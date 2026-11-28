# Move solwise.org to AWS Lightsail (always on)

Approved 2026-10-18: AWS Lightsail, 1 GB plan, Oregon, about $7/month plus automatic snapshots (about $1-2/month).
Afterwards solwise.org no longer depends on your PC. Cloudflare stays in front; the server opens no web ports.

```
visitor -> Cloudflare -> tunnel "solwise-aws" (cloudflared on the server) -> Solwise on 127.0.0.1:5000 -> /srv/solwise/data
```

Time: about 1-2 hours the first time. The switch itself (part 7) is about 5 minutes of "site unavailable"; do it at a quiet hour.
You do every sign-up, payment and secret yourself. Secrets go only into the server's `.env` file, never into the repo or a chat.

Commands marked **PC** go in PowerShell on your PC; **server** commands go in the Lightsail browser terminal (part 2).

---

## 1. Protect the AWS account (5 minutes)
1. Turn on two-step sign-in (MFA) for the account: top-right account menu -> **Security credentials** -> **Assign MFA device**.
2. Set a budget alert: search **Budgets** -> **Create budget** -> **Monthly cost budget** -> amount **$15** -> your email. You get an email if the bill heads past it.

## 2. Create the server (10 minutes)
1. Open https://lightsail.aws.amazon.com -> **Create instance**.
2. Location: **Oregon (us-west-2)**, zone A. (The region menu on the main AWS console does not matter here.)
3. Platform **Linux/Unix**, blueprint **OS Only -> Ubuntu 24.04 LTS**.
4. Tick **Enable automatic snapshots** (one a day, kept 7 days).
5. Plan: the **$7 / 1 GB** one (with a public IPv4 address, so you can copy files to it). Name it `solwise`. **Create instance**.
6. When it says *Running*, open it -> **Networking** tab -> under IPv4 and IPv6 firewall, **delete the HTTP (80) rule**. Keep only SSH (22).
7. Open a terminal: the **Connect** tab -> **Connect using SSH**. A black browser window opens; this is "the server".
8. For copying files from the PC: Lightsail top-right -> **Account** -> **SSH keys** -> download the default key for Oregon.
   Save it as `C:\Users\ajorg\.ssh\lightsail-oregon.pem`, note the server's **Public IPv4** from its page, then on the **PC**:
   ```powershell
   $key = "$env:USERPROFILE\.ssh\lightsail-oregon.pem"
   icacls $key /inheritance:r /grant:r "$($env:USERNAME):R"   # ssh refuses a key others can read
   $server = "ubuntu@<Public IPv4>"
   ssh -i $key $server "echo connected"                       # answer yes to the fingerprint question
   ```
   Keep this PowerShell window open: later steps reuse `$key` and `$server`.

## 3. Prepare the server (10 minutes, server)
```bash
# 1 GB of swap so a busy moment never runs out of memory
sudo fallocate -l 1G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

# Updates (Ubuntu installs security updates by itself after this) and Docker from Ubuntu's own packages
sudo apt update && sudo apt -y upgrade
sudo apt -y install docker.io docker-compose-v2 docker-buildx
sudo systemctl enable --now docker

# Folders: data (owned by the app's user, id 10001) and the tunnel's settings (read by cloudflared, id 65532)
sudo mkdir -p /opt/solwise /srv/solwise/data/incoming /srv/solwise/cloudflared
sudo chown -R 10001:10001 /srv/solwise/data
```
If `apt upgrade` asks about restarting services, accept the defaults. If it says a reboot is needed: `sudo reboot`, then reconnect.

## 4. Copy the code to the server (5 minutes)
**PC**, in the Solwise folder (`C:\Users\ajorg\Solwise V4`). Use the approved commit or branch name in place of `<commit>`:
```powershell
git archive --format=tar.gz -o "$env:USERPROFILE\solwise-code.tar.gz" <commit>
New-Item -ItemType Directory -Force "$env:USERPROFILE\solwise-deploy" | Out-Null
tar -xzf "$env:USERPROFILE\solwise-code.tar.gz" -C "$env:USERPROFILE\solwise-deploy"   # used for the backups in parts 6 and 7
scp -i $key "$env:USERPROFILE\solwise-code.tar.gz" "${server}:/tmp/"
```
**Server:**
```bash
sudo tar -xzf /tmp/solwise-code.tar.gz -C /opt/solwise && rm /tmp/solwise-code.tar.gz
```

