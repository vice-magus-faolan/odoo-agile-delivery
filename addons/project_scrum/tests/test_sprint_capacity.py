"""Capacity is an assumption, never a placement or historical authority."""

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.mail.tests.common import mail_new_test_user


@tagged("post_install", "-at_install")
class TestSprintCapacity(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.reader = mail_new_test_user(
            cls.env, "capacity_reader", groups="project.group_project_user"
        )
        cls.planner = mail_new_test_user(
            cls.env, "capacity_planner", groups="project_scrum.group_scrum_master"
        )
        cls.project = cls.env["project.project"].create(
            {
                "name": "Capacity Project",
                "agile_enabled": True,
                "agile_key": "CAPACITY",
                "agile_estimation_method": "fibonacci",
                "privacy_visibility": "employees",
                "company_id": cls.env.company.id,
            }
        )
        cls.team = cls.env["project.agile.team"].create(
            {"name": "Capacity team", "project_id": cls.project.id}
        )
        cls.sprint = (
            cls.env["project.sprint"]
            .with_user(cls.planner)
            .create(
                {
                    "name": "Capacity Sprint",
                    "project_id": cls.project.id,
                    "team_id": cls.team.id,
                }
            )
        )
        cls.point_type = cls.env["project.agile.item.type"].create(
            {
                "name": "Capacity point work",
                "code": "capacity_points",
                "can_schedule_in_sprint": True,
                "uses_story_points": True,
            }
        )
        cls.hour_type = cls.env["project.agile.item.type"].create(
            {
                "name": "Capacity hour work",
                "code": "capacity_hours",
                "can_schedule_in_sprint": True,
                "uses_story_points": False,
            }
        )
        cls.point_task = cls._task(
            "Point work", cls.point_type, agile_story_points=3, allocated_hours=99
        )
        cls.hour_task = cls._task(
            "Hour work", cls.hour_type, allocated_hours=5, agile_story_points=8
        )
        cls.missing_points = cls._task("Missing points", cls.point_type)
        cls.missing_hours = cls._task("Missing hours", cls.hour_type)
        cls.negative_hours = cls._task(
            "Nonpositive hours", cls.hour_type, allocated_hours=-3
        )

    @classmethod
    def _task(cls, name, item_type, **values):
        return cls.env["project.task"].create(
            {
                "name": name,
                "project_id": cls.project.id,
                "agile_item_type_id": item_type.id,
                "sprint_id": cls.sprint.id,
                **values,
            }
        )

    def _comparison(self):
        return self.sprint.with_user(self.reader)._get_capacity_comparisons()[
            self.sprint.id
        ]

    def test_units_unset_zero_and_unestimated_are_not_combined(self):
        self.assertFalse(self.sprint.env.su)
        initial = self._comparison()
        self.assertFalse(initial["unit"])
        self.assertEqual(initial["loads"][0]["load"], 3)
        self.assertEqual(initial["loads"][1]["load"], 5)
        self.assertEqual(initial["loads"][0]["unestimated_items"], 1)
        self.assertEqual(initial["loads"][1]["unestimated_items"], 2)
        self.sprint.write({"capacity_unit": "points", "capacity_amount": 0})
        zero = self._comparison()
        self.assertEqual(zero["unit"], "points")
        self.assertEqual(zero["amount"], 0)
        self.assertEqual(zero["loads"][0]["overflow"], 3)
        self.assertEqual(zero["loads"][0]["remaining"], 0)
        self.sprint.write({"capacity_unit": "hours", "capacity_amount": 8})
        hours = self._comparison()
        self.assertEqual(hours["loads"][1]["remaining"], 3)
        self.assertEqual(hours["loads"][1]["overflow"], 0)
        self.sprint.write({"capacity_unit": False})
        self.assertFalse(self._comparison()["unit"])

    def test_fractional_hours_compare_at_minute_precision_without_changing_inputs(self):
        self.hour_task.write({"allocated_hours": 0.1})
        self._task("Fractional hours", self.hour_type, allocated_hours=0.2)
        self.sprint.write({"capacity_unit": "hours", "capacity_amount": 0.3})
        equal = self._comparison()["loads"][1]
        self.assertEqual(equal["overflow"], 0)
        self.assertEqual(equal["remaining"], 0)
        self.assertEqual(self.hour_task.allocated_hours, 0.1)
        self.assertEqual(self.sprint.capacity_amount, 0.3)
        self.sprint.write({"capacity_amount": 0.8})
        remaining = self._comparison()["loads"][1]
        self.assertEqual(remaining["remaining"], 0.5)
        self.assertEqual(remaining["overflow"], 0)
        self.sprint.write({"capacity_amount": 0.05})
        over = self._comparison()["loads"][1]
        self.assertEqual(over["remaining"], 0)
        self.assertEqual(over["overflow"], 0.25)
        self.assertEqual(over["load"], equal["load"])
        self.assertEqual(self._comparison()["loads"][0]["load"], 3)
        self.assertIsNone(self._comparison()["loads"][0]["overflow"])

    def test_capacity_edits_and_post_start_estimates_preserve_original_history(self):
        self.sprint.action_start()
        events = self.sprint.scope_event_ids
        history = events.read(load=None)
        committed = self.sprint.committed_task_ids.ids
        placement = (self.point_task | self.hour_task).read(
            ["sprint_id", "agile_team_id"], load=None
        )
        self.sprint.write(
            {
                "capacity_unit": "points",
                "capacity_amount": 0,
                "capacity_note": "Manual planning workshop",
            }
        )
        self.assertEqual(history, events.read(load=None))
        self.assertEqual(events, self.sprint.scope_event_ids)
        self.assertEqual(self.sprint.committed_task_ids.ids, committed)
        self.point_task.with_user(self.reader).write({"agile_story_points": 5})
        self.hour_task.with_user(self.reader).write({"allocated_hours": 8})
        self.assertEqual(self._comparison()["loads"][0]["overflow"], 5)
        self.assertEqual(self._comparison()["loads"][1]["load"], 8)
        self.assertEqual(history, events.read(load=None))
        self.assertEqual(
            placement,
            (self.point_task | self.hour_task).read(
                ["sprint_id", "agile_team_id"], load=None
            ),
        )
        new_events = self.sprint.scope_event_ids - events
        self.assertEqual(new_events.mapped("event_type"), ["reestimated"])
        self.assertEqual(new_events.task_id, self.point_task)
        self.assertEqual(new_events.previous_story_points, 3)
        self.assertEqual(new_events.story_points, 5)
        self.assertEqual(self.sprint.committed_task_ids.ids, committed)

    def test_caller_visible_allocation_includes_done_and_cancelled_not_archives(self):
        self.point_task.write({"state": "1_done"})
        self.hour_task.write({"state": "1_canceled"})
        self.assertEqual(self._comparison()["loads"][0]["load"], 3)
        self.assertEqual(self._comparison()["loads"][1]["load"], 5)
        self.env["ir.rule"].create(
            {
                "name": "Hide capacity hours",
                "model_id": self.env["ir.model"]._get_id("project.task"),
                "domain_force": repr([("id", "!=", self.hour_task.id)]),
            }
        )
        self.env.invalidate_all()
        self.assertEqual(self._comparison()["loads"][1]["load"], 0)
        self._task(
            "Template allocation",
            self.point_type,
            is_template=True,
            agile_story_points=8,
        )
        self.assertEqual(self._comparison()["loads"][0]["load"], 3)
        self.point_task.active = False
        self.assertEqual(self._comparison()["loads"][0]["load"], 0)
        self.assertEqual(
            self.sprint.with_context(active_test=False)._get_capacity_comparisons()[
                self.sprint.id
            ]["loads"][0]["load"],
            0,
        )

    def test_existing_configuration_rights_and_invalid_inputs(self):
        self.assertFalse(self.planner.has_group("project.group_project_manager"))
        self.assertFalse(self.planner.has_group("base.group_system"))
        for values in (
            {"capacity_unit": "points"},
            {"capacity_amount": 8},
            {"capacity_note": "Forged assumption"},
        ):
            with self.assertRaises(AccessError), self.cr.savepoint():
                self.sprint.with_user(self.reader).write(values)
        for amount in (-1, float("inf"), float("nan")):
            with self.assertRaises(ValidationError), self.cr.savepoint():
                self.sprint.write({"capacity_amount": amount})
        self.sprint.write({"capacity_unit": "points", "capacity_amount": 3})
        self.assertEqual(self._comparison()["loads"][0]["remaining"], 0)
        self.assertEqual(self._comparison()["loads"][0]["overflow"], 0)
        self.assertFalse(self.sprint.copy().capacity_unit)

    def test_project_and_company_revocation_deny_configuration(self):
        self.project.write({"privacy_visibility": "followers"})
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.sprint.write({"capacity_unit": "hours"})
        self.assertFalse(
            self.env["project.sprint"]
            .with_user(self.reader)
            .search([("id", "=", self.sprint.id)])
        )
        self.project.write({"privacy_visibility": "employees"})
        self.sprint.write({"capacity_unit": "hours"})
        company = self.env["res.company"].create({"name": "Foreign capacity company"})
        other_project = self.env["project.project"].create(
            {
                "name": "Foreign Capacity",
                "agile_enabled": True,
                "agile_key": "FOREIGNCAP",
                "privacy_visibility": "employees",
                "company_id": company.id,
            }
        )
        other_team = self.env["project.agile.team"].create(
            {"name": "Foreign team", "project_id": other_project.id}
        )
        other = self.env["project.sprint"].create(
            {
                "name": "Foreign Sprint",
                "project_id": other_project.id,
                "team_id": other_team.id,
            }
        )
        with self.assertRaises(AccessError), self.cr.savepoint():
            other.with_user(self.planner).write({"capacity_unit": "hours"})
        self.assertFalse(
            self.env["project.sprint"]
            .with_user(self.reader)
            .search([("id", "=", other.id)])
        )
