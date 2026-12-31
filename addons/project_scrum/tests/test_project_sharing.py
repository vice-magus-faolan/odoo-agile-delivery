from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.project_agile.tests.test_project_sharing import (
    ProjectSharingStateCommon,
    ProjectSharingStateTourCommon,
)


class SprintSharingCommon(ProjectSharingStateCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.item_type.can_schedule_in_sprint = True
        cls.project = cls._project(
            "PSSPRINT", cls.item_type, agile_estimation_method="fibonacci"
        )
        cls.reader = cls._portal("sprint_reader")
        cls._share(cls.project, {**cls.modes, cls.reader: "read"})
        cls.team = cls.env["project.agile.team"].create(
            {"name": "Internal team", "project_id": cls.project.id}
        )
        cls.sprint = cls.env["project.sprint"].create(
            {
                "name": "Internal Sprint",
                "project_id": cls.project.id,
                "team_id": cls.team.id,
            }
        )

    def _history(self, tasks):
        events = self.env["project.sprint.scope.event"].search(
            [("task_id", "in", tasks.ids)], order="id"
        )
        return [
            (event.task_id, event.event_type, event.actor_id, event.story_points)
            for event in events
        ]


@tagged("post_install", "-at_install")
class TestSprintProjectSharing(SprintSharingCommon):
    def _scheduled(self, author, name="Planned work", points=5):
        task = self._task(author, self.project, name)
        task.sudo().message_subscribe(self.limited.partner_id.ids)
        task.with_user(self.manager).write(
            {"sprint_id": self.sprint.id, "agile_story_points": points}
        )
        return task

    def test_unscheduled_and_draft_work_records_no_history(self):
        unscheduled = self._task(self.editor, self.project, "Unscheduled")
        planned = self._scheduled(self.manager)
        for task in (unscheduled, planned):
            for state in ("1_done", "01_in_progress"):
                self._set_state(task, self.editor, state)
        self.assertFalse(self._history(unscheduled | planned))
        self.assertFalse(unscheduled.sudo().sprint_id)
        self.assertEqual(planned.sudo().sprint_id, self.sprint)

    def test_active_sprint_records_each_customer_change_once(self):
        tasks = self._scheduled(self.manager) | self._scheduled(self.editor, points=3)
        self.sprint.action_start()
        for task in tasks:
            points = task.sudo().agile_story_points
            expected = self._history(task)
            self.assertEqual([event[1] for event in expected], ["committed"])
            for user in (self.editor, self.limited):
                for state, event_type in (
                    ("1_done", "completed"),
                    ("01_in_progress", "reopened"),
                ):
                    with self.subTest(task=task.id, user=user.login, state=state):
                        # Saving the same state again is not another transition.
                        self._set_state(task, user, state)
                        self._set_state(task, user, state)
                        expected.append((task.sudo(), event_type, user, points))
                        self.assertEqual(self._history(task), expected)
            self.assertEqual(task.sudo().sprint_id, self.sprint)
            self.assertEqual(task.sudo().agile_team_id, self.team)
        self.assertEqual(self.sprint.committed_task_ids, tasks.sudo())
        self.assertFalse(self.sprint.scope_event_ids.filtered("reason"))

    def test_one_save_records_one_event_per_task(self):
        tasks = self._scheduled(self.manager) | self._scheduled(self.editor)
        self.sprint.action_start()
        before = len(self._history(tasks))
        # A request can name the same record more than once.
        repeated = self.env["project.task"].with_user(self.editor)
        repeated.browse([*tasks.ids, *tasks.ids]).write({"state": "1_done"})
        completed = self._history(tasks)[before:]
        self.assertEqual(
            [(event[0], event[1]) for event in completed],
            [(task.sudo(), "completed") for task in tasks],
        )

    def test_reopening_blocked_work_records_one_event(self):
        self.project.allow_task_dependencies = True
        blocker = self._task(self.manager, self.project, "Open blocker")
        task = self._scheduled(self.manager)
        self.sprint.action_start()
        self._set_state(task, self.editor, "1_done")
        task.write({"depend_on_ids": [Command.link(blocker.id)]})
        before = self._history(task)
        # Odoo then moves the task to Waiting, which is not another transition.
        task.with_user(self.editor).write({"state": "01_in_progress"})
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(task.state, "04_waiting_normal")
        self.assertEqual(
            self._history(task),
            [*before, (task.sudo(), "reopened", self.editor, 5)],
        )

    def test_refused_change_records_no_history(self):
        shared = self._scheduled(self.editor, "Shared")
        hidden = self._scheduled(self.manager, "Not followed")
        hidden.message_unsubscribe(self.limited.partner_id.ids)
        tasks = shared | hidden
        self.sprint.action_start()
        before = self._history(tasks)
        done = {"state": "1_done"}
        for user, work, values in (
            (self.reader, shared, done),
            (self.limited, hidden, done),
            (self.limited, tasks, done),
            (self.editor, shared, {**done, "sprint_id": False}),
            (self.editor, shared, {**done, "sprint_id": self.sprint.id}),
            (self.editor, shared, {**done, "agile_team_id": False}),
            (self.editor, shared, {**done, "agile_story_points": 8}),
        ):
            with self.subTest(user=user.login, values=values):
                with self.assertRaises(AccessError):
                    work.with_user(user).write(values)
                self.env.invalidate_all()
                self.assertEqual(set(tasks.sudo().mapped("state")), {"01_in_progress"})
                self.assertEqual(tasks.sudo().sprint_id, self.sprint)
                self.assertEqual(self._history(tasks), before)

    def test_closed_sprint_history_is_not_rewritten(self):
        task = self._scheduled(self.manager)
        self.sprint.action_start()
        self._set_state(task, self.editor, "1_done")
        self.sprint.action_close()
        self.assertEqual(self.sprint.state, "closed")
        before = self._history(task)
        self.assertEqual([event[1] for event in before], ["committed", "completed"])
        for state in ("01_in_progress", "1_done"):
            self._set_state(task, self.editor, state)
        self.assertEqual(self._history(task), before)
        self.assertEqual(task.sudo().sprint_id, self.sprint)

    def test_customers_gain_no_scrum_access(self):
        task = self._scheduled(self.editor)
        self.sprint.action_start()
        for user in (self.editor, self.limited):
            caller = self._set_state(task, user, "1_done")
            for name in ("sprint_id", "agile_team_id", "agile_story_points"):
                with self.assertRaises(AccessError):
                    caller.read([name])
            for model in (
                "project.sprint",
                "project.agile.team",
                "project.sprint.scope.event",
            ):
                with self.assertRaises(AccessError):
                    self.env[model].with_user(user).search([])


@tagged("post_install", "-at_install")
class TestSprintProjectSharingTour(ProjectSharingStateTourCommon, SprintSharingCommon):
    def test_customer_completes_and_reopens_active_sprint_work(self):
        for user in (self.editor, self.limited):
            tasks = (
                self._task(self.manager, self.project, "Staff request")
                | self._task(user, self.project, "Customer request")
            ).sudo()
            with self.subTest(user=user.login):
                tasks.message_subscribe(user.partner_id.ids)
                tasks.write({"sprint_id": self.sprint.id, "agile_story_points": 5})
                if self.sprint.state == "draft":
                    self.sprint.action_start()
                before = self._history(tasks)
                expected = []
                for state, event_type in (
                    ("1_done", "completed"),
                    ("01_in_progress", "reopened"),
                ):
                    self._change_in_browser(user, tasks, state)
                    expected += [(task, event_type, user, 5) for task in tasks]
                    self.assertEqual(self._history(tasks)[len(before) :], expected)
            # The next customer starts with a board of their own requests.
            tasks.active = False