## 5. Settings and the new tunnel (15 minutes)
**Secrets (server).** Make the settings file and fill it in:
```bash
cd /opt/solwise/deploy && sudo cp env.example .env && sudo chmod 600 .env && sudo nano .env
```
For each empty line, copy the value from your PC's Windows user settings. To see one on the **PC** without it landing anywhere else:
`[Environment]::GetEnvironmentVariable('SUPABASE_URL','User')` (repeat for `SUPABASE_PUBLISHABLE_KEY`, `GAMBIT_FLASK_SECRET_KEY`,
`GROQ_API_KEY`, `GAMBIT_AUTH_ENABLED`). Paste into nano, then Ctrl+O, Enter, Ctrl+X. Leave `TUNNEL_ID` for the next step.
Using the same `GAMBIT_FLASK_SECRET_KEY` as the PC keeps everyone's sign-in working across the move.

**New tunnel (PC).** Your PC is already signed in to Cloudflare (it runs the tunnel "solwise"):
```powershell
$cf = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
& $cf tunnel create solwise-aws          # prints "Created tunnel solwise-aws with id <ID>" and writes <ID>.json
# Route commands must name the tunnel by its ID and skip the PC's config.yml: that file names the OLD tunnel
# and silently wins over the name you type (found 2026-10-18: test.solwise.org went to the PC tunnel).
Set-Content "$env:USERPROFILE\.cloudflared\empty.yml" "# no tunnel here"
$route = @("--config", "$env:USERPROFILE\.cloudflared\empty.yml", "tunnel", "--origincert", "$env:USERPROFILE\.cloudflared\cert.pem", "route", "dns", "--overwrite-dns")
& $cf @route <ID> test.solwise.org      # a test address; solwise.org itself is NOT touched yet
scp -i $key "$env:USERPROFILE\.cloudflared\<ID>.json" "${server}:/tmp/credentials.json"
```
**Server:**
```bash
sudo mv /tmp/credentials.json /srv/solwise/cloudflared/credentials.json
sudo cp /opt/solwise/deploy/cloudflared/config.yml /srv/solwise/cloudflared/config.yml
sudo chown -R 65532:65532 /srv/solwise/cloudflared && sudo chmod 600 /srv/solwise/cloudflared/credentials.json
sudo nano /opt/solwise/deploy/.env       # set TUNNEL_ID=<ID>
```

