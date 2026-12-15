# Writing a parser pack

Phase C11-B. A parser pack teaches Checkorca-CE to read the alert mails of one tool: which mails are its own, which job and client a mail is about, and whether the run succeeded. This guide walks through writing one for a tool the built-in packs ([parser-packs.md](parser-packs.md)) do not know. The full reference of the format and the engine is [parsers.md](parsers.md).

## Before you start

- Collect three or more real alert mails of the tool: a success, a failure and, if the tool sends them, a warning. Save them as `.eml` files (in most mail programs: Save as, or drag the message to a folder).
- Look at what stays the same in every mail of the tool (sender, subject words, a line in the body) and where the job name, the client and the result are written.
- Write packs from mails you received yourself or from the vendor's public documentation. Before a mail leaves your organisation (in a pull request, an issue or a test fixture), replace client names, host names, addresses and anything secret with placeholder values (`example.com`, `192.0.2.10`, fictional companies).

## 1. Start from the smallest pack

```yaml
id: example-backup            # lower case; the file name when it is shipped
version: 1                    # raise by one with every change
vendor: Example Backup
status: unverified
match:
  all:
    - from: '@backup\.example\.com$'
  any:
    - subject: '(?i)\bbackup job\b'
extract:
  job_name: {regex: 'Job name: (?P<name>[^\n]+)'}
  client_hint: {regex: 'Customer: (?P<client>[^\n]+)'}
status_rules:
  - {status: failed, regex: '(?i)\b(failed|error)\b', in: subject}
  - {status: warning, regex: '(?i)\bwarning\b', in: subject}
  - {status: success, regex: '(?i)\b(success|completed)\b', in: subject}
```

- **match** decides which mails are the pack's. Every `all` condition and at least one `any` condition must match. Give at least two conditions (sender and subject, say): the fallback pack `generic-keywords` claims many backup mails with one condition, and the pack with more matching conditions wins. A tie between packs leaves the mail unmatched rather than guessing.
- **extract** reads values with a regular expression that has exactly one named group. `job_name` is what Checkorca matches against your jobs; `client_hint` helps when several clients have a job of the same name.
- **status_rules** are tried in order; the first that matches gives the status. Put failure first. A mail that no rule matches is `unknown`, which never counts as a success.

Regular expressions use Python's syntax with inline flags (`(?i)` for case-insensitive, `(?m)` for multi-line). Write them in single quotes so backslashes stay as written.

## 2. Try it on the test bench

In the web app, open the parser packs, create a custom pack, paste the YAML and upload one of your `.eml` files to the test bench. The bench shows:

- which packs claimed the mail and their scores, so you see whether yours wins;
- the values it read, highlighted in the mail, and the status rule that matched;
- the issues of a pack that does not load, each with the line it is about.

The bench runs in a separate process with time limits, so a slow pattern cannot slow down the worker. Try every mail you collected, including ones from other tools: your pack must not claim those.

## 3. Make the patterns safe

Every pattern gets at most 50 ms per mail and one mail at most 5 seconds over all packs. A pattern that runs out of time fails that mail, or, while packs compete for the mail, takes only your pack out of the competition for it (the message then lists your pack under skipped packs). To stay well inside the limits:

- bound what you read: `(?P<name>\S[^\r\n]{0,199})` instead of `(?P<name>.*)`;
- prefer possessive quantifiers for spaces (`[ \t]*+`);
- avoid nested repetition such as `(\w+\s?)+`.

## 4. Digest mails

Some tools send one mail with many jobs. Add `split` with a pattern that starts each record (`split: {record: '(?m)^Job: '}`); every record then gives its own result, and `extract` and `status_rules` apply per record. At most 200 records per mail.

## 5. Use it

Save the pack and enable it; the worker uses it from its next tick (within a minute). Mails that were unmatched before stay as they are: send a new one, or upload the old `.eml` again to an upload inbox, to see it parsed.

A custom pack can be exported as a YAML file and imported on another Checkorca-CE install. Raise `version` with every change; the server refuses a changed pack whose version did not rise.

## 6. Share it

To ship a pack with Checkorca-CE, open a pull request that adds `app/parsers/packs/<id>.yaml` and its fixtures in `app/parsers/packs/fixtures/<id>/`: one `<name>.eml` and one `<name>.expected.json` per fixture, written from the vendor's public documentation (`origin: public-documentation`) or cleaned as described above (`origin: real`). The test suite runs every fixture against every built-in pack, so a pack that would steal other tools' mail fails there. How a pack becomes `verified` is in [parser-packs.md](parser-packs.md).

## Limits to know

- A pack reads text: the subject, sender, recipients and the visible text of the body (HTML is turned into text). It does not read attachments or images.
- Times without a time zone take the zone of the mail's `Date` header, else UTC; a time that cannot be read is left empty.
- A `format` without a year (such as `%d %b %H:%M` for `31 Dec 23:50`) gets its year from the time Checkorca received the mail, not from the sender's `Date` header (a device with a wrong clock does not move it). Of the next, the same and the previous year, the latest that puts the time at most one day after the mail was received is used: a mail received on 1 January about 31 December gets last year's date, and a mail received at 23:35 on 31 December about `1 Jan 00:30` gets next year's. A year without 29 February is skipped; if none of the three fits, the time is left empty. On the test bench, where a pasted mail has no received time, its `Date` header counts, else the current time. Give the year in the format (`%Y`) whenever the mail shows it.
- A pack decides from what the mail says. A mail that reports success for a backup that did not really work is recorded as a success; Checkorca's own check is that every expected run reports at all.
