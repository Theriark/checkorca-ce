<p align="center">
  <img src="frontend/public/brand/logo-mark-512x512.png" width="200" alt="Checkorca logo">
</p>

<h1 align="center">Checkorca-CE</h1>

<p align="center">
  <strong>Every backup reports, or you hear about it before the client does.</strong><br>
  Community Edition · free & open source · self-hosted
</p>

<p align="center">
  <img src="https://img.shields.io/badge/first%20release-27.0.0%20in%20preparation-E5383B" alt="First release 27.0.0 in preparation">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.14-blue" alt="Python 3.14"></a>
  <img src="https://img.shields.io/badge/PostgreSQL-16-336791?logo=postgresql&logoColor=white" alt="PostgreSQL 16">
  <img src="https://img.shields.io/badge/docker-compose-2496ED?logo=docker&logoColor=white" alt="Docker Compose">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT licence">
</p>

**Self-hosted backup and job-status monitor for small MSPs: catches failed and silent backup jobs.**

Checkorca-CE is the free, open-source, self-hosted Community Edition of Checkorca. It
collects backup and scheduled-job results from alert e-mails, webhooks and HTTP pings,
knows which jobs should report and when, and shows every morning which clients are
verified, failed or silent. Its key job is to catch the backup that never reported.

**Alert mail · Webhook · Ping → Parse → Match to a job → Expected schedule → Morning check → Alert**

**MIT licence · Docker Compose · PostgreSQL 16 · No outside account, no licence key**

