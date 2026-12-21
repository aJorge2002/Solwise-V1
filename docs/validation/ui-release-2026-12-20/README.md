# Signed in UI review, 20 December 2026 UTC

## Breadcrumbs and mobile back link (follow up)

Two kinds of evidence, kept apart:

* **Static captures** (`breadcrumbs/before/`, `breadcrumbs/after/`): Codex's first pass. Signed in HTML was saved from pytest
  fixtures and opened from disk in Chrome. They are a baseline only. The `after` set predates the final CSS (its desktop
  trail sat 32px right of the heading, see `after/resume-1280-dark.png`) and is kept unchanged as evidence of that state.
* **Live browser validation** ([MATRIX.md](breadcrumbs/MATRIX.md)): a loopback Flask server running this branch inside
  pytest with fictional data, real sign in cookies, Chrome driven by Playwright with a fresh temporary profile, every non
  loopback request aborted and outbound sockets refused in the server. Page overflow was compared with the same harness
  run against production main before this branch (`git archive a3112d4` in a temporary folder outside the repository).

Final live result: **79 of 79 routes pass** ([MATRIX.md](breadcrumbs/MATRIX.md)), checked at 1440, 1280, 768, 375 and
320 in dark and light, with keyboard focus, JavaScript disabled, clicked parent links and permission checks for a
limited staff member. The owner chose to review the final look in person, so no new final screenshots were taken.
Captures from an intermediate run, taken before the last fixes, were removed.

Chrome with fictional records. Desktop is 1440 by 930 and phone is 375 by 812. Light mode uses a browser override of the existing dark theme lock. The Home notice describes a simulated invoice in the fixture. No message left the test environment.

| View | Desktop dark | Desktop light | Phone dark | Phone light |
| --- | --- | --- | --- | --- |
| Home | [before](before/agency_index-1440-dark.png) / [after](after/agency_index-1440-dark.png) | [before](before/agency_index-1440-light.png) / [after](after/agency_index-1440-light.png) | [before](before/agency_index-375-dark.png) / [after](after/agency_index-375-dark.png) | [before](before/agency_index-375-light.png) / [after](after/agency_index-375-light.png) |
| Leads | [before](before/leads-1440-dark.png) / [after](after/leads-1440-dark.png) | [before](before/leads-1440-light.png) / [after](after/leads-1440-light.png) | [before](before/leads-375-dark.png) / [after](after/leads-375-dark.png) | [before](before/leads-375-light.png) / [after](after/leads-375-light.png) |
| Inbox | [before](before/inbox-1440-dark.png) / [after](after/inbox-1440-dark.png) | [before](before/inbox-1440-light.png) / [after](after/inbox-1440-light.png) | [before](before/inbox-375-dark.png) / [after](after/inbox-375-dark.png) | [before](before/inbox-375-light.png) / [after](after/inbox-375-light.png) |
| Calendar | [before](before/calendar-1440-dark.png) / [after](after/calendar-1440-dark.png) | [before](before/calendar-1440-light.png) / [after](after/calendar-1440-light.png) | [before](before/calendar-375-dark.png) / [after](after/calendar-375-dark.png) | [before](before/calendar-375-light.png) / [after](after/calendar-375-light.png) |
| Customers | [before](before/agency_contacts-1440-dark.png) / [after](after/agency_contacts-1440-dark.png) | [before](before/agency_contacts-1440-light.png) / [after](after/agency_contacts-1440-light.png) | [before](before/agency_contacts-375-dark.png) / [after](after/agency_contacts-375-dark.png) | [before](before/agency_contacts-375-light.png) / [after](after/agency_contacts-375-light.png) |
| Agents | [before](before/agents-1440-dark.png) / [after](after/agents-1440-dark.png) | [before](before/agents-1440-light.png) / [after](after/agents-1440-light.png) | [before](before/agents-375-dark.png) / [after](after/agents-375-dark.png) | [before](before/agents-375-light.png) / [after](after/agents-375-light.png) |
| Client home | [before](before/agency_client-1440-dark.png) / [after](after/agency_client-1440-dark.png) | [before](before/agency_client-1440-light.png) / [after](after/agency_client-1440-light.png) | [before](before/agency_client-375-dark.png) / [after](after/agency_client-375-dark.png) | [before](before/agency_client-375-light.png) / [after](after/agency_client-375-light.png) |
| Client calendar | [before](before/agency_appointments-1440-dark.png) / [after](after/agency_appointments-1440-dark.png) | [before](before/agency_appointments-1440-light.png) / [after](after/agency_appointments-1440-light.png) | [before](before/agency_appointments-375-dark.png) / [after](after/agency_appointments-375-dark.png) | [before](before/agency_appointments-375-light.png) / [after](after/agency_appointments-375-light.png) |
| Business profile | [before](before/profile-1440-dark.png) / [after](after/profile-1440-dark.png) | [before](before/profile-1440-light.png) / [after](after/profile-1440-light.png) | [before](before/profile-375-dark.png) / [after](after/profile-375-dark.png) | [before](before/profile-375-light.png) / [after](after/profile-375-light.png) |
| Workspace | [before](before/workspace_home-1440-dark.png) / [after](after/workspace_home-1440-dark.png) | [before](before/workspace_home-1440-light.png) / [after](after/workspace_home-1440-light.png) | [before](before/workspace_home-375-dark.png) / [after](after/workspace_home-375-dark.png) | [before](before/workspace_home-375-light.png) / [after](after/workspace_home-375-light.png) |
| More open | [after](after/open-1440-dark.png) | [after](after/open-1440-light.png) | [after](after/open-375-dark.png) | [after](after/open-375-light.png) |

