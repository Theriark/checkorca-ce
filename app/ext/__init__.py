"""The extension API of Checkorca-CE, frozen at EXTENSION_API_LEVEL 1
(phase C12, rnd-report-2 5.3; docs/extension-api.md).

Every seam is a typing Protocol with a CE default, in its own module:

| Seam | Module | CE default |
| --- | --- | --- |
| AccessPolicy | app/access | AllowAllPolicy |
| AuthProvider | auth.py | none (password sign-in) |
| AuditSink | audit.py | DatabaseAuditSink |
| TicketSink | tickets.py | none |
| EventSubscriber | events.py | the notification queue only |
| ChannelKind | notifications.py | email, slack, teams, webhook |
| EscalationPolicy | notifications.py | AllAtOnce |
| SuppressionProvider | suppression.py | NoSuppression |
| ParserPackSource | parsers.py | TablePackSource |
| MailboxConnector | ingest.py | the IMAP connector |
| ResultSource | ingest.py | none (results API and ping URLs) |
| RetentionPolicy | retention.py | RetainBySettings |
| ReportRenderer | reports.py | the digest renderer |
| UiExtension | ui.py | none |
| EntitlementView | entitlements.py | CommunityEntitlements |

The in-process events (FlipCreated, OccurrenceChanged, NotificationSent;
events.py) are part of the API. Plugins come from the entry-point group
checkorca.plugins (loader.py). The names below can be imported from app.ext;
they load on first use, so importing app.ext stays cheap and free of cycles.
"""

from importlib import import_module
from typing import Any, Final

# The level a plugin must be built for; GET /api/v1/edition and system/status
# report it. A change to a seam, an event or the registry raises it.
EXTENSION_API_LEVEL: Final = 1

_SEAMS: Final = {
    "AccessPolicy": "app.access",
    "AllowAllPolicy": "app.access",
    "AuthProvider": "app.ext.auth",
    "ExternalIdentity": "app.ext.auth",
    "AuditSink": "app.ext.audit",
    "AuditRecord": "app.ext.audit",
    "DatabaseAuditSink": "app.ext.audit",
    "TicketSink": "app.ext.tickets",
    "EventSubscriber": "app.ext.events",
    "FlipCreated": "app.ext.events",
    "OccurrenceChanged": "app.ext.events",
    "NotificationSent": "app.ext.events",
    "ChannelKind": "app.ext.notifications",
    "EscalationPolicy": "app.ext.notifications",
    "AllAtOnce": "app.ext.notifications",
    "SuppressionProvider": "app.ext.suppression",
    "NoSuppression": "app.ext.suppression",
    "ParserPackSource": "app.ext.parsers",
    "TablePackSource": "app.ext.parsers",
    "MailboxConnector": "app.ext.ingest",
    "ResultSource": "app.ext.ingest",
    "RetentionPolicy": "app.ext.retention",
    "RetainBySettings": "app.ext.retention",
    "ReportRenderer": "app.ext.reports",
    "UiExtension": "app.ext.ui",
    "EntitlementView": "app.ext.entitlements",
    "CommunityEntitlements": "app.ext.entitlements",
    "PluginRegistry": "app.ext.loader",
    "Extensions": "app.ext.loader",
    "load_extensions": "app.ext.loader",
}

__all__ = ["EXTENSION_API_LEVEL", *_SEAMS]


def __getattr__(name: str) -> Any:
    module = _SEAMS.get(name)
    if module is None:
        raise AttributeError(f"module 'app.ext' has no attribute {name!r}")
    return getattr(import_module(module), name)
