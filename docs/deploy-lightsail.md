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
- **Restore a backup:** `sudo docker compose stop app`, move `/srv/solwise/data/Gambit` aside, copy the archive into
  `/srv/solwise/data/incoming/`, run the `restore` line from part 6, `sudo docker compose up -d`.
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
