import {registry} from "@web/core/registry";

const OPEN_SHARED_PROJECT = [
  {
    trigger: "table a:contains(Shared client board)",
    run: "click",
    expectUnloadPage: true,
  },
  {trigger: ".o_project_sharing .o_kanban_renderer"},
];

const FORM_TITLE = ".o_form_view .o_field_widget[name=name] textarea";

registry.category("web_tour.tours").add("agile_portal_task_create", {
  steps: () => [
    ...OPEN_SHARED_PROJECT,
    {trigger: "button.o-kanban-button-new", run: "click"},
    {
      trigger:
        ".o_kanban_quick_create .o_field_widget[name=name] input, .o_kanban_quick_create .o_field_widget[name=name] textarea",
      run: "edit Board request",
    },
    {trigger: ".o_kanban_quick_create .o_kanban_add", run: "click"},
    {trigger: ".o_kanban_record:contains(Board request)"},
    {trigger: "button.o_switch_view.o_list", run: "click"},
    {trigger: ".o_list_button_add", run: "click"},
    {trigger: FORM_TITLE, run: "edit List request"},
    {trigger: ".o_form_button_save", run: "click"},
    {trigger: ".o_form_view .o_form_saved"},
  ],
});

registry.category("web_tour.tours").add("agile_portal_task_reopen", {
  steps: () => [
    ...OPEN_SHARED_PROJECT,
    {trigger: ".o_kanban_record:contains(Board request)", run: "click"},
    {trigger: `${FORM_TITLE}:value(Board request)`},
    // The generated key stays internal.
    {trigger: ".o_form_view:not(:contains(PSTOUR))"},
    {trigger: ".o_back_button a", run: "click"},
    {trigger: "button.o_switch_view.o_list", run: "click"},
    {
      trigger: ".o_data_row:contains(List request) .o_data_cell[name=name]",
      run: "click",
    },
    {trigger: `${FORM_TITLE}:value(List request)`},
  ],
});
