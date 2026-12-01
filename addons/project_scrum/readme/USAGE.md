## Plan a draft Sprint

As a Scrum master or Project administrator, open Project **Tasks > Sprints** and select the Draft
Sprint. Choose **Product Backlog** to see its Project unscheduled tasks whose
**Agile Item Type** allows Sprint scheduling. Typeless tasks are not eligible.
Create and estimate work, then prioritize it with the backlog list handle.

Select tasks from one Project and use **Actions > Assign to Sprint**. Select the
Draft Sprint and choose **Apply**. The wizard also accepts Active Sprints and
records added scope. Alternatively, users with task write access can edit the
**Sprint** field. Tasks can join only a Draft or Active Sprint in their own Project
and company.

Set **Agile Team** on a task to separate business analyst (BA) and development work within one
Project. Leave it empty when ownership is not yet known. Assignment gives an
unteamed task the Sprint's team; work already owned by another team is refused.
When assigning a selection, either every task moves or none does. Returning work
to Product Backlog keeps its team. Filter or group the backlog by **Agile Team**.

As a Scrum master or Project administrator, choose **Sprint Backlog** to review assigned work.
When the Project uses milestones, this task list shows **Milestone** and supports
native milestone search and grouping. Active Sprint cards show the milestone.
Use the milestone's **Release contents** to inspect work across
Sprints, including completed tasks; a release is not limited to the current Sprint.
Select tasks and use **Actions > Remove from Sprint**, then **Apply**, to return
work to the backlog. Project **Tasks > Product Backlog** shows all open,
unscheduled work, including unschedulable item types and tasks without an item type.
The Sprint button and Sprint Planning board show only Sprint-eligible work.
Done, Canceled, archived and template tasks stay out of both backlog queues.

## Set advisory capacity

As a Scrum master or Project administrator, open the Sprint and find **Advisory team
capacity**. Choose **Capacity Unit**, enter **Capacity Amount** and record the manual
assumption or source in **Capacity Note**. The amount belongs to this Sprint and its
Agile team, not every team in the Project. Leave the unit empty for no assumption;
selecting a unit with an amount of zero means zero capacity. Clearing the unit disables
the comparison even if an earlier amount is retained. Negative or non-finite capacity
is refused. Copies start without a capacity assumption.

The optional Sprint Planning board compares this assumption with current assigned work
in the same unit. Story-point item types contribute only effective points; hour-based
types contribute only native **Allocated Time** in hours. Estimates are not converted.
Zero or negative task estimates are counted as unestimated, not as free capacity.

The full caller-visible allocation includes all active assigned non-template tasks,
including Done and Cancelled work, across every card page and milestone. It is total
allocation, not remaining effort. Archived work is excluded. Hidden work supplies no
privileged total, so these comparisons do not certify the whole team availability.

Capacity is advisory. Editing it in a Draft or Active Sprint does not move work, change
estimates or rewrite commitment, scope history or historical metrics. Closed Sprints
retain their existing immutability. Leave and calendar integration, per-person
allocation and velocity-based suggestions are deferred. The manual assumption is not a
delivery promise and needs no HR, timesheet or resource-planning addon.

## Start and work

Open Project **Tasks > Active Sprint** for current work grouped by stage.
Use **Agile Team** in search to focus on your team. The **Active Sprint** search
filter excludes Draft and Closed Sprints; **Sprint Backlog** still includes history.

As a Scrum master or Project administrator, choose **Start Sprint**. Close any Active Sprint for
the same Project/team first. Starting freezes all assigned tasks, including archived
work, and records **Committed** events. You need read access to every assigned task;
otherwise the Sprint stays Draft without commitment or events. Tasks already in
**Done** state, including archived tasks, also receive **Completed** events.

To complete a task, set its state to **Done**. Merely moving it to a stage named
Done does not change its state.

In an Active Sprint, membership changes record **Added** or **Removed** events;
estimate changes record **Reestimated** with previous and new points. Moving into
**Done** records **Completed**; moving out records **Reopened**.
Unchanged writes do not add events.

## Close and read history

As a Scrum master or Project administrator, choose **Close Sprint**. When the close wizard opens,
choose **Move to Product Backlog** or **Move to Draft Sprint**, then **Close Sprint**.
A carry-over target must be a different Draft Sprint for the same Project, company
and team. Closing requires edit access to every unfinished task, including archived
tasks. Canceled tasks also count as unfinished.

Closing moves all unfinished work or none and records **Carried to Product Backlog**
or **Carried to Draft Sprint** events. Completed work stays on the closed Sprint.
With no unfinished work, closing is direct.

Open **Scope History** on the Sprint to read immutable events with task, observed
points, actor, time and an optional carry-over target column. Closed Sprint
assignments are frozen; later task state or estimate changes do not rewrite history.
There is no reopen action.

Archive-inclusive starting commitment applies to newly started Sprints. Existing
Active and Closed Sprints keep their original commitment and events; earlier gaps
for tasks archived before start are not automatically repaired.
