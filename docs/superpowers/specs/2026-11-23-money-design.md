# Project 7: Money (invoices, card payments, retainers, rebilling) (design)

Date: 2026-11-23. Owner's direction: "finish all the projects ... whatever you deem best ... do not stop to ask".
Builds on projects 1, 2 and 6. The builder's calls are marked *(call)*.

## Why

The agency sells a free week, then setup work and a monthly retainer, and it pays Twilio and Amazon for each client's
texts, calls, numbers and emails. GoHighLevel lets an agency invoice clients, take card payments, run monthly
subscriptions and re-bill usage with a markup. This project does that inside Solwise, so getting paid sits next to the
work.

## Decisions

1. **The agency's own Stripe account** *(call)*. Each agency connects its own Stripe account by storing its secret key and
   webhook signing secret (sealed; `python -m gambit.crm.admin set-stripe`). Card details never reach Solwise: customers
   pay on Stripe's hosted checkout page. Solwise's own subscription billing is unchanged and separate.
2. **Invoices.** Per client: lines (description, quantity, unit price), a due date, the address it goes to. States: draft,
   sent, paid, void. "Send" emails the client a link to a Solwise page showing the invoice with a "Pay by card" button
   (Stripe Checkout, one payment). Stripe's webhook marks it paid. "Mark as paid" records cash or check.
3. **Rebilling.** "Add usage" puts a month's Twilio and Amazon costs (project 2's usage) on an invoice as lines, raised by
   the agency's markup percent (default 0) *(call)*.
4. **Retainers.** Per client: a name and a monthly amount. Its pay link starts a monthly Stripe subscription; Stripe's
   webhooks record each payment and a cancellation. Monthly recurring revenue is the sum of active retainers.
5. **Money page** for the agency: owed (sent, unpaid), paid this month, monthly recurring revenue, and each client's
   balance.
6. **Permissions.** New action `billing.manage`: owners and admins; never agents (money). Staff do not see money pages.
7. **Webhook.** `POST /hooks/stripe/<agency id>`, verified with that agency's signing secret by Stripe's own library;
   refused otherwise. Events used: `checkout.session.completed`, `invoice.paid`, `customer.subscription.deleted`.

## Data (crm.db v6, additive)

`agency_payments`, `invoices`, `invoice_lines`, `retainers`, `payments`.

## Anti-goals

- A card number reaches Solwise. A client sees another client's invoice. An invoice is marked paid without Stripe's
  signed word or a member's press. A webhook from another Stripe account changes an invoice.

## Left to the builder

Invoice numbering (per agency, from 1001), page layouts, email wording.
