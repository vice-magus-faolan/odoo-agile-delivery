"""Manual Sprint assumptions and current, caller-visible allocation."""

import math

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools.float_utils import float_round


class ProjectSprint(models.Model):
    _inherit = "project.sprint"

    # Compare at the board display precision; retain raw assumptions and totals.
    _CAPACITY_ROUNDING = {"points": 0.01, "hours": 1 / 60}

    capacity_unit = fields.Selection(
        [("points", "Story points"), ("hours", "Hours")],
        copy=False,
        help="Unset means no assumption. A unit with zero means zero capacity.",
    )
    capacity_amount = fields.Float(
        copy=False,
        help="Manual capacity for this Sprint and team, in the selected unit.",
    )
    capacity_note = fields.Char(
        size=240,
        copy=False,
        help="Explain the manual assumption or its source (up to 240 characters).",
    )

    @api.constrains("capacity_amount", "capacity_note")
    def _check_capacity_assumption(self):
        for sprint in self:
            if not math.isfinite(sprint.capacity_amount) or sprint.capacity_amount < 0:
                raise ValidationError(
                    self.env._("Capacity must be finite and nonnegative.")
                )
            if len(sprint.capacity_note or "") > 240:
                raise ValidationError(
                    self.env._("Keep the capacity assumption within 240 characters.")
                )

    def _capacity_task_domain(self):
        # Count all currently assigned non-template work, including Done/Cancelled.
        # Allocation is not remaining effort; neither card filters nor pages apply.
        return Domain(
            [
                ("sprint_id", "in", self.ids),
                ("project_id", "in", self.project_id.ids),
                ("company_id", "in", [False, *self.env.companies.ids]),
                ("active", "=", True),
                ("has_template_ancestor", "=", False),
                ("has_project_template", "=", False),
            ]
        )

    def _get_capacity_comparisons(self):
        """Compare already-authorized Sprints using only caller-visible Tasks."""
        tasks = self.env["project.task"]
        # Native template exclusion resolves ancestry. Share its transaction-local
        # expansion across both aggregates, never cache it across reads or callers.
        domain = self._capacity_task_domain().optimize_full(tasks)
        estimated = (
            Domain("agile_uses_story_points", "=", True)
            & Domain("agile_effective_story_points", ">", 0)
        ) | (
            Domain("agile_uses_story_points", "=", False)
            & Domain("allocated_hours", ">", 0)
        )
        known = tasks._read_group(
            domain & estimated,
            ["sprint_id", "agile_uses_story_points"],
            ["agile_effective_story_points:sum", "allocated_hours:sum", "__count"],
        )
        unknown = tasks._read_group(
            domain & ~estimated,
            ["sprint_id", "agile_uses_story_points"],
            ["__count"],
        )
        loads = {
            (sprint.id, unit): {
                "unit": unit,
                "load": 0.0,
                "estimated_items": 0,
                "unestimated_items": 0,
            }
            for sprint in self
            for unit in ("points", "hours")
        }
        for sprint, uses_points, points, hours, count in known:
            row = loads[sprint.id, "points" if uses_points else "hours"]
            row.update(load=points if uses_points else hours, estimated_items=count)
        for sprint, uses_points, count in unknown:
            loads[sprint.id, "points" if uses_points else "hours"][
                "unestimated_items"
            ] = count
        return {
            sprint.id: {
                "unit": sprint.capacity_unit or False,
                "amount": sprint.capacity_amount,
                "note": sprint.capacity_note or "",
                "loads": [
                    {
                        **loads[sprint.id, unit],
                        "remaining": max(
                            0.0,
                            float_round(
                                sprint.capacity_amount - loads[sprint.id, unit]["load"],
                                precision_rounding=self._CAPACITY_ROUNDING[unit],
                            ),
                        )
                        if sprint.capacity_unit == unit
                        else None,
                        "overflow": max(
                            0.0,
                            float_round(
                                loads[sprint.id, unit]["load"] - sprint.capacity_amount,
                                precision_rounding=self._CAPACITY_ROUNDING[unit],
                            ),
                        )
                        if sprint.capacity_unit == unit
                        else None,
                    }
                    for unit in ("points", "hours")
                ],
            }
            for sprint in self
        }
