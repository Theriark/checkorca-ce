# Changelog

All notable changes to Checkorca-CE are listed here. Versions follow `MAJOR.MINOR.PATCH`; the first release is 27.0.0, and release candidates are tagged `27.0.0-rc.N`.

## Unreleased (27.0.0)

The first release of the Community Edition. Not yet released: everything below is in development and may change before 27.0.0.

### Added

- Results in by HTTP ping, webhook ingest, the built-in SMTP listener, IMAP polling and `.eml` upload, with per-inbox sender rules and size and rate limits ([docs/receiving-mail.md](docs/receiving-mail.md)).
- Clients and jobs with expected schedules (daily times, cron or interval, time zone, grace, maximum runtime), so a job that never reports is caught as missed.
- Declarative parser packs: a generic keyword pack and vendor packs written from public documentation (unverified until a real sample confirms them), custom packs, a test bench and import and export ([docs/parser-packs.md](docs/parser-packs.md), [docs/pack-authoring.md](docs/pack-authoring.md)). A pack skipped for a mail is kept on the message.
- Unmatched results: bind them to a job or create the job from them.
- The evaluator: one state per job (ok, warning, failing, missed, unknown, paused) and the history of every expected run.
- The Morning check dashboard, the run ribbon, trends, per-vendor and per-client breakdowns, CSV exports and the daily digest.
- Notifications by e-mail, Slack, Microsoft Teams and generic webhook, with rules per client or job, retries and an optional 24-hour reminder.
- Retention purge with settings for raw mails, results and audit events ([docs/data-protection.md](docs/data-protection.md)).
- `/metrics` for Prometheus behind a token, an optional outbound heartbeat, and `python -m app rotate-fernet` for key rotation.
- Backup and restore scripts and the upgrade rule ([docs/backup-restore.md](docs/backup-restore.md), [docs/upgrade.md](docs/upgrade.md)).
- Users with the admin and technician roles, API tokens with read or ingest scope, and an audit trail.
- A Docker Compose install ([docs/quick-start.md](docs/quick-start.md)) and a deterministic demo seed for development hosts (`python -m app seed demo`).
- Hardened containers: read-only root file system with a small in-memory `/tmp`, no Linux capabilities, no-new-privileges, no setuid or file-capability files in the image, 448 MiB per app container; the worker is healthy once its SMTP listener accepts; `MAIL_DOMAIN` and the SMTP TLS settings are read from `.env` ([docs/security.md](docs/security.md#container-hardening-phase-c11-p)).
- The project's own security review (phase C11-S): a test for every item of its checklist in `tests/security/` and `frontend/e2e/security.spec.ts`, the findings by severity, the reviewed grype exceptions and the known gaps ([docs/security-review.md](docs/security-review.md)).
- The extension API, frozen at level 1: every seam as a typed protocol with its CE default, the in-process events, plugins from the `checkorca.plugins` entry-point group (a plugin of another level is refused and CE runs on), and `GET /api/v1/edition` and `GET /api/v1/edition/licences` ([docs/extension-api.md](docs/extension-api.md)).
- Settings > Edition and Settings > Licences for every role: the Community Edition, its extension API level and the installed plugins (loaded or refused, with the reason), and the licence notices of the install; pages that server plugins add appear in the menu or under Settings for the roles they name ([docs/extension-api.md](docs/extension-api.md)).

### Known limits

- One organisation per install; no single sign-on and no OAuth sign-in for IMAP (Microsoft 365 needs forwarding, see [docs/receiving-mail.md](docs/receiving-mail.md)).
- Vendor packs start unverified: they were written from public documentation, not from real mail.
- A forged alert mail can look genuine; see the spoofing section of [docs/security.md](docs/security.md).
