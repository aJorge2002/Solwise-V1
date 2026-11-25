# Account templates (2026-11-24)

Owner: "build account templates end-to-end" (GHL calls these snapshots). Set up one client well, then give a new or
existing client the same setup in one click; ship ready packs by trade. Calls made for the owner are `Ruling:` lines in
`.superpowers/sdd/2026-11-24-account-templates/progress.md`.

## What a template holds (setup only, never a business's own data)
Tags; custom fields; pipelines with their stages; forms (fields, text, thank you; slug made fresh); booking types
(length, notice, buffer, days ahead, confirm first; no people); chat widget on/off and greeting; the review message
(never the review link: it belongs to one business); automations (steps, trigger) with tags, stages and forms
referred to by name.
Never: contacts, consents, notes, messages, calls, appointments, deals, invoices, retainers, payments, phone numbers,
email domains, calendar people, hook addresses, reporting emails, activity.

## Pieces
1. **Save as a template**: on a client, owner/admin names it; Solwise reads the client's setup into a JSON template
   stored per agency (crm.db v9: `account_templates` id, agency_id, name, description, body JSON, version, created_by,
   created_at, updated_at). Up to 50 per agency; body up to 256 KB.
2. **Apply a template**: to a new client (a template select on the add client form) or an existing one (a Templates
   page per client with a preview of what will be added). Applying adds what is missing and never changes or deletes
   anything that exists: a tag, field, pipeline, form, booking type or automation with the same name is skipped and
   listed. Automations are added **off**; one "Turn them all on" button after the owner has checked them. Booking
   types are added off until the client has a calendar person. All in one transaction; the activity log says what
   was added.
3. **Ready packs** in code: "Home services" (plumber, HVAC, electrician), "Health and beauty" (dentist, salon, spa),
   "Restaurants and shops", "Any business". Each: a pipeline, tags, a quote or booking form, a booking type, the
   matching ready made automations, a review message.
4. **Templates page** in the agency area: list (packs and saved), rename, delete, download as a file, upload a file
   (strictly checked: known keys only, same limits and checks as building by hand; anything else is refused).
5. Every write goes through `CrmService` with the actor; owner/admin only (`workflow.manage` or a new
   `template.manage` permission); staff and agents cannot; other agencies' templates are 404.

## Not in this part
Pushing a template's later changes to clients already set up from it; selling templates between agencies.
