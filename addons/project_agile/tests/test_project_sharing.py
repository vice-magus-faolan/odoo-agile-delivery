from contextlib import contextmanager

from psycopg2.errors import NotNullViolation

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form, HttpCase, tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

from odoo.addons.mail.tests.common import mail_new_test_user

INTERNAL_TEMPLATE = "<p>Internal triage checklist</p>"


class ProjectSharingCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = mail_new_test_user(
            cls.env, "sharing_manager", groups="project.group_project_manager"
        )
        cls.item_type = cls.env["project.agile.item.type"].create(
            {
                "name": "Client request",
                "code": "sharing_client_request",
                "tracks_environments": True,
                "new_description_template": INTERNAL_TEMPLATE,
            }
        )

    @classmethod
    def _portal(cls, login):
        return mail_new_test_user(cls.env, login, groups="base.group_portal")

    @classmethod
    def _project(cls, key, item_type=None, **values):
        """An Agile Project whose first column is reserved for another item type."""
        story = cls.env.ref("project_agile.project_agile_item_type_story")
        return (
            cls.env["project.project"]
            .with_user(cls.manager)
            .create(
                {
                    "name": "Shared client board",
                    "privacy_visibility": "portal",
                    "agile_enabled": True,
                    "agile_key": key,
                    "agile_default_item_type_id": item_type and item_type.id,
                    "agile_environment_ids": [Command.create({"name": "Production"})],
                    "type_ids": [
                        Command.create(
                            {
                                "name": "Story intake",
                                "sequence": 1,
                                "agile_item_type_ids": [Command.set(story.ids)],
                            }
                        ),
                        Command.create({"name": "New", "sequence": 2}),
                        Command.create({"name": "Finished", "sequence": 3}),
                    ],
                    **values,
                }
            )
        )

    @classmethod
    def _share(cls, project, modes):
        """Use the native Share wizard, without sending invitations."""
        cls.env["project.share.wizard"].with_user(cls.manager).create(
            {
                "res_model": "project.project",
                "res_id": project.id,
                "collaborator_ids": [
                    Command.create(
                        {
                            "partner_id": user.partner_id.id,
                            "access_mode": mode,
                            "send_invitation": False,
                        }
                    )
                    for user, mode in modes.items()
                ],
            }
        ).action_share_record()

    def _next_number(self, project):
        """Number of the next key. Used numbers survive a database rollback."""
        self.env.invalidate_all()
        sequence = self.env["ir.sequence"].search(
            [("code", "=", project._agile_sequence_code())]
        )
        return sequence.number_next_actual

    def _count(self, project):
        tasks = self.env["project.task"].with_context(active_test=False)
        return tasks.search_count([("project_id", "=", project.id)])

    def _assert_agile_policy(self, task, project, number):
        """Check the internal values the customer cannot see."""
        task = task.sudo()
        self.assertEqual(task.project_id, project)
        self.assertEqual(task.agile_key, f"{project.agile_key}-{number}")
        self.assertEqual(task.agile_item_type_id, project.agile_default_item_type_id)
        self.assertEqual(
            task.agile_environment_status_ids.environment_id,
            project.agile_environment_ids
            if project.agile_default_item_type_id
            else self.env["project.agile.environment"],
        )


