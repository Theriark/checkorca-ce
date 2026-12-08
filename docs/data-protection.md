# Data protection

Phase C11-B. What personal data Checkorca-CE stores, where, for how long, and how to export and delete it. This page describes what the software does so an operator can fit it into their own data protection work. It is not legal advice, and Checkorca-CE makes no claim to comply with the GDPR or any other law, standard or certification: whether an installation is lawful depends on how the operator runs it.

## Who is responsible

Checkorca-CE is self-hosted. The organisation that installs and runs it (usually an MSP) decides what it monitors and keeps; it is responsible for the data in it, typically as a processor for its clients or as a controller for its own staff. The Checkorca-CE project and its maintainers do not receive, host or see any of that data: the software sends nothing to them (see [What leaves the server](#what-leaves-the-server)).

## What it stores

| Data | Personal data it can contain | Where |
| --- | --- | --- |
| Alert mails as received | whatever the backup tools write: host names, user names, e-mail addresses, file paths, error texts | `raw_message` (compressed) |
| Results read from them | job and client names, times, a few details (host, size, error) | `job_result` |
| Clients and jobs | client names and notes the operator types in | `client`, `job` |
| Occurrences, state changes, notifications | client and job names, times, the reason of a change | `occurrence`, `flip`, `notification` |
| User accounts | e-mail address, role, Argon2id password hash | `app_user` |
| Sessions | the IP address of the sign-in, times; the session itself only as a hash | `app_session` |
| Audit events | who did what and when: the user id, the client IP address, the action, ids and field names, never content | `audit_event` |
| Notification channels | e-mail recipients, relay user names; secrets encrypted | `channel` |

The operator chooses what reaches Checkorca: configure the backup tools to send alert mails without content that is not needed, and use the sender rules of each inbox ([receiving-mail.md](receiving-mail.md)).

## How long it is kept

A daily retention purge deletes what the settings no longer keep ([ingest.md](ingest.md), retention purge). The defaults, changed by an admin in Settings:

| Kind | Default | Notes |
| --- | --- | --- |
| Raw alert mails | 30 days | a result outlives its mail; its link to the mail becomes empty |
| Results, occurrences, state changes, notifications | 90 days | at least 23 days, or 0; per job the rows the current state is built from stay |
| Audit events | 365 days | |
| Sessions | 12 hours after the last use, at most 7 days | |

A setting of 0 keeps that kind for good. Users, clients, jobs and settings stay until someone deletes them.

The purge works only on Checkorca's own database. Backups of that database ([backup-restore.md](backup-restore.md)) keep what was in it when they were made; a restored backup is purged again by the next daily run. Keep backups only as long as you need them, and protect them like the database itself.

## Access, export and deletion

- **Access:** signed-in users see the data of every client (CE has one organisation and two roles, admin and technician). Read-only API tokens see the same data through the API.
- **Export:** an admin or technician can export a client's records as CSV (`GET /api/v1/clients/{client_id}/export.csv`), and the day and history exports cover all clients ([dashboard.md](dashboard.md)).
- **Delete a client:** deleting a client removes it with its jobs, results, mails, occurrences, state changes and notifications in one transaction (the client delete map, `app/repos/client_delete.py`; [ingest.md](ingest.md) lists the tables). Audit events keep only ids, never the client's content.
- **Delete a message:** an admin can delete one alert mail with the results it produced (`DELETE /api/v1/messages/{id}`).
- **Delete a user:** an admin deletes a user account; its sessions go with it. Audit events keep the user's id.

## What leaves the server

Checkorca-CE sends no usage data, analytics or crash reports anywhere, loads no fonts or scripts from other servers, and does not check for updates on its own. It makes outbound connections only to what an admin configures:

- the notification channels (e-mail relay, Slack, Microsoft Teams, webhook): client and job names, the change of state and its reason, and a link ([notifications.md](notifications.md));
- IMAP servers of IMAP inboxes;
- the optional external heartbeat URL (`EXTERNAL_HEARTBEAT_URL`), which receives an empty request.

## Security of the data

How credentials, sessions and outbound requests are protected, and what the operator must protect themselves, is in [security.md](security.md).

## Limits

- Checkorca-CE has no data subject request workflow, no consent management and no per-client retention; requests are handled with the export and delete functions above.
- It cannot remove personal data from the text of a stored alert mail; it can only delete the mail.
- It cannot tell personal data from other data in a mail. What a backup tool writes is stored as written until the purge.
