# Security notes

What Checkorca-CE protects against and what it does not, how the server treats what it sends out and the credentials it stores. Reporting a vulnerability: `SECURITY.md`. Sign-in, sessions, CSRF and API tokens: `docs/auth.md`. Personal data and retention: [data-protection.md](data-protection.md).

## Threat model (phase C11-B)

Checkorca-CE is self-hosted by one MSP for its own staff. It reads alert mails and pings about the backups and jobs of the MSP's clients and tells the MSP which ones are verified, failed or silent. It never connects to a client's systems and never touches a backup.

**What it holds that is worth protecting:** the alert mails as received (they can name client hosts, shares, users and error texts), the results read from them, the list of clients and jobs, user accounts (Argon2id password hashes), session and API token hashes, and the stored credentials (IMAP passwords, notification channel secrets and URLs, encrypted with `FERNET_KEY`).

**Who it defends against, and how:**

| Who | What they could try | What stands in the way |
| --- | --- | --- |
| Anyone on the internet | sign in, guess tokens, use the API | sign-in rate limits and lockout, Argon2id, 32-byte random sessions and tokens stored as SHA-256, CSRF tokens on every change, security headers ([auth.md](auth.md)) |
| A sender of mail or pings | flood the inbox or the ping URLs, send huge or hostile messages, send a forged "success" | per-source and per-token rate limits, 5 MB and 256 KB header caps, bounded parsing (50 ms per pattern, 5 s per mail), sender rules per inbox, escaping everywhere mail text is shown; forged mail: see spoofing below |
| A technician | change settings meant for admins, read secrets | roles checked on every route; secrets are write-only and never shown; audit events for changes |
| An admin, or a stolen admin session | point a webhook at internal systems | the SSRF guard (below); cloud metadata and link-local addresses are never called |
| Someone who reads the database or a backup | learn credentials | stored credentials are Fernet ciphertext; passwords, sessions and tokens are hashes; backups are written readable by their owner only ([backup-restore.md](backup-restore.md)) |
| Someone who reads the logs | learn secrets or mail content | logs carry ids, classes and counts, never mail content or secrets; known secrets are redacted |

**Out of scope, and the operator's job:** the security of the host, Docker and the database server; TLS in front of the web app (the session cookie needs HTTPS outside `localhost`); the firewall; keeping `SECRET_KEY`, `FERNET_KEY` and the backups safe; updates of the image. A person with shell access to the server or the database password can read everything; Checkorca-CE cannot protect against that.

A security review by the project's own development process (phase C11-S) is in [security-review.md](security-review.md): its findings, the test of each checklist item, and the known gaps. Checkorca-CE has had no independent audit or penetration test, and it makes no claim of conformity with any standard or regulation.

## Spoofed alert mail (residual risk)

E-mail can be forged. A forged mail that looks like a tool's success could make a failed or missing backup look verified, and a forged failure could raise a false alarm. Checkorca-CE limits this but cannot rule it out:

- **The inbox address is the main secret.** An SMTP inbox address has 24 random characters; a mail to any other address is refused. Keep the addresses out of public places; replace an inbox whose address has leaked ([receiving-mail.md](receiving-mail.md)).
- **Sender rules** (`sender_allowlist`) accept only listed `From` addresses or domains. The `From` header is chosen by the sender, so this stops mistakes and casual misuse, not a deliberate forger who knows the address and the tool.
- **Require a DKIM pass** (`require_auth_results`) trusts the topmost `Authentication-Results` header. That header is written by the mail server that received the message, so it helps for an IMAP mailbox or a forwarder behind a server that checks DKIM. A sender that talks to Checkorca's own SMTP listener directly can write that header itself: on that path, the check proves nothing ([ingest.md](ingest.md), sender checks).
- **Silence is still caught.** A forged success can hide one failure, but every expected run must report: a job that stops reporting turns missed whatever was forged before.

For the strongest setup, receive through a mail system that checks SPF, DKIM and DMARC (way 2 or 3 of [receiving-mail.md](receiving-mail.md)), turn on the DKIM requirement there, and list the senders.

## Stored credentials (legal D-6)

Columns ending in `_enc` hold Fernet ciphertext made with `FERNET_KEY` (`app/security/crypto.py`): the IMAP password of an inbox, the external heartbeat URL and, from phase C9, the secret of a notification channel (`channel.secret_enc`: the relay password, or the URL of a slack, teams or webhook channel, whose path is often the credential). They are write-only:

