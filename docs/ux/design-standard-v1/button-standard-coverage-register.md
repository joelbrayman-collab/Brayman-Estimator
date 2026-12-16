# Button standard coverage register (16 Dec 2026)

Directive: Button Design Refinement. Classified by purpose (label and route), never by position. Source: `tools/design_system/classify_buttons.py` run over app/templates.

| Class assigned | Count | Meaning |
|---|---|---|
| default | 224 | Neutral secondary; compact text when inside a table cell |
| skip-dynamic | 52 | Label is a template variable: renders as neutral secondary; needs human review |
| button-destructive | 20 | Delete/Remove/Void/Retire/Reject/Archive (burgundy) |
| button-primary | 86 | Principal action (muted gold) |
| button-plain | 42 | Back/Cancel (text action) |

## Scope
- `design-system/buttons.css` loaded by office, field, supplier, training, login and standalone bases.
- Buttons that already carry another class (icon buttons, tabs, calculators, wizard controls) are NOT restyled by this standard and remain on their own rules; listed for audit below.
- Legacy rules in app.css, v1-refinement.css and feature stylesheets are overridden by higher specificity (`body[data-ds="1"]`) and later load order; they were not deleted (no-drift).

## Needs human review (dynamic labels)

- assemblies/detail.html: `{{ item.cost_item.canonical_material.code }}`
- assemblies/form.html: `{{ "Update Assembly" if assembly else "Save Assemb`
- estimates/form.html: `{{ "Update Estimate" if estimate else "Save Estima`
- estimates/version_detail.html: `{{ contractor_copy.APPROVE_ALL_COSTING_BUTTON }}`
- getting_started/index.html: `Next: {{ c.next.step.title }}`
- labour_engine/candidates_list.html: `{{ contractor_copy.LABOUR_RATES_HEADING }} home`
- labour_engine/cost_rates_list.html: `{{ contractor_copy.LABOUR_RATES_HEADING }} home`
- labour_engine/mappings_list.html: `{{ contractor_copy.LABOUR_RATES_HEADING }} home`
- labour_engine/standards_list.html: `{{ contractor_copy.LABOUR_RATES_HEADING }} home`
- labour_engine/task_form.html: `{{ "Update Labour Task" if task else "Save Labour `
- labour_engine/tasks_list.html: `{{ contractor_copy.LABOUR_RATES_HEADING }} home`
- project_controls/change_orders/detail.html: `{% if next_view == 'hub' %}Back to project{% else `
- project_controls/change_orders/form.html: `{{ "Save Change Order" if change_order else "Creat`
- projects/close_confirm.html: `{{ contractor_copy.PROJECT_CLOSE_ACTION }}`
- projects/close_confirm.html: `{{ contractor_copy.PROJECT_LIFECYCLE_CANCEL }}`
- projects/construction_information.html: `{% if revision %}Save a new revision{% else %}Save`
- projects/detail.html: `{{ contractor_copy.SCHEDULE_ADD }}`
- projects/detail.html: `{{ contractor_copy.BUILD_WORK_PLAN_BUTTON }}`
- projects/detail.html: `Lock {{ monitor.unlocked_source.label }} as the ba`
- projects/detail.html: `{{ contractor_copy.WALKTHROUGH_ADD_TO_PUNCH_LIST }`
- projects/detail.html: `{% if walkthrough_latest_invitation and walkthroug`
- projects/detail.html: `{{ contractor_copy.PUNCH_LIST_SAVE }}`
- projects/detail.html: `{{ contractor_copy.PUNCH_LIST_COMPLETE }}`
- projects/detail.html: `{{ contractor_copy.PUNCH_LIST_ADD }}`
- projects/permit_report.html: `{{ contractor_copy.PERMIT_GENERATE_BUTTON }}`
- projects/quickbooks_entry.html: `Issue and supersede {{ issued_same[0].package_numb`
- projects/reopen_confirm.html: `{{ contractor_copy.PROJECT_REOPEN_ACTION }}`
- projects/reopen_confirm.html: `{{ contractor_copy.PROJECT_LIFECYCLE_CANCEL }}`
- projects/setup.html: `{{ action_label }}`
- proposal_templates/form.html: `{{ "Update Template" if template else "Save Templa`
- proposal_templates/list.html: `{{ "Deactivate" if template.is_active else "Activa`
- proposals/form.html: `{{ "Update Proposal" if proposal else "Save Propos`
- schedule/_work_order.html: `{{ contractor_copy.SCHEDULE_ADD_DEPENDENCY }}`
- schedule/appointment_form.html: `{% if appointment %}Save appointment{% else %}Add `
- schedule/calendar_feed.html: `{% if feed %}Make a new address{% else %}Turn on m`
- schedule/item_form.html: `{% if item %}Save dates{% else %}{{ contractor_cop`
- schedule/item_form.html: `{{ contractor_copy.SCHEDULE_ASSIGN }}`
- settings/crews/detail.html: `{{ contractor_copy.SCHEDULE_ADD_CREW_MEMBER }}`
- settings/crews/form.html: `{{ contractor_copy.SCHEDULE_ADD_CREW }}`
- settings/people/detail.html: `{{ "Save number" if texts.contact and texts.contac`
- settings/people/employee.html: `{{ "Save the cost profile" if person else "Add the`
- time/detail.html: `{{ contractor_copy.TIME_REVIEW_HEADING }}`
- time/detail.html: `{{ contractor_copy.TIME_APPROVE_BUTTON }}`
- time/detail.html: `{{ contractor_copy.TIME_RETURN_BUTTON }}`
- time/form.html: `{{ contractor_copy.TIME_REVIEW_HEADING }}`
- time/form.html: `{{ contractor_copy.FIELD_SUBMIT_TIME }}`
- time/review.html: `{{ contractor_copy.TIME_APPROVE_SELECTED }}`
- training/_site_bar.html: `&#8592; Back to the Training Centre as {{ training`
- training/base.html: `{{ l }}{% if r == pathway_current %} (current){% e`
- work_structure/project_work.html: `{{ contractor_copy.BUILD_WORK_PLAN_BUTTON }}`
- work_structure/project_work.html: `{{ contractor_copy.ADD_ACTIVITY_BUTTON }}`
- work_structure/project_work.html: `{{ contractor_copy.ADD_WORK_ITEM_BUTTON }}`

