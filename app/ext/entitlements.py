"""The EntitlementView seam (rnd-report-2 5.3): which edition runs and which
of its features it unlocks.

CE is the community edition: CommunityEntitlements answers edition
"community" and no edition feature. Nothing in CE asks it before it does
something (E-1): nothing verifies a licence or reminds of one, and no
entitlement turns a CE feature off. An edition registers its own view
(app/ext/loader.py) and asks it only for its own features. GET
/api/v1/edition reports the edition.
Frozen in phase C12 (EXTENSION_API_LEVEL 1).
"""

from typing import Protocol


class EntitlementView(Protocol):
    """The running edition and its features."""

    # community, or the edition a plugin provides.
    edition: str

    def allows(self, feature: str) -> bool:
        """Whether the edition's feature is unlocked. CE features are never
        asked about: they are always on."""
        ...


class CommunityEntitlements:
    """CE: the community edition, with no edition feature."""

    edition = "community"

    def allows(self, feature: str) -> bool:
        return False
