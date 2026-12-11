# Agents and outreach: step by step (2026-12-11)

This is the text version of video 6, `instructional-videos/6-agents-and-outreach.mp4`.

**Read this first: what is live.** **Start outreach** (PR #123) and the hand-over text (PR #124) are merged on main, but solwise.org still runs `2d80499`. Until you deploy, the live site has no Start outreach card. See "On the live site today" at the bottom.

---

## What an agent is

An agent is an AI helper that belongs to one business (a client). It writes to that business's customers in the business's own words and answers their replies, up to 3 replies over 3 days. It uses only the facts in **What Sol knows**. Every agent is listed under **Agents** in the sidebar.

**Leads** is a different feature. It finds new businesses for *your own* agency and drafts emails that you send from your Gmail. Agents talk to people *for a client*.

## Part 1: get the business ready (once per client)

1. **A verified sending address.** Open the client, then **Set up**, then **Email from your domain**. It must show **Done**, meaning the domain is verified in Amazon SES.
2. **A postal address.** Open the client's details page and fill in **Address**. Every email must show one, so outreach refuses to start without it.
3. **What the agent knows.** Open **More for this client**, then **Sol answers**, then **What Sol knows**. Enter prices, hours, the service area and the booking link, then press **Save**. The agent answers only from these facts. If something is missing, it says so and does not guess.

## Part 2: make the agent

4. Go to **Agents**, then **Make an agent**, then **Pick a template and the businesses**.
5. For **Template**, choose **Win back past customers**. The name is confusing, but this is the only template that starts from a list and writes an **email** first, and outreach needs exactly that.
6. For **Name**, enter something that says what it does, for example "Restaurant outreach".
7. In **What it should say**, describe in plain words who you are writing to and what you offer. Add the rule: *"Never thank them for interest: this is a first contact."*
8. Set **Text or email** to **Email**.
9. **A person approves each message**:
   - Untick it if the agent should answer replies on its own.
   - Leave it ticked if you want to approve each reply under **Okay to send?**
   - Either way, you always review the **first** email.
10. Leave **Keep the conversation going (up to 3 replies)** ticked. Without it, outreach is refused.
11. Tick the business, then press **Make it**.

## Part 3: turn it on and start outreach

12. Open the agent from **Your agents** and press **Turn on**. New agents start off. Nothing automatic goes out before 8 am or after 9 pm in the customer's time.
13. On the same page, find the **Start outreach** card. If it lists problems, such as the agent being off, no verified address or no postal address, fix each one with the link next to it.
14. In **Recipient email**, type the **one** address you want to reach. For a test, use your own inbox. Optionally, open **Add their name** and enter a first and last name.
15. Press **Write the first email**. Nothing is sent yet.
16. After a few seconds the draft appears, with the status **Needs your attention**, which means it is waiting for your review.
17. Read the draft and edit the **Subject** or **Message** as needed. Solwise adds the business's name, postal address and an unsubscribe link at the bottom.
18. Press **Send & enable replies**.

## Part 4: watch it work

19. The status goes from **Sending** to **Awaiting reply** once Amazon accepts the email. The **Conversation** shows exactly what went out.
20. When they reply, the status becomes **Responding**. A few seconds later the agent's answer appears in the conversation. It also labels the contact (Interested, Not interested, Has a question or Wants a call) and may move the deal forward.
21. You stay in control:
    - **Pause and take over** stops the agent in this conversation so you can reply yourself.
    - **Let [agent] answer again** gives the conversation back to the agent.
    - If they reply "stop" or "unsubscribe", or click the unsubscribe link, the agent stops at once.
    - If they ask for a person, a discount or anything it can't answer, the agent hands over and alerts your team. If you set an alert phone, your phone also gets a text.
22. **Open in the inbox** shows the same thread with the business's other messages.
23. Back on the agent's page, **Recent outreach** lists everyone it has written to, with their status, and **What it did** keeps the record.

## Checklist before sending to your specific test email

- [ ] The client's **Email from your domain** shows Done.
- [ ] The client has a postal address.
- [ ] **What Sol knows** is filled in.
- [ ] The agent was made from **Win back past customers**, uses **Email**, has **Keep the conversation going** ticked, and is **turned on**.
- [ ] It is between 8 am and 9 pm in the recipient's time.
- [ ] The recipient email is the one you approved. Nobody else.
- [ ] An agent answers only 3 replies. For a fresh demo, start a fresh outreach. A used-up conversation goes straight to a person.

## On the live site today (before deploying #123)

The live site has no Start outreach card. The older route, from `2026-12-11-feature-demo.md`, is:

- Add the recipient as a contact on the client, with email consent recorded.
- Give that contact a tag.
- On the agent, use **Run it for a list** with that tag.

This route has no screen for reviewing the first email, and it can open with "thanks for your interest". To get the flow in this guide, deploy main first (needs your OK).

## Known issues found while recording

1. **The outreach page labels the agent's own answers "You".** Messages the agent sends are saved with actor `system:automation`, but `outreach.html` checks for `system:agent`.
2. **In demo mode, only the first email ever sends.** `messaging/fakes.py` `_sid` cuts `"ses-" + 32 hex` to 34 characters, so every fake SES id is the same, and the second send fails `UNIQUE messages.provider_id`. Live SES is not affected. The video's practice copy patches around this. The app code is unchanged.