## Every classified button

| Template | Element | Label | Class |
|---|---|---|---|
| accounting/receipts.html | button | Show | default |
| assemblies/detail.html | button | Update Component | default |
| assemblies/detail.html | a | {{ item.cost_item.canonical_material.code }} | skip-dynamic |
| assemblies/detail.html | a | Edit | default |
| assemblies/detail.html | button | Delete | button-destructive |
| assemblies/detail.html | button | Add Component | button-primary |
| assemblies/detail.html | a | Add Cost Item | default |
| assemblies/form.html | button | {{ "Update Assembly" if assembly else "Save Assemb | skip-dynamic |
| build/event_detail.html | a | Back to project | button-plain |
| build/event_detail.html | button | Confirm | default |
| build/event_detail.html | button | Reject | button-destructive |
| build/event_detail.html | button | Record correction | button-primary |
| build/event_form.html | a | Back to project | button-plain |
| build/event_form.html | button | Save original | button-primary |
| calculators/_link_project.html | button | Use result only | default |
| calculators/_link_project.html | button | Add to project | default |
| calculators/_link_project.html | button | New Project | default |
| calculators/carry_restore.html | button | Show my result | default |
| calculators/icf_wall.html | button | Calculate | button-primary |
| calculators/trade_area.html | button | Calculate | button-primary |
| calculators/trade_area.html | button | Calculate and send to the estimate review | button-primary |
| calculators/wall_framing.html | button | Calculate | button-primary |
| calculators/wall_framing.html | button | Calculate and send to the estimate review | button-primary |
| calculators/wall_framing.html | button | Calculate and request framing quote | button-primary |
| calculators/wall_framing.html | button | Calculate | button-primary |
| clients/form.html | button | Save Client | button-primary |
| estimates/approved_costs.html | a | Back to the estimate version | button-plain |
| estimates/approved_costs.html | button | Use the approved cost on this line | default |
| estimates/approved_costs.html | button | Add to the estimate at the approved cost | button-primary |
| estimates/calculation_list.html | a | Back to estimate | button-plain |
| estimates/calculation_list.html | button | Offer this count | default |
| estimates/calculation_record.html | a | Back to quantities | button-plain |
| estimates/calculation_review.html | a | Back to the estimating stage | button-plain |
| estimates/calculation_review.html | a | Back to Add from calculation | button-plain |
| estimates/calculation_review.html | a | Calculation details | default |
| estimates/calculation_review.html | button | Leave for labour | default |
| estimates/calculation_review.html | button | Add to estimate | default |
| estimates/calculation_test_load.html | a | Back to Add from calculation | button-plain |
| estimates/calculation_test_load.html | button | Load test calculation | default |
| estimates/detail.html | a | Edit Estimate | default |
| estimates/detail.html | a | Estimates | default |
| estimates/detail.html | a | Add work | default |
| estimates/detail.html | a | Estimate this work | default |
| estimates/detail.html | a | Add work | default |
| estimates/detail.html | a | View Version | default |
| estimates/detail.html | button | Unlock | default |
| estimates/detail.html | button | Lock | default |
| estimates/detail.html | a | View | default |
| estimates/detail.html | button | Set as Current | default |
| estimates/detail.html | button | Unlock | default |
| estimates/detail.html | button | Lock | default |
| estimates/detail.html | button | Create New Version | button-primary |
| estimates/form.html | button | {{ "Update Estimate" if estimate else "Save Estima | skip-dynamic |
| estimates/form.html | a | Create Project | default |
| estimates/internal_breakdown.html | a | Back to version | button-plain |
| estimates/internal_breakdown.html | button | Print | default |
| estimates/labour_hours.html | a | Back to the estimate version | button-plain |
| estimates/labour_hours.html | button | Save labour hours | button-primary |
| estimates/version_detail.html | button | Estimate | default |
| estimates/version_detail.html | button | Pricing &amp; Markup | default |
| estimates/version_detail.html | button | Summary | default |
| estimates/version_detail.html | button | Version History | default |
| estimates/version_detail.html | button | Update Pricing | button-primary |
| estimates/version_detail.html | button | {{ contractor_copy.APPROVE_ALL_COSTING_BUTTON }} | skip-dynamic |
| estimates/version_detail.html | a | Open pricing lock | default |
| estimates/version_detail.html | button | Apply org pricing policy | button-primary |
| estimates/version_detail.html | button | Add Section | button-primary |
| estimates/version_detail.html | button | Move Up | default |
| estimates/version_detail.html | button | Move Down | default |
| estimates/version_detail.html | button | Delete Section | button-destructive |
| estimates/version_detail.html | button | Save Section | button-primary |
| estimates/version_detail.html | button | Update Line Item | default |
| estimates/version_detail.html | a | Edit | default |
| estimates/version_detail.html | button | Up | default |
| estimates/version_detail.html | button | Down | default |
| estimates/version_detail.html | button | Delete | button-destructive |
| estimates/version_detail.html | button | Add Cost Item | button-primary |
| estimates/version_detail.html | button | Add Assembly | button-primary |
| estimates/version_detail.html | button | Add Line | button-primary |
| estimates/wall_form_quantities.html | a | Back | button-plain |
| estimates/wall_form_quantities.html | button | Calculate | button-primary |
| estimates/wall_form_quantities.html | button | Review on this estimate | default |
| getting_started/index.html | a | Next: {{ c.next.step.title }} | skip-dynamic |
| historical_estimates/detail.html | button | Record Review Decision | button-primary |
| historical_estimates/index.html | button | Upload previous estimates | button-primary |
| labour_engine/candidate_detail.html | a | Back | button-plain |
| labour_engine/candidate_detail.html | button | Apply transition | button-primary |
| labour_engine/candidate_form.html | button | Save draft | button-primary |
| labour_engine/candidates_list.html | a | New suggested update | default |
| labour_engine/candidates_list.html | a | {{ contractor_copy.LABOUR_RATES_HEADING }} home | skip-dynamic |
| labour_engine/candidates_list.html | a | Review | default |
| labour_engine/cost_rate_detail.html | a | Back | button-plain |
| labour_engine/cost_rates_list.html | a | {{ contractor_copy.LABOUR_RATES_HEADING }} home | skip-dynamic |
| labour_engine/cost_rates_list.html | button | Approve as the company labour rate | button-primary |
| labour_engine/cost_rates_list.html | a | View | default |
| labour_engine/index.html | a | Open | default |
| labour_engine/index.html | a | Review | default |
| labour_engine/index.html | a | Map | default |
| labour_engine/index.html | a | Open | default |
| labour_engine/index.html | a | Open | default |
| labour_engine/index.html | a | Review | default |
| labour_engine/mapping_detail.html | a | Back to mappings | button-plain |
| labour_engine/mapping_detail.html | button | Accept mapping | default |
| labour_engine/mapping_detail.html | button | Reject mapping | button-destructive |
| labour_engine/mapping_detail.html | button | Mark as not labour | default |
| labour_engine/mapping_detail.html | button | Revoke mapping | default |
| labour_engine/mappings_list.html | a | {{ contractor_copy.LABOUR_RATES_HEADING }} home | skip-dynamic |
| labour_engine/mappings_list.html | button | Suggest | default |
| labour_engine/mappings_list.html | a | Review | default |
| labour_engine/standard_detail.html | a | Back | button-plain |
| labour_engine/standard_detail.html | button | Withdraw draft standard | default |
| labour_engine/standard_form.html | button | Save draft | button-primary |
| labour_engine/standards_list.html | a | New draft standard | default |
| labour_engine/standards_list.html | a | {{ contractor_copy.LABOUR_RATES_HEADING }} home | skip-dynamic |
| labour_engine/standards_list.html | a | View | default |
| labour_engine/task_detail.html | a | Edit | default |
| labour_engine/task_detail.html | button | Archive task | button-destructive |
| labour_engine/task_detail.html | a | View | default |
| labour_engine/task_form.html | button | {{ "Update Labour Task" if task else "Save Labour  | skip-dynamic |
| labour_engine/tasks_list.html | a | New Labour Task | default |
| labour_engine/tasks_list.html | a | {{ contractor_copy.LABOUR_RATES_HEADING }} home | skip-dynamic |
| labour_engine/tasks_list.html | a | Hide archived | default |
| labour_engine/tasks_list.html | a | Show archived | default |
| labour_engine/tasks_list.html | a | View | default |
| material_catalogue/detail.html | a | Back to catalogue | button-plain |
| material_catalogue/detail.html | button | Unlink | default |
| material_catalogue/detail.html | a | Cost item | default |
| material_catalogue/detail.html | button | Link cost item | default |
| material_catalogue/detail.html | a | Add Cost Item | default |
| material_catalogue/list.html | button | Filter | default |
| material_catalogue/list.html | a | View | default |
| payroll_time/banked_worker.html | button | Record time off | button-primary |
| payroll_time/banked_worker.html | button | Adjust | default |
| payroll_time/company.html | button | Set up Shop / Company Work | button-primary |
| payroll_time/company.html | button | Add | button-primary |
| payroll_time/company.html | button | Show | default |
| payroll_time/hours_policy.html | button | Set up Shop / Company Work | button-primary |
| payroll_time/links.html | button | Save | default |
| payroll_time/links.html | button | Save | default |
| payroll_time/links.html | button | Save | default |
| payroll_time/quickbooks_time.html | button | Retry | default |
| payroll_time/quickbooks_time.html | button | Send anyway | default |
| plan_intelligence/detail.html | a | View the plan | default |
| plan_intelligence/detail.html | a | Estimate costs | default |
| plan_intelligence/detail.html | a | Download | default |
| plan_intelligence/detail.html | a | Back to drawings | button-plain |
| plan_intelligence/detail.html | a | Sheet Index | default |
| plan_intelligence/detail.html | a | AI Take-off | default |
| plan_intelligence/detail.html | button | Reprocess (idempotent) | default |
| plan_intelligence/detail.html | button | Force reprocess | default |
| plan_intelligence/detail.html | button | Archive document | button-destructive |
| plan_intelligence/list.html | a | Upload PDF | default |
| plan_intelligence/list.html | a | Scope of work | default |
| plan_intelligence/list.html | a | Back to project | button-plain |
| plan_intelligence/list.html | button | Search | default |
| plan_intelligence/list.html | a | Download | default |
| plan_intelligence/list.html | a | Upload PDF | default |
| plan_intelligence/list.html | button | Generate | button-primary |
| plan_intelligence/list.html | button | Use | default |
| plan_intelligence/sheet_create.html | a | Back to Sheet Index | button-plain |
| plan_intelligence/sheet_create.html | button | Create Sheet | button-primary |
| plan_intelligence/sheet_create.html | a | Cancel | button-plain |
| plan_intelligence/sheet_measure.html | a | Sheet Review | default |
| plan_intelligence/sheet_measure.html | a | Sheet Index | default |
| plan_intelligence/sheet_measure.html | button | Pick 2 Points | default |
| plan_intelligence/sheet_measure.html | button | Save Calibration | button-primary |
| plan_intelligence/sheet_measure.html | button | Apply Preset Scale | button-primary |
| plan_intelligence/sheet_measure.html | button | Confirm | button-primary |
| plan_intelligence/sheet_measure.html | button | Void | button-destructive |
| plan_intelligence/sheet_measure.html | button | Save Measurement | button-primary |
| plan_intelligence/sheet_measure.html | button | Void | button-destructive |
| plan_intelligence/sheet_review.html | a | Measure & Calibrate | default |
| plan_intelligence/sheet_review.html | a | AI Take-off | default |
| plan_intelligence/sheet_review.html | a | Back to Sheet Index | button-plain |
| plan_intelligence/sheet_review.html | button | Re-extract | default |
| plan_intelligence/sheet_review.html | button | Accept Suggestion | default |
| plan_intelligence/sheet_review.html | button | Map Page | default |
| plan_intelligence/sheet_review.html | button | Save & Review | button-primary |
| plan_intelligence/sheets_index.html | button | Scan / Suggest Sheets | default |
| plan_intelligence/sheets_index.html | a | New Sheet | default |
| plan_intelligence/sheets_index.html | a | AI Take-off | default |
| plan_intelligence/sheets_index.html | a | Drawings | default |
| plan_intelligence/sheets_index.html | button | Finalize Sheet Index | default |
| plan_intelligence/sheets_index.html | a | Review | default |
| plan_intelligence/sheets_index.html | a | Measure | default |
| plan_intelligence/sheets_index.html | button | Scan / Suggest Sheets | default |
| plan_intelligence/takeoff_index.html | a | Drawings | default |
| plan_intelligence/takeoff_index.html | a | Sheet Index | default |
| plan_intelligence/takeoff_index.html | button | Start mock take-off run | button-primary |
| plan_intelligence/takeoff_index.html | a | Review | default |
| plan_intelligence/takeoff_index.html | a | View | default |
| plan_intelligence/takeoff_map.html | a | Back to package | button-plain |
| plan_intelligence/takeoff_map.html | a | Open Estimates | default |
| plan_intelligence/takeoff_map.html | a | Open Estimates | default |
| plan_intelligence/takeoff_map.html | a | Open Assemblies | default |
| plan_intelligence/takeoff_map.html | a | Open Cost Library | default |
| plan_intelligence/takeoff_map.html | button | Preview | default |
| plan_intelligence/takeoff_map.html | button | Insert into estimate | default |
| plan_intelligence/takeoff_package.html | a | Back to take-off | button-plain |
| plan_intelligence/takeoff_package.html | a | Source run | default |
| plan_intelligence/takeoff_package.html | a | Map to estimate | default |
| plan_intelligence/takeoff_package.html | button | Approve package (it cannot change after) | button-primary |
| plan_intelligence/takeoff_run.html | a | Back to take-off | button-plain |
| plan_intelligence/takeoff_run.html | button | Apply review | button-primary |
| plan_intelligence/takeoff_run.html | button | Create draft package | button-primary |
| plan_intelligence/upload.html | a | Back to drawings | button-plain |
| plan_intelligence/upload.html | button | Upload | button-primary |
| plan_intelligence/uploaded.html | a | Add more plans | default |
| pricing_engine/index.html | button | Approve as the company default | button-primary |
| pricing_engine/index.html | button | Approve the pricing rules | button-primary |
| pricing_engine/policy_detail.html | button | Approve (human) | button-primary |
| pricing_engine/policy_form.html | button | Create draft | button-primary |
| pricing_engine/policy_form.html | a | Cancel | button-plain |
| project_controls/change_orders/detail.html | a | Download PDF | default |
| project_controls/change_orders/detail.html | a | Edit | default |
| project_controls/change_orders/detail.html | a | {% if next_view == 'hub' %}Back to project{% else  | skip-dynamic |
| project_controls/change_orders/detail.html | button | Save Status | button-primary |
| project_controls/change_orders/detail.html | button | Update Item | default |
| project_controls/change_orders/detail.html | a | Edit | default |
| project_controls/change_orders/detail.html | button | Delete | button-destructive |
| project_controls/change_orders/detail.html | button | Add Item | button-primary |
| project_controls/change_orders/detail.html | a | Edit notes | default |
| project_controls/change_orders/form.html | button | {{ "Save Change Order" if change_order else "Creat | skip-dynamic |
| project_controls/change_orders/list.html | a | New Change Order | default |
| project_controls/change_orders/list.html | button | Apply filters | button-primary |
| project_controls/change_orders/list.html | a | New Change Order | default |
| projects/close_confirm.html | button | {{ contractor_copy.PROJECT_CLOSE_ACTION }} | skip-dynamic |
| projects/close_confirm.html | a | {{ contractor_copy.PROJECT_LIFECYCLE_CANCEL }} | skip-dynamic |
| projects/construction_drawing_preview.html | a | All drawing sets | default |
| projects/construction_drawing_preview.html | a | Download PDF | default |
| projects/construction_drawing_preview.html | a | Download DXF | default |
| projects/construction_drawings.html | a | Back to project | button-plain |
| projects/construction_drawings.html | button | Generate drawings | button-primary |
| projects/construction_drawings.html | button | Save to Project Plans | default |
| projects/construction_drawings.html | button | Attach to estimate | default |
| projects/construction_drawings.html | button | Attach to proposal | default |
| projects/construction_drawings.html | button | Attach to supplier request | default |
| projects/construction_information.html | a | Back to project | button-plain |
| projects/construction_information.html | button | Remove this level | button-destructive |
| projects/construction_information.html | button | Add a level | button-primary |
| projects/construction_information.html | button | Remove this group | button-destructive |
| projects/construction_information.html | button | Add a member group | button-primary |
| projects/construction_information.html | button | {% if revision %}Save a new revision{% else %}Save | skip-dynamic |
| projects/contract_review.html | button | Generate contract | button-primary |
| projects/correct_client.html | a | Back to project | button-plain |
| projects/correct_client.html | button | Save client | button-primary |
| projects/deck_takeoff.html | a | Back to project | button-plain |
| projects/deck_takeoff.html | button | Request framing quote | default |
| projects/deck_takeoff.html | button | Import the supplier response | default |
| projects/deck_takeoff.html | button | Save product facts | button-primary |
| projects/deck_takeoff_enter.html | a | Back to the takeoff | button-plain |
| projects/deck_takeoff_enter.html | button | Check the response | default |
| projects/deck_takeoff_response.html | a | Back to the takeoff | button-plain |
| projects/deck_takeoff_response.html | button | Record the ready prices | button-primary |
| projects/deck_takeoff_response.html | button | Approve cost | default |
| projects/deck_takeoff_response.html | button | Reject | button-destructive |
| projects/detail.html | button | Overview | default |
| projects/detail.html | button | Estimate | default |
| projects/detail.html | button | Proposals &amp; Contracts | default |
| projects/detail.html | button | Purchasing | default |
| projects/detail.html | button | Schedule | default |
| projects/detail.html | button | Costs | default |
| projects/detail.html | button | Documents | default |
| projects/detail.html | a | Resume estimating | default |
| projects/detail.html | a | Internal cost estimate | default |
| projects/detail.html | a | Review Pricing &amp; Prepare Proposal | default |
| projects/detail.html | a | Resume estimating | default |
| projects/detail.html | a | Internal cost estimate | default |
| projects/detail.html | a | Review Pricing &amp; Prepare Proposal | default |
| projects/detail.html | a | Start the guided estimate | default |
| projects/detail.html | a | New estimate | default |
| projects/detail.html | a | {{ contractor_copy.SCHEDULE_ADD }} | skip-dynamic |
| projects/detail.html | button | {{ contractor_copy.BUILD_WORK_PLAN_BUTTON }} | skip-dynamic |
| projects/detail.html | button | Lock {{ monitor.unlocked_source.label }} as the ba | skip-dynamic |
| projects/detail.html | button | Save actual | button-primary |
| projects/detail.html | button | Record correction | default |
| projects/detail.html | button | {{ contractor_copy.WALKTHROUGH_ADD_TO_PUNCH_LIST } | skip-dynamic |
| projects/detail.html | button | {% if walkthrough_latest_invitation and walkthroug | skip-dynamic |
| projects/detail.html | button | {{ contractor_copy.PUNCH_LIST_SAVE }} | skip-dynamic |
| projects/detail.html | button | {{ contractor_copy.PUNCH_LIST_COMPLETE }} | skip-dynamic |
| projects/detail.html | button | {{ contractor_copy.PUNCH_LIST_ADD }} | skip-dynamic |
| projects/detail.html | a | Open drawings | default |
| projects/detail.html | button | Drawings are required | default |
| projects/detail.html | button | Drawings are not required | default |
| projects/detail.html | a | Upload PDF | default |
| projects/detail.html | a | Open drawings | default |
| projects/detail.html | a | Update Context | default |
| projects/edit_context.html | a | Back to project | button-plain |
| projects/edit_context.html | button | Save New Context Version | button-primary |
| projects/edit_location.html | a | Back to project | button-plain |
| projects/edit_location.html | button | Save location and preliminary profile | button-primary |
| projects/labour_quote_request.html | button | Print or save as PDF | default |
| projects/labour_quote_request.html | a | Record a returned quote | default |
| projects/permit_report.html | a | Back to project | button-plain |
| projects/permit_report.html | a | Download PDF | default |
| projects/permit_report.html | button | {{ contractor_copy.PERMIT_GENERATE_BUTTON }} | skip-dynamic |
| projects/permit_report.html | button | Save fact | button-primary |
| projects/project_lead.html | a | Back to project | button-plain |
| projects/project_lead.html | button | Save Project Lead | button-primary |
| projects/quickbooks_entry.html | a | Back to project | button-plain |
| projects/quickbooks_entry.html | button | Mark reviewed | button-primary |
| projects/quickbooks_entry.html | button | Regenerate from current sources | default |
| projects/quickbooks_entry.html | button | Issue and supersede {{ issued_same[0].package_numb | skip-dynamic |
| projects/quickbooks_entry.html | button | Issue frozen package | default |
| projects/quickbooks_entry.html | button | Entered in QuickBooks | default |
| projects/quickbooks_entry.html | button | Reverse entry | default |
| projects/quickbooks_entry.html | button | Record correction | button-primary |
| projects/reopen_confirm.html | button | {{ contractor_copy.PROJECT_REOPEN_ACTION }} | skip-dynamic |
| projects/reopen_confirm.html | a | {{ contractor_copy.PROJECT_LIFECYCLE_CANCEL }} | skip-dynamic |
| projects/scope_delivery.html | a | Labour quote request sheet | default |
| projects/scope_delivery.html | a | Back to project | button-plain |
| projects/scope_delivery.html | button | Confirm | default |
| projects/scope_delivery.html | button | Use this cost on the line | default |
| projects/scope_delivery.html | button | Undo | default |
| projects/scope_delivery.html | button | Select quote | default |
| projects/scope_delivery.html | button | Reject | button-destructive |
| projects/scope_delivery.html | button | Record quote | button-primary |
| projects/scope_of_work.html | a | Return to setup | default |
| projects/scope_of_work.html | a | Drawings | default |
| projects/scope_of_work.html | a | Back to project | button-plain |
| projects/scope_of_work.html | button | Remove from scope | button-destructive |
| projects/scope_of_work.html | button | Add work | button-primary |
| projects/setup.html | a | {{ action_label }} | skip-dynamic |
| projects/supplier_package.html | a | Back to project | button-plain |
| projects/supplier_package.html | button | Add requirement | button-primary |
| projects/supplier_package.html | button | Mark reviewed | default |
| projects/supplier_package.html | button | Save mapping | default |
| projects/supplier_package.html | button | Generate Supplier Package | button-primary |
| projects/supplier_package.html | button | Issue Supplier Package | default |
| projects/supplier_package.html | a | Supplier Estimate Request | default |
| projects/supplier_package.html | button | Issue | default |
| projects/supplier_package_output.html | a | Mapping Review | default |
| projects/supplier_package_output.html | a | Download PDF | default |
| proposal_templates/form.html | button | {{ "Update Template" if template else "Save Templa | skip-dynamic |
| proposal_templates/list.html | a | New Template | default |
| proposal_templates/list.html | a | Edit | default |
| proposal_templates/list.html | button | Set Default | default |
| proposal_templates/list.html | button | {{ "Deactivate" if template.is_active else "Activa | skip-dynamic |
| proposals/detail.html | a | Preview | default |
| proposals/detail.html | a | Download PDF | default |
| proposals/detail.html | a | Edit Proposal | default |
| proposals/detail.html | a | Back to list | button-plain |
| proposals/detail.html | button | Save Status | button-primary |
| proposals/detail.html | button | Proposal | default |
| proposals/detail.html | button | Approvals | default |
| proposals/detail.html | button | Revision History | default |
| proposals/detail.html | button | Activity | default |
| proposals/detail.html | a | Open full page | default |
| proposals/detail.html | a | Download PDF | default |
| proposals/detail.html | button | Update Line Item | default |
| proposals/detail.html | a | Edit | default |
| proposals/form.html | button | {{ "Update Proposal" if proposal else "Save Propos | skip-dynamic |
| proposals/partials/customer_issue_approval.html | button | Freeze this customer estimate for approval | default |
| schedule/_work_order.html | button | {{ contractor_copy.SCHEDULE_ADD_DEPENDENCY }} | skip-dynamic |
| schedule/appointment_form.html | button | {% if appointment %}Save appointment{% else %}Add  | skip-dynamic |
| schedule/calendar_feed.html | a | Open in Apple Calendar or Outlook | default |
| schedule/calendar_feed.html | button | {% if feed %}Make a new address{% else %}Turn on m | skip-dynamic |
| schedule/company.html | button | Mon–Fri | default |
| schedule/company.html | button | Full week | default |
| schedule/company.html | button | Show dates | default |
| schedule/company.html | button | Print | default |
| schedule/item_form.html | button | {% if item %}Save dates{% else %}{{ contractor_cop | skip-dynamic |
| schedule/item_form.html | button | {{ contractor_copy.SCHEDULE_ASSIGN }} | skip-dynamic |
| schedule/text_notices.html | button | Send waiting notices now | button-primary |
| settings/brand_profile.html | button | Save Brand Profile | button-primary |
| settings/crews/detail.html | button | {{ contractor_copy.SCHEDULE_ADD_CREW_MEMBER }} | skip-dynamic |
| settings/crews/form.html | button | {{ contractor_copy.SCHEDULE_ADD_CREW }} | skip-dynamic |
| settings/people/detail.html | button | Reactivate sign-in | default |
| settings/people/detail.html | button | {{ "Save number" if texts.contact and texts.contac | skip-dynamic |
| settings/people/employee.html | button | {{ "Save the cost profile" if person else "Add the | skip-dynamic |
| settings/people/employees.html | button | Save the company WSIB rate | button-primary |
| settings/people/new.html | button | Add and email the link | button-primary |
| supplier/inbox.html | a | PRO Desk quotations | default |
| supplier/pro_desk/customer.html | a | Open the quotation and drawing (PDF) | default |
| supplier/pro_desk/customer.html | button | Accept | default |
| supplier/pro_desk/index.html | a | Quick Quote | default |
| supplier/pro_desk/new.html | button | Start the quotation | button-primary |
| supplier/pro_desk/prices.html | button | Load prices | default |
| supplier/pro_desk/quick.html | a | Set up a standard building | default |
| supplier/pro_desk/quick.html | button | Price this building | default |
| supplier/pro_desk/quote.html | button | Confirm the building | button-primary |
| supplier/pro_desk/quote.html | button | Issue the quotation | default |
| supplier/pro_desk/quote.html | a | Quotation PDF | default |
| supplier/pro_desk/quote.html | button | Record the answer | button-primary |
| supplier/pro_desk/quote.html | a | Open the order sheet | default |
| supplier/pro_desk/quote.html | button | Prepare the order for entry | default |
| supplier/pro_desk/settings.html | button | Save settings | button-primary |
| supplier/pro_desk/standards.html | button | Save the standard | button-primary |
| suppliers/quote_comparison.html | a | Back to supplier requests | button-plain |
| time/detail.html | a | {{ contractor_copy.TIME_REVIEW_HEADING }} | skip-dynamic |
| time/detail.html | button | {{ contractor_copy.TIME_APPROVE_BUTTON }} | skip-dynamic |
| time/detail.html | button | {{ contractor_copy.TIME_RETURN_BUTTON }} | skip-dynamic |
| time/detail.html | button | Correct approved time | default |
| time/form.html | a | {{ contractor_copy.TIME_REVIEW_HEADING }} | skip-dynamic |
| time/form.html | button | {{ contractor_copy.FIELD_SUBMIT_TIME }} | skip-dynamic |
| time/review.html | a | Record time | default |
| time/review.html | button | Filter | default |
| time/review.html | button | {{ contractor_copy.TIME_APPROVE_SELECTED }} | skip-dynamic |
| training/_site_bar.html | button | &#8592; Back to the Training Centre as {{ training | skip-dynamic |
| training/base.html | button | {{ l }}{% if r == pathway_current %} (current){% e | skip-dynamic |
| work_structure/catalog.html | button | Retire | button-destructive |
| work_structure/catalog.html | button | Add work type | button-primary |
| work_structure/catalog.html | button | Retire | button-destructive |
| work_structure/catalog.html | button | Add element | button-primary |
| work_structure/catalog.html | button | Retire | button-destructive |
| work_structure/catalog.html | button | Add activity | button-primary |
| work_structure/project_work.html | a | Project Hub | default |
| work_structure/project_work.html | button | {{ contractor_copy.BUILD_WORK_PLAN_BUTTON }} | skip-dynamic |
| work_structure/project_work.html | button | Record extra work | button-primary |
| work_structure/project_work.html | button | Rename | default |
| work_structure/project_work.html | button | Update order | button-primary |
| work_structure/project_work.html | button | Retire work item | button-destructive |
| work_structure/project_work.html | button | Rename | default |
| work_structure/project_work.html | button | Retire | button-destructive |
| work_structure/project_work.html | button | Record approved change | default |
| work_structure/project_work.html | button | Review as extra work | default |
| work_structure/project_work.html | button | Link to change order | default |
| work_structure/project_work.html | button | Create change order | default |
| work_structure/project_work.html | a | Open change order form | default |
| work_structure/project_work.html | button | Record as original work | default |
| work_structure/project_work.html | button | {{ contractor_copy.ADD_ACTIVITY_BUTTON }} | skip-dynamic |
| work_structure/project_work.html | button | Add change order activity | button-primary |
| work_structure/project_work.html | button | {{ contractor_copy.ADD_WORK_ITEM_BUTTON }} | skip-dynamic |
| work_structure/project_work.html | button | Add change order work item | button-primary |
