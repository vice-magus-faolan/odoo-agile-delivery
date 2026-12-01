"""Whole-Sprint load and native rendered planning/configuration coverage."""

from odoo.exceptions import AccessError
from odoo.tests import HttpCase, tagged

from odoo.addons.mail.tests.common import mail_new_test_user


@tagged("post_install", "-at_install", "agile_capacity")
class TestPlanningCapacity(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.reader = mail_new_test_user(
            cls.env,
            "capacity_ui_reader",
            groups="project.group_project_user,project.group_project_milestone",
        )
        cls.planner = mail_new_test_user(
            cls.env,
            "capacity_ui_planner",
            groups="project_scrum.group_scrum_master,project.group_project_milestone",
        )
        cls.project = cls.env["project.project"].create(
            {
                "name": "Team capacity planning",
                "agile_enabled": True,
                "agile_key": "CAPUI",
                "agile_estimation_method": "fibonacci",
                "allow_milestones": True,
                "privacy_visibility": "employees",
                "company_id": cls.env.company.id,
            }
        )
        cls.teams = cls.env["project.agile.team"].create(
            [
                {"name": name, "project_id": cls.project.id}
                for name in ("Capacity Alpha", "Capacity Beta")
            ]
        )
        cls.sprints = cls.env["project.sprint"].create(
            [
                {
                    "name": "Alpha capacity Sprint",
                    "project_id": cls.project.id,
                    "team_id": cls.teams[0].id,
                    "capacity_unit": "points",
                    "capacity_amount": 0,
                    "capacity_note": "Manual workshop assumption",
                },
                {
                    "name": "Beta capacity Sprint",
                    "project_id": cls.project.id,
                    "team_id": cls.teams[1].id,
                    "capacity_unit": "hours",
                    "capacity_amount": 8,
                },
                {
                    "name": "Unset capacity Sprint",
                    "project_id": cls.project.id,
                    "team_id": cls.teams[0].id,
                },
            ]
        )
        cls.point_type = cls.env["project.agile.item.type"].create(
            {
                "name": "Capacity UI points",
                "code": "capacity_ui_points",
                "can_schedule_in_sprint": True,
            }
        )
        cls.hour_type = cls.env["project.agile.item.type"].create(
            {
                "name": "Capacity UI hours",
                "code": "capacity_ui_hours",
                "can_schedule_in_sprint": True,
                "uses_story_points": False,
            }
        )
        cls.release = cls.env["project.milestone"].create(
            {"name": "Capacity release", "project_id": cls.project.id}
        )
        cls.points = cls.env["project.task"].create(
            [
                {
                    "name": f"Capacity point {index:03}",
                    "project_id": cls.project.id,
                    "agile_item_type_id": cls.point_type.id,
                    "sprint_id": cls.sprints[0].id,
                    "agile_story_points": 1,
                    "allocated_hours": 99,
                    "agile_backlog_sequence": index,
                    "milestone_id": cls.release.id if index == 0 else False,
                }
                for index in range(101)
            ]
        )
        cls.hour = cls.env["project.task"].create(
            {
                "name": "Capacity hour work",
                "project_id": cls.project.id,
                "agile_item_type_id": cls.hour_type.id,
                "sprint_id": cls.sprints[0].id,
                "allocated_hours": 5,
                "agile_story_points": 8,
                "agile_backlog_sequence": 200,
            }
        )
        cls.env["project.task"].create(
            [
                {
                    "name": "Unestimated capacity points",
                    "project_id": cls.project.id,
                    "agile_item_type_id": cls.point_type.id,
                    "sprint_id": cls.sprints[0].id,
                    "agile_backlog_sequence": 201,
                },
                {
                    "name": "Unestimated capacity hours",
                    "project_id": cls.project.id,
                    "agile_item_type_id": cls.hour_type.id,
                    "sprint_id": cls.sprints[0].id,
                    "agile_backlog_sequence": 202,
                },
                {
                    "name": "Beta allocated work",
                    "project_id": cls.project.id,
                    "agile_item_type_id": cls.hour_type.id,
                    "sprint_id": cls.sprints[1].id,
                    "allocated_hours": 3,
                },
            ]
        )
        cls.sprints[:2].action_start()

    def _snapshot(self, **options):
        return (
            self.env["project.project"]
            .with_user(self.reader)
            .get_agile_planning_snapshot(self.project.id, **options)
        )

    def test_complete_load_ignores_cards_milestones_and_pages_but_not_teams(self):
        first = self._snapshot(team_id=self.teams[0].id)
        alpha = next(row for row in first["sprints"] if row["id"] == self.sprints[0].id)
        self.assertEqual(len(alpha["items"]), 100)
        self.assertEqual(alpha["item_count"], 104)
        self.assertEqual(alpha["capacity"]["loads"][0]["load"], 101)
        self.assertEqual(alpha["capacity"]["loads"][1]["load"], 5)
        self.assertEqual(
            [row["unestimated_items"] for row in alpha["capacity"]["loads"]], [1, 1]
        )
        second = self._snapshot(
            team_id=self.teams[0].id, task_cursor=first["pages"]["tasks"]
        )
        self.assertEqual(
            next(row for row in second["sprints"] if row["id"] == alpha["id"])[
                "capacity"
            ],
            alpha["capacity"],
        )
        filtered = self._snapshot(
            team_id=self.teams[0].id, milestone_id=self.release.id
        )
        selected = next(row for row in filtered["sprints"] if row["id"] == alpha["id"])
        self.assertEqual(selected["item_count"], 1)
        self.assertEqual(selected["current_points"], 1)
        self.assertEqual(selected["capacity"], alpha["capacity"])
        beta = self._snapshot(team_id=self.teams[1].id)["sprints"]
        self.assertEqual([row["id"] for row in beta], self.sprints[1].ids)
        self.assertEqual(beta[0]["capacity"]["loads"][1]["load"], 3)
        self.assertEqual(beta[0]["capacity"]["loads"][1]["remaining"], 5)

    def test_public_snapshot_fractional_hours_preserve_raw_load_and_history(self):
        sprint = self.sprints[1]
        tasks = self.env["project.task"].search([("sprint_id", "=", sprint.id)])
        tasks.write({"allocated_hours": 0.1})
        extra = self.env["project.task"].create(
            {
                "name": "Fractional capacity hours",
                "project_id": self.project.id,
                "agile_item_type_id": self.hour_type.id,
                "sprint_id": sprint.id,
                "allocated_hours": 0.2,
            }
        )
        history = sprint.scope_event_ids.read(load=None)
        sprint.write({"capacity_amount": 0.3})
        equal = self._snapshot(team_id=self.teams[1].id)["sprints"][0]["capacity"]
        self.assertEqual(equal["loads"][1]["overflow"], 0)
        self.assertEqual(equal["loads"][1]["remaining"], 0)
        extra.write({"allocated_hours": 0})
        tasks.write({"allocated_hours": 7 + 20 / 60})
        sprint.write({"capacity_amount": 8})
        remaining = self._snapshot(team_id=self.teams[1].id)["sprints"][0]["capacity"]
        self.assertEqual(remaining["loads"][1]["load"], 7 + 20 / 60)
        self.assertAlmostEqual(remaining["loads"][1]["remaining"], 40 / 60)
        self.assertEqual(remaining["loads"][1]["overflow"], 0)
        sprint.write({"capacity_amount": 7})
        over = self._snapshot(team_id=self.teams[1].id)["sprints"][0]["capacity"]
        self.assertAlmostEqual(over["loads"][1]["overflow"], 20 / 60)
        self.assertEqual(over["loads"][1]["remaining"], 0)
        self.assertEqual(history, sprint.scope_event_ids.read(load=None))
        self.assertEqual(tasks.allocated_hours, 7 + 20 / 60)

    def test_hidden_work_and_teams_do_not_supply_capacity_totals(self):
        self.env["ir.rule"].create(
            {
                "name": "Hidden capacity point",
                "model_id": self.env["ir.model"]._get_id("project.task"),
                "domain_force": repr([("id", "!=", self.points[0].id)]),
            }
        )
        self.env.invalidate_all()
        alpha = next(
            row
            for row in self._snapshot()["sprints"]
            if row["id"] == self.sprints[0].id
        )
        self.assertEqual(alpha["capacity"]["loads"][0]["load"], 100)
        self.env["ir.rule"].create(
            {
                "name": "Hidden capacity team",
                "model_id": self.env["ir.model"]._get_id("project.agile.team"),
                "domain_force": repr([("id", "!=", self.teams[0].id)]),
            }
        )
        self.env.invalidate_all()
        self.assertEqual(
            [row["id"] for row in self._snapshot()["sprints"]], self.sprints[1].ids
        )
        with self.assertRaises(AccessError):
            self._snapshot(team_id=self.teams[0].id)

    def _action(self):
        return self.env["ir.actions.act_window"].create(
            {
                "name": "Team capacity Project",
                "res_model": "project.project",
                "res_id": self.project.id,
                "view_mode": "form",
            }
        )

    def test_real_planning_load_filters_pages_and_reader_configuration(self):
        history = self.sprints.scope_event_ids.read(load=None)
        self.start_tour(
            f"/odoo/action-{self._action().id}",
            "agile_capacity_reader",
            login=self.reader.login,
        )
        self.assertEqual(history, self.sprints.scope_event_ids.read(load=None))
        self.assertEqual(self.sprints[0].capacity_amount, 0)

    def test_real_post_start_native_capacity_edit_and_refreshed_comparison(self):
        events = self.sprints.scope_event_ids
        history = events.read(load=None)
        committed = self.sprints[0].committed_task_ids.ids
        self.assertFalse(self.planner.has_group("project.group_project_manager"))
        self.assertFalse(self.planner.has_group("base.group_system"))
        action = self._action()
        self.start_tour(
            f"/odoo/action-{action.id}", "agile_capacity_edit", login=self.planner.login
        )
        self.assertEqual(self.sprints[0].capacity_amount, 2)
        self.assertEqual(events, self.sprints.scope_event_ids)
        self.assertEqual(history, events.read(load=None))
        self.assertEqual(committed, self.sprints[0].committed_task_ids.ids)
        self.start_tour(
            f"/odoo/action-{action.id}",
            "agile_capacity_updated",
            login=self.reader.login,
        )
        self.assertEqual(history, events.read(load=None))
