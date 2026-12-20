# CI/CD

Checkorca-CE follows the Theriark release standard: one version line starting at 27.0.0, candidates `v27.0.0-rc.N`, and exactly three one-button workflows. No workflow moves `stage` or `main`; the gate scripts do that.

## Branches

| Branch | Holds | Moved by |
| --- | --- | --- |
| `development` | All work; feature branches merge here by pull request | Pull request merges |
| `stage` | Exactly what Stage runs | The Gate 2 script (fast-forward to the candidate tag) |
| `main` | What was released; default branch, so GitHub can dispatch the workflows | The Gate 3 script (merges `stage`) |

`main` is never merged into `development`.

## Workflows

| Workflow | File | What it does |
| --- | --- | --- |
| `CI` | `ci.yml` | The merge gate on a pull request labelled `ci-go` (the pull request's author adds it after the local checks pass, and removes and adds it again for a new commit) and on every push to `development`. After a green gate on `development` the job `deploy-development` builds the image once, pushes `ghcr.io/theriark/checkorca-ce:sha-<commit>` and deploys that digest to Development; the job `deploy-development-ran` then fails the run if that deployment did not succeed (see "Job conditions" below). `workflow_dispatch` with `mode=lock` only compiles the hashed requirement files and `frontend/package-lock.json` on a feature branch (npm without running package scripts) and commits them. |
| `Promote - Stage` | `promote-stage.yml` | Gate 2. Runs from `development` with no inputs: reads the digest and commit Development runs, runs the tests on that commit, creates or reuses the annotated tag `v27.x.y-rc.N`, tags the same digest in GHCR, deploys it to Stage and verifies health, digest and revision. Its `plan` job also attaches the SBOM of that exact digest (see "SBOM of the promoted digest"). |
| `Release` | `release.yml` | Gate 3. Runs from `development` with no inputs: reads what Stage runs (stage head, digest, candidate tag), never rebuilds, and creates the GHCR version tag, the annotated stable tag `v27.x.y` and the GitHub Release with notes from the merged pull requests. CE has no Production deployment. A re-run when everything exists changes nothing. |

Both gate workflows take an optional `dry_run` (default false) that checks everything and changes nothing.

### Release dry run before the first promotion

The release standard wants green dry runs of `promote-stage.yml` and `release.yml` before Gate 2, but Stage gets its first image only at the first Gate 2 promotion: until then the Stage application's `dockerImage` is empty and it has no deployment. So `release.yml` behaves like this:

| Stage application | `dry_run=true` | `dry_run=false` (Gate 3) |
| --- | --- | --- |
| No image and no deployment (never promoted) | Stand-in: the digest Development runs is checked as the candidate (below); the run is green when every remaining check passes | Fails: `Stage runs '', not an immutable ghcr.io/theriark/checkorca-ce@sha256 digest`; nothing is written |
| `ghcr.io/theriark/checkorca-ce@sha256:...` | Every check against Stage, as before | Every check, then the writes |
| Any other image, or no image but a deployment | Fails with the same error | Fails with the same error |

The stand-in is found and cross-checked exactly like the `plan` job of `promote-stage.yml`: the Dokploy Development application's `dockerImage` must be an immutable `@sha256` digest, its revision label a commit of `development`, the `sha-<commit>` tag the same digest, and a successful CI push run on `development` for that commit must hold a successful Development deployment job; Development must answer `/healthz`, and the `stage` branch must be an ancestor of the commit (Gate 2 fast-forwards it there). The candidate is the one Gate 2 would create or reuse (`release_tags.sh next`), and its version must be `27.0.0`. The log carries `::notice::Stage has no image yet (first release); dry run checks the Development digest <image>@<digest> = <commit> (CI run <id>) instead`, and the summary says the same.

Skipped with a stand-in, because they cannot hold before the first promotion (the log and the summary name them): Stage `/healthz`; the `stage` head equal to the Stage digest's `sha-<commit>` and revision; and `main` containing the `stage` head. Everything else runs against the stand-in: the stable tag `v27.0.0` absent or already on that commit, the GHCR tags `27.0.0` and the candidate absent or on that digest, the GitHub Release absent or published, the image manifest read from GHCR and the release notes. Every write step has `if: steps.mode.outputs.dry_run == 'false' && steps.stage.outputs.stand_in == 'false'`, and the first one refuses again itself; a stand-in exists only in a dry run.

### SBOM of the promoted digest

The `plan` job of `promote-stage.yml` finds the digest Development runs (the Dokploy Development application's `dockerImage`, which must be `ghcr.io/theriark/checkorca-ce@sha256:...`, cross-checked against the image's revision label, the `sha-<commit>` tag and the successful CI run that deployed it). Read only, before any write and so also with `dry_run=true`, it runs syft (`anchore/sbom-action`, the same pinned version and SPDX JSON format as the CI `sbom` job) on `ghcr.io/theriark/checkorca-ce@<digest>`, pulled from GHCR with the job's `packages: read` token, never rebuilt. The run fails if the document is not SPDX or lists no packages. It is uploaded as the run artefact `sbom-development-<sha12>.spdx.json`, where `<sha12>` is the first 12 hex characters of the digest (kept 90 days); the package count, digest and commit go to the run summary.

All three share the concurrency group `checkorca-ce-delivery` with `cancel-in-progress: false`, so deployments never overlap and a live one is never cancelled. Pull request runs have their own group per branch and cancel superseded runs.

## The merge gate

| # | Check | Input that switches it on |
| --- | --- | --- |
| 1 | ruff check, ruff format check (the diff is printed), mypy (strict for schedule, evaluator, parsers via `pyproject.toml`) | `pyproject.toml` |
| 2 | pytest against PostgreSQL 16; no skipped test (a strict `xfail` is allowed only for a test on `ALLOWED_XFAILS` in `.github/scripts/no_skips.py`: the security findings of `docs/security-review.md`); coverage 80 percent overall and 95 percent for `app/schedule`, `app/evaluator`, `app/parsers` | `pyproject.toml` |
| 3 | `alembic upgrade head`, `alembic check`, `downgrade -1`, `upgrade head` | `alembic.ini` |
| 3b | Restore test (`restore-test`): migrations, seed accounts and demo data (the worker's first tick), `scripts/backup.sh`, `scripts/restore.sh` into a second empty database with the commands of `docs/backup-restore.md`, equal row counts in every table (the counts go to the run summary), then `python -m app migrate` on the restored database. The client tools are PostgreSQL 16, the server's major version: `pg_dump`, `pg_restore` and `psql` run from the same pinned `postgres:16` image (the runner image has no `postgresql-client-16`) | `pyproject.toml` |
| Upgrade | `previous-release`: the last stable release (`v27.0.0` or later, no candidate) migrates an empty database from its own hashed lock and seeds it (accounts, then the demo data from its worker's first tick); the job saves the row count of every table and fails if `app_user`, `settings`, `parser_pack`, `client`, `job`, `inbox`, `raw_message`, `job_result`, `occurrence` or `flip` is empty. This commit then runs `python -m app migrate` and, before its own seed, compares: any table of the previous release that is gone or has fewer rows, or a missing seed account, fails the job (the counts go to the run summary). Only then `alembic check` and this commit's seed, which ensures the accounts (creates missing ones and resets existing ones to the configured role and password) and so cannot be the proof that they survived (docs/upgrade.md, one release back). **Skipped** (job-level `if`) until the first stable tag exists; the gate then shows it as `skipped` and lets only this job skip, and requires it to succeed once a stable tag exists | A stable tag `v27.0.0` or later |
| 4 | Frontend: `npm run lint`, `npm run typecheck`, `npm run test` (Vitest), `npm run e2e` (Playwright with axe; screenshots at 1440, 768, 390 in `frontend/screenshots`, uploaded) | `frontend/package.json` |
| 5 | pip-audit from the hashed dev lock (any known vulnerability; exceptions in an optional `.pip-audit-exceptions`, none today) and npm audit from moderate up through `tools/npm_audit_gate.py` (reviewed exceptions in `.npm-audit-exceptions` with a review date at most 90 days old, valid only while every vulnerable copy is `"dev": true` in `frontend/package-lock.json`) | Python app or frontend |
| 6 | Licence audit: `python tools/licence_audit.py` on the runtime packages, again with `--scope dev` on the development packages, and `npm run licence:audit` on every package of `frontend/package-lock.json`; reviewed exceptions in `licence-exceptions.toml` | `tools/licence_audit.py` or frontend |
| 7 | No `psycopg` in the lock files, no `checkorca-ee`/`checkorca_ee` reference in `app` or `frontend/src`, gitleaks credential scan (default rules) of the tree and of every commit of the pull request or push | Always |
| 8 | docker build; the image must not run as root and must hold no setuid or setgid file | `Dockerfile` |
| 9 | Compose smoke, which is the quick start: the commands of steps 1 and 2 of `docs/quick-start.md` as written (`.env` with throwaway values generated by the page's own commands, `docker compose up -d --build --wait`; only `git clone` and `cd` are left out, CI has the commit checked out), taken from the page by `.github/scripts/quick_start.py`; `/readyz` on port 8080 answers 200; `scripts/smoke.sh` sends one e-mail through the SMTP listener and finds it in the API; the stop and start lines of the page, and `/readyz` again. Then the hardening of the web and worker containers (read-only root, `/tmp` tmpfs, no capabilities, no-new-privileges, uid 10001) from `docker inspect` and from inside; the page's `docker compose down -v` at the end | `docker-compose.yml` |
| DCO | `Signed-off-by: Name <e-mail>` on every commit of the pull request (DCO 1.1, CONTRIBUTING.md). On a push to `development` the new commits are checked except the merge or squash commits GitHub writes (this relies on the rule that nobody commits to `development` directly); a `github-actions[bot]` commit is exempt only when it is exactly a lock job commit (its message, only the lock files); a Dependabot commit is exempt only when GitHub committed it, GitHub reports its signature as verified, its subject starts with `Bump ` or `bump ` (after an optional conventional prefix such as `chore(deps): `) and it changes only dependency manifests, and on a pull request only when Dependabot opened it; a later signed commit of the same author can sign off an earlier one (retroactive sign-off, CONTRIBUTING.md). The check is `.github/scripts/dco.sh`, tested by `tests/test_dco.py` | Always |
| Links | lychee 0.24.2 (image pinned by index digest) on every Markdown file git tracks and the built-in packs' `docs_url`: relative links and `#anchors` offline, all must resolve (`tests/test_doc_links.py` of C11-B checks the same with GitHub's anchor rules in job 2); links to other sites with three retries: a 404 or 410 fails, a timeout, a 5xx or 429 is a warning in the run, so another site's outage never turns the gate red. lychee-action is not used: it downloads lychee without a checksum | Always |
| Brand | `sha256sum -c MANIFEST.sha256` in `frontend/public/brand`, and the folder holds exactly the files of the manifest | Always |
| SBOM | syft on the built image: `sbom.spdx.json` (SPDX JSON) uploaded as an artefact; the base image digests go to the run summary (legal R-4). grype scans the SBOM, OS layer included, and fails on a high or critical vulnerability that has a fix (reviewed exceptions in `.grype.yaml`). A Debian package fixed in trixie-security that the base image does not carry yet is upgraded in the image (see "Debian security updates in the image"). Dependabot proposes newer base image digests, Python and npm versions and action SHAs (`.github/dependabot.yml`) | `Dockerfile` |

`STRICT` in `ci.yml` is `"true"` since phase C0 (THE-1909): every check above must succeed and a skipped check fails the gate (the one exception is `previous-release` before the first stable release, above). With `false` (before the application existed) checks without their input were skipped and shown as skipped, never as passed, and a tripwire failed the run if an application file landed.

Licence allow-list for runtime dependencies (rnd-report-2 5.1): MIT, BSD-2-Clause, BSD-3-Clause, Apache-2.0, ISC, PSF-2.0, Python-2.0, CNRI-Python, 0BSD, Unlicense, CC0-1.0; MPL-2.0 only for development packages that are not shipped. LGPL, GPL, AGPL, SSPL and unknown fail.

### Job conditions

A job's `if:` without a status function (`always()`, `!cancelled()`, `success()`, `failure()`) gets an implicit `success()`, which is false as soon as any job anywhere above it was skipped, not only its direct `needs`. `previous-release` is skipped until the first stable tag exists, so every job below `gate` needs an explicit condition. From C10-P (325363b) until this was fixed, `deploy-development` had none: every merge ran a green gate and skipped the deployment, and the run was still green.

| Job | Condition | Why |
| --- | --- | --- |
| `gate` | `always()` and a gate event | It must report every result; it fails on a failed or cancelled check, and in STRICT mode on any skip except `previous-release` before the first stable tag. |
| `deploy-development` | `!cancelled() && needs.gate.result == 'success'`, a push to `development`, `DEPLOY_DEVELOPMENT_ENABLED == 'true'` | The gate's result is the only test of the checks; a failed gate never deploys. |
| `deploy-development-ran` | `!cancelled()`, a push to `development`, `DEPLOY_DEVELOPMENT_ENABLED == 'true'` | Fails the run unless `deploy-development` succeeded, so a deployment that was due can never be skipped silently again. |
| `compose-smoke`, `sbom` | `!cancelled() && needs.docker-build.result == 'success'` and their input | `docker-build` has its own `if:`, so the result is checked by name; a failed or skipped build skips them, and the gate then fails. |
| `promote` (`promote-stage.yml`) | implicit `success()` and not a dry run | Only `plan` and `test` are above it, and both always run; any failure stops the promotion. |
| `release` (`release.yml`) | none | The only job. |

`tests/test_repository_files.py` fails if, in any of the three workflows, a job below a job with its own `if:` (other than `detect`, which is skipped only together with the whole run) has no status function in its condition.

### Contract for the application (phase C0)

- Python package in `app/`, tests in `tests/`, hashed `requirements.txt` and `requirements-dev.txt` (from `requirements.in` and `requirements-dev.in` through the lock job). The lock job installs pip-tools only from the hashed `.github/lock-tools/requirements.txt`; it commits and pushes with git hooks and fsmonitor off, no proxy and TLS verified. Every gate run installs the same list in the lint job and runs `pip-compile --dry-run`, so a broken tool update fails CI before the lock job needs it.
- Frontend in `frontend/` with `package-lock.json` and the npm scripts `lint`, `typecheck`, `test`, `e2e`, `licence:audit`.
- The image takes the build argument `REVISION`, runs as a non-root user, serves `/healthz` and `/readyz` on port 8080 and reports `revision` in the `/healthz` JSON. The Python version (3.14.x) is reported only to signed-in users, as `python` in `GET /api/v1/system/status`, not on the unauthenticated `/healthz`.
- `docker-compose.yml` (web on 8080, worker on 2525, PostgreSQL 16 with the volume `pgdata`) reads `POSTGRES_PASSWORD`, `SECRET_KEY`, `FERNET_KEY` and `BASE_URL` from `.env`, and the optional `MAIL_DOMAIN`, `SMTP_TLS_CERT_FILE` and `SMTP_TLS_KEY_FILE` (empty by default; `docs/receiving-mail.md`); the compose smoke test writes `.env` with the quick start's commands, which generate throwaway values for each run.
- Runtime settings as declared in `deploy/dokploy.json`: `SECRET_KEY`, `FERNET_KEY`, `DATABASE_URL` (asyncpg), `BASE_URL`, `ROLE` (`all` runs web and worker in one container), `METRICS_TOKEN` (the bearer token `/metrics` answers; empty refuses every scrape), `EXTERNAL_HEARTBEAT_URL` (the dead-man URL the worker GETs every minute through the SSRF guard; empty, the default, keeps the watcher off), `ALLOW_PRIVATE_TARGETS` (`false`), `OUTBOUND_ALLOWED_HOSTS` (`hooks.example.net,smtp.example.net`: Development's network alias for its notification receivers, docs/notifications.md), `FORWARDED_ALLOW_IPS` (`172.31.1.0/24,172.17.0.1`: dokploy-network, which Traefik connects from, and the Docker bridge gateway Traefik records for the cloudflared tunnel; a per-client address also needs Traefik to trust the tunnel hop, a host setting outside this repository; see `docs/auth.md`), the Development seed `DEV_SEED`, `DEV_SEED_ACCOUNTS`, `DEV_SEED_PASSWORD_ADMIN`, `DEV_SEED_PASSWORD_TECHNICIAN`, `DEV_DEMO_DATA`, and the demo data's channel targets `DEV_DEMO_RELAY_HOST` (`smtp.example.net`), `DEV_DEMO_RELAY_PORT` (`1025`), and, set by the operator on the Development application and not declared, `DEV_DEMO_SLACK_URL` and `DEV_DEMO_WEBHOOK_URL` (below; docs/dashboard.md). Code defaults, not declared: `PORT` 8080, `SMTP_PORT` 2525, `LOG_LEVEL` info.

### Debian security updates in the image

The runtime stage of the `Dockerfile` runs `apt-get install --only-upgrade` for the Debian packages whose security fix the pinned `python:3.14-slim` digest does not carry yet (today `passwd` and `login.defs`, CVE-2026-150246). The upgrade is unpinned: trixie-security keeps only the newest version of a package, so an exact `package=version` pin fails the build as soon as Debian ships the next one.

The three image builds (`docker-build`, `sbom` and `deploy-development` in `ci.yml`) reuse layers from the GitHub Actions build cache (`type=gha`). An unchanged `RUN apt-get ...` line is served from that cache, with the packages of the day the layer was first built, even after Debian has shipped a fix. The build argument `DEBIAN_SECURITY_REFRESH` (a date, declared just above that `RUN` and echoed by it) is the cache key of that layer:

- **When to bump it:** grype in the `sbom` job reports a high or critical vulnerability in a Debian package with a fix in trixie-security, and the fix is not yet in the pinned base digest (or the package is not yet in the upgrade line).
- **How:** in the fix pull request, set `ARG DEBIAN_SECURITY_REFRESH=` to that day's date (`YYYY-MM-DD`) and, if needed, add the package to the `--only-upgrade` list and to the comment above it. Never pin a version and never add a `.grype.yaml` exception for it. The changed line makes `docker-build` run apt again and write the new layer to the cache; `sbom` reads that same layer, so grype scans what was built. After the merge, `deploy-development` builds it once more in the `development` cache scope (a pull request's cache is not visible there) and pushes that digest.
- **When to remove it:** once a Dependabot base digest ships the fixed version, drop the package from the upgrade line. Keep the argument for the next fix.

Build once, promote the same digest still holds: `promote-stage.yml` and `release.yml` never build; they tag and deploy the digest `deploy-development` pushed. The refresh is a source change, so it reaches Stage only through that digest. The alternative, `no-cache-filters` for the runtime stage, was not chosen: every build would run apt on its own, so the image grype scans in `sbom` could differ from the one `docker-build` checked and from the one `deploy-development` pushes, and every merge would produce a new digest for unchanged sources.

## Deployment wiring

- Development: `ce-dev-checkorca.theriark.dev`. Stage: `ce-stg-checkorca.theriark.dev`. No Production.
- `deploy/dokploy.json` declares the runtime (PostgreSQL 16, environment entries by kind, seed accounts). The setup broker's `dokploy_prepare` creates it in Dokploy with generated values that nobody sees, then sets the repository variable `DEPLOY_DEVELOPMENT_ENABLED=true`. It accepts only the kinds `hex32`, `hex64`, `fernet`, `token24`, `postgres_url`, `base_url`, `literal` and `dev_licence` (`tests/test_repository_files.py` pins that); any other kind makes it refuse the whole file. So `DEV_DEMO_SLACK_URL` and `DEV_DEMO_WEBHOOK_URL` (the receivers of the demo data's channels, docs/dashboard.md) are not declared: the operator (Cloud & Infrastructure) sets them by hand on the Development application, as secrets. `dokploy_prepare` keeps existing env values, so they survive a re-run. Until then a merge deploys nothing.
- The Dokploy application ids come from the setup broker's `github_repo_status` and are written into the workflows: `DEV_APPLICATION_ID` `zdq2bYVkPCKllskIYhYQZ` (ci.yml, promote-stage.yml; release.yml reads it only for the dry-run stand-in) and `STAGE_APPLICATION_ID` `fCwRCuJlf50NfQhaLImDx` (promote-stage.yml, release.yml). An id that is empty or malformed makes `deploy-development`, `Promote - Stage` and `Release` refuse before any read or write.
- Dependabot opens its pull requests against `development` (`target-branch` on every entry of `.github/dependabot.yml`). GitHub reads that file from the default branch `main`, so the setting takes effect once the first release has merged it there. `target-branch` applies to version updates only: Dependabot security updates always target the default branch `main`.
- `.github/actions/dokploy-deploy` deploys one `image@sha256` digest to one existing application: it checks that the application carries the expected domain, records the previous image as the rollback target, updates and deploys once (never replays a write), waits for the new deployment, requires two healthy answers and confirms the exact digest. On failure it restores the previous image.

### Container hardening

`docker-compose.yml` runs the web and worker containers with a read-only root file system, a 32 MiB `/tmp` tmpfs (`noexec,nosuid,nodev`), `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]` and `mem_limit: 448m` (the budget of `docs/parsers.md`, Test bench memory); the database gets `no-new-privileges`. The web container is healthy when `GET /healthz` answers 200, the worker when its SMTP listener accepts a TCP connection on `SMTP_PORT` (`app/healthcheck.py`; the image's own health check picks the same by `ROLE`, the web port for `all`). Why and what it protects: `docs/security.md`, Container hardening.

Dokploy runs the image as an Application (a Swarm service, `ROLE=all`). Development and Stage need 448 MiB: the budget counts the 32 MiB `/tmp` of Compose, and the same uploads spool to `/tmp` on the container's layer there. In Dokploy v0.31 an Application has no setting for a read-only root, dropped capabilities, no-new-privileges or a tmpfs mount (its service spec carries the image, environment, mounts, health check, command, ulimits, labels and resources only). The Development and Stage applications must match:

| Setting | Value | Where in Dokploy |
| --- | --- | --- |
| Memory limit | 448 MiB (`469762048` bytes) | Advanced, Resources, Memory Limit |
| Environment | `deploy/dokploy.json`; `MAIL_DOMAIN`, `SMTP_TLS_CERT_FILE`, `SMTP_TLS_KEY_FILE` stay unset (no SMTP port is published there) | Environment |
| Mounts | none (the app keeps no files; `volumes: []` in `deploy/dokploy.json`) | Advanced, Volumes |
| Read-only root, no capabilities, no-new-privileges, `/tmp` tmpfs | not available on a Dokploy Application | none |

What the image gives on Dokploy by itself: the process runs as uid 10001 with no effective capability (a non-root process gets none, and the image has no setuid, setgid or file-capability file through which it could gain one), and every file of the app, its packages and Python belongs to root and is read-only for that user. Writable for it are only `/tmp`, `/var/tmp` and `/run/lock` on the container's own layer, which a new deployment discards. A host-wide `"no-new-privileges": true` in the Docker daemon configuration of the Dokploy host would add the flag to every container there; that is a host decision of the infrastructure operator, not a setting of this repository.

### Secrets and variables (names only)

| Name | Kind | Where | Set by |
| --- | --- | --- | --- |
| `DOKPLOY_URL` | Actions secret | repository | setup broker (`github_repo_setup`) |
| `DOKPLOY_API_KEY` | Actions secret | repository | setup broker |
| `CF_ACCESS_CLIENT_ID` | Actions secret | repository | setup broker |
| `CF_ACCESS_CLIENT_SECRET` | Actions secret | repository | setup broker |
| `DEPLOY_DEVELOPMENT_ENABLED` | Actions variable | repository | setup broker (`dokploy_prepare`) |
| `development`, `stage` | Environments | repository | setup broker |
| `GITHUB_TOKEN` | built in | every run | GitHub |

CI on pull requests needs no secret.

## Metrics (C10-B)

`GET /metrics` (Prometheus text format, `app/ops/metrics.py`) answers six `checkorca_` metrics: `checkorca_messages_received_total` (accepted messages on every channel, duplicates included), `checkorca_results_total{status}`, `checkorca_unmatched`, `checkorca_evaluator_lag_seconds`, `checkorca_notification_failures_total` (final failures after the retry ladder) and `checkorca_heartbeat_age_seconds` (`NaN` before the first tick). The gauges are read from the database on every scrape; the counters live in the process that does the work, so `ROLE=all` (the Dokploy default) shows them all, while the Docker Compose install runs web and worker in two containers and its scrapes see the web side only. Scrape with `Authorization: Bearer <METRICS_TOKEN>`: a missing or wrong token answers 401, and so does every scrape while `METRICS_TOKEN` is empty (the safe default). Every `/metrics` answer carries `Cache-Control: no-store`, like the API's. The token is a secret and never appears in a log line.

## External heartbeat (C10-B)

With `EXTERNAL_HEARTBEAT_URL` set, the worker GETs that URL once every tick (about every minute) while it holds the lock, through the same SSRF guard as the webhook channels (`app/security/ssrf.py`): only public targets unless `ALLOW_PRIVATE_TARGETS` or `OUTBOUND_ALLOWED_HOSTS` allows the host. Point it at a dead-man service (healthchecks.io and the like): the service alerts when Checkorca's pings stop. An empty URL (the default) keeps the watcher off. The URL usually carries its own token in its query, so it is a secret: it never appears in a log line, and a refused target or a failed GET is logged as one readable sentence that names no part of the URL after the host (`app/ops/heartbeat.py`).

## Rollback

Rollback is not a button. Revert the change on `development`; the merge deploys the reverted commit to Development, and the next Gate 2 promotes it. Every deployment summary records the previous image digest. The database is never downgraded in place: migrations stay compatible with the previous release.