- No API answer carries one: forms get `secret_set` and a masked hint (for an inbox `****` and the last four characters of a secret of 12 or more characters; for a channel `****` only, see below).
- Audit events name changed fields (`secret`), never values.
- A delivery error stored in `notification.error` or `channel.last_error` has the channel's secret replaced by `****`; the e-mail kind's errors are fixed sentences that never repeat the relay's answer.
- Logs carry ids, classes and counts (`app/logging.py`); an exception keeps its class and stack, not its text.
- Changing where a secret is sent (an inbox's IMAP host, port, TLS or user name; an e-mail channel's host, port, STARTTLS or user name) needs the secret again, so a stored secret never follows a new target. A URL channel's target is its secret: a new URL replaces it whole.
- A URL channel answers `config: {url_set, url_host}` only; delivery errors and SSRF refusals name the host, the address, the port or the HTTP status, never the path or query.

`tests/api/test_notifications_api.py` puts a canary relay password and a canary webhook URL in and checks the API, the exports, the digest preview, the activity timeline, the notification history, the audit trail and the logs; `tests/notify/test_webhook_kinds.py` checks that a canary URL path never reaches a delivery error or a log.

## Outbound requests (SSRF)

Every outbound HTTP request made on an admin's behalf goes through `app/security/ssrf.py` `check_target`: the webhook, Slack and Teams channels (phase C9-I: when a channel is created or its URL changed, and before every send and test) and the outbound heartbeat (phase C10). Only `http` and `https`; the host is resolved and every address must be public: loopback, private, link-local (where cloud metadata services answer), shared, multicast, reserved and unspecified addresses, the metadata addresses and IPv6 forms of them are refused. The caller connects to a checked address and follows no redirect (a `3xx` is a failed delivery, so a redirect to a private address is never reached), so a DNS answer cannot change between the check and the request. TLS certificates are verified against the URL's host. One request has 10 seconds after the guard's DNS step.

Two settings relax the rule, for a target on the operator's own network:

| Variable | Default | Effect |
| --- | --- | --- |
| `ALLOW_PRIVATE_TARGETS` | `false` | `true` allows every address except the never set below (the scheme rule stays) |
| `OUTBOUND_ALLOWED_HOSTS` | empty | comma-separated host names allowed whatever they resolve to, except an address of the never set; exact matches only (no wildcard, no subdomain) |

The never set is never called, whatever the two settings say: the cloud metadata addresses (`169.254.169.254`, `169.254.170.2`, `100.100.100.200`, the Azure WireServer `168.63.129.16` and the AWS range `fd00:ec2::/32`, which holds the IPv6 metadata endpoint and the EKS Pod Identity agent) and, since phase C9-I, every link-local address (`169.254.0.0/16`, `fe80::/10`), each also inside an IPv6 address (IPv4-mapped, SIIT, IPv4-compatible, 6to4, NAT64 `64:ff9b::/96`). Opening private targets on a cloud server therefore does not open its instance credentials to a webhook URL. C9-I decided the C9-B security review note this way because metadata services also answer on other link-local addresses than the listed ones, and no webhook receiver of an MSP lives on link-local; an operator who needs one there has no setting for it, by design.

A URL that names an IPv6 zone (`http://[fd00:ec2::254%1]/`) is refused: a zone names an interface, never a receiver, and Python compares a zoned address as different from the same address without one. Zone ids in DNS answers are dropped before the check, and the metadata comparison ignores a zone too.

Residual risk: an operator's own NAT64 prefix (the local-use `64:ff9b:1::/48` of RFC 8215 or any other) is not decoded, so an IPv4 address embedded under it is judged as the IPv6 address it is (private or public). On such a network keep `ALLOW_PRIVATE_TARGETS` false. Any admin can still make a blind POST to any port of a public address; the answer they see is the status or a one-sentence cause, never the body.

A refusal is a readable sentence (`10.0.0.5 is a private address. ...`); the API answers it as a 422 problem document. `POST /api/v1/channels/check-url` (admins) runs the check on a URL without sending anything.

### The IMAP host of an inbox

