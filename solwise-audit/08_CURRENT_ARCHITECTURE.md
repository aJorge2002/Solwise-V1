# 08 — Current architecture (VERIFIED from code, deploy files and host checks)

```mermaid
flowchart TB
  subgraph Internet
    B[Browsers: agencies, clients, visitors]
    WH[Webhooks: Stripe, Twilio, SNS/SES, Retell]
  end
  CF[Cloudflare DNS + Tunnel<br/>free plan]
  B --> CF
  WH --> CF
  subgraph LS[AWS Lightsail 2 GB, us-west-2, $12/mo]
    subgraph DC[Docker Compose]
      T[cloudflared container]
      subgraph APP[app container: Python 3.13, Flask 3.1, Waitress 1 proc x 8 threads]
        WEB[Web routes + Jinja pages]
        WK[Messaging worker thread<br/>tick 5 s, lease 60 s, watchdog]
        RT[Outreach run threads]
        LED[AI cost ledger<br/>per-user/app $ caps]
      end
    end
    DB[(19 SQLite files /data/Gambit<br/>8.6 MB)]
    PL[(OSM places.sqlite<br/>weekly Geofabrik build)]
    CRON[Host cron: 03:15 backup + ops_check,<br/>03:45 encrypted S3 export, Sun places build]
  end
  CF --> T --> WEB
  WEB --> DB
  WK --> DB
  RT --> DB
  RT --> PL
  CRON --> DB
  CRON --> S3[(S3 solwise-offsite-backups<br/>90-day lifecycle)]
  WEB --> SUP[Supabase Auth]
  WEB --> STR[Stripe]
  LED -.reserve/settle.-> DB
  RT -->|Sonnet 5.5 + web search| ANT[Anthropic API]
  WK -->|agents, AI replies| ANT
  WEB -->|financial AI, Sol, uploads| GROQ[Groq gpt-oss-20b/120b]
  RT -.idle alternative.-> OAI[OpenAI Responses]
  RT --> GP[Google Places Text Search]
  RT --> OSM[Overpass / Nominatim]
  RT --> SITES[Lead websites, safe_fetch]
  WK -->|agency keys| TW[Twilio]
  WK -->|agency keys| SES[AWS SES/SNS of agency]
```

Key properties:

| Property | State | Label |
|---|---|---|
| Single point of failure | One instance, one process; Lightsail daily snapshots + nightly backups; no standby | V |
| Scaling model | Vertical only; SQLite + in-process threads prevent multiple app replicas without redesign | V |
| AI routing | Hard-wired per feature: Claude for outreach/agents/replies, Groq for analytics; no gateway | V |
| Cost control | Central ledger with worst-case reservation (BEGIN IMMEDIATE), live caps $3/user/day, $10/app/day, $50/app/month; run cap $3 | V |
| Observability | Logs to container stdout; `/healthz`; email alerts; no metrics/uptime probe | V |
| Secrets | `.env` on host; agency keys sealed with `GAMBIT_INTEGRATIONS_KEY` (Fernet) | V |
| CI/CD | None; manual deploy with backup first | V |
