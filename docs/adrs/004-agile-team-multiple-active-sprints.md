# ADR-004: Teams and multiple active Sprints

## Status

Accepted and implemented in `project_scrum`.

## Context and decision

A Project may host several delivery teams. A global or per-Project single-active-Sprint
rule would block legitimate parallel work; unowned concurrent Sprints would make
capacity and reporting ambiguous.

The narrow `project.agile.team` model supplies a durable Sprint ownership boundary that
native Project roles do not provide. A team belongs to one Agile-enabled Project and
inherits its company. Different teams may have active Sprints in the same Project.

A native Odoo 19 `models.UniqueIndex` prevents two active Sprints with the same
`(project_id, team_id)`, including competing transactions. Draft and closed Sprints do
not reserve the slot. Activation preserves permission, state and consistency checks and
translates the index's `IntegrityError` into a business error within a savepoint,
rolling back commitment and scope evidence.

## Alternatives and consequences

One active Sprint globally couples unrelated workspaces. One per Project prevents
parallel teams. Unlimited Sprints without teams obscure ownership. The selected boundary
instead requires Project/team/company compatibility and reports which team owns each
Sprint.

Tasks optionally reference this same team in `project_scrum`; core Agile does not depend
on Scrum. Assignment inherits the Sprint team only for unteamed work and rejects
incompatible teams through task creation, task updates, the assignment wizard and the
planning board. Returning work retains its team. Project/company compatibility is
enforced, and ownership edits cannot invalidate assigned work. A versioned ORM update
assigns existing Sprint work its owning team without rewriting scope history.

Task placement, Sprint creation and Sprint team changes bump a private team revision
through the ORM. Sprint team changes write both the old and requested teams; carry-over
writes its target team too. Changing a team's Project writes the same team row. When
these operations conflict, one retries in a fresh transaction and rechecks membership
and compatibility. This also rejects an ownership edit using an old repeatable-read
snapshot after placement has committed; a claim alone covers only overlapping
operations.

Native nonwaiting claims raise the existing retryable concurrency error on contention;
stale row versions also use native transaction retry. Simultaneous placement changes for
one team can therefore make one another retry. Caller Task, Sprint, Project and company
checks remain in force. Only the private revision write is elevated, after team/Project
read checks. The revision marks conflicts, not membership history or permission. Sprint
scope events are unchanged, and the optional planning UI is not required.

Copying a Project or creating one from a template clears the copied tasks' source team
and Sprint, including subtasks. Copying a task into another Project also clears implicit
placement while accepting valid destination defaults. Ordinary task duplicates in the
same Project keep their team and Sprint. Original tasks and Sprint history are
unchanged.

Team membership, a configurable per-team concurrency policy and no-team Sprints are not
supplied. Carry-over targets remain compatible Draft Sprints for the same team.

## Advisory Sprint capacity

The Sprint owns an optional manual capacity assumption for its existing team: a unit
(points or hours), finite nonnegative amount and short source/assumption note. The
absence of a unit means unset, while a selected unit and zero amount mean zero capacity.
Native Sprint creation/write rights and Project/company checks remain authoritative;
there is no new configuration role or mutation endpoint. Closed-Sprint immutability is
unchanged. Copies omit the assumption. No default is inherited from another Sprint or
inferred from historical velocity.

The current-user ORM projection aggregates active assigned non-template tasks across
that entire Sprint, independently of card filters/pages. Done and Cancelled tasks remain
allocated work. It is not remaining effort or hidden-work disclosure. Point-based types
use effective story points; hour-based types use Community Project native
`allocated_hours` (see the pinned Project source in ADR-014). Retained estimates in the
other unit are ignored. Positive estimates supply allocation; nonpositive estimates
supply unestimated-item counts. The chosen unit alone is compared; other-unit work is
never converted or silently treated as covered.

This needs no HR/resource/timesheet dependency, new persisted totals, claim or lifecycle
write. Capacity changes do not update Tasks, committed membership or scope events.
Existing estimate-change history remains native Scrum behavior. Historical analytics
continues using immutable evidence, not this mutable assumption. Leave/calendars,
per-person allocation and velocity suggestions are deferred; revisit them only with an
explicit provenance and availability contract. This per-Sprint assumption avoids a
second planning engine and keeps future maintenance local to Scrum and its optional UI.

Capacity comparisons round only the derived difference: hours to one minute and points
to 0.01, matching the board display precision. Stored assumptions, Task estimates and
numeric aggregate loads are unchanged. The board uses native Odoo number formatting for
points and hours:minutes formatting for durations.
