# Quick start with Docker Compose

Phase C11-B. From an empty folder to the first result in about five minutes on a machine that already has Docker with the Compose plugin. This is a test install: for a server that receives real alert mail, read [receiving-mail.md](receiving-mail.md), [security.md](security.md) and [backup-restore.md](backup-restore.md) next.

## What you need

- Docker Engine with the Compose plugin (`docker compose version`).
- Free ports 8080 (web app and API) and 2525 (the worker's SMTP listener) on the machine.
- A browser on the same machine. The session cookie is `Secure`, so sign-in works only on `localhost` or over HTTPS ([auth.md](auth.md)); for another machine, put the app behind a TLS proxy first.

## 1. Get the code and write `.env`

```sh
git clone https://github.com/Theriark/checkorca-ce.git
cd checkorca-ce
```

Create `.env` next to `docker-compose.yml` with four values of your own:

```sh
cat > .env <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 24)
SECRET_KEY=$(openssl rand -hex 32)
FERNET_KEY=$(python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')
BASE_URL=http://localhost:8080
EOF
chmod 600 .env
```

- `POSTGRES_PASSWORD` becomes part of the database URL, so keep it URL-safe (hex is).
- `SECRET_KEY` (at least 32 characters) protects sessions and API tokens; `FERNET_KEY` encrypts the stored credentials (IMAP passwords, channel secrets). Keep both in your password manager: a backup cannot be used without them ([backup-restore.md](backup-restore.md)).

## 2. Start it

```sh
docker compose up -d --build --wait
curl http://localhost:8080/readyz
```

`--wait` returns when the database, the web container and the worker are healthy. The web container applies the database migrations before it opens port 8080. `/readyz` answers 200 once the worker has ticked (up to a minute).

## 3. Create the first admin

Open `http://localhost:8080`. With no user yet, the app shows the first-run page: enter your e-mail address and a password of 12 to 128 characters. You are signed in as the admin. An admin adds further users (admin or technician) under **Settings > Users**, and creates API tokens for scripts under **Settings > API tokens**; a token's value is shown once, when it is created ([auth.md](auth.md)).

## 4. Send a first result

Two ways that need nothing else:

- **A ping.** Create a client and a job (Clients, then the job's schedule, for example daily at 22:00). The job page shows its ping URL. Call it when the job ends:

  ```sh
  curl -fsS http://localhost:8080/api/v1/ping/<the job's ping token>
  curl -fsS http://localhost:8080/api/v1/ping/<the job's ping token>/fail   # a failed run
  ```

- **A test mail.** Create an inbox of kind SMTP under Inboxes. Its address is `<code>@localhost` here (the host of `BASE_URL`, or `MAIL_DOMAIN` when set). `scripts/smoke.sh` shows a complete example that sends one synthetic message to port 2525; or upload a saved `.eml` file: Inboxes, then Messages, then Upload .eml.

The mail goes through the parser packs ([parser-packs.md](parser-packs.md)). A result whose job Checkorca does not know waits under Unmatched, where you bind it to a job or create the job from it.

## 5. What to read next

- Get real alert mail in: [receiving-mail.md](receiving-mail.md).
- Teach it a tool it does not know yet: [pack-authoring.md](pack-authoring.md).
- Notifications by e-mail, Slack, Teams or webhook: [notifications.md](notifications.md).
- Backups of Checkorca itself and upgrades: [backup-restore.md](backup-restore.md), [upgrade.md](upgrade.md).
- What it protects and what it does not: [security.md](security.md), [data-protection.md](data-protection.md).

## Stop, start, remove

```sh
docker compose stop          # stop, keep the data
docker compose up -d --wait  # start again
docker compose down          # remove the containers, keep the database volume
docker compose down -v       # remove everything, the database included
```
