# Receiving alert mail

Phase C11-B. How backup and job alert e-mails reach Checkorca-CE. Every way ends in the same place: the message is checked (size, sender rules), stored once per inbox and parsed by the parser packs ([ingest.md](ingest.md), [parsers.md](parsers.md)). Pick the one that fits the mail system you already have.

| Way | Inbox kind | Fits when |
| --- | --- | --- |
| [MX on a subdomain](#1-mx-on-a-subdomain) | SMTP | you can publish an MX record and open port 25 to the server |
| [A mail rule plus IMAP](#2-a-mail-rule-plus-imap) | IMAP | alerts already arrive in a mailbox you can read with IMAP and a password |
| [A forwarder through the ingest URL](#3-a-forwarder-through-the-ingest-url) | webhook | another system (a mail server script, an automation tool) can make an HTTPS request |
| `.eml` upload | upload | testing a pack, or a one-off mail |

Each inbox has its own address or URL. Use one inbox per source if you want to tell them apart, and set its sender rules (below) to the senders you expect.

## 1. MX on a subdomain

Checkorca's worker runs its own SMTP listener on port 2525 inside the container. It accepts mail only for the addresses of its SMTP inboxes, never relays and sends no bounce ([ingest.md](ingest.md), SMTP listener).

1. Choose a subdomain that only Checkorca uses, for example `alerts.example.com`, and set `MAIL_DOMAIN=alerts.example.com` in `.env` (below; without it the host of `BASE_URL` is used). Inbox addresses are `<code>@alerts.example.com`, where the code is 24 random letters and digits.
2. Publish an MX record for the subdomain that points at the server: `alerts.example.com. MX 10 checkorca.example.com.` Leave the MX records of your main domain alone.
3. Let port 25 reach the listener: map it to the worker's port 2525 (`"0.0.0.0:25:2525"`, below) and open it in the firewall. Publish it on IPv4 or with host networking: the per-sender limits see the TCP peer address, and a proxy that hides it puts every sender into one shared limit.
4. For TLS, mount a certificate and key into the worker and set `SMTP_TLS_CERT_FILE` and `SMTP_TLS_KEY_FILE`; the listener then offers STARTTLS. Without them it speaks plain SMTP, and the alert mails cross the internet unencrypted on the last hop. The worker runs as uid 10001, so that user must be able to read both files; the worker refuses to start when one is missing or unreadable.
5. Create an SMTP inbox in the web app and point the backup tool's alert recipient at its address.

`docker-compose.yml` passes `MAIL_DOMAIN`, `SMTP_TLS_CERT_FILE` and `SMTP_TLS_KEY_FILE` through from `.env` to both the web and the worker container; all three are empty unless you set them. Add them to `.env`:

```sh
MAIL_DOMAIN=alerts.example.com
SMTP_TLS_CERT_FILE=/certs/fullchain.pem
SMTP_TLS_KEY_FILE=/certs/privkey.pem
```

The two file settings are paths inside the container, so the certificate folder still has to be mounted into the worker, and port 25 mapped. Add a `docker-compose.override.yml` next to `docker-compose.yml` (Compose reads it automatically; `!override` replaces the `2525:2525` mapping and needs Compose 2.24 or later):

```yaml
services:
  worker:
    volumes:
      - ./certs:/certs:ro
    ports: !override
      - "0.0.0.0:25:2525"
```

Then run `docker compose up -d --wait`. The containers' root file system is read-only (only `/tmp` is writable, [security.md](security.md)), so the certificate must come in through a mount like this one; a renewed certificate in `./certs` is read when the worker restarts (`docker compose restart worker`). Set the TLS settings together or not at all: with only one of them, or with a file the worker (uid 10001) cannot read, the worker refuses to start and says why in its log (`docker compose logs worker`).

Many home and business connections block port 25. If yours does, use way 2 or 3.

## 2. A mail rule plus IMAP

When the alerts already land in a mailbox (a shared `backups@` mailbox, say), add a rule there that moves or copies them into a folder of their own, and let Checkorca poll that folder.

1. In the mail system, create the folder (for example `Checkorca`) and a rule that files the backup tools' mails into it.
2. In Checkorca create an IMAP inbox: host, port (993), user name, password, folder, and how often to poll (default every 5 minutes). The password is stored encrypted and never shown again ([security.md](security.md)).
3. Checkorca reads only unseen messages, at most 50 per poll, and marks each one Seen after it stored it. Messages it already has are recognised and stored once.

Use a mailbox account that can read only what Checkorca needs. TLS on port 993 checks the server's certificate against the system's trusted certificates. With TLS off, Checkorca speaks plain IMAP without STARTTLS: the password crosses the network in clear text at every poll, and so do the mails it reads. Anyone on the path can read both, and the password usually opens the whole mailbox. Turn TLS off only for a server on a trusted network of your own, as for an e-mail channel's relay without STARTTLS ([security.md](security.md#the-smtp-relay-is-not-filtered)).

The host may be a name, a public address or one of your own network; a link-local or cloud metadata address (such as `169.254.169.254`) is refused, and so is a name that resolves to one ([security.md](security.md#the-imap-host-of-an-inbox)).

**Microsoft 365 and Exchange Online:** Microsoft has turned off password sign-in (basic authentication) for IMAP in Exchange Online, and IMAP there needs OAuth 2.0. The Community Edition does not have OAuth sign-in for IMAP. With Microsoft 365, use an Exchange mail flow rule or an Outlook rule that forwards the alerts to an SMTP inbox address (way 1) or to a forwarder (way 3). Google Workspace and Gmail accounts behave the same way where password sign-in for IMAP is off: forward instead.

## 3. A forwarder through the ingest URL

Any system that can make an HTTPS request can deliver a raw message:

```sh
curl -fsS -X POST \
  -H "Authorization: Bearer $CHECKORCA_INBOX_TOKEN" \
  -H "Content-Type: message/rfc822" \
  --data-binary @alert.eml \
  https://checkorca.example.com/api/v1/ingest/email/<inbox code>
```

1. Create a webhook inbox. Its token (`chki_…`) is shown once: store it with the forwarder, like a password. Rotating it under the inbox stops the old one at once.
2. The body is the whole message as received (RFC 822), at most 5 MB, with `From`, `Subject`, `Date` and `Message-ID` headers. The answer is 202 with the stored message id, also for a message Checkorca already has (`"duplicate": true`).
3. A mail server that can pipe a message to a command (a Postfix transport, a Sieve or procmail rule) can run the `curl` above for each alert. An ingest-scope API token works as well and can deliver to any SMTP or webhook inbox.

Each token has 120 requests a minute; above that the answer is 429 with `Retry-After`.

## Sender rules (every inbox)

- **Allowed senders**: list the sender addresses (`alerts@backup.example.com`) or domains (`@backup.example.com`) of your tools. Every address in the `From` header must be listed; subdomains are not included. An empty list accepts any sender.
- **Require a DKIM pass**: the topmost `Authentication-Results` header must report `dkim=pass` for the `From` domain or a parent domain of it. Use it for an IMAP mailbox or a forwarder behind a mail server that checks DKIM and writes that header. Do not rely on it for mail that reaches Checkorca's own SMTP listener directly: a sender can write that header itself ([security.md](security.md), spoofing).

A refused message is not stored; the sender gets a fixed answer that names no address.

## Limits to know

- Checkorca does not send mail through these inboxes and keeps no outgoing mail queue; it receives only.
- 5 MB per message, at most 256 KB of headers.
- An inbox address is a secret of sorts: anyone who knows it can deliver mail to it (within the sender rules). If one leaks, create a new inbox, move the tools to it and delete the old one, which stops its address at once. A webhook inbox can rotate its token instead.
- What a message becomes depends on the parser packs. A mail no pack claims is kept and listed under Messages as unmatched; nothing is guessed.