[Quick Start](#-quick-start) · [Preview](#-preview) · [Ways in](#-ways-in) · [Parser packs](#-parser-packs) · [Documentation](#-documentation)

---

# 🚀 Quick Start

The tested way to run Checkorca-CE is the Compose stack of this repository: PostgreSQL 16,
the web container (web app and API) and the worker (evaluator, SMTP listener, IMAP poller,
notifications). You need Docker with the Compose plugin and free ports 8080 and 2525.

## 1. Get the code and write `.env`

Until the first release (27.0.0) is published, the application lives on the `development`
branch:

```bash
git clone --branch development https://github.com/Theriark/checkorca-ce.git
cd checkorca-ce
```

Create `.env` next to `docker-compose.yml` with four values of your own:

```bash
cat > .env <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 24)
SECRET_KEY=$(openssl rand -hex 32)
FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
BASE_URL=http://localhost:8080
EOF
chmod 600 .env
```

- `POSTGRES_PASSWORD` becomes part of the database URL, so keep it URL-safe (hex is).
- `SECRET_KEY` protects sessions and API tokens; `FERNET_KEY` encrypts the stored
  credentials (IMAP passwords, channel secrets). Keep both in your password manager: a
  backup cannot be used without them.

## 2. Start it

```bash
docker compose up -d --build --wait
curl http://localhost:8080/readyz
```

`--wait` returns when the database, the web container and the worker are healthy. The web
container applies the database migrations before it opens port 8080. `/readyz` answers 200
once the worker has ticked (up to a minute).

| Service | Address | What it does |
| --- | --- | --- |
| Web app and API | `http://localhost:8080` | the interface, the REST API, ping URLs and webhook ingest |
| SMTP listener | port `2525` | receives alert mail for SMTP inboxes |
| PostgreSQL 16 | inside the Compose network | all of Checkorca's state |

## 3. Create the first admin

Open `http://localhost:8080`. With no user yet, the app shows the first-run page: enter your
e-mail address and a password of 12 to 128 characters. You are signed in as the admin. The
session cookie is `Secure`, so sign-in works on `localhost` or over HTTPS; for another
machine, put the app behind a TLS proxy first.

## 4. Send a first result

Create a client and a job (for example daily at 22:00). The job page shows its ping URL.
Call it when the job ends:

```bash
curl -fsS http://localhost:8080/api/v1/ping/<the job's ping token>
curl -fsS http://localhost:8080/api/v1/ping/<the job's ping token>/fail   # a failed run
```

Or create an SMTP inbox under **Inboxes** and send it a backup alert, or upload a saved
`.eml` file under **Inboxes → Messages**. A result whose job Checkorca does not know waits
under **Unmatched**, where you bind it to a job or create the job from it.

The complete walk-through is [docs/quick-start.md](docs/quick-start.md).

## Stop, start, remove

```bash
docker compose stop          # stop, keep the data
docker compose up -d --wait  # start again
docker compose down          # remove the containers, keep the database volume
docker compose down -v       # remove everything, the database included
```

---

# 🚀 Project Status

| | |
| --- | --- |
| First release | **27.0.0**, in preparation (release candidates are tagged `27.0.0-rc.N`) |
| Edition | Community Edition, MIT licence |
| Branch | `development` holds the application; `main` receives the first release |
| Image | built from this repository (`docker compose up --build`); one image runs the web and worker roles |
| Runtime | Python 3.14, FastAPI, SQLAlchemy 2 with asyncpg, Alembic, PostgreSQL 16 |
| Web app | React, TypeScript and Vite |
| Extension API | level 1, frozen ([docs/extension-api.md](docs/extension-api.md)) |

What is in the first release is listed in [CHANGELOG.md](CHANGELOG.md).

---

# 📸 Preview

The pictures below come from the running Development environment of Checkorca-CE, with its
demo clients and jobs.

## Morning check

The first page of the day: verified, failed, silent, unmatched and paused counts against
yesterday, the coverage of the last 24 hours, and the Night Ribbon with every expected run
from 18:00 to 12:00. A filled ring reported; a hollow ring stayed silent.

![Checkorca-CE Morning check, dark theme](docs/images/morning-check-1440-dark.png)

## Light theme

The same page in the light theme. The theme follows the system or the switch in the top bar.

![Checkorca-CE Morning check, light theme](docs/images/morning-check-1440-light.png)

## A client

One client with its jobs, their worst state, the Night Ribbon and the history. Jobs, history
and the client itself export as CSV.

![Checkorca-CE client page with a failed job](docs/images/client-detail-1440.png)

## Jobs

Every job with its kind, its expected schedule and time zone, its state and the last
success. Filters, saved views and CSV import and export.

![Checkorca-CE jobs list](docs/images/jobs-1440.png)

## Parser packs

The built-in packs that read vendor alert mail. Each can be switched off, tested on the
test bench or replaced by a pack of your own.

![Checkorca-CE parser packs](docs/images/parsers-1440.png)

## Notifications

Channels by e-mail, Slack, Microsoft Teams and webhook, the rules that decide what each one
hears, and the history of every message.

![Checkorca-CE notification channels](docs/images/notifications-1440.png)

## On a phone

| Morning check | Jobs |
| --- | --- |
| <img src="docs/images/morning-check-390.png" width="260" alt="Checkorca-CE Morning check on a phone"> | <img src="docs/images/jobs-390.png" width="260" alt="Checkorca-CE jobs on a phone"> |

---

# What is Checkorca?

An MSP runs backups and scheduled jobs for many clients, in many tools. Each tool sends its
own alert mail, in its own words, at its own time. A failure is easy to miss among the
successes, and a backup that never ran sends nothing at all.

Checkorca-CE gives every job an expected schedule. Results come in by mail, webhook or ping;
parser packs read the vendor's words; the evaluator compares what arrived with what should
have arrived. Every morning the technician sees one page per day: what is verified, what
failed, and what stayed silent.

---

# 🐋 Why the name?

**Check** is what the first hour of an MSP's day is: the morning check of last night's
backups. The **orca** is the black-and-white animal in the logo, because a result is
black and white too: a job reported, or it did not.

---

# Why Checkorca?

| The problem | What Checkorca-CE does |
| --- | --- |
| A backup that never ran sends no mail | every job has an expected schedule; a run that does not report turns **missed** |
| Every tool writes its alerts differently | parser packs read each vendor's mail into one result: success, warning or failure |
| Alert mail is buried in a shared mailbox | inboxes per source, sender rules, and one Morning check page |
| A mail no pack understands gets lost | it waits under **Unmatched** until someone binds it to a job |
| Alert fatigue | one alert when a job reaches its failure threshold, one recovery when it is fine again |
| Proving the backups to a client | per-client history and CSV exports |

---

# ✨ Features

## Results in

- HTTP ping URLs per job: success, start and fail.
- A results API for scripts and RMM tools, with ingest-scope API tokens.
- Its own SMTP listener, IMAP polling of an existing mailbox, a webhook ingest URL for raw
  mail, and `.eml` upload.
- Per-inbox sender rules, an optional DKIM requirement, and size and rate limits.

## Schedules and states

- Expected schedules: daily times, cron or interval, in the job's time zone, with grace and
  a maximum runtime. Daylight saving changes are handled.
- One state per job: ok, warning, failing, missed, unknown, paused, maintenance.
- A failure threshold per job, so one bad night does not page anyone.
- The history of every expected run, and pause or archive per job.

## Parser packs

- Declarative packs for Veeam, Synology, Acronis, N-able Cove and MSP360, and a generic
  keyword pack for everything else.
- A test bench, a pack editor, and import and export of your own packs.
- Vendor packs start **unverified**: written from public documentation. A mail a pack
  cannot read goes to the generic pack or to Unmatched, never to a wrong success.

## Morning check and reports

- The Morning check dashboard with trends, coverage and the Night Ribbon.
- Per-vendor and per-client breakdowns, CSV exports of a day and of 30 days.
- A daily e-mail digest, with a preview in the app.

## Notifications

- Channels by e-mail (your SMTP relay), Slack, Microsoft Teams and generic webhook.
- Rules per client or job, retries, and an optional 24-hour reminder.
- A documented webhook payload ([docs/webhook-payload.schema.json](docs/webhook-payload.schema.json)).

## Operations

- Users with the admin and technician roles, API tokens with read or ingest scope, and an
  audit trail.
- Retention settings for raw mail, results and audit events.
- Prometheus `/metrics` behind a token, an optional outbound dead-man heartbeat, and
  `/healthz` and `/readyz`.
- Backup and restore scripts, and an upgrade path tested in CI.

## Security

- Stored credentials encrypted with `FERNET_KEY`, never returned by the API.
- Outbound requests (webhooks, heartbeat, IMAP hosts) checked against private and internal
  addresses.
- Hardened containers: non-root user, read-only root file system, no Linux capabilities,
  no-new-privileges.
- The project's own security review, with a test for every checklist item
  ([docs/security-review.md](docs/security-review.md)).

---

# 📨 Ways in

| Way | Inbox kind | Fits when |
| --- | --- | --- |
| Ping URL | none, per job | a script or scheduler can call a URL when the job ends |
| Results API `POST /api/v1/results` | none | a script or RMM tool can send JSON with an API token |
| MX on a subdomain | SMTP | you can publish an MX record and open port 25 to the server |
| A mail rule plus IMAP | IMAP | alerts already arrive in a mailbox you can read with IMAP |
| A forwarder through the ingest URL | webhook | another system can make an HTTPS request with the raw mail |
| `.eml` upload | any | testing a pack, or a one-off mail |

How to set each one up: [docs/receiving-mail.md](docs/receiving-mail.md). The routes and their
limits: [docs/ingest.md](docs/ingest.md).

---

# 🧩 Parser packs

| Pack | Reads mail from | Status |
| --- | --- | --- |
| `veeam-br` | Veeam Backup & Replication | unverified |
| `synology-abb` | Synology Active Backup for Business | unverified |
| `synology-hyperbackup` | Synology Hyper Backup | unverified |
| `acronis-cp-legacy` | Acronis Cyber Protect (on-premises) | unverified |
| `acronis-cp-cloud` | Acronis Cyber Protect Cloud | unverified |
| `nable-cove` | N-able Cove Data Protection | unverified |
| `msp360` | MSP360 Backup | unverified |
| `generic-keywords` | any backup or job alert no other pack claims | unverified |

**Unverified** means the pack was written from the vendor's public documentation and tested
against fixtures written from that documentation; no real mail of that vendor has been
checked yet. How a pack becomes verified, and how to send a sample:
[docs/parser-packs.md](docs/parser-packs.md). Writing a pack for a new tool:
[docs/pack-authoring.md](docs/pack-authoring.md).

Checkorca-CE is an independent open-source project. It is not affiliated with, endorsed by
or sponsored by any backup or software vendor whose products it can read alerts from; their
names are trademarks of their owners and are used only to describe compatibility.

---

# 🧩 Core Concepts

## Client

A customer of the MSP. Clients hold jobs and have aliases, so a result that names the client
differently still finds it.

## Job

One backup or scheduled task of a client, with a kind (backup, script and others), an
expected schedule and a failure threshold.

## Schedule

When a job should report: daily times, cron or an interval, in the job's time zone, plus a
grace period and a maximum runtime ([docs/schedules.md](docs/schedules.md)).

## Occurrence

One expected run. It closes as verified, warning, failed, missed or maintenance.

## Job state

Derived from the newest closed occurrence: ok, warning, failing, missed, unknown, paused or
maintenance ([docs/evaluator.md](docs/evaluator.md)).

## Flip

A change of job state. Flips are the single source of alerts: one when the threshold is
reached, one recovery when the job is fine again.

## Inbox

Where mail comes in: an SMTP address, an IMAP mailbox or a webhook URL, each with its own
sender rules.

## Unmatched

Results that no job claims yet. Bind one to a job, or create the job from it.

---

# 🏗️ Architecture

```text
          Backup tools, scripts, RMM
   alert mail │   webhook, results API, ping URL
              │              │
              ▼              ▼
┌───────────────────┐  ┌──────────────────────────────┐
│ worker            │  │ web (port 8080)              │
│ SMTP listener 2525│  │ web app (React) · REST API   │
│ IMAP poller       │  │ ingest routes · ping URLs    │
│ parser packs      │  └──────────────┬───────────────┘
│ evaluator         │                 │
│ notifications     │                 │
└─────────┬─────────┘                 │
          │      ┌─────────────────┐  │
          └─────►│  PostgreSQL 16  │◄─┘
                 │   all state     │
                 └─────────────────┘

  worker ──► e-mail relay · Slack · Microsoft Teams · webhook · dead-man heartbeat
```

One image runs every role: `python -m app all|web|worker|migrate|seed`. The Compose stack runs
web and worker as two containers; a single container with `ROLE=all` runs both.

---

# ⚡ Design Principles

## Silence is a result

A job that should have reported and did not is the most important thing on the page. Every
expected run must report; a forged or mistaken success can hide one failure, never a job
that stopped reporting.

## Never a wrong success

A mail a pack cannot read goes to the generic pack or to Unmatched. Packs that were not
checked against real mail say so.

## One alert per change

Alerts come from state changes, not from every result, so a failing job pages once and a
recovery closes it.

## Secrets stay secret

Stored credentials are encrypted and never returned; tokens and URLs with secrets never
appear in a log line.

---

# ⚙️ Configuration

| Setting | Required | Default | What it does |
| --- | --- | --- | --- |
| `POSTGRES_PASSWORD` | yes | | the database password, part of the database URL (Compose) |
| `SECRET_KEY` | yes | | protects sessions and API tokens; at least 32 characters |
| `FERNET_KEY` | yes | | encrypts stored credentials; rotate with `python -m app rotate-fernet` |
| `BASE_URL` | yes | `http://localhost:8080` | the address users open; its host names SMTP inbox addresses |
| `MAIL_DOMAIN` | no | | the domain of SMTP inbox addresses, when it differs from `BASE_URL` |
| `SMTP_TLS_CERT_FILE`, `SMTP_TLS_KEY_FILE` | no | | STARTTLS on the SMTP listener with a mounted certificate and key |
| `METRICS_TOKEN` | no | | the bearer token `/metrics` answers; empty refuses every scrape |
| `EXTERNAL_HEARTBEAT_URL` | no | | a dead-man URL the worker calls every minute; empty keeps it off |
| `ALLOW_PRIVATE_TARGETS` | no | `false` | lets notification targets use private addresses |
| `OUTBOUND_ALLOWED_HOSTS` | no | | host names allowed despite the private-address check |
| `LOG_LEVEL` | no | `info` | log level |

---

# 🛡️ Production Deployment

- Put the web app behind a TLS proxy: the session cookie is `Secure`.
- Pick how alert mail arrives ([docs/receiving-mail.md](docs/receiving-mail.md)). For the
  strongest setup, receive through a mail system that checks SPF, DKIM and DMARC, turn on the
  DKIM requirement and list the senders.
- Treat inbox addresses and ping URLs like passwords; replace an inbox whose address leaked.
- Keep `SECRET_KEY`, `FERNET_KEY` and every old `FERNET_KEY` in a password manager.
- Back up daily (below), and read [docs/security.md](docs/security.md) and
  [docs/data-protection.md](docs/data-protection.md).

---

# 💾 Backup and Restore

```bash
bash scripts/backup.sh                       # writes checkorca-backup-<UTC time>.dump
bash scripts/restore.sh checkorca-backup-20261124-013000.dump
```

The dump holds the whole database. The `.env` secrets are not in it and must be kept apart:
without the same `SECRET_KEY` and `FERNET_KEY` a restored install cannot read its sessions,
tokens and stored credentials. The restore replaces the database in one transaction and
rolls back on any error. Details: [docs/backup-restore.md](docs/backup-restore.md).

## Upgrades

An upgrade is supported from exactly one release back. Back up, pull or rebuild the new
image, and start it: the web container migrates on start. The rollback is the dump and the
previous image ([docs/upgrade.md](docs/upgrade.md)).

---

# 🚢 Releases

Feature branches merge into `development` through pull requests with CI. A release candidate
(`v27.x.y-rc.N`) is promoted to Stage as the same tested image. The release never rebuilds:
it tags exactly what Stage runs as `v27.x.y` in GitHub Container Registry and publishes the
GitHub Release with its notes. How CI, the Stage promotion and the release work:
[docs/ci-cd.md](docs/ci-cd.md).

---

# ⚠️ Known Limits

- One organisation per install.
- No single sign-on, and no OAuth sign-in for IMAP: Microsoft 365 mailboxes need forwarding
  ([docs/receiving-mail.md](docs/receiving-mail.md)).
- Vendor packs start unverified; no Datto pack and no Veeam Backup for Microsoft 365 pack.
- A forged alert mail can look genuine; see the spoofing section of
  [docs/security.md](docs/security.md).

---

# 📚 Documentation

| Page | What it covers |
| --- | --- |
| [Quick start](docs/quick-start.md) | from an empty folder to the first result |
| [Receiving mail](docs/receiving-mail.md) | MX, IMAP, forwarder and upload |
| [Ingest](docs/ingest.md) | data model, worker, routes and limits |
| [Schedules](docs/schedules.md) | daily, cron and interval schedules |
| [Evaluator](docs/evaluator.md) | occurrences, job states and flips |
| [Dashboard](docs/dashboard.md) | Morning check, exports and the digest |
| [Notifications](docs/notifications.md) | channels, rules, digest and reminders |
| [Webhook payload schema](docs/webhook-payload.schema.json) | the JSON a webhook channel sends |
| [Parsers](docs/parsers.md) | the pack format, the loader and the parser engine |
| [Parser packs](docs/parser-packs.md) | the built-in packs and their status |
| [Pack authoring](docs/pack-authoring.md) | writing a pack for a new tool |
| [Sign-in and tokens](docs/auth.md) | sessions, API tokens and access |
| [Extension API](docs/extension-api.md) | level 1 seams, events and plugins |
| [OpenAPI](docs/openapi.json) | the REST API description |
| [Security](docs/security.md) | threat model and container hardening |
| [Security review](docs/security-review.md) | the project's own review and its findings |
| [Data protection](docs/data-protection.md) | personal data and retention |
| [Backup and restore](docs/backup-restore.md) | backup and restore scripts |
| [Upgrade](docs/upgrade.md) | the one-release-back rule |
| [CI/CD](docs/ci-cd.md) | CI, Stage promotion and release |
| [Licences](docs/licences.md) | dependency licences |
| [Design direction](docs/design-direction.md) | the look of the web app |
| [Spikes](docs/spikes.md) | the backend spikes of the first phase |
| [Changelog](CHANGELOG.md) | what changed in each release |

---

# 🤝 Contributing

`development` is the integration branch. Work happens on feature branches with pull requests
into it, and every commit is signed off (DCO 1.1). See [CONTRIBUTING.md](CONTRIBUTING.md) and
the [code of conduct](CODE_OF_CONDUCT.md).

Report vulnerabilities privately: see [SECURITY.md](SECURITY.md).

---

# 📄 License

MIT, see [LICENSE](LICENSE) and [NOTICE](NOTICE).

<p align="center">Powered by <strong>Theriark</strong></p>