## 6. Rehearsal with a copy of today's data (20 minutes; solwise.org stays on the PC)
**PC** (safe while the PC copy runs: the backup uses SQLite's own copy, which is consistent mid-use):
```powershell
$env:PYTHONPATH = "$env:USERPROFILE\solwise-deploy\src"
python -m gambit.backup create --out "$env:USERPROFILE\solwise-move"    # prints the archive's full path
scp -i $key "<that path>" "${server}:/tmp/"
```
**Server** (`<file>` = the archive's name):
```bash
sudo mv /tmp/solwise-backup-*.tar.gz /srv/solwise/data/incoming/ && sudo chown -R 10001:10001 /srv/solwise/data
cd /opt/solwise/deploy
sudo docker compose build
sudo docker compose run --rm app python -m gambit.backup restore /data/incoming/<file>
sudo docker compose up -d
sudo docker compose ps                   # after ~30 s both services "Up", the app "(healthy)"
curl -s http://127.0.0.1:5000/healthz    # ok
```
Then in your browser open **https://test.solwise.org**: sign in, open a saved report, check the dashboard and Help.
If something is wrong: `sudo docker compose logs --tail 100 app`. Nothing here affects solwise.org.

Test the nightly backup and install it:
```bash
sudo docker compose exec -T app python -m gambit.backup create --keep 14 && ls -l /srv/solwise/data/backups
sudo cp /opt/solwise/deploy/solwise-backup.cron /etc/cron.d/solwise-backup && sudo chmod 644 /etc/cron.d/solwise-backup
```

## 7. The switch (about 5 minutes, at a quiet hour)
Anything saved on the PC after its final backup would be lost, so the PC app stops first.
1. **Server:** stop the rehearsal and set its data aside:
   ```bash
   cd /opt/solwise/deploy && sudo docker compose stop app
   sudo mv /srv/solwise/data/Gambit /srv/solwise/data/Gambit-rehearsal
   ```
2. **PC:** close the **Solwise window** (the one `run_live.ps1` opened). Leave the tunnel window running for now.
   solwise.org now shows a Cloudflare error page.
3. **PC:** final copy, as in part 6: `python -m gambit.backup create --out "$env:USERPROFILE\solwise-move"`, then `scp` it to `/tmp/`.
4. **Server:** restore and start:
   ```bash
   sudo mv /tmp/solwise-backup-*.tar.gz /srv/solwise/data/incoming/ && sudo chown -R 10001:10001 /srv/solwise/data
   sudo docker compose run --rm app python -m gambit.backup restore /data/incoming/<new file>
   sudo docker compose up -d && sleep 30 && curl -s http://127.0.0.1:5000/healthz
   ```
5. **PC:** point solwise.org and www at the new tunnel (Cloudflare switches within seconds):
   ```powershell
   & $cf @route <ID> solwise.org          # <ID> = the solwise-aws tunnel id; each line must print that id
   & $cf @route <ID> www.solwise.org
   ```
6. Check **https://solwise.org/healthz** says `ok`, then sign in on solwise.org and open a report.
7. **PC:** stop the old tunnel (Ctrl+C in its window). Keep `%LOCALAPPDATA%\Gambit` on the PC untouched for at least two weeks as a fallback.

**Going back** (only in the first minutes, before anyone saves anything on the server):
`& $cf @route <old tunnel ID> solwise.org` (and www; the old ID is the `tunnel:` line in the PC's config.yml), then run `scripts\run_live.ps1` as before.

## 8. Day to day
- **Status:** `cd /opt/solwise/deploy && sudo docker compose ps` / logs: `sudo docker compose logs --tail 100 app`.
- **Deploy a new version:** part 4 with the new commit, then `cd /opt/solwise/deploy && sudo docker compose up -d --build`.
  The app restarts in about 10 seconds; uploads waiting on a check page are lost, so pick a quiet moment.
  (Part 4's `tar` overwrites the code but never touches `.env`, which is not in the repo.)
- **Backups:** nightly at 03:15 UTC in `/srv/solwise/data/backups` (newest 14), plus Lightsail's daily snapshot of the whole disk.
  Now and then keep a copy off AWS: **PC** `scp -i $key "${server}:/srv/solwise/data/backups/<file>" "$env:USERPROFILE\solwise-backups\"`
  (backups are readable only by the app's user: first `sudo cp` the file to `/tmp` and `sudo chown ubuntu` it, and delete that copy afterwards).
- **Verified encrypted export:** set a separate `SOLWISE_BACKUP_KEY` and point `SOLWISE_OFFSITE_DIR` at storage that is
  independently backed up or remotely mounted. Run `sudo sh /opt/solwise/deploy/export-backup.sh`; it verifies the source,
  writes an authenticated encrypted copy, then decrypts and restore-checks that copy. Do not schedule it while the
  compose default `/srv/solwise/offsite` is in use: that folder is on the same server and is not an off-site backup.
- **Off-site copy to S3 (2026-11-28):** `/srv/solwise/offsite` is only the staging folder; `export-offsite.sh` runs
  the export above, then uploads the encrypted file to a private S3 bucket in us-west-2 and keeps the newest 3 locally.
  Once: in the AWS console make the bucket (Block all public access on, versioning on, a lifecycle rule expiring
  objects after 90 days) and an IAM user with only `s3:PutObject` on `arn:aws:s3:::<bucket>/*` and an access key;
  `sudo bash /opt/solwise/deploy/set-backup-export.sh` (asks for both, makes `SOLWISE_BACKUP_KEY` and shows it once:
  save it in a password manager, the copies cannot be opened without it); `sudo sh /opt/solwise/deploy/export-offsite.sh`;
  then `sudo install -o root -g root -m 644 /opt/solwise/deploy/solwise-export.cron /etc/cron.d/solwise-export`.
  The key cannot delete or read objects, so a broken-into server cannot erase the copies. Restore: download the
  `.enc` file in the console, `python -m gambit.backup decrypt <file> --out <archive>` with `SOLWISE_BACKUP_KEY` set,
  then restore as below.
- **Restore a backup:** `sudo docker compose stop app`, move `/srv/solwise/data/Gambit` aside, copy the archive into
  `/srv/solwise/data/incoming/`, run the `restore` line from part 6, `sudo docker compose up -d`.
- **Error emails:** `GAMBIT_ERROR_ALERTS_AGENCY=1` in `.env` emails agency 1's owners when a page errors (at most once an
  hour; page name and error kind only). It sends once messaging is live; before that it only writes a log line.
- **Watch it (optional):** a free uptime checker (for example UptimeRobot) on `https://solwise.org/healthz` emails you if it stops answering.
- **Bigger plan:** Lightsail -> the instance -> **Snapshots** -> create one -> **Create new instance** from it on the 2 GB plan.

## Beta access code and the Supabase waitlist (2026-10-20)
New accounts must enter one shared code at their first sign-in; without it they join the waitlist and see nothing private.
Accounts made before the release keep signing in as before (the gate's start is fixed the first time it runs, in `access.db`).

1. **Supabase table (once).** Supabase dashboard -> *SQL Editor* -> *New query*: paste `deploy/supabase_waitlist.sql`, **Run**.
   Read the list any time in *Table Editor -> waitlist* (`source` says landing page, sign-up, or local copy).
2. **The code.** In the server's `.env`: `GAMBIT_ACCESS_CODE=solwise_beta` (any text; case and spaces are ignored). Then
   `cd /opt/solwise/deploy && sudo docker compose up -d`. To retire a leaked code, change it and run that line again;
   accounts already let in stay in. Empty means nobody new gets in.
3. **Copy the old list (once).** The landing page's earlier sign-ups are in the server's `waitlist.db`:
   `sudo docker compose exec app python -m gambit.waitlist_sync`. It prints how many were sent; safe to repeat.
   The app always keeps its own copy too, and logs "The Supabase waitlist could not be reached" if a send fails; run the same line afterwards.

## Connected calendars: Google Calendar and Calendly (optional, 2026-10-20)
Off until all of its settings exist. Each provider needs an OAuth app you own; owners then press **Connect** in Workspace > Calendar > Connected calendars.

1. **Token key (once).** On the PC: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Put it in the server's `.env` as `GAMBIT_INTEGRATIONS_KEY=`. Keep a copy somewhere safe: without it, saved connections cannot be opened (owners would reconnect). Never commit it.
2. **Google Cloud** (console.cloud.google.com): create a project; *APIs & Services > Library*: enable **Google Calendar API**. *OAuth consent screen*: External; app name Solwise; support email; scopes `openid`, `email`, `https://www.googleapis.com/auth/calendar.events`; while in *Testing*, add each tester's Google account under *Test users* (up to 100). *Credentials > Create credentials > OAuth client ID*: type **Web application**; Authorized redirect URI **`https://solwise.org/work/connections/google/callback`** (add `http://127.0.0.1:5004/work/connections/google/callback` for local tests). Put the client ID and secret in `.env` as `GOOGLE_OAUTH_CLIENT_ID=` and `GOOGLE_OAUTH_CLIENT_SECRET=`. For more than 100 users or no "unverified app" warning, Google must verify the app (calendar.events is a sensitive scope).
3. **Calendly** (developer.calendly.com): sign in, *Create new app*; kind **Web**; environment Production (Sandbox for tests); redirect URI **`https://solwise.org/work/connections/calendly/callback`**. Put the client ID and secret in `.env` as `CALENDLY_OAUTH_CLIENT_ID=` and `CALENDLY_OAUTH_CLIENT_SECRET=`.
4. `GAMBIT_PUBLIC_URL=https://solwise.org` must be set (it already is) so the redirect URIs match exactly. Then `cd /opt/solwise/deploy && sudo docker compose up -d` and check `/work/connections`.

## Agency area (2026-11-22)
After a release that includes the Agency area, create the agency once on the server, using the email you sign in with:

    sudo docker compose exec app python -m gambit.crm.admin new-agency --name "Your agency" --owner-email you@example.com
    sudo docker compose exec app python -m gambit.crm.admin list

Sign in on solwise.org with that (confirmed) email and "Clients" appears in the sidebar. `crm.db` sits in `/srv/solwise/data` with the other databases and is in the nightly backup. Add staff with `add-member --role staff`, limit them with `limit-member`.

## Email and phone service (messaging, 2026-11-22)
Messaging is off until `GAMBIT_MESSAGING_MODE=live` is in `/opt/solwise/deploy/.env`. Do these once, outside Solwise, before turning it on. Everything Amazon is in US West (Oregon), `us-west-2`.

**Done on solwise.org (2026-11-23):** everything Amazon below (account 537101772064; bucket `solwise-inbound-mail`; IAM user `solwise-app` without keys yet; SES production access approved). SNS subscriptions are added at go-live. Google OAuth: project `solwise-515619`, client "Solwise web" (Internal), set with `sudo bash /opt/solwise/deploy/set-google.sh` (hidden prompt).

**Twilio (about 30 minutes, plus Twilio's review)**
1. Upgrade the Twilio account (add a card). Solwise makes one sub-account per client by itself.
2. Trust Hub: complete the **primary customer profile** for the agency as an ISV (Twilio reviews it; texting registrations for clients cannot start before it is approved).
3. Note the main Account SID and Auth Token (Console, Account info).

**Amazon SES, S3 and SNS (about 1 hour, plus Amazon's review)**
1. SES: request **production access** (leave the sandbox) in `us-west-2`.
2. SES: verify the agency's own sending domain (for example `solwise.org`): add the DKIM records SES shows. Alert emails to owners come from an address on it.
3. Reply domain (for example `reply.solwise.org`): add an MX record `10 inbound-smtp.us-west-2.amazonaws.com` and verify it in SES.
4. S3: create a private bucket (for example `solwise-inbound-mail`), Block Public Access on, with a lifecycle rule that deletes objects after 30 days. Allow SES to write to it (the console offers the bucket policy when you pick the bucket in the receipt rule).
5. SNS: create two standard topics named exactly **`solwise-inbound`** and **`solwise-events`** (Solwise refuses other names). Add an HTTPS subscription to each: `https://solwise.org/hooks/ses/inbound` and `https://solwise.org/hooks/ses/events`. Set the subscriptions' delivery retry policy to about an hour (for example 20 retries, up to 300 seconds apart). Solwise confirms the subscriptions itself once it is live.
6. SES receipt rule set (make it active): one rule for the reply domain with one action, **Deliver to S3 bucket**, choosing the bucket and, in the same action, the SNS topic `solwise-inbound`. (A separate "Publish to SNS" action sends a different message that Solwise ignores.) Emails also wait in the bucket, so Solwise reads any it missed every 15 minutes.
7. SES configuration set named exactly **`solwise`** with an SNS event destination for **Bounce** and **Complaint** events to `solwise-events`. Every email Solwise sends uses it.
8. Note the 12 digit AWS account id (top right of the console): Solwise accepts SNS messages only from topics in that account.
9. IAM: create a user for Solwise with access keys and only this policy (replace the bucket name):

        {"Version": "2012-10-17", "Statement": [
          {"Effect": "Allow", "Action": ["ses:SendRawEmail", "ses:SendEmail", "ses:CreateEmailIdentity", "ses:GetEmailIdentity",
            "ses:PutEmailIdentityMailFromAttributes"], "Resource": "*"},
          {"Effect": "Allow", "Action": ["s3:GetObject", "s3:DeleteObject"], "Resource": "arn:aws:s3:::solwise-inbound-mail/*"},
          {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": "arn:aws:s3:::solwise-inbound-mail"}]}

**Solwise settings**
1. In `/opt/solwise/deploy/.env` (if not already there): `GAMBIT_INTEGRATIONS_KEY` (seals the secrets), `GAMBIT_SES_REPLY_DOMAIN=reply.solwise.org`. `GAMBIT_PUBLIC_URL=https://solwise.org` is set in `compose.yml`. Restart. (Done on solwise.org 2026-11-23.)
2. Store the agency's keys (sealed in `crm.db`; the token and secret are read from variables so they never appear in the shell history):

        export TW_TOKEN='...'; export AWS_SECRET='...'
        sudo -E docker compose exec -e TW_TOKEN -e AWS_SECRET app python -m gambit.crm.admin set-messaging --agency 1 \
          --twilio-sid AC... --twilio-token env:TW_TOKEN --aws-key AKIA... --aws-secret env:AWS_SECRET --aws-account 123456789012 \
          --bucket solwise-inbound-mail --sender-domain solwise.org --sender-email alerts@solwise.org
        sudo docker compose exec app python -m gambit.crm.admin show-messaging --agency 1

   Email only (Twilio still a trial): `sudo bash /opt/solwise/deploy/set-email.sh` (copy of `deploy/set-email.sh`) asks
   for the solwise-app access key with a hidden prompt and runs the command above without the Twilio flags.
3. Add `GAMBIT_MESSAGING_MODE=live` to `/opt/solwise/deploy/.env` and restart. Startup stops with a clear message if a setting is missing.
4. Point a free uptime monitor (for example UptimeRobot) at `https://solwise.org/healthz`. It answers "unavailable" when the messaging worker has stopped. The details are on **Clients, Health** in Solwise.

**First live check (one real client):** Clients, the client, Messaging: buy a number, set where calls go, turn on forwarding at a test phone and press Test forwarding; send the texting registration and wait for approval; set up the email domain and add its DNS records. Then call and let it ring out (the call log shows it and the caller gets the text-back), reply to that text, send an email and answer it, text STOP, and check Usage.

## Booking, automations, AI call data, invoices and the phone app (2026-11-23)
All of these run inside Solwise once the Agency area is on. What to set up outside Solwise:

**Google Calendar for bookable people (optional).** In the Google Cloud console, on the same OAuth client used for connected calendars, add the redirect URI `https://solwise.org/connect/google/callback`. Without Google settings, people get an email per booking instead.

**Retell (AI receptionist call data).** In Retell, set the webhook URL to `https://solwise.org/hooks/retell`. Then store the Retell API key (it signs the webhooks):

    export RETELL_KEY='...'
    sudo -E docker compose exec -e RETELL_KEY app python -m gambit.crm.admin set-retell --agency 1 --key env:RETELL_KEY

**Stripe (invoices and retainers, the agency's own account).** In your Stripe dashboard (Developers, Webhooks) add an endpoint `https://solwise.org/hooks/stripe/1` (1 is your agency number from `admin list`) with the events `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed`, `invoice.paid` and `customer.subscription.deleted`. Then store the keys (and an optional markup on rebilled usage):

    export SK='sk_live_...'; export WH='whsec_...'
    sudo -E docker compose exec -e SK -e WH app python -m gambit.crm.admin set-stripe --agency 1 --key env:SK --webhook-secret env:WH --markup 20

**The phone app.** Nothing to set up. On a client's page in Solwise, "Give the business the phone app" with the owner's email; they sign in at `https://solwise.org/app` on their phone and use "Add to Home Screen".

**First live checks:** book a time on a client's booking page and see it on the Calendar and the person's Google Calendar; send a form with the text box ticked; chat from the website; let a call reach Retell and see its summary in the inbox; send a $1 invoice and pay it with a real card, then refund it in Stripe.

## Outreach on Claude (2026-11-23)
Outreach's AI (finding businesses, fit check with background, phone and address lookup, writing) runs on Claude when
its settings are set. **Server:** `sudo bash /opt/solwise/deploy/set-claude.sh` asks for the Claude API key (hidden),
adds Sonnet 5.5 with its prices (2.00 / 10.00 USD per million tokens, web search 10.00 per 1000) and a 3.00 USD cap per
run, then `cd /opt/solwise/deploy && sudo docker compose up -d`. When OpenAI is also set, `GAMBIT_OUTREACH_AI` picks one.
Every phone and address on a lead comes from the business's own site, its map listing, or a cited listing (Google, Yelp,
BBB, chamber, state registry) that names the business; otherwise the card says where it was looked for.
