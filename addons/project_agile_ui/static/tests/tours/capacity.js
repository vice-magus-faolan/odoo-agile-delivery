import {registry} from "@web/core/registry";

function openPlanningBoard() {
  return [
    {
      trigger: ".o_form_view .o-form-buttonbox",
      async run(actions) {
        // Optional addons can move this stat button into native overflow.
        if (
          !document.querySelector(
            ".o_form_view button[name=action_open_agile_planning]"
          )
        ) {
          await actions.click(".o_form_view .o_button_more");
        }
      },
    },
    {
      // Native dropdown content is rendered outside the Project form.
      trigger: "button[name=action_open_agile_planning]",
      run: "click",
    },
  ];
}

registry.category("web_tour.tours").add("agile_capacity_reader", {
  steps: () => [
    ...openPlanningBoard(),
    {
      trigger:
        ".o_agile_planning_board__sprint:contains(Unset capacity Sprint) .o_agile_planning_board__capacity-assumption:contains(Not set)",
    },
    {
      trigger:
        ".o_agile_planning_board__sprint:contains(Alpha capacity Sprint) .o_agile_planning_board__capacity-assumption:contains(0 points)",
    },
    {
      trigger:
        ".o_agile_planning_board__sprint:contains(Alpha capacity Sprint) [data-capacity-unit=points]:contains(101 points allocated):contains(1 unestimated items):contains(Over capacity by 101 points)",
    },
    {
      trigger:
        ".o_agile_planning_board__sprint:contains(Alpha capacity Sprint) [data-capacity-unit=hours]:contains(5:00 hours allocated):contains(1 unestimated items)",
    },
    {
      trigger:
        ".o_agile_planning_board__sprint:contains(Beta capacity Sprint) [data-capacity-unit=hours]:contains(3:00 hours allocated):contains(5:00 remaining capacity)",
    },
    {trigger: "#agile-planning-team", run: "selectByLabel Capacity Alpha"},
    {
      trigger:
        ".o_agile_planning_board:not([aria-busy=true]):not(:has(.o_agile_planning_board__sprint:contains(Beta capacity Sprint)))",
    },
    {trigger: ".o_agile_planning_board__next-tasks", run: "click"},
    {trigger: ".o_agile_planning_board__item-count:contains(Showing 4 of 104)"},
    {
      trigger:
        ".o_agile_planning_board__capacity [data-capacity-unit=points]:contains(101 points allocated)",
    },
    {trigger: "#agile-planning-milestone", run: "edit Capacity release"},
    {
      trigger: ".o-autocomplete--dropdown-item:contains(Capacity release)",
      run: "click",
    },
    {trigger: ".o_agile_planning_board__item-count:contains(Showing 1 of 1)"},
    {
      trigger:
        ".o_agile_planning_board__capacity [data-capacity-unit=points]:contains(101 points allocated)",
    },
    {
      trigger: ".o_agile_planning_board__sprint button:contains(Alpha capacity Sprint)",
      run: "click",
    },
    {
      trigger: ".o_form_view .o_field_widget[name=capacity_amount]",
      run() {
        if (
          document.querySelector(".o_field_widget[name=capacity_amount] input") ||
          document.querySelector(".o_field_widget[name=capacity_unit] select")
        ) {
          throw new Error("An ordinary reader must not edit capacity configuration");
        }
      },
    },
  ],
});

registry.category("web_tour.tours").add("agile_capacity_edit", {
  steps: () => [
    ...openPlanningBoard(),
    {
      trigger: ".o_agile_planning_board__sprint button:contains(Alpha capacity Sprint)",
      run: "click",
    },
    {
      trigger: ".o_form_view .o_field_widget[name=capacity_amount] input",
      run: "edit 2",
    },
    {
      trigger: ".o_form_status_indicator_buttons:not(.invisible) .o_form_button_save",
      run: "click",
    },
    {
      trigger:
        ".o_form_view:has(.o_form_status_indicator_buttons.invisible) .o_field_widget[name=capacity_amount] input",
      run() {
        if (
          Number(
            document.querySelector(".o_field_widget[name=capacity_amount] input").value
          ) !== 2
        ) {
          throw new Error("Native form did not retain the manual capacity edit");
        }
      },
    },
  ],
});

registry.category("web_tour.tours").add("agile_capacity_updated", {
  steps: () => [
    ...openPlanningBoard(),
    {
      trigger:
        ".o_agile_planning_board__sprint:contains(Alpha capacity Sprint) .o_agile_planning_board__capacity-assumption:contains(2 points)",
    },
    {
      trigger:
        ".o_agile_planning_board__sprint:contains(Alpha capacity Sprint) [data-capacity-unit=points]:contains(Over capacity by 99 points)",
    },
    {trigger: ".o_agile_planning_board__refresh", run: "click"},
    {
      trigger:
        ".o_agile_planning_board:not([aria-busy=true]) .o_agile_planning_board__sprint:contains(Alpha capacity Sprint) [data-capacity-unit=points]:contains(Over capacity by 99 points)",
    },
  ],
});
