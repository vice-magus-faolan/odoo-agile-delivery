/** @odoo-module **/

import {expect, test} from "@odoo/hoot";
import {animationFrame} from "@odoo/hoot-mock";
import {
  contains,
  defineModels,
  mockService,
  mountWithCleanup,
} from "@web/../tests/web_test_helpers";
import {mailModels} from "@mail/../tests/mail_test_helpers";
import {AgilePlanningBoard} from "@project_agile_ui/planning_board";

defineModels(mailModels);

test("project_agile_ui capacity distinguishes unset and zero and never compares the other unit", async () => {
  let unit = false;
  let amount = 0;
  mockService("orm", {
    call: async () => ({
      project: {id: 42, name: "Capacity Project"},
      teams: [],
      sprints: [
        {
          id: 7,
          name: "Capacity Sprint",
          team: "Team",
          state: "active",
          items: [],
          current_points: 0,
          committed_points: 0,
          capacity: {
            unit,
            amount,
            note: "Manual workshop",
            loads: [
              {
                unit: "points",
                load: 8,
                estimated_items: 2,
                unestimated_items: 1,
                remaining: Math.max(0, amount - 8),
                overflow: Math.max(0, 8 - amount),
              },
              {
                unit: "hours",
                load: 5,
                estimated_items: 1,
                unestimated_items: 2,
                remaining: Math.max(0, amount - 5),
                overflow: Math.max(0, 5 - amount),
              },
            ],
          },
        },
      ],
      backlog: {items: [], next_cursor: false},
    }),
  });
  mockService("action", {doAction: () => undefined});
  const board = await mountWithCleanup(AgilePlanningBoard, {
    props: {action: {context: {project_id: 42}}},
  });
  expect(".o_agile_planning_board__capacity-assumption").toHaveText(/Not set/);
  expect(".o_agile_planning_board__capacity [role=alert]").toHaveCount(0);
  expect("[data-capacity-unit=points]").toHaveText(
    /8 points allocated.*1 unestimated items/
  );
  expect("[data-capacity-unit=hours]").toHaveText(
    /5 hours allocated.*2 unestimated items/
  );
  unit = "points";
  await contains(".o_agile_planning_board__refresh").click();
  expect(".o_agile_planning_board__capacity-assumption").toHaveText(/0 points/);
  expect("[data-capacity-unit=points] [role=alert]").toHaveText(
    /Over capacity by 8 points/
  );
  expect("[data-capacity-unit=hours]").not.toHaveText(
    /remaining capacity|Over capacity/
  );
  unit = "hours";
  amount = 8;
  await board.load();
  await animationFrame();
  expect("[data-capacity-unit=hours]").toHaveText(/3 remaining capacity/);
  expect("[data-capacity-unit=points]").not.toHaveText(
    /remaining capacity|Over capacity/
  );
  expect(".o_agile_planning_board__capacity-assumption").toHaveText(/Manual workshop/);
});