@tagged("post_install", "-at_install")
class TestProjectSharingCreate(ProjectSharingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.editor = cls._portal("sharing_editor")
        cls.limited = cls._portal("sharing_limited")
        cls.reader = cls._portal("sharing_reader")
        cls.outsider = cls._portal("sharing_outsider")
        cls.typed = cls._project("PSTYPED", cls.item_type)
        cls.untyped = cls._project("PSNONE")
        for project in cls.typed | cls.untyped:
            cls._share(
                project,
                {cls.editor: "edit", cls.limited: "edit_limited", cls.reader: "read"},
            )
        cls.other = cls._project("PSOTHER", cls.item_type)
        cls._share(cls.other, {cls.outsider: "edit"})

    def _tasks(self, user, project, **context):
        tasks = self.env["project.task"].with_user(user)
        self.assertFalse(tasks.env.su)
        return tasks.with_context(default_project_id=project.id, **context)

    def _stage(self, project, name):
        return project.type_ids.filtered(lambda stage: stage.name == name)

    @contextmanager
    def _assert_refused(self, error, projects):
        """The attempt fails, stores no row and uses no key in any Project."""
        before = [(self._count(p), self._next_number(p)) for p in projects]
        with self.assertRaises(error):
            yield
        after = [(self._count(p), self._next_number(p)) for p in projects]
        self.assertEqual(after, before)

    def test_both_edit_modes_create_typed_and_untyped_work(self):
        self.assertFalse(self.untyped.agile_default_item_type_id)
        for project in self.typed | self.untyped:
            for user in (self.editor, self.limited):
                with self.subTest(project=project.agile_key, user=user.login):
                    number = self._next_number(project)
                    task = self._tasks(user, project).create(
                        {"name": "Customer request", "description": "<p>My words</p>"}
                    )
                    self.env.invalidate_all()
                    self.assertEqual(task.name, "Customer request")
                    self.assertEqual(task.description, "<p>My words</p>")
                    task.write({"name": "Customer correction"})
                    self.assertEqual(task.display_name, "Customer correction")
                    self.assertEqual(task.sudo().create_uid, user)
                    self.assertIn(user.partner_id, task.sudo().message_partner_ids)
                    self._assert_agile_policy(task, project, number)
                    self.assertEqual(self._next_number(project), number + 1)
                    for name in ("agile_key", "agile_item_type_id"):
                        with self.assertRaises(AccessError):
                            task.read([name])

    def test_sharing_form_defaults_hide_internal_configuration(self):
        fields_list = ["stage_id", "description", "agile_key", "agile_item_type_id"]
        for project, stage in ((self.typed, "New"), (self.untyped, "Story intake")):
            tasks = self._tasks(self.editor, project)
            stage = self._stage(project, stage)
            self.assertEqual(tasks.default_get(fields_list), {"stage_id": stage.id})
            number = self._next_number(project)
            view = "project.project_sharing_project_task_view_form"
            with Form(tasks, view=view) as form:
                self.assertEqual(form.stage_id, stage)
                self.assertFalse(form.description)
                form.name = "Form request"
            self.assertEqual(form.record.sudo().stage_id, stage)
            self._assert_agile_policy(form.record, project, number)
        # Only Edit collaborators receive a default derived from the hidden type.
        self.assertEqual(
            self._tasks(self.reader, self.typed).default_get(fields_list),
            {"stage_id": self._stage(self.typed, "Story intake").id},
        )

    def test_internal_template_is_not_shown_to_customers(self):
        customer = self._tasks(self.editor, self.typed).create({"name": "Short"})
        self.assertFalse(customer.description)
        explicit = self._tasks(
            self.editor, self.typed, default_description="<p>Link text</p>"
        ).create({"name": "Prefilled"})
        self.assertEqual(explicit.description, "<p>Link text</p>")
        internal = self._tasks(self.manager, self.typed).create({"name": "Team work"})
        self.assertEqual(internal.description, INTERNAL_TEMPLATE)

    def test_chosen_column_stays_unless_the_type_forbids_it(self):
        for project, chosen, expected in (
            (self.typed, "Finished", "Finished"),
            (self.typed, "Story intake", "New"),
            (self.untyped, "Story intake", "Story intake"),
        ):
            stage = self._stage(project, chosen)
            for context, values in (
                ({"default_stage_id": stage.id}, {}),
                ({}, {"stage_id": stage.id}),
            ):
                task = self._tasks(self.editor, project, **context).create(
                    {"name": "Column request", **values}
                )
                self.assertEqual(task.stage_id, self._stage(project, expected))

    def test_archived_default_type_leaves_work_untyped(self):
        self.item_type.active = False
        task = self._tasks(self.editor, self.typed).create({"name": "No active type"})
        self.assertFalse(task.sudo().agile_item_type_id)
        self.assertTrue(task.sudo().agile_key)

    def test_forged_internal_input_stores_nothing(self):
        for project in self.typed | self.untyped:
            for values in (
                {"agile_key": f"{project.agile_key}-99"},
                {"agile_key": False},
                {"agile_item_type_id": self.item_type.id},
                {"agile_item_type_id": False},
                {"agile_story_points": 5},
                {"agile_tracks_environments": True},
                {"agile_environment_status_ids": []},
                {"project_id": self.other.id},
            ):
                defaults = {
                    f"default_{name}": value
                    for name, value in values.items()
                    if name != "project_id"
                }
                attempts = [({}, [{"name": "Valid"}, {"name": "Forged", **values}])]
                if defaults:
                    attempts.append((defaults, [{"name": "Forged default"}]))
                for context, vals_list in attempts:
                    # Client context never stands in for authorization.
                    tasks = self._tasks(
                        self.editor, project, project_sharing_create=True, **context
                    )
                    with (
                        self.subTest(values=values, context=context),
                        self._assert_refused(AccessError, project | self.other),
                    ):
                        tasks.create(vals_list)

    def test_unauthorized_callers_store_nothing(self):
        company = self.env["res.company"].create({"name": "Other sharing company"})
        self.manager.company_ids |= company
        foreign = self._project("PSFOREIGN", self.item_type, company_id=company.id)
        self._share(foreign, {self.editor: "edit"})
        for user, project in (
            (self.reader, self.typed),
            (self.reader, self.untyped),
            (self.outsider, self.typed),
            (self.outsider, self.untyped),
            (self.editor, self.other),
            (self.editor, foreign),
        ):
            with (
                self.subTest(user=user.login, project=project.agile_key),
                self._assert_refused(AccessError, project),
            ):
                self._tasks(user, project).create({"name": "Refused"})

    def test_limited_collaborator_sees_only_followed_work(self):
        team_task = self._tasks(self.manager, self.typed).create({"name": "Team work"})
        # Odoo lets current collaborators follow work created after sharing.
        team_task.message_unsubscribe(self.limited.partner_id.ids)
        own = self._tasks(self.limited, self.typed).create({"name": "Own request"})
        tasks = self.env["project.task"].with_user(self.limited)
        self.assertEqual(tasks.search([("project_id", "=", self.typed.id)]), own)
        with self.assertRaises(AccessError):
            team_task.with_user(self.limited).read(["name"])
        with self.assertRaises(AccessError):
            tasks.create({"name": "Below hidden work", "parent_id": team_task.id})

    def test_subtasks_follow_the_configured_type_policy(self):
        children = [Command.create({"name": "Customer detail"})]
        for context, values in (
            ({}, {"child_ids": children}),
            ({"default_child_ids": children}, {}),
        ):
            with self._assert_refused(ValidationError, self.typed):
                self._tasks(self.editor, self.typed, **context).create(
                    {"name": "Refused breakdown", **values}
                )
        self.item_type.allowed_child_type_ids = self.item_type
        parent = self._tasks(self.editor, self.typed).create(
            {"name": "Accepted breakdown", "child_ids": children}
        )
        parent.write({"child_ids": [Command.create({"name": "Later detail"})]})
        work = parent.sudo() | parent.sudo().child_ids
        self.assertEqual(len(work), 3)
        self.assertEqual(work.agile_item_type_id, self.item_type)
        self.assertEqual(len(set(work.mapped("agile_key"))), 3)
        self.assertTrue(all(work.mapped("agile_key")))

    def _breakdown(self, *names, **values):
        """Commands for one subtask per level; values go on the deepest one."""
        *outer, last = names
        commands = [Command.create({"name": last, **values})]
        for name in reversed(outer):
            commands = [Command.create({"name": name, "child_ids": commands})]
        return commands

    def test_refused_subtask_stores_nothing_from_the_batch(self):
        self.item_type.allowed_child_type_ids = self.item_type
        denied_value = {"agile_key": False}
        for valid, denied in (
            (self._breakdown("Detail"), self._breakdown("Denied", **denied_value)),
            (
                self._breakdown("Middle", "Detail"),
                self._breakdown("Middle", "Denied", **denied_value),
            ),
        ):
            for context, first, second in (
                ({}, {"child_ids": valid}, {"child_ids": denied}),
                ({"default_child_ids": valid}, {}, {"child_ids": denied}),
                ({"default_child_ids": denied}, {"child_ids": valid}, {}),
            ):
                with (
                    self.subTest(context=context, first=first, second=second),
                    self._assert_refused(AccessError, self.typed),
                ):
                    self._tasks(self.editor, self.typed, **context).create(
                        [{"name": "First", **first}, {"name": "Second", **second}]
                    )

    def test_accepted_batch_gives_every_task_one_key(self):
        self.item_type.allowed_child_type_ids = self.item_type
        number = self._next_number(self.typed)
        parents = self._tasks(
            self.editor,
            self.typed,
            default_child_ids=self._breakdown("Middle", "Deep detail"),
        ).create(
            [
                {"name": "First"},
                {"name": "Second", "child_ids": self._breakdown("Detail")},
            ]
        )
        self.env.invalidate_all()
        self.assertEqual(parents.mapped("name"), ["First", "Second"])
        work = self.env["project.task"].search([("id", "child_of", parents.ids)])
        # Subtasks are numbered before their parent, like internal creation.
        work = work.sorted(lambda task: int(task.agile_key.rpartition("-")[2]))
        self.assertEqual(
            work.mapped("name"),
            ["Deep detail", "Middle", "Detail", "First", "Second"],
        )
        self.assertEqual(work.create_uid, self.editor)
        for expected, task in enumerate(work, start=number):
            self._assert_agile_policy(task, self.typed, expected)
            with self.assertRaises(ValidationError):
                task.write({"agile_key": f"{self.typed.agile_key}-999"})
        self.assertEqual(self._next_number(self.typed), number + len(work))

    def test_client_context_cannot_postpone_keys(self):
        self.item_type.allowed_child_type_ids = self.item_type
        for forged in (True, [], {"task_ids": []}):
            with self.subTest(forged=forged):
                parent = self._tasks(
                    self.editor, self.typed, agile_pending_keys=forged
                ).create({"name": "Parent", "child_ids": self._breakdown("Detail")})
                parent.write({"child_ids": self._breakdown("Later detail")})
                work = parent.sudo() | parent.sudo().child_ids
                self.assertEqual(len(work), 3)
                self.assertTrue(all(work.mapped("agile_key")))
                self.assertEqual(len(set(work.mapped("agile_key"))), 3)

    def test_refused_change_to_linked_work_uses_no_key(self):
        self.item_type.allowed_child_type_ids = self.item_type
        existing = self._tasks(self.editor, self.typed).create({"name": "Existing"})
        self.env.flush_all()
        with (
            mute_logger("odoo.sql_db"),
            self._assert_refused(NotNullViolation, self.typed),
        ):
            self._tasks(self.editor, self.typed).create(
                {
                    "name": "Parent",
                    "child_ids": [
                        *self._breakdown("Detail"),
                        Command.update(existing.id, {"name": False}),
                    ],
                }
            )
            self.env.flush_all()

    def test_refused_save_of_a_parent_uses_no_key(self):
        self.item_type.allowed_child_type_ids = self.item_type
        parent = self._tasks(self.editor, self.typed).create({"name": "Parent"})
        self.env.flush_all()
        stage = self._stage(self.typed, "Story intake")
        detail = self._breakdown("Detail")
        mixed = [
            *self._breakdown("Accepted", "Detail"),
            *self._breakdown("Accepted", "Denied", agile_key=False),
        ]
        for error, values in (
            (ValidationError, {"child_ids": detail, "stage_id": stage.id}),
            (AccessError, {"child_ids": mixed}),
        ):
            with self.subTest(values=values), self._assert_refused(error, self.typed):
                parent.write(values)
        self.assertFalse(parent.sudo().child_ids)


@tagged("post_install", "-at_install")
class TestProjectSharingTour(HttpCase, ProjectSharingCommon):
    def _customer_journey(self, mode):
        for key, item_type in (("PSTOURT", self.item_type), ("PSTOURN", None)):
            with self.subTest(mode=mode, key=key):
                user = self._portal(f"{key.lower()}_{mode}")
                project = self._project(key, item_type)
                first = self._next_number(project)
                self._share(project, {user: mode})
                url = "/my/projects"
                self.start_tour(url, "agile_portal_task_create", login=user.login)
                # A new browser session reads only what was stored.
                self.start_tour(url, "agile_portal_task_reopen", login=user.login)
                tasks = self.env["project.task"].search(
                    [("project_id", "=", project.id)], order="id"
                )
                self.assertEqual(
                    tasks.mapped("name"), ["Board request", "List request"]
                )
                self.assertEqual(tasks.create_uid, user)
                for number, task in enumerate(tasks, start=first):
                    self._assert_agile_policy(task, project, number)

    def test_edit_collaborator_creates_from_board_and_list(self):
        self._customer_journey("edit")

    def test_limited_collaborator_creates_from_board_and_list(self):
        self._customer_journey("edit_limited")


class ProjectSharingStateCommon(ProjectSharingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.editor = cls._portal("state_editor")
        cls.limited = cls._portal("state_limited")
        cls.modes = {cls.editor: "edit", cls.limited: "edit_limited"}

    def _task(self, author, project, name, **values):
        """Work added after sharing, so current collaborators follow it."""
        tasks = self.env["project.task"].with_user(author)
        task = tasks.with_context(default_project_id=project.id).create(
            {"name": name, **values}
        )
        return tasks.browse(task.id)

    def _set_state(self, task, user, state):
        """Save as this caller, then drop everything the save left in memory."""
        caller = self.env["project.task"].with_user(user).browse(task.ids)
        self.assertFalse(caller.env.su)
        caller.write({"state": state})
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(set(caller.mapped("state")), {state})
        return caller


@tagged("post_install", "-at_install")
class TestProjectSharingState(ProjectSharingStateCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.reader = cls._portal("state_reader")
        cls.outsider = cls._portal("state_outsider")
        cls.tracked = cls._project("PSDTRACK", cls.item_type)
        cls.untracked = cls._project("PSDPLAIN", agile_environment_ids=[])
        cls.plain = cls._project(
            False, agile_enabled=False, agile_environment_ids=[], type_ids=[]
        )
        for project in cls.tracked | cls.untracked | cls.plain:
            cls._share(project, {**cls.modes, cls.reader: "read"})
        cls.other = cls._project("PSDOTHER", cls.item_type)
        cls._share(cls.other, {cls.outsider: "edit"})

    def _private_values(self, task):
        task = task.sudo()
        return (
            task.agile_key,
            task.agile_item_type_id,
            task.agile_tracks_environments,
            task.agile_environment_status_ids.mapped(
                lambda line: (line.environment_id, line.status, line.actor_id)
            ),
            task.stage_id,
            task.message_partner_ids,
        )

    def test_customers_complete_and_reopen_shared_work(self):
        for project in self.tracked | self.untracked | self.plain:
            for author in (self.manager, self.editor, self.limited):
                task = self._task(author, project, "Shared work")
                self.assertEqual(
                    len(task.sudo().agile_environment_status_ids),
                    len(project.agile_environment_ids),
                )
                task.sudo().message_subscribe(self.limited.partner_id.ids)
                before = self._private_values(task)
                for user in (self.editor, self.limited, self.manager):
                    with self.subTest(
                        project=project.agile_key, author=author.login, user=user.login
                    ):
                        self._set_state(task, user, "1_done")
                        self.assertTrue(task.sudo().is_closed)
                        self._set_state(task, user, "1_done")
                        self._set_state(task, user, "01_in_progress")
                        # Finishing work never says that it was deployed.
                        self.assertEqual(self._private_values(task), before)

    def test_reopening_adds_only_missing_environments_of_that_task(self):
        self.item_type.allowed_child_type_ids = self.item_type
        parent = self._task(self.manager, self.tracked, "Parent")
        child = self._task(
            self.manager, self.tracked, "Hidden child", parent_id=parent.id
        )
        child.message_unsubscribe(self.limited.partner_id.ids)
        with self.assertRaises(AccessError):
            child.with_user(self.limited).read(["name"])
        production = parent.agile_environment_status_ids
        production.write({"status": "done"})
        (parent | child).write({"state": "1_done"})
        # Closed work receives no lines for environments added later.
        staging = self.env["project.agile.environment"].create(
            {"name": "Staging", "project_id": self.tracked.id}
        )
        self.assertEqual(parent.agile_environment_status_ids, production)
        self._set_state(parent, self.limited, "01_in_progress")
        added = parent.agile_environment_status_ids - production
        self.assertEqual(added.environment_id, staging)
        self.assertEqual(added.status, "todo")
        self.assertEqual(added.actor_id, self.limited)
        # The line has its own internal discussion.
        self.assertNotIn(self.limited.partner_id, added.message_partner_ids)
        self.assertEqual(production.status, "done")
        self.assertEqual(production.actor_id, self.manager)
        self.assertEqual(child.state, "1_done")
        self.assertNotIn(staging, child.agile_environment_status_ids.environment_id)
        lines = parent.agile_environment_status_ids
        self._set_state(parent, self.limited, "1_done")
        self._set_state(parent, self.limited, "01_in_progress")
        self.assertEqual(parent.agile_environment_status_ids, lines)
        for model in ("project.task.environment.status", "project.agile.environment"):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.limited).search([])

    def test_reopening_blocked_work_leaves_subtasks_to_internal_users(self):
        """Odoo moves blocked work to Waiting in a second, elevated write."""
        self.item_type.allowed_child_type_ids = self.item_type
        self.tracked.allow_task_dependencies = True
        blocker = self._task(self.manager, self.tracked, "Open blocker")
        families = {}
        for user in (self.editor, self.limited, self.manager):
            parent = self._task(self.manager, self.tracked, "Blocked parent")
            child = self._task(
                self.manager, self.tracked, "Hidden child", parent_id=parent.id
            )
            child.message_unsubscribe(self.limited.partner_id.ids)
            (parent | child).write({"state": "1_done"})
            parent.write({"depend_on_ids": [Command.link(blocker.id)]})
            families[user] = parent, child
        with self.assertRaises(AccessError):
            families[self.limited][1].with_user(self.limited).read(["name"])
        production = self.tracked.agile_environment_ids
        staging = self.env["project.agile.environment"].create(
            {"name": "Staging", "project_id": self.tracked.id}
        )
        for user, (parent, child) in families.items():
            with self.subTest(user=user.login):
                self.assertEqual((parent | child).mapped("state"), ["1_done"] * 2)
                parent.with_user(user).write({"state": "01_in_progress"})
                self.env.flush_all()
                self.env.invalidate_all()
                self.assertEqual(parent.state, "04_waiting_normal")
                lines = parent.agile_environment_status_ids
                self.assertEqual(len(lines), 2)
                self.assertEqual(lines.environment_id, production | staging)
                added = lines.filtered(lambda line: line.environment_id == staging)
                self.assertEqual(added.actor_id, user)
                self.assertEqual(child.state, "1_done")
                self.assertEqual(
                    child.agile_environment_status_ids.environment_id,
                    production | staging if user == self.manager else production,
                )

    def test_repeated_ids_add_one_line_per_task_and_environment(self):
        for user in (self.editor, self.limited, self.manager):
            with self.subTest(user=user.login):
                tasks = self._task(self.manager, self.tracked, "First")
                tasks |= self._task(self.manager, self.tracked, "Second")
                retained = tasks.agile_environment_status_ids
                retained.write({"status": "done"})
                tasks.write({"state": "1_done"})
                environment = self.env["project.agile.environment"].create(
                    {"name": f"Added for {user.login}", "project_id": self.tracked.id}
                )
                # A request can name the same record more than once.
                repeated = self.env["project.task"].with_user(user)
                repeated = repeated.browse([*tasks.ids, *tasks.ids])
                repeated.write({"state": "01_in_progress"})
                self.env.flush_all()
                self.env.invalidate_all()
                self.assertEqual(set(tasks.mapped("state")), {"01_in_progress"})
                added = tasks.agile_environment_status_ids - retained
                self.assertEqual(len(added), 2)
                self.assertEqual(added.task_id, tasks)
                self.assertEqual(added.environment_id, environment)
                self.assertEqual(set(added.mapped("status")), {"todo"})
                self.assertEqual(set(retained.mapped("status")), {"done"})

    def test_unauthorized_callers_change_nothing(self):
        own = self._task(self.editor, self.tracked, "Shared")
        hidden = self._task(self.manager, self.tracked, "Not followed")
        hidden.message_unsubscribe(self.limited.partner_id.ids)
        own.sudo().message_subscribe(self.limited.partner_id.ids)
        foreign = self._task(self.outsider, self.other, "Other client")
        work = (own | hidden | foreign).sudo()
        self.env["project.agile.environment"].create(
            {"name": "Staging", "project_id": self.tracked.id}
        )
        before = [self._private_values(task) for task in work]
        for user, tasks in (
            (self.reader, own),
            (self.outsider, own),
            (self.editor, foreign),
            (self.limited, hidden),
            (self.editor, own | foreign),
            (self.limited, own | hidden),
        ):
            with self.subTest(user=user.login, tasks=tasks.mapped("name")):
                with self.assertRaises(AccessError):
                    tasks.with_user(user).write({"state": "1_done"})
                self.env.invalidate_all()
                self.assertEqual(set(work.mapped("state")), {"01_in_progress"})
                self.assertEqual([self._private_values(task) for task in work], before)

    def test_state_change_does_not_carry_private_input(self):
        task = self._task(self.editor, self.tracked, "Shared")
        before = self._private_values(task)
        for values in (
            {"agile_key": "PSDTRACK-99"},
            {"agile_key": task.sudo().agile_key},
            {"agile_item_type_id": False},
            {"agile_story_points": 5},
            {"agile_tracks_environments": False},
            {"agile_environment_status_ids": []},
            {"project_id": self.other.id},
            {"active": False},
        ):
            with self.subTest(values=values), self.assertRaises(AccessError):
                task.write({"state": "1_done", **values})
            self.env.invalidate_all()
            self.assertEqual(task.state, "01_in_progress")
            self.assertEqual(self._private_values(task), before)

    def test_client_context_cannot_shape_internal_lines(self):
        task = self._task(self.editor, self.tracked, "Shared")
        self._set_state(task, self.editor, "1_done")
        self.env["project.agile.environment"].create(
            {"name": "Staging", "project_id": self.tracked.id}
        )
        with self.assertRaises(AccessError):
            task.with_context(default_agile_tracks_environments=True).write(
                {"state": "01_in_progress"}
            )
        task.with_context(
            default_status="verified", default_actor_id=self.manager.id
        ).write({"state": "01_in_progress"})
        lines = task.sudo().agile_environment_status_ids
        self.assertEqual(lines.mapped("status"), ["todo", "todo"])
        self.assertEqual(lines.actor_id, self.editor)


class ProjectSharingStateTourCommon(HttpCase, ProjectSharingStateCommon):
    def _change_in_browser(self, user, tasks, state):
        """Every tour starts a new session, so it first shows what was stored."""
        tours = {
            "1_done": "agile_portal_task_done",
            "01_in_progress": "agile_portal_task_in_progress",
        }
        self.start_tour("/my/projects", tours[state], login=user.login)
        self.env.invalidate_all()
        self.assertEqual(tasks.mapped("state"), [state, state])


@tagged("post_install", "-at_install")
class TestProjectSharingStateTour(ProjectSharingStateTourCommon):
    def _customer_journey(self, mode):
        no_environments = {"agile_environment_ids": []}
        for key, item_type, values in (
            ("PSSTATET", self.item_type, {}),
            ("PSSTATEN", None, no_environments),
            (False, None, {"agile_enabled": False, **no_environments}),
        ):
            with self.subTest(mode=mode, key=key):
                user = self._portal(f"{key or 'plain'}_{mode}".lower())
                project = self._project(key, item_type, **values)
                self._share(project, {user: mode})
                tasks = (
                    self._task(self.manager, project, "Staff request")
                    | self._task(user, project, "Customer request")
                ).sudo()
                for state in ("1_done", "01_in_progress"):
                    self._change_in_browser(user, tasks, state)
                    lines = tasks.agile_environment_status_ids
                    self.assertEqual(
                        lines.mapped("status"),
                        ["todo"] * 2 * len(project.agile_environment_ids),
                    )

    def test_edit_collaborator_completes_and_reopens_work(self):
        self._customer_journey("edit")

    def test_limited_collaborator_completes_and_reopens_work(self):
        self._customer_journey("edit_limited")
