"""Answers of GET /api/v1/edition and GET /api/v1/edition/licences (C12-B)."""

from typing import Literal

from pydantic import BaseModel

from app.access import Role
from app.ext.ui import UiPlacement


class UiExtensionOut(BaseModel):
    """A page a plugin adds to the web app (app/ext/ui.py)."""

    id: str
    title: str
    script: str
    placement: UiPlacement
    min_role: Role


class PluginOut(BaseModel):
    """One entry of the checkorca.plugins group. status is loaded or refused;
    detail says why a plugin was refused (one sentence)."""

    name: str
    package: str | None
    version: str | None
    extension_api_level: int | None
    status: Literal["loaded", "refused"]
    detail: str | None
    ui_extensions: list[UiExtensionOut]


class EditionOut(BaseModel):
    """The running edition (community in CE), the extension API level it
    provides and every installed plugin, loaded or refused."""

    edition: str
    extension_api_level: int
    plugins: list[PluginOut]


type NoticeName = Literal["LICENSE", "NOTICE", "THIRD_PARTY_NOTICES"]


class LicenceNotice(BaseModel):
    """One licence file of the install: name is LICENSE, NOTICE or
    THIRD_PARTY_NOTICES, text its whole content."""

    name: NoticeName
    text: str
