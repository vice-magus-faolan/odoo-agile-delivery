# `project_agile` domain design

## Boundary

Beneficiary: delivery teams that need Agile semantics while retaining Odoo Project. The
module depends only on `project`, is opt-in per project, and never introduces a parallel
issue model. Native `project.task.parent_id`, `child_ids`, and dependencies remain
authoritative. Scrum is isolated in the optional `project_scrum` module.

Non-goals: Scrum lifecycle, analytics, Knowledge, Git providers, OWL UI, Jira migration,
a custom wiki, and a custom dependency model.

## Module tree

```text
addons/project_agile/
  __init__.py
  __manifest__.py
  README.rst
  readme/
  data/
  models/
  security/
  tests/
  views/
docs/adrs/001-work-item-key-generation.md
docs/adrs/002-configurable-item-type-hierarchy.md
```

The module now installs its data, access rules, and inherited Odoo views with the
reviewed domain contract. It does not replace a global Project or Task view; ordinary
projects remain outside the Agile action domain and conditional fields.

## Current domain contract

`project.project` includes:

- `agile_enabled`: per-project opt-in switch.
- `agile_key`: validated, unique namespace for generated work-item keys.
- `agile_default_item_type_id`: optional default configuration.
- `agile_estimation_method`: narrow MVP selection (`none`, `fibonacci`).

`project.task` includes:

- `agile_item_type_id`: configuration-backed work-item type.
- `agile_key`: immutable, indexed generated identifier.
- `agile_story_points`: numeric estimation value.
- `agile_acceptance_criteria`: dedicated rich-text acceptance criteria.
- `agile_backlog_sequence`: explicit backlog ordering, not creation date.

`project.agile.item.type` is the one new model justified by a persistent,
customer-configurable type-policy invariant. It exposes `name`, `code`, `sequence`,
`active`, and canonical `allowed_child_type_ids`. Do not add stored computed fields, a
duplicate allowed-parent relation, or other models unless a new invariant requires one.

## Constraints and sequence strategy

See ADR-001 and ADR-002. In brief: project-local `ir.sequence` allocation gives
concurrency-safe immutable keys; a database uniqueness constraint backs task keys;
native hierarchy is constrained at the model layer for Agile type policy and project
isolation. Non-Agile projects receive no key or policy enforcement.

## Security model

Item-type configuration has an explicit ACL: existing Project managers may read, create,
update, and delete configuration; Project users may only read it. The menu is
manager-only. Existing Project task access rules remain authoritative for task fields;
no broad ACL bypasses native task record rules. Employee and manager ORM paths are
covered by tests. Portal task labels retain the native title without reading internal
Agile keys; label caches are caller-specific. Agile fields remain outside native portal
field access.

Native Project sharing owns customer task creation in plain and Agile-enabled Projects.
Its create checks every submitted field, context default and record as the portal
caller, so Agile, Sprint and team values are refused. Only the tasks it accepts are then
completed with elevation, from the Project configuration: the active default item type,
environment lines and one key. A stage reserved for other item types is replaced by the
first compatible stage, because the customer cannot see or change the type. A subtask is
refused when the type of its parent does not allow the default type. Keys come last,
after the checks on every task and subtask in the same save, so refused work does not
use one. A failure after that point, such as in another extension, can still leave a gap
in the numbers.

The starting description of the item type is left out of customer tasks: it can hold
internal guidance, and the customer would see it.

Customers with Edit or Edit with limited access can also complete and reopen the shared
tasks they can edit. The native write checks the whole change as the customer first.
Only then are missing environment lines added with elevation, and only for the tasks
that were changed, not for subtasks the customer may be unable to see. This also applies
when Odoo moves reopened work with an open blocker to Waiting. Marking work done never
changes an environment status. Customers still cannot move an existing Agile task to
another parent.

Extensions of task creation or state changes must not read internal fields as this
caller; see `_is_project_sharing_caller`.

## Initial ordinary views and actions

The module uses inherited standard Odoo Project and Task views plus standard list,
Kanban, and search views. It adds a manager-only item-type configuration action and a
Product Backlog action scoped to Agile work and explicitly ordered by
`agile_backlog_sequence`. It introduces no Scrum fields or custom JavaScript. Exact Odoo
19 view external IDs were inspected in the target image before the view inheritance was
added.

## Verification

The module contract and Odoo tests cover clean installation, Agile key
generation/uniqueness/stability, cross-project move rejection, ordinary-project
isolation, valid and invalid type policy, native cycle handling, story-point validation,
type reconfiguration, manager/employee access, seeded configuration, stable view/action
XML IDs, and explicit backlog ordering. Focused tests and `./scripts/verify` run against
disposable verification databases. The verifier removes its own disposable resources.
Never reset a shared database to recover a failed development check.

## Architectural boundaries

Native Tasks remain work items; use configurable type policy rather than hardcoded Jira
hierarchies. Native blocking relationships remain authoritative. Add a semantic
relationship model only for a demonstrated relation native Odoo does not represent. Task
acceptance criteria are distinct from a team's Definition of Done. Agile stays opt-in;
Scrum, analytics, documents, Git, planning UI and future Jira import must not be
dependencies of the core. Standard views remain usable without custom OWL.

Use existing documentation backends for general knowledge, not a custom wiki.
Relationships, templates and navigation may connect Projects, Tasks, retrospective and
future release notes without copying page/editor/history engines. Prefer extending
suitable native/OCA capabilities after checking exact APIs and licenses. Native
milestones already support release planning, filtering and live contents navigation when
the Project enables Milestones. They are not immutable published versions. See
[ADR-005](adrs/005-release-version-model.md) for the supported workflow, deliberately
unsupported capabilities and conditions for reconsidering them.
[Jira migration](https://github.com/vice-magus-faolan/odoo-agile-delivery/issues/103)
remains deferred. The optional Document Page relationships are defined in
[ADR-006](adrs/006-knowledge-relationship-model.md).
