1. Open **Project > Projects**, open the Project form and choose **Sprint
   Planning**. The board shows visible Draft and Active Sprints with active teams.
2. Find work in the board's **Product Backlog**. This queue includes active, unscheduled
   tasks whose item type permits Sprint scheduling, excluding templates.
   Typeless, Done and Canceled tasks are not eligible. Choose **Agile Team** to
   filter the backlog and Sprints, or **All teams** to include unteamed work.
   Changing teams starts from the first page. Use **Load more backlog items** for
   additional work from the same team.
   Project **Tasks > Product Backlog** is the general queue: it also includes
   unschedulable item types and tasks without an item type, which cannot be assigned
   to a Sprint.
3. Choose a **Draft Sprint**, then **Assign to Sprint**. Alternatively, drag the
   item onto a Draft Sprint. The board does not assign to Active Sprints; use
   the [Scrum workflow](https://github.com/vice-magus-faolan/odoo-agile-delivery/tree/19.0/addons/project_scrum#usage)
   for the supported native assignment paths.
4. Choose **Return to Product Backlog** on an assigned item to remove it from a
   Draft or Active Sprint. Removal from an Active Sprint records scope history.
   Use **Move earlier** and **Move later**, or drag within the backlog, to
   prioritize work. Buttons provide the same actions without dragging.
5. Choose a Sprint name or backlog task key to open its form. **Open Sprints
   list** and **Open Product Backlog list** offer ordinary list and form views.
   The latter keeps the selected team and the board's Sprint-eligible queue.

In Sprint Planning, open the native command palette with **Ctrl+K** (**Command+K**
on macOS) and search for **Agile**. Commands create work, open Product Backlog or
Active Sprints, and focus **Find work by key**. **Keyboard commands** on the board
lists the direct shortcuts: **Alt+Shift+N**, **Alt+Shift+B**, **Alt+Shift+S** and
**Alt+Shift+F**, respectively. On macOS, use Control instead of Alt. Direct
shortcuts require focus on the board and pause while typing, composing text or
using a dialog. Native global shortcuts keep their normal behavior.

Choose **New work item**, enter a **Name** and press **Enter** or **Create**.
The native Task uses the Project default item type, compatible stage, selected
team and milestone. Creation requires current Task creation permission and an
available Agile Project. Before saving, **Cancel**, **Escape** or the header close
button discards the draft without creating work. While saving, dismissal is
unavailable: wait for the result rather than treating a pending create as canceled.
Focus returns to **New work item** after closing. Saving refreshes the board without
clearing filters; an item whose default type is not Sprint-eligible may be absent
from this planning queue. Use the general Product Backlog to find it.
A rejected save keeps the draft and restores dismissal: check the Project defaults
and current access, or cancel and refresh to select an available team or milestone.

**Find work by key** searches all visible active work in this Project, including
scheduled items. Type a key or name and select a suggestion or press **Enter**.
The server rechecks the selected item before opening its native form. **Active
Sprint** opens the current Active Sprints list, narrowed to the selected team;
an empty list means no matching visible Active Sprint.

Use **Next Sprints** to reach Sprints beyond the current 20-Sprint page.
Use **Next assigned items** to reach work beyond the current 100-card page across
those Sprints, including a single Sprint with more than 100 items. Each Sprint
shows how many of its visible, filtered items are on the current page and its
complete count. An empty column on one page does not mean the Sprint is empty.
**First Sprints** and **First assigned items** return to the beginning.
The team selector shows up to 100 active teams at a time; choose **Next teams**
to reach more, or **First teams** to start again. The selected team remains available.
These controls replace the current window; backlog paging still adds 50 items at
a time. Sprints are ordered by state and descending identity, teams by identity,
and assigned items by backlog sequence then identity.
Assignment inherits a Sprint team only for unteamed work;
an incompatible team selection is refused without moving any work.

For a Project using native milestones, choose **Milestone** to filter both backlog
and Sprint cards. Type a name and select a suggestion or press Enter. Clearing the
field restores all milestones. Changing milestones restarts backlog paging and
keeps the selected team. **Group loaded items by milestone** groups only the cards
already loaded, not the complete release. Sprint counts and current points use the
active Tasks in that Sprint that you can see and that match the selected milestone.
Committed points sum the commitment events of those same Tasks; use native Sprint
history for the full historical commitment.
Clear the milestone filter and grouping to reorder work; assignment and return
remain available. **Open Product Backlog list** keeps the milestone and team.
**Release contents** opens the same grouped list as the milestone form: every Task
you can see in that milestone, not only the loaded cards or the selected team.
It lists Tasks in every state, including Done and Cancelled, and leaves out archived
Tasks and templates.
Milestone controls and badges are absent when the Project disables milestones.

## Advisory Sprint capacity

Each Sprint shows **Advisory team capacity**, its manual assumption and separate points
and hours allocated. **Not set** is different from zero capacity. Open the Sprint name
to configure it as a Scrum master or Project administrator; ordinary readers can only
view it. See [capacity setup and scope](https://github.com/vice-magus-faolan/odoo-agile-delivery/tree/19.0/addons/project_scrum#set-advisory-capacity).

This summary covers all your visible active assigned non-template work for that Sprint
and team, including Done and Cancelled work. Milestone filters, loaded cards and paging
do not narrow it. Other teams remain separate. It shows total allocation, not remaining
effort, and cannot include hidden work. The existing **Current (filtered)** and
**Committed for visible assigned work** point figures still follow the card filters.

Hours appear as hours:minutes, matching Task estimates. Remaining and over-capacity
comparisons use one-minute precision for hours and two decimal places for points.

Only the chosen capacity unit has a remaining-capacity or over-capacity comparison.
The other unit and work with missing, zero or negative estimates are shown separately;
they are not covered by that comparison. A remaining balance with unestimated work is
not a claim that everything fits. Use **Refresh** after native edits. Warnings never
move work or rewrite commitment or historical metrics. Leave, calendar, per-person and
velocity calculations are not supplied; the visible manual assumption is not a promise.

After a rejected change, the board refreshes. Review current placement before
retrying. If a page load fails, **Retry** requests that page again; a changed
planning page reloads the first page. If a stale-data warning appears, reload the page or reopen Sprint Planning
before making another change. If access is denied, check the selected companies
and ask a Project administrator to check your access. The ordinary lists still
require the same permissions.

For task completion, follow [Start and work in the Scrum guide](https://github.com/vice-magus-faolan/odoo-agile-delivery/tree/19.0/addons/project_scrum#start-and-work).

## Active Sprint swimlanes

From the same Project form, choose **Active Sprint board**. Ordinary **Sprint
Planning** and **Active Sprint** lists remain available. Choose **Epic** or
**Assignee** under **Swimlanes**; stages remain columns in both presentations.
**Agile Team** and **Active Sprint** narrow the work. Type a name and choose a
suggestion or press **Enter**; clearing a selector restores all matching work.
Changing the team clears the selected Sprint.

Epic lanes use the nearest readable item of the seeded Epic type, including the
item itself. Descendants below a Story or Feature remain under that Epic. Work
with no Epic ancestor uses **No Epic**. An unreadable ancestor, or ancestry beyond
32 levels, uses **Epic context unavailable** instead of claiming that no Epic
exists. Assignee lanes show one-owner work under that person when their name can
be displayed. If a sole owner cannot be displayed, the work uses **Assignee
unavailable** without revealing that person's identity. Work without owners uses
**Unassigned**, and work with several owners appears once under **Multiple
assignees**. Open the native Task to inspect its assignments.

The board shows at most 50 distinct items per page, ordered by identity. Lane
and stage columns describe that window; their counts are page counts. The
**unique visible items** total covers the complete current filter, not just this
page. **Next items** reaches additional cards and lanes; **Refresh / first
items** starts again. **Open lane page** opens exactly that lane's displayed
items. **All filtered work** opens the complete matching native list. If more
than 100 Active Sprints match, select one Sprint before opening a native work
list; the board's item paging still works across all matching Sprints.

Changing presentation never changes parents or assignees. The board does not
support dragging between stages or lanes. Activate a card with a click or
**Tab**, then **Enter**, to open its native Task form; native access and
per-item-type stage rules still govern edits. Stage columns appear for the
current page's work, not every configured empty stage. Use the ordinary Project
Kanban for its full stage configuration. All controls are keyboard accessible;
the labeled matrix can be focused and scrolled on narrow screens.

After native edits, refresh the board to see current placement. An unavailable
page clears its cards instead of presenting stale work under new filters. Use
**Refresh / first items** after a changed page, or ask a Project administrator to
check Project, team, Sprint and company access after a denial.


### Advisory WIP warnings

When enabled by a Project administrator, **Advisory WIP — visible open work**
shows each configured stage, its full-scope count, advisory limit and any excess.
**Over limit** also appears on an occupied stage header. Equality is within the
limit. The summary includes empty and off-page configured stages even when this
page has no cards there; lane and cell counts still describe only this page.

WIP counts cover your visible active, non-template work in the selected Project,
team and Active Sprints with active teams, across every page and lane. Done and
Canceled tasks do not count; folding a stage does not by itself close its work.
All assigned item types count under the same native stage rules. Unstaged work
has no stage limit. Archived work and Draft or Closed Sprints do not count.
Hidden tasks, Sprints and stages do not supply privileged totals or identities.
These are your visible-scope counts, not global enforced capacity.

Refresh after editing work or settings. Filters narrow the count; changing lanes
or pages does not. A stage removed from the Project no longer contributes a WIP
summary until it is linked again. Limits never block creation, bulk stage moves,
leaving a stage or completion, and viewing warnings changes no Sprint history.


## Epic and release roadmap

From an active Agile Project form, choose **Roadmap**. Project users need read
access to that Project and its work. The view is read-only; opening a Task or
milestone uses its normal native form and permissions.

Choose **Project**, **Item type**, **Agile Team** or **Milestone** to narrow the
plan. Milestone controls require native milestones to be enabled for the Project.
**Group this work page by** groups the displayed work by type, team or milestone.
Release milestones use their own deadlines and Reached state; team and type filters
do not hide the release list. A release is not a Sprint end or a detected deployment.

Choose **From (UTC)** and **Through (UTC)** for a window of 1–366 inclusive days.
The Project interval uses its actual planned dates. Work shows native deadlines,
or intervals when this installation provides readable native planned starts. No
start is inferred from assignment time, a parent or a Sprint. Text dates remain
available alongside the visual positions. Choose **Unscheduled** for work and
milestones without deadlines; these records are not assigned invented dates.

Each work and milestone page contains up to 50 visible records. Totals cover the
whole current selection, while group counts cover this page only. **Next work**
and **Next milestones** replace their independent pages. **Refresh / first pages**
starts again after a native edit or changed-page warning. **All filtered work —
all dates** opens the ordinary list, including work outside this date window and
without deadlines. Closed, archived and template work is excluded. Native Project
milestone navigation remains available for releases outside the current window.

Choose a work key or release name to open its native record. After an access error,
check the selected Project, filters and companies; selecting the Project again
clears its filters. Without the optional UI addon, ordinary Project Task lists,
calendar and milestone forms remain available. The roadmap needs no Enterprise Gantt
or OCA timeline dependency. Odoo.sh and Enterprise remain the primary deployment
target; the verified Community baseline does not establish hosted-edition acceptance.
