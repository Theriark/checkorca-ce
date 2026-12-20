"""The UiExtension manifest (rnd-report-2 5.3): pages an edition adds to the
web app.

A plugin registers one UiExtension per page. The web app reads them from
GET /api/v1/edition (each plugin's ui_extensions) and adds a navigation entry
that loads the page's script, an ES module the plugin serves from its own API
router (mounted under /api/v1/ext/<plugin>/, app/ext/loader.py); the core
pages never change for it. CE ships no UI
extension. Frozen in phase C12 (EXTENSION_API_LEVEL 1).
"""

import re
from dataclasses import dataclass
from typing import Final, Literal

from app.access import Role

# A page id: lower case letters, digits and hyphens, at most 40 characters.
UI_ID: Final = re.compile(r"[a-z][a-z0-9-]{0,39}")
# Where a page's entry may appear in the navigation.
type UiPlacement = Literal["main", "settings"]


@dataclass(frozen=True, slots=True)
class UiExtension:
    """One page of an edition.

    id names the page (its route is /ext/<id>); title is the navigation text;
    script is the path of its ES module, which must lie under
    /api/v1/ext/ so the Content-Security-Policy's script-src 'self' allows
    it; min_role hides it from technicians when admin.
    """

    id: str
    title: str
    script: str
    placement: UiPlacement = "main"
    min_role: Role = "technician"

    def __post_init__(self) -> None:
        if UI_ID.fullmatch(self.id) is None:
            raise ValueError("a UI extension id is 1 to 40 of a-z, 0-9 and -")
        if not self.title.strip() or len(self.title) > 60:
            raise ValueError("a UI extension title is 1 to 60 characters")
        if not self.script.startswith("/api/v1/ext/") or ".." in self.script:
            raise ValueError("a UI extension script lies under /api/v1/ext/")
