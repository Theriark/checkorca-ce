# Extension API (level 1)

Phase C12-B. The extension API is how another edition, or a plugin of your own, adds to Checkorca-CE without changing it: every place where behaviour can be replaced or extended is a seam, a typing `Protocol` in `app/ext` with a CE default. The API is frozen at **level 1** (`EXTENSION_API_LEVEL` in `app/ext/__init__.py`). A change to a seam, an event, a record the seams pass or the registry raises the level; `tests/plugins/test_extension_seams.py` pins all of them and fails on any change.

CE itself never asks for a licence and turns no feature off (E-1): the API only adds. Without a plugin, CE runs on its defaults.

## The seams

| Seam | Module | What it decides | CE default |
| --- | --- | --- | --- |
| `AccessPolicy` | `app/access` | every repository call, and which rows a list shows | `AllowAllPolicy`: roles are checked on the routes |
| `AuthProvider` | `app/ext/auth.py` | sign-in through another identity system | none: e-mail and password ([auth.md](auth.md)) |
| `AuditSink` | `app/ext/audit.py` | where audit events go, in the caller's transaction | `DatabaseAuditSink`: the `audit_event` table |
| `TicketSink` | `app/ext/tickets.py` | a ticket for a job that turned failing or missed | none |
| `EventSubscriber` | `app/ext/events.py` | reactions to the in-process events | the notification queue only |
| `ChannelKind` | `app/ext/notifications.py` | one way to deliver a notification | email, slack, teams, webhook ([notifications.md](notifications.md)) |
| `EscalationPolicy` | `app/ext/notifications.py` | which channel hears about a flip, and when | `AllAtOnce` |
| `SuppressionProvider` | `app/ext/suppression.py` | planned maintenance windows | `NoSuppression` |
| `ParserPackSource` | `app/ext/parsers.py` | the packs that parse mail | `TablePackSource`: the enabled packs |
| `MailboxConnector` | `app/ext/ingest.py` | reading a mailbox (inbox kind `imap`) | the IMAP connector |
| `ResultSource` | `app/ext/ingest.py` | runs that do not arrive as e-mail | none: the results API and ping URLs |
| `RetentionPolicy` | `app/ext/retention.py` | how long data is kept | `RetainBySettings` ([data-protection.md](data-protection.md)) |
| `ReportRenderer` | `app/ext/reports.py` | how the morning digest reads | the digest renderer |
| `UiExtension` | `app/ext/ui.py` | a page added to the web app (a manifest, not a protocol) | none |
| `EntitlementView` | `app/ext/entitlements.py` | the running edition and its own features | `CommunityEntitlements`: edition `community`, no feature |

Each module's docstring is the contract: what the seam is called with, in which transaction, what it must never do (log a secret, block the tick) and what happens when it raises. Every name can be imported from `app.ext` (`from app.ext import AuditSink`).

## In-process events

The evaluator and the dispatcher raise three events, delivered inside the worker after the transaction that made them has committed (`app/ext/events.py`). Their fields are part of the API:

| Event | Fields | Raised by |
| --- | --- | --- |
| `FlipCreated` | `flip_id`, `job_id`, `client_id`, `from_state`, `to_state`, `reason`, `at` | the evaluator, when a job changes state |
| `OccurrenceChanged` | `job_id`, `scheduled_for`, `old_state`, `new_state`, `at` | the evaluator, for each occurrence it writes or removes |
| `NotificationSent` | `notification_id`, `flip_id`, `channel_id`, `status` | the dispatcher, for each notification about a flip |