## Page checklist

All 45 signed in captures plus six additional views. Width columns report document overflow in pixels before and after. Primary labels are visible text from primary button classes in the initial phone view. A blank entry can mean a list of peer actions, a disclosure or a read only screen. This scan does not evaluate every possible form or data state.

| Fixture | Desktop | Phone | Primary text |
| --- | --- | --- | --- |
| agency_account_templates | 0 to 0 | 0 to 0 | Upload |
| agency_activity | 0 to 0 | 0 to 0 |  |
| agency_agents | 0 to 0 | 0 to 0 |  |
| agency_agent_edit | 0 to 0 | 0 to 0 | Save |
| agency_ai_agents | 0 to 0 | 0 to 0 |  |
| agency_appointment | 0 to 0 | 0 to 0 |  |
| agency_appointments | 0 to 0 | 0 to 0 |  |
| agency_approvals | 0 to 0 | 0 to 0 |  |
| agency_automation | 0 to 0 | 0 to 0 | Save |
| agency_automations | 0 to 0 | 0 to 0 |  |
| agency_billing | 0 to 0 | 0 to 0 | Send now |
| agency_booking | 0 to 0 | 0 to 0 | Save |
| agency_brand | 0 to 0 | 0 to 0 | Save |
| agency_calls | 0 to 0 | 0 to 0 |  |
| agency_chat | 0 to 0 | 0 to 0 | Save |
| agency_client | 0 to 0 | 0 to 0 |  |
| agency_client_account_template | 0 to 0 | 0 to 0 |  |
| agency_client_new | 0 to 0 | 0 to 0 | Add |
| agency_client_usage | 0 to 0 | 0 to 0 |  |
| agency_contact | 0 to 0 | 0 to 0 | Save |
| agency_contacts | 0 to 0 | 0 to 0 | Add |
| agency_conversation | 0 to 0 | 0 to 0 | Send to Ann |
| agency_email_list | 0 to 0 | 0 to 0 |  |
| agency_forms | 0 to 0 | 0 to 0 | Make form |
| agency_health | 0 to 0 | 0 to 0 |  |
| agency_import | 0 to 0 | 0 to 0 | Check the file |
| agency_inbox | 0 to 0 | 0 to 0 |  |
| agency_index | 0 to 0 | 0 to 0 | Find leads |
| agency_invoice | 0 to 0 | 0 to 0 | Send again to ann@x.example |
| agency_messaging | 0 to 0 | 0 to 0 |  |
| agency_money | 0 to 0 | 0 to 0 |  |
| agency_pipeline | 0 to 0 | 0 to 0 | Add deal |
| agency_plans | 0 to 0 | 0 to 0 | Make plan |
| agency_rebilling | 0 to 0 | 0 to 0 | Save |
| agency_report | 0 to 0 | 0 to 0 | Email this report to the business |
| agency_settings | 0 to 0 | 0 to 0 |  |
| agency_sol_replies | 0 to 0 | 0 to 0 | Save |
| agency_templates | 0 to 0 | 0 to 0 |  |
| agency_template_edit | 0 to 0 | 0 to 0 | Save |
| agency_usage | 0 to 0 | 0 to 0 |  |
| agents | 0 to 0 | 0 to 0 | Make an agent |
| app_conversation | 0 to 0 | 0 to 0 | Send email |
| app_home | 0 to 0 | 0 to 0 |  |
| app_jobs | 0 to 0 | 0 to 0 | Done |
| app_pick | 0 to 0 | 0 to 0 |  |
| calendar | 0 to 0 | 6 to 0 |  |
| inbox | 0 to 0 | 0 to 0 |  |
| leads | 0 to 0 | 0 to 0 | Find buyers |
| more | 0 to 0 | 0 to 0 |  |
| profile | 0 to 0 | 0 to 0 | Save and see customer suggestions |
| workspace_home | 0 to 0 | 0 to 0 |  |