Any signed-in user can set the IMAP host of an inbox, and the worker connects to it every poll, so it is held to the never set too (C11-S finding 1, [security-review.md](security-review.md#1-the-imap-host-of-an-inbox-is-not-held-to-the-never-set-of-the-ssrf-guard-low)); unlike a webhook URL, a private or loopback address stays allowed, because an MSP's mail server usually lives on its own network.

- **When the inbox is saved** (`POST /api/v1/inboxes`, `PATCH /api/v1/inboxes/{id}`): a host that is a link-local or metadata address, in any spelling the resolver reads (`169.254.169.254`, `fd00:ec2::254`, `fe80::1`, `::ffff:169.254.169.254`, `2852039166`), is refused with a 422 that names the field `body.imap.host` and says why (`169.254.169.254 is a cloud metadata address. An IMAP inbox never connects to a link-local or metadata address; ...`). A name is not resolved here: what it resolves to can change.
- **Before every connection** (`app/ingest/imap.py`, `open_client`): the poller resolves the host once and refuses it when any of its addresses is in the never set, so a name that resolves to a metadata address, or to a public and a link-local one, is never connected to. The refusal is logged as `imap host refused` with the inbox id, the host and the address (never the user name or the password) and the poll is tried again at the next interval. The connection then goes to the checked addresses, in the resolver's order, not to the name again, so a DNS answer that changes between the check and the connection is never reached. With TLS the certificate and SNI are still checked against the host name, not the address.

`ALLOW_PRIVATE_TARGETS` and `OUTBOUND_ALLOWED_HOSTS` do not apply to IMAP hosts, and no setting allows a never-set address for one.

### The SMTP relay is not filtered

The relay of an e-mail channel (`host`, `port`) is **not** checked by the SSRF guard. MSPs usually send through an internal relay (an Exchange or Postfix server on their own network, a smart host on a private address), so refusing private addresses would make the e-mail channel unusable for them. Only an admin can set or change a relay, the connection speaks SMTP only (no HTTP request is made to it), and the stored relay password only goes to the host it was entered for (see above). Use `starttls: true` with a relay outside a trusted network; the server then requires a certificate the system trusts before it logs in. With `starttls: false` and a user name, the relay password crosses the network in clear text: use that only for a relay on a trusted network.

Channel answers show `secret_hint` as `****` only: a relay password is chosen by a person, so even its last four characters are not shown to technicians or read tokens (inbox IMAP passwords keep the last-four hint).

## Notifications

What a notification carries: the client and job names, the change of state, its reason and a link to the job (`docs/notifications.md`). No message content of the backup mails, no result details and no credentials. The digest HTML escapes every name and has no script, image or remote content (`app/notify/digest.py`). E-mail header values are single lines, so a name with a line break cannot add a header. Slack and Teams bodies escape every field that carries a name, a reason or a label (`&`, `<`, `>` as entities, so a name cannot mention `@channel` or add a link; for Teams `[` and `]` as numeric references too, so a Markdown link or image stays text); the webhook payload is JSON and carries names as plain strings, for the receiver to escape where it renders them (`docs/notifications.md`).

## Container hardening (phase C11-P)

What an attacker who gets code to run inside the web or worker container (through a bug in Checkorca or one of its packages) can still do is kept small:

- **No root, no way to become root.** The image runs as uid 10001. Every file of the app, its packages and Python belongs to root and cannot be changed by that user. The image has no setuid or setgid file (`su`, `passwd`, `mount` and nine more lose the bit in the Dockerfile; CI job 8 fails if one comes back) and no file with file capabilities (CI job 8 fails on any `security.capability` attribute), and no `pip`.
- **Read-only root file system** (`read_only: true` in `docker-compose.yml`): nothing in the container can be changed or added; a write anywhere but `/tmp` fails. `/tmp` is a 32 MiB tmpfs in memory (room for three concurrent 5 MB uploads, which spool there above 1 MiB), mounted `noexec,nosuid,nodev`, so a file written there cannot be run, and it is gone after a restart. The app keeps all its state in PostgreSQL.
- **No Linux capability** (`cap_drop: [ALL]`): the app listens on 8080 and 2525 as an ordinary user and needs none; without them a process cannot change file owners, send raw packets or bind a port below 1024.
- **no-new-privileges** (`security_opt`): no process in the container can gain privileges when it starts another program, even if a setuid file appeared.
- The database container gets `no-new-privileges` too; its entrypoint changes to the postgres user with `gosu`, which needs capabilities, so they stay.

CI job 9 starts the stack from the quick start and checks each app container from inside: no effective capability, `NoNewPrivs` set, `/` not writable, `/tmp` writable.

What this does not change: the container still reaches the network (outbound requests go through the SSRF guard above), it holds the database URL and the keys in its environment, and it shares the host's kernel. A Docker or kernel flaw, or a person with access to the host, is outside what a container can defend against.

On Dokploy (the Development and Stage applications), the application settings can set the memory limit but not a read-only root, dropped capabilities or no-new-privileges: [ci-cd.md](ci-cd.md#container-hardening) lists what the application must match and what the image gives there on its own.