A subscriber gets each event once, in order, within 10 seconds; one that raises or takes longer is logged with its name and the event type (never the event's content) and skipped. A ticket sink gets the `FlipCreated` events to `failing` or `missed` the same way.

## Writing a plugin

A plugin is an installed Python distribution that names an object in the entry-point group `checkorca.plugins`:

```toml
[project.entry-points."checkorca.plugins"]
example = "example_plugin"
```

The object, here the module `example_plugin`, has the level it was built for and a `register` function:

```python
EXTENSION_API_LEVEL = 1


def register(registry):
    registry.add_event_subscriber(MySubscriber())
    registry.add_channel_kind(MyPagerKind())
```

`tests/plugins/noop_plugin` is the smallest one. The registry (`app/ext/loader.py`, `PluginRegistry`) has one method per part:

- set once over all plugins: `set_access_policy`, `set_audit_sink`, `set_escalation_policy`, `set_suppression_provider`, `set_parser_pack_source`, `set_mailbox_connector` (kind `imap` only), `set_retention_policy`, `set_report_renderer`, `set_entitlements`;
- added by any plugin: `add_auth_provider`, `add_ticket_sink`, `add_event_subscriber`, `add_channel_kind` (a new name; the CE kinds cannot be replaced), `add_result_source`, `add_ui_extension`, `add_api_router` (routes served under `/api/v1/ext/<plugin name>/`, guarded by the router itself).

The web app and the worker each read the group once when they start. A plugin is **refused**, with one error log line and without stopping Checkorca, when:

- it was built for another level (`plugin example (example-plugin 1.0) refused: it was built for extension API level 2; this is level 1; Checkorca-CE runs without it`); its `register` is never called;
- it cannot be imported, has no `register`, or its `register` raises; also when the import or `register` exits (`SystemExit`, such as `sys.exit()` or argparse reading Checkorca's own arguments), so no plugin can stop Checkorca at start-up;
- it sets a part another plugin set, adds a channel kind that exists or a page id another plugin added;
- its name is not 1 to 40 of `a-z`, `0-9`, `_` and `-`, or another plugin has the same name.

Nothing a refused plugin registered is used. A plugin that sets an `AccessPolicy` is trusted with every repository call: install only plugins you trust, like any other software on the server.

## Edition and licences

`GET /api/v1/edition` (admins, technicians and API tokens of scope read) answers `EditionOut`:

```json
{
  "edition": "community",
  "extension_api_level": 1,
  "plugins": [
    {
      "name": "example",
      "package": "example-plugin",
      "version": "1.0.0",
      "extension_api_level": 1,
      "status": "loaded",
      "detail": null,
      "ui_extensions": [
        {"id": "reports", "title": "Reports", "script": "/api/v1/ext/example/reports.js", "placement": "main", "min_role": "technician"}
      ]
    }
  ]
}
```

`plugins` lists every entry of the group, loaded or refused (`PluginOut`; `detail` says why a plugin was refused). CE without plugins answers `"plugins": []`. `edition` comes from the `EntitlementView`.

`GET /api/v1/edition/licences` (the same readers) answers a list of `LicenceNotice` (`name`, `text`): `LICENSE`, `NOTICE` and, in the container image, `THIRD_PARTY_NOTICES` with every third-party package and its licence text ([licences.md](licences.md)). A file that is not there (a source checkout has no `THIRD_PARTY_NOTICES`) is left out. `system/status` reports the same `extension_api_level`.

### Web pages

The web app reads `ui_extensions` from `GET /api/v1/edition` once a user is signed in (`frontend/src/plugins/PluginHost.tsx`). It uses the pages of loaded plugins only and shows each one the user's role may open (`min_role` `admin` hides it from technicians): placement `main` in the sidebar, `settings` in the Settings sub-navigation. The page lives at `/ext/<id>`; it imports `script` as an ES module, which must export

```js
export function mount(element, context) {
  // context: { user: { email, role }, theme: 'light' | 'dark', apiBase: '/api/v1/ext/<plugin>/' }
  // draw into element; optionally return a function that runs when the page is left
}
```

A script that does not load shows an error with a retry; one without `mount` says so. The Edition page (`/settings/edition`) lists every plugin with its version, level and status, and the reason for a refused one; the Licences page (`/settings/licences`) shows the notices below.

The schemas are in `app/api/v1/edition_schemas.py`; the web app's types come from `docs/openapi.json` (`components["schemas"]["EditionOut"]`, `PluginOut`, `UiExtensionOut` and `LicenceNotice` in `frontend/src/api/schema.d.ts`).
