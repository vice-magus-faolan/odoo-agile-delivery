"""Runtime regression tests for the small provider-neutral Git facts skeleton."""

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase

from odoo.addons.mail.tests.common import mail_new_test_user


class TestProjectGitFact(TransactionCase):
    def setUp(self):
        super().setUp()
        self.project = self.env["project.project"].create(
            {
                "name": "Engineering",
                "privacy_visibility": "employees",
                "agile_enabled": True,
                "agile_key": "ENG",
            }
        )
        self.task = self.env["project.task"].create(
            {"name": "Immutable association", "project_id": self.project.id}
        )
        self.repository = self.env["project.git.repository"].create(
            {
                "name": "delivery",
                "provider": "github",
                "provider_repository_id": "42",
                "canonical_url": "https://github.com/acme/delivery",
                "project_id": self.project.id,
            }
        )

    def test_repository_requires_an_agile_project(self):
        ordinary_project = self.env["project.project"].create(
            {"name": "Ordinary", "privacy_visibility": "employees"}
        )

        with self.assertRaises(ValidationError):
            self.env["project.git.repository"].create(
                {
                    "name": "ordinary",
                    "provider": "github",
                    "provider_repository_id": "43",
                    "canonical_url": "https://github.com/acme/ordinary",
                    "project_id": ordinary_project.id,
                }
            )

    def test_delivery_identity_is_repository_scoped(self):
        values = {
            "repository_id": self.repository.id,
            "provider_delivery_id": "delivery-1",
            "event_type": "push",
            "payload_sha256": "a" * 64,
            "payload_size": 2,
        }
        delivery = self.env["project.git.delivery"].create(values)

        self.assertEqual(delivery.state, "received")
        with self.env.cr.savepoint(), self.assertRaises(IntegrityError):
            self.env["project.git.delivery"].create(values)

    def test_task_association_captures_the_immutable_agile_key(self):
        association = self.env["project.git.task.association"].create(
            {
                "repository_id": self.repository.id,
                "task_id": self.task.id,
                "source_type": "pull_request",
                "source_provider_id": "99",
            }
        )

        self.assertEqual(association.agile_key, self.task.agile_key)
        with self.assertRaises(ValidationError):
            association.write({"source_provider_id": "100"})
        with self.assertRaises(ValidationError):
            association.sudo().unlink()

    def test_history_acl_denies_manager_mutation_but_allows_trusted_append(self):
        manager = mail_new_test_user(
            self.env, "Git history manager", groups="project.group_project_manager"
        )
        delivery = (
            self.env["project.git.delivery"]
            .sudo()
            .create(
                {
                    "repository_id": self.repository.id,
                    "provider_delivery_id": "history-acl",
                    "event_type": "push",
                    "payload_sha256": "b" * 64,
                    "payload_size": 2,
                }
            )
        )
        cases = (
            (
                "project.git.branch",
                {"name": "feature", "provider_branch_id": "feature"},
            ),
            ("project.git.commit", {"sha": "c" * 40}),
            ("project.git.pull.request", {"provider_request_id": "100"}),
            ("project.git.check", {"provider_check_id": "101", "name": "CI"}),
            (
                "project.git.task.association",
                {
                    "task_id": self.task.id,
                    "source_type": "commit",
                    "source_provider_id": "c" * 40,
                },
            ),
            (
                "project.git.association.audit",
                {
                    "delivery_id": delivery.id,
                    "task_id": self.task.id,
                    "source_type": "commit",
                    "source_provider_id": "c" * 40,
                    "source_field": "message",
                    "agile_key": self.task.agile_key,
                    "outcome": "associated",
                    "reason": "exact_key",
                },
            ),
        )
        for model_name, specific_values in cases:
            with self.subTest(model=model_name):
                model = self.env[model_name].with_user(manager)
                values = {"repository_id": self.repository.id, **specific_values}
                self.assertFalse(model.env.su)
                with self.assertRaises(AccessError):
                    model.create(values)
                record = model.sudo().create(values)
                record.with_user(manager).check_access("read")
                write_error = (
                    ValidationError
                    if model_name
                    in {
                        "project.git.task.association",
                        "project.git.association.audit",
                    }
                    else AccessError
                )
                with self.assertRaises(write_error):
                    record.with_user(manager).write(
                        {"repository_id": self.repository.id}
                    )
                with self.assertRaises(AccessError):
                    record.with_user(manager).unlink()

    def test_trusted_association_and_audit_history_remain_immutable(self):
        association = (
            self.env["project.git.task.association"]
            .sudo()
            .create(
                {
                    "repository_id": self.repository.id,
                    "task_id": self.task.id,
                    "source_type": "commit",
                    "source_provider_id": "d" * 40,
                }
            )
        )
        delivery = (
            self.env["project.git.delivery"]
            .sudo()
            .create(
                {
                    "repository_id": self.repository.id,
                    "provider_delivery_id": "immutable-audit",
                    "event_type": "push",
                    "payload_sha256": "d" * 64,
                    "payload_size": 2,
                }
            )
        )
        audit = (
            self.env["project.git.association.audit"]
            .sudo()
            .create(
                {
                    "repository_id": self.repository.id,
                    "delivery_id": delivery.id,
                    "task_id": self.task.id,
                    "source_type": "commit",
                    "source_provider_id": "d" * 40,
                    "source_field": "message",
                    "agile_key": self.task.agile_key,
                    "outcome": "associated",
                    "reason": "exact_key",
                }
            )
        )
        for record, values in (
            (association, {"agile_key": "ENG-999"}),
            (audit, {"reason": "unknown_key"}),
        ):
            with self.subTest(model=record._name):
                before = record.read()
                with self.assertRaises(ValidationError):
                    record.write(values)
                with self.assertRaises(ValidationError):
                    record.unlink()
                self.assertEqual(record.read(), before)
