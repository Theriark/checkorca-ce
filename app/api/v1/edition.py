"""edition: which edition runs, its extension API level and plugins, and the
licence notices of the install (phase C12-B, legal R-3).

Admins, technicians and API tokens of scope read. CE answers edition
community. Nothing here checks a licence or limits a feature (E-1): the
answer only reports. The notices are the files next to the app: LICENSE and
NOTICE (also in a source checkout) and THIRD_PARTY_NOTICES (written when the
image is built, Dockerfile); a file that is not there is left out.
"""

import asyncio
from functools import cache
from pathlib import Path
from typing import Final

from fastapi import APIRouter

from app.api.deps import ReaderDep, ServicesDep
from app.api.v1.edition_schemas import (
    EditionOut,
    LicenceNotice,
    NoticeName,
    PluginOut,
    UiExtensionOut,
)
from app.ext import EXTENSION_API_LEVEL

router = APIRouter(prefix="/edition", tags=["edition"])

# The folder that holds the app package: /srv/checkorca in the image.
NOTICES_DIR: Final = Path(__file__).resolve().parents[3]
NOTICE_FILES: Final[tuple[NoticeName, ...]] = (
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES",
)


@cache
def read_notices(folder: Path) -> tuple[LicenceNotice, ...]:
    """The notice files of folder, in NOTICE_FILES order; read once per
    process, as they do not change while it runs."""
    notices = []
    for name in NOTICE_FILES:
        path = folder / name
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            notices.append(LicenceNotice(name=name, text=text))
    return tuple(notices)


@router.get("")
async def edition(principal: ReaderDep, services: ServicesDep) -> EditionOut:
    """The edition, the extension API level and the plugins (loaded or
    refused, with the reason)."""
    extensions = services.extensions
    return EditionOut(
        edition=extensions.edition,
        extension_api_level=EXTENSION_API_LEVEL,
        plugins=[
            PluginOut(
                name=plugin.name,
                package=plugin.package,
                version=plugin.version,
                extension_api_level=plugin.extension_api_level,
                status=plugin.status,
                detail=plugin.detail,
                ui_extensions=[
                    UiExtensionOut(
                        id=page.id,
                        title=page.title,
                        script=page.script,
                        placement=page.placement,
                        min_role=page.min_role,
                    )
                    for page in plugin.ui_extensions
                ],
            )
            for plugin in extensions.plugins
        ],
    )


@router.get("/licences")
async def licences(principal: ReaderDep) -> list[LicenceNotice]:
    """The licence notices of the install: LICENSE, NOTICE and, in the image,
    THIRD_PARTY_NOTICES (every third-party package with its licence text)."""
    return list(await asyncio.to_thread(read_notices, NOTICES_DIR))
