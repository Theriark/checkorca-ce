# Security review (phase C11-S)

The application security review of Checkorca-CE before the Gate 2 release candidate: the threat model in short, the findings ordered by severity, which test covers each item of the C11 security checklist, the grype decisions of plan amendment 2, and the known gaps and limits.

| | |
| --- | --- |
| Reviewed code | `development` at `000555751065113c33ee6601708959e43a701d1e` (C11-P and #52 merged) |
| Review branch | `feat/checkorca-ce-c11-s`: tests, `.grype.yaml` and this document only; no application code changed |
| Date | 2026-12-17 |
| Reviewer | Application Security Engineer (the project's own development process; no independent audit, see [security.md](security.md)) |
| Method | code reading of every route, the outbound kinds, the ingest paths and the packs; tests in `tests/security/` and `frontend/e2e/security.spec.ts` that drive the running app; each defect found is an `xfail(strict=True)` test that turns red once it is fixed |

## Summary

No high or medium finding. Three low findings, each with a strict `xfail` test, and four informational notes. All three are fixed: their tests now pass, and their `xfail` marks and `ALLOWED_XFAILS` entries are gone, so the list is empty. Infos 4, 6 and 7 are addressed as their sections say; info 5 stays an accepted trade-off.

Each low finding was held by an `xfail(strict=True)` test until its fix. CI accepts an expected failure only when its test is on `ALLOWED_XFAILS` in `.github/scripts/no_skips.py`, and `tests/test_no_skips.py` pins that list to exactly the xfail tests in `tests/` (none today); `xfail_strict` in `pyproject.toml` turns an unexpected pass into a failure. The fix task of a finding removes the test's xfail mark and its `ALLOWED_XFAILS` entry in the same change.

| # | Severity | Title | Owner | Test |
| --- | --- | --- | --- | --- |
| 1 | Low | The IMAP host of an inbox is not held to the never set of the SSRF guard | Integration | `tests/security/test_ssrf_outbound.py::test_an_imap_inbox_never_names_a_link_local_or_metadata_host` (fixed) |
| 2 | Low | Inbox answers show the last four characters of the IMAP password to technicians and read tokens | Backend | `tests/security/test_secret_canary.py::test_no_part_of_an_imap_password_is_shown` (fixed) |
| 3 | Low | A 256 KiB body of repeated success words takes a built-in status rule past its 50 ms, so the mail fails to parse | Integration | `tests/security/test_regex_dos.py::test_the_body_keyword_rule_looks_behind_only_after_a_negation` (fixed) |
| 4 | Info | An API token outlives the admin who made it | Backend | `tests/security/test_auth_lockout.py::test_the_token_of_a_deleted_or_disabled_creator_keeps_working`; `tests/api/test_users_api.py` (the tokens are listed) |
| 5 | Info | Anyone can keep a known account locked, and the 423 shows that the account exists | Backend | `tests/security/test_auth_lockout.py` (lockout tests) |
| 6 | Info | Credentials in clear text when an admin turns TLS off for a relay or a mailbox | Backend | none (a documented choice) |
| 7 | Info | `/metrics` answers carry no `Cache-Control: no-store` | Backend | `tests/ops/test_metrics.py` (fixed) |

## Threat model in short

The full model is in [security.md](security.md#threat-model-phase-c11-b); this is what the review worked from.

**Assets.** The stored alert mails and the results read from them; clients, jobs, schedules and their history; user accounts (Argon2id hashes); session, API token, inbox token and ping token hashes; the stored credentials (IMAP passwords, channel secrets and URLs, the heartbeat URL), Fernet-encrypted; the process secrets `SECRET_KEY`, `FERNET_KEY`, `METRICS_TOKEN`, `EXTERNAL_HEARTBEAT_URL` and the database password; and the integrity of the verdict itself (verified, failed, silent).

**Principals.**

| Principal | Credential | Reaches |
| --- | --- | --- |
| Anonymous | none | sign-in, first run (until a user exists), `/healthz`, `/readyz`, the web app's files |
| Mail or ping sender | the inbox address or code, an inbox or API token of scope ingest, or a ping URL | the ingest routes, the SMTP listener on 2525 |
| Script or dashboard | API token of scope read | the read routes (`reader` in the route matrix) |
| Technician | session cookie plus `X-CSRF-Token` | every non-admin route: clients, jobs, inboxes, messages, packs, unmatched |
| Admin | session cookie plus `X-CSRF-Token` | everything, including users, tokens, channels, rules, settings and deleting messages |
| Prometheus | `METRICS_TOKEN` | `/metrics` |
| The worker | the process itself | the database, IMAP servers, SMTP relays, webhook targets, the dead-man URL |

**Trust boundaries.** Browser to web app (TLS at the operator's proxy, cookie `Secure`, CSRF token on every change); scripts to API (Bearer tokens, per-token rate limit); mail senders to the SMTP listener and the ingest routes (inbox secret, per-source limits, size caps); the app to its outbound targets (the SSRF guard for HTTP; admin-only relays; inbox-owned IMAP hosts); the web process to the test bench child (its own process, CPU and memory limits, no environment); the app to PostgreSQL (the database password); the container to the host (C11-P hardening, see Known gaps).

**Input origins.** JSON and multipart bodies of the API (64 KiB unless a route takes more); raw mail by SMTP, IMAP, HTTP ingest and `.eml` upload (5 MB, 256 KiB of headers); ping URLs; parser packs (YAML, 64 KiB, regexes bounded at run time); CSV import (1 MiB, 5,000 rows); the environment of the container; DNS answers for outbound names; the answers of webhook targets, relays and IMAP servers (status line or reply code only).

## Findings

### 1. The IMAP host of an inbox is not held to the never set of the SSRF guard (Low)

- **Owner:** Integration (the IMAP poller), with the inbox schema of Backend.
- **Where:** `app/api/v1/ingest_schemas.py:70` (`Host` accepts any name or address), used by `ImapSettings` (`:95`) and `ImapPatch` (`:107`); `app/ingest/imap.py:67` (`open_client` connects to the host as stored).
- **Preconditions:** a signed-in user, technician or admin (inboxes are not admin-only, by design).
- **What happens:** an IMAP inbox may name `169.254.169.254`, `fd00:ec2::254`, any link-local address, or a name that resolves to one, on any port. The worker then opens a TCP connection there every poll and speaks IMAP (TLS or plain, as the inbox says). The SSRF guard promises that link-local and metadata addresses are "never called, whatever the settings say" ([security.md](security.md#outbound-requests-ssrf)); the IMAP poller does not go through it.
- **Impact:** small. The connection is blind (no answer reaches the user; poll errors are only logged with the inbox id) and speaks IMAP, not HTTP, so a metadata service answers it with an error and gives nothing away. It is still an outbound connection to the instance's metadata service and to internal ports, chosen by a non-admin, every few minutes.
- **Fixed:** as below; see [security.md](security.md#the-imap-host-of-an-inbox) for how the poller resolves once and connects to the checked addresses.
- **Smallest fix:** refuse an IMAP host whose literal address `is_never` (`app/security/ssrf.py:135`) in `ImapSettings` and `ImapPatch` (422), and in `open_client` resolve the host first and refuse to connect when any address `is_never`. Private addresses stay allowed (an MSP's own mail server). Document the IMAP host under "Outbound requests".

### 2. Inbox answers show the last four characters of the IMAP password (Low)

- **Owner:** Backend.
- **Where:** `app/api/v1/inboxes.py` (`secret_hint` returned `****` plus the last four characters of a password of 12 or more).
- **Preconditions:** any principal that may read inboxes: a technician, or an API token of scope read.
- **What happens:** `GET /api/v1/inboxes` and `GET /api/v1/inboxes/{id}` answer `imap.secret_hint` as `****` and the password's last four characters. Channels answer `****` only, for the reason [security.md](security.md#the-smtp-relay-is-not-filtered) gives itself: "a relay password is chosen by a person, so even its last four characters are not shown to technicians or read tokens". An IMAP password is chosen by a person just the same, and usually opens a whole mailbox.
- **Impact:** a read token (often held by a dashboard or a script) or a technician learns a third of a 12-character password and narrows a guess; a password reused elsewhere loses part of its strength.
- **Smallest fix:** `secret_hint` in `app/api/v1/inboxes.py` returns `MASK` whenever a password is stored, like `channel_out`; drop the "(inbox IMAP passwords keep the last-four hint)" clause of `docs/security.md:73` and the "last four characters" wording of its Stored credentials list. The UI shows the hint as it comes and needs no change.
- **Fixed:** `secret_hint` answers `****` whenever a password is stored (null when none), for every reader; the last-four helper `mask_hint` is removed, so no API answer can show part of a stored secret. [security.md](security.md) and [ingest.md](ingest.md) say so.

### 3. A body of repeated success words takes a built-in status rule past its 50 ms (Low)

- **Owner:** Integration (the built-in packs).
- **Where:** `app/parsers/packs/generic-keywords.yaml:78` (`/status_rules/8`, the body-keyword "failed" rule; `/status_rules/0` is the same pattern on the subject, which is capped at 4,000 characters and stays fast).
- **Preconditions:** a mail that `generic-keywords` claims (its subject names a backup, job or task) with a body of about 256 KiB made of words such as `successfully`, `finished` or `complete` and little else. Someone who knows an inbox address can send one; a real backup log does not look like this (a 256 KiB log of "... backed up successfully" lines parses in time).
- **What happens:** the rule is linear, but each such word starts its look-behinds; on 256 KiB of `successfully ` the search costs about 120 ms of CPU against the 50 ms each pattern gets (`app/parsers/engine.py:64`), so the claimed mail ends as `ParseFailed` (timeout) instead of a result. The pack's own header says a 256 KiB body "stays far inside the 50 ms timeout". The test counts the look-behinds instead of timing them, so a faster runner cannot make it pass: 40,330 on that body (each success alternative looks behind every keyword it matches), where a negation-first rule runs at most one per negation, none here.
- **Impact:** that mail gives no result: its job turns missed at the deadline (a false alarm, never a false success), and the message shows a parse error. Every other pattern of every shipped pack stays linear and well inside its time on the adversarial inputs of `tests/security/test_regex_dos.py`.
- **Fixed:** generic-keywords version 6. Version 5 matched the negation first, which moved the cost to bodies of negation words (`not `, `didn't `: 60 to 75 ms). Version 6 gives each negation its own status rule (not, cannot, never, unable to, n't, no or without, did not), each starting with that word, so each pattern gets its own 50 ms and an attacker can no longer cross the 50 ms with one word repeated, nor with a negation and a filler; the failure and warning words keep the version 4 rules, and the body success rule is split into `completed/finished successfully` and a rule that starts at `succe`. Statuses equal version 4 (fuzzed through the engine); where version 4 found several failures in one text, the highlighted span is a later one of them. `tests/security/test_regex_dos.py` times every pattern of every built-in pack on more than 500 full-size bodies (each status word, negation, contraction, filler and letter, and every negation followed by every filler) against a baseline pattern on the same body: at most 1.5 times it, about 28 ms on VM-05. The worst rule measures 1.3 to 1.4 times (about 26 ms), so the margin under 50 ms is about 1.9x, not 2x: a negation followed by fillers such as `be` or `yet` needs a group per filler, and that costs about 0.5 µs per negation in the regex module whatever the rule's form, unless fewer fillers are accepted, which would change statuses.
- **Smallest fix:** in the three success-keyword alternatives of `/status_rules/8` (and `/0`), match the negation first and the keyword after it (`\b(?:not|never|cannot|unable[ \t]+to|\w+n[''’]t)[ \t]+(?:…){0,2}(?:complete[ds]?|…)\b`) instead of the keyword followed by a look-behind, so a keyword without a negation costs one failed literal match; raise the pack version and keep its fixtures green.

### 4. An API token outlives the admin who made it (Info)

- **Owner:** Backend.
- **Where:** `app/api/v1/users.py:182` ("its tokens stay, without a creator"); `app/repos/tokens.py:38` (`find_active` checks revocation only).
- **What happens:** tokens belong to the installation, not to a person, by design: disabling or deleting their creator leaves them working. Revocation stops a token at once (tested).
- **Recommendation:** when an admin is disabled or deleted, list the tokens they created in the answer or the UI ("3 tokens made by this user are still active") so the remaining admin can revoke them; mention it in [auth.md](auth.md). No change to the design.
- **Done:** `PATCH /api/v1/users/{id}` answers `active_tokens` (id, label, scope of each token the user created that is not revoked) while the user is disabled, and `DELETE /api/v1/users/{id}` answers 200 with the same list, read before the delete; the design is unchanged ([auth.md](auth.md#api-tokens)). The UI shows the list in a follow-up of Frontend.

### 5. Lockout as a nuisance, and account presence (Info)

- **Owner:** Backend.
- **Where:** `app/api/v1/auth.py:167` (423 while locked) and `:171` (five failures lock for five minutes).
- **What happens:** anyone who knows an address can keep that account locked by failing five times every five minutes (the per-address rate limit of 10 a minute allows it), and the 423 shows that an address has an account. Both are accepted trade-offs of the planned 423 ([auth.md](auth.md)). A running session is not affected (tested), so a locked-out admin who is signed in keeps working.
- **Recommendation:** none for CE; an operator who sees it can block the source at the proxy.

### 6. Credentials in clear text when TLS is turned off (Info)

- **Owner:** Backend.
- **Where:** `app/notify/email.py:252` (with `starttls: false` and a user name the login runs without TLS); `app/ingest/imap.py:77` (`tls: false` logs in over plain IMAP).
- **What happens:** an admin (relay) or any signed-in user (mailbox) can turn TLS off; the password then crosses the network in clear text. [security.md](security.md#the-smtp-relay-is-not-filtered) says so for the relay.
- **Recommendation:** add the same sentence for IMAP inboxes to [receiving-mail.md](receiving-mail.md), and show a warning next to the switch in the UI.
- **Done:** [receiving-mail.md](receiving-mail.md#2-a-mail-rule-plus-imap) says that with TLS off the password and the mails cross the network in clear text at every poll; the UI warning is a follow-up of Frontend.

### 7. `/metrics` answers carry no `Cache-Control: no-store` (Info)

- **Owner:** Backend.
- **Where:** `app/api/middleware.py` adds `no-store` to answers under `/api/` only; `/metrics` (`app/ops/metrics.py`) is outside it.
- **What happens:** the metrics answer is authenticated (Bearer `METRICS_TOKEN`) but not marked `no-store`. Shared caches do not store answers to requests with an `Authorization` header unless told to, so nothing is cached in practice.
- **Recommendation:** add `Cache-Control: no-store` to the `/metrics` answers for consistency.
- **Fixed:** every `/metrics` answer, the 401 included, carries `Cache-Control: no-store` (`tests/ops/test_metrics.py`).

### Checked and found sound

Sessions are server-side, rotate at sign-in (no fixation), slide at most once a minute, end after 12 idle hours or 7 days, and end at once on sign-out, a new password, disabling or deleting the user (the session lookup itself refuses a disabled user); a demoted admin loses the admin routes on the next request. The CSRF check comes before body parsing and the role check, accepts only the header (not a query, form field or another session's token), and the cookie is `HttpOnly`, `Secure`, `SameSite=Lax`. Every outbound HTTP kind refuses the guard's table through the running app, including numeric host spellings (`2130706433`, `0x7f000001`, `0177.0.0.1`, `127.1`) that the resolver turns into loopback, a name that turns private between storing and sending, and every redirect. The redaction of known secrets holds, and no stored secret reached a log line, an answer, an export, the digest, a notification body or the audit trail in the canary run. Every route of the API refuses a body past its limit from the declared length and while streaming; every list caps `limit` and `cursor`. The XSS sweep found every name rendered as text on every page, the digest preview in an empty-sandbox frame.

## Checklist coverage

The C11 checklist of the plan (C11-S) and amendment 1, item by item. No test is marked xfail any more: the findings above that tests held are fixed.

| Checklist item | Test |
| --- | --- |
| Sign-in failures, lockout after `MAX_FAILED_LOGINS`, its expiry | `tests/security/test_auth_lockout.py` (`test_failures_lock_after_max_failed_logins_and_the_lock_expires`, `test_the_lock_does_not_end_a_running_session`, `test_unknown_disabled_and_wrong_answer_alike`); also `tests/api/test_auth_api.py` |
| Session renewal, sign-out, revocation, no fixation | `tests/security/test_auth_lockout.py` (`test_a_session_renews_while_used_and_ends_when_idle_or_old`, `test_an_idle_session_ends`, `test_sign_out_revokes_the_session_on_the_server`, `test_sign_in_gives_a_new_session_each_time`) |
| Disabled, demoted or deleted user; revoked token stop at once | `tests/security/test_auth_lockout.py` (`test_disabling_a_user_ends_their_sessions_at_once`, `test_a_disabled_flag_alone_stops_a_session`, `test_a_demoted_admin_loses_the_admin_routes_at_once`, `test_deleting_a_user_ends_their_sessions`, `test_a_new_password_ends_the_other_sessions`, `test_a_revoked_token_stops_at_once`; finding 4) |
| Technician vs admin on every admin route, matrix from the router | `tests/security/test_auth_lockout.py` (`ACCESS` table checked against `helpers.api_routes`; `test_every_route_is_classified`, `test_a_technician_gets_403_on_every_admin_route`, `test_an_admin_passes_the_role_check_on_every_admin_route`, `test_a_technician_may_use_every_user_route`, `test_without_a_credential_every_guarded_route_answers_401`, `test_a_read_token_is_no_session`) |
| CSRF on every unsafe route, list from the router | `tests/security/test_csrf_routes.py` (guards from `helpers.api_routes`); also `tests/api/test_csrf_api.py` |
| SSRF per outbound kind: webhook, Slack, Teams | `tests/security/test_ssrf_outbound.py` (`test_every_url_kind_refuses_the_target`, `test_a_dns_answer_that_turns_private_after_storing_is_refused_on_send`, `test_no_kind_follows_a_redirect`, `test_the_never_set_stays_refused_under_both_settings`); also `tests/notify/test_webhook_kinds.py` |
| SSRF: check-url | `tests/security/test_ssrf_outbound.py` (`test_check_url_refuses_the_target`, `test_a_name_that_resolves_privately_is_refused_everywhere`) |
| SSRF: the heartbeat | `tests/security/test_ssrf_outbound.py` (`test_the_heartbeat_refuses_the_target`, redirect and DNS tests); also `tests/ops/test_heartbeat.py` |
| SSRF: loopback, private, link-local, metadata, IPv6-embedded, private DNS answer, no redirect, control characters of #45 | `tests/security/test_ssrf_outbound.py` (`REFUSED` table, per kind); the guard itself in `tests/security/test_ssrf.py` |
| SMTP relay: admin-only by design | `tests/security/test_ssrf_outbound.py` (`test_only_an_admin_sets_or_changes_a_relay`, `test_a_relay_host_with_control_characters_is_refused`) |
| IMAP host | `tests/security/test_ssrf_outbound.py` (`test_an_imap_inbox_never_names_a_link_local_or_metadata_host`, finding 1, fixed); the poller's resolve-and-pin in `tests/ingest/test_imap.py` |
| XSS per page via Playwright, digest preview included | `frontend/e2e/security.spec.ts` (every page: clients, client, jobs, job, morning check, digest preview, inboxes, messages, message, parsers, pack, unmatched, notifications, settings, users, tokens, system); also the hostile cases of `dashboard.spec.ts`, `detail.spec.ts`, `notifications.spec.ts` |
| Security headers on HTML, API and error answers; HSTS only for https; cache-control | `tests/security/test_headers_answers.py`; also `tests/security/test_headers.py` |
| Secret canary in logs, API answers, exports, digest, notification bodies, error answers | `tests/security/test_secret_canary.py` (`test_no_canary_leaves_through_any_surface`, `test_the_database_password_stays_out_of_errors_and_logs`, `test_a_secret_logged_by_mistake_is_redacted`; finding 2 in `test_no_part_of_an_imap_password_is_shown`) |
| Body size limits per route (`BODY_LIMITS`), upload caps | `tests/security/test_limits.py` (`test_every_body_limit_names_a_route_that_exists`, `test_a_declared_body_past_the_route_limit_answers_413` for every unsafe route, `test_a_streamed_body_without_a_length_is_cut_at_the_limit`, `test_the_upload_caps_hold_inside_the_framing_allowance`) |
| SMTP per-source and session limits | `tests/ingest/test_smtp.py` (real listener: per-source rate, session cap, per-source cap, recipients, size, idle timeout); values pinned in `tests/security/test_limits.py::test_the_smtp_limits_are_the_documented_ones` |
| Sign-in rate limiting | `tests/security/test_limits.py::test_sign_in_is_limited_per_address_whatever_x_forwarded_for_says`; token rate limit in `tests/api/test_bearer_api.py` |
| Pagination limit caps | `tests/security/test_limits.py::test_every_list_caps_its_page_size_and_cursor` (every list route from the OpenAPI document) |
| Bench CPU and memory limits | `tests/security/test_limits.py` (`test_the_bench_child_runs_under_its_cpu_and_memory_limits`, `test_a_child_that_eats_memory_is_stopped_by_its_limit`); also `tests/parsers/test_bench.py` |
| Regex DoS: catastrophic pack patterns end in time or are refused; shipped packs on adversarial input | `tests/security/test_regex_dos.py` (finding 3 in `test_every_builtin_pattern_costs_at_most_the_bound_on_a_full_size_body` and `test_the_split_rules_give_the_statuses_of_version_4`) |
| Amendment 1: CSRF on `/users` and `/tokens` | `tests/security/test_users_tokens.py::test_each_call_needs_the_csrf_proof_and_passes_with_it` |
| Amendment 1: technician 403 on each | `tests/security/test_users_tokens.py::test_each_call_is_403_for_a_technician` (and no API token opens them) |
| Amendment 1: XSS on both pages | `frontend/e2e/security.spec.ts` (users and tokens test) |
| Amendment 1: a token shown once, never in lists, exports, logs; not in the query cache | `tests/security/test_users_tokens.py::test_a_token_is_shown_once_and_never_again`; the query and mutation cache in `frontend/src/features/settings/access.test.tsx` ("creates a token, shows the value once, and keeps it out of every cache"), the page after reload in `frontend/e2e/access.spec.ts` |

## Grype decisions (plan amendment 2)

The draft block of C11-P0 (#44, `c9012ad`) listed the eight CPython 3.14.11 findings of the `python:3.14-slim` image that have a fix only in CPython 3.15 or 3.16. Each reason was checked against the code at the reviewed commit; all eight still hold and are active in `.grype.yaml` `ignore:`, each with its reason, reachability, the reviewer and the date. The scan settings in `ci.yml` are unchanged: it still fails on a high or critical finding that has a fix.

| CVE | Severity | Decision | Reachability |
| --- | --- | --- | --- |
| CVE-2026-107784 | medium | ignore | Not reachable: Windows-only tarfile filter; app/ and the runtime packages never import tarfile (pip is removed from the image) |
| CVE-2025-15367 | medium | ignore | Not reachable: poplib is never imported |
| CVE-2026-116566 | medium | ignore, contained | Input reaches `getaddrinfo`, never with a NUL: `host_of` and `check_target` refuse control characters before resolving (#45, `df3cff3`), every resolved address is checked, connections go to checked addresses only; the IMAP and relay host patterns allow no NUL |
| CVE-2026-115559 | medium | ignore | Not reachable: the IMAP poller uses implicit TLS or plain IMAP, never `starttls()` |
| CVE-2026-16052 | low | ignore | Not reachable: the only cookie has fixed attributes and a server-made value; request cookies go through Starlette's own parser |
| CVE-2026-103995 | low | ignore | Not reachable: app/ does not use http.client (Starlette and FastAPI import its status table only); the HEALTHCHECK calls our own `127.0.0.1:8080/healthz` |
| CVE-2026-115791 | medium | ignore | Not reachable: the tarfile and zipfile command lines never run in the image |
| CVE-2026-19552 | negligible | ignore | Not reachable: `ssl.get_server_certificate()` is never called |

## Known gaps

- **CPython findings without a released 3.14 fix.** The eight entries above stay in the image until it moves to CPython 3.15 or later: CVE-2026-107784, CVE-2025-15367, CVE-2026-116566 (contained, see above), CVE-2026-115559, CVE-2026-16052, CVE-2026-103995, CVE-2026-115791 and CVE-2026-19552. Re-check them when the base image changes; remove an entry once grype no longer reports it.
- **Container hardening on Dokploy.** A Dokploy v0.31 Application has no setting for a read-only root, dropped capabilities, no-new-privileges or a tmpfs `/tmp` (C11-P review, [ci-cd.md](ci-cd.md#container-hardening)). On Development and Stage the image runs as uid 10001 with no effective capability and read-only app files, but with a writable container layer and without the no-new-privileges flag. Compose installs get the full set.
- **Spoofed alert mail.** A forged success can hide one failure; silence is still caught ([security.md](security.md#spoofed-alert-mail-residual-risk)).
- **Blind outbound requests.** An admin can make a blind POST to any port of a public address through a webhook channel (only the status line comes back), and choose any SMTP relay, private ones included; a signed-in user can point an IMAP inbox at any host outside the never set, private ones included (finding 1 keeps link-local and metadata addresses out).
- **An operator's own NAT64 prefix** is not decoded by the SSRF guard ([security.md](security.md#outbound-requests-ssrf)).
- **CSP** allows inline styles (`style-src 'unsafe-inline'`) for the UI library; scripts stay `'self'` only. HSTS has no `includeSubDomains` or preload; the session cookie has no `__Host-` prefix. Neither weakens the defaults of a single-host install.
- **Rate limits live in the web process** (one process per install); several web replicas would each keep their own buckets.
- **What was not tested here:** the host, Docker, the database server, the TLS proxy, and the Dokploy and Cloudflare setup, which are the operator's or the platform's; no penetration test or independent audit has been done.
