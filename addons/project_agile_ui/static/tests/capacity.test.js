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
    /5:00 hours allocated.*2 unestimated items/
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
  expect("[data-capacity-unit=hours]").toHaveText(/3:00 remaining capacity/);
  expect("[data-capacity-unit=points]").not.toHaveText(
    /remaining capacity|Over capacity/
  );
  expect(".o_agile_planning_board__capacity-assumption").toHaveText(/Manual workshop/);
});

test("project_agile_ui renders fractional capacity amounts as native numbers and durations", async () => {
  const capacity = {
    unit: "hours",
    amount: 8,
    loads: [
      {
        unit: "hours",
        load: 7 + 20 / 60,
        remaining: 40 / 60,
        overflow: 0,
        estimated_items: 1,
        unestimated_items: 0,
      },
    ],
  };
  mockService("orm", {
    call: async () => ({
      project: {id: 42, name: "Fractional capacity"},
      teams: [],
      sprints: [
        {id: 7, name: "Fractional Sprint", state: "active", items: [], capacity},
      ],
      backlog: {items: [], next_cursor: false},
    }),
  });
  mockService("action", {doAction: () => undefined});
  const board = await mountWithCleanup(AgilePlanningBoard, {
    props: {action: {context: {project_id: 42}}},
  });
  expect(".o_agile_planning_board__capacity-assumption").toHaveText(/08:00 hours/);
  expect("[data-capacity-unit=hours]").toHaveText(
    /07:20 hours allocated.*00:40 remaining capacity/
  );
  expect(".o_agile_planning_board__capacity [role=alert]").toHaveCount(0);
  capacity.amount = 7;
  capacity.loads[0].remaining = 0;
  capacity.loads[0].overflow = 20 / 60;
  await board.load();
  await animationFrame();
  expect(".o_agile_planning_board__capacity-assumption").toHaveText(/07:00 hours/);
  expect("[role=alert]").toHaveText(/Over capacity by 00:20 hours/);
  capacity.amount = 0.3;
  capacity.loads[0] = {
    unit: "hours",
    load: 0.1 + 0.2,
    remaining: 0,
    overflow: 0,
    estimated_items: 2,
    unestimated_items: 0,
  };
  await board.load();
  await animationFrame();
  expect(".o_agile_planning_board__capacity-assumption").toHaveText(/00:18 hours/);
  expect("[data-capacity-unit=hours]").toHaveText(
    /00:18 hours allocated.*00:00 remaining capacity/
  );
  expect(".o_agile_planning_board__capacity [role=alert]").toHaveCount(0);
  capacity.unit = "points";
  capacity.amount = 0.5;
  capacity.loads[0] = {
    ...capacity.loads[0],
    unit: "points",
    remaining: 0.2,
    overflow: 0,
  };
  await board.load();
  await animationFrame();
  expect(".o_agile_planning_board__capacity-assumption").toHaveText(/0.5 points/);
  expect("[data-capacity-unit=points]").toHaveText(
    /0.3 points allocated.*0.2 remaining capacity/
  );
  capacity.amount = 0;
  capacity.loads[0].remaining = 0;
  capacity.loads[0].overflow = 0.1 + 0.2;
  await board.load();
  await animationFrame();
  expect("[role=alert]").toHaveText(/Over capacity by 0.3 points/);
});
