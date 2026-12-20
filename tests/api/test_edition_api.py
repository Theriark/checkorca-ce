"""edition and edition/licences (phase C12-B): the edition, the extension API
level, the plugins and the licence notices, for sessions and read tokens."""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.api.v1 import edition
from app.db.models import AppUser
from app.ext.loader import PluginInfo, load_extensions
from app.ext.ui import UiExtension
from app.main import create_app
from app.settings import load_settings
from helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF_HEADER,
    TECHNICIAN_EMAIL,
    TECHNICIAN_PASSWORD,
    FakeClock,
    another_browser,
    running,
    sign_in,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def notices(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A notices folder of the test's own, and a fresh cache."""
    monkeypatch.setattr(edition, "NOTICES_DIR", tmp_path)
    edition.read_notices.cache_clear()
    yield tmp_path
    edition.read_notices.cache_clear()


async def test_ce_answers_the_community_edition_without_plugins(
    client: httpx.AsyncClient, admin: AppUser
) -> None:
    await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    answer = await client.get("/api/v1/edition")
    assert answer.status_code == 200
    assert answer.json() == {
        "edition": "community",
        "extension_api_level": 1,
        "plugins": [],
    }


async def test_a_technician_and_a_read_token_may_read_it(
    app: FastAPI, client: httpx.AsyncClient, admin: AppUser, technician: AppUser
) -> None:
    csrf = await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    created = await client.post(
        "/api/v1/tokens",
        json={"label": "Wallboard", "scope": "read"},
        headers={CSRF_HEADER: csrf},
    )
    bearer = {"Authorization": f"Bearer {created.json()['token']}"}
    async with another_browser(app) as reader:
        for path in ("/api/v1/edition", "/api/v1/edition/licences"):
            assert (await reader.get(path)).status_code == 401
            assert (await reader.get(path, headers=bearer)).status_code == 200
    async with another_browser(app) as tech:
        await sign_in(tech, TECHNICIAN_EMAIL, TECHNICIAN_PASSWORD)
        assert (await tech.get("/api/v1/edition")).status_code == 200


async def test_the_plugins_are_listed_loaded_or_refused(
    db_engine: object, admin: AppUser, clock: FakeClock
) -> None:
    page = UiExtension("reports", "Reports", "/api/v1/ext/example/reports.js")

    class Good:
        EXTENSION_API_LEVEL = 1

        def register(self, registry: object) -> None:
            registry.add_ui_extension(page)  # type: ignore[attr-defined]

    class Newer:
        EXTENSION_API_LEVEL = 2

        def register(self, registry: object) -> None:
            raise AssertionError("never called")

    class Entry:
        def __init__(self, name: str, plugin: object) -> None:
            self.name, self.plugin, self.dist = name, plugin, None

        def load(self) -> object:
            return self.plugin

    extensions = load_extensions([Entry("example", Good()), Entry("newer", Newer())])  # type: ignore[list-item]
    application = create_app(
        load_settings(), static_dir=None, clock=clock, extensions=extensions
    )
    async with running(application) as client:
        await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
        answer = (await client.get("/api/v1/edition")).json()
    assert answer["edition"] == "community"
    assert answer["plugins"] == [
        {
            "name": "example",
            "package": None,
            "version": None,
            "extension_api_level": 1,
            "status": "loaded",
            "detail": None,
            "ui_extensions": [
                {
                    "id": "reports",
                    "title": "Reports",
                    "script": "/api/v1/ext/example/reports.js",
                    "placement": "main",
                    "min_role": "technician",
                }
            ],
        },
        {
            "name": "newer",
            "package": None,
            "version": None,
            "extension_api_level": 2,
            "status": "refused",
            "detail": "it was built for extension API level 2; this is level 1",
            "ui_extensions": [],
        },
    ]
    assert isinstance(extensions.plugins[0], PluginInfo)


async def test_the_licences_are_the_notice_files_in_order(
    client: httpx.AsyncClient, admin: AppUser, notices: Path
) -> None:
    (notices / "NOTICE").write_text("Checkorca-CE\nnotice text\n")
    (notices / "LICENSE").write_text("MIT License\n")
    (notices / "THIRD_PARTY_NOTICES").write_text("example 1.0\nLicence: MIT\n")
    await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    answer = await client.get("/api/v1/edition/licences")
    assert answer.status_code == 200
    assert answer.json() == [
        {"name": "LICENSE", "text": "MIT License\n"},
        {"name": "NOTICE", "text": "Checkorca-CE\nnotice text\n"},
        {"name": "THIRD_PARTY_NOTICES", "text": "example 1.0\nLicence: MIT\n"},
    ]


async def test_a_missing_notice_file_is_left_out(
    client: httpx.AsyncClient, admin: AppUser, notices: Path
) -> None:
    (notices / "NOTICE").write_text("notice\n")
    await sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    answer = await client.get("/api/v1/edition/licences")
    assert answer.json() == [{"name": "NOTICE", "text": "notice\n"}]


def test_a_checkout_serves_its_own_license_and_notice() -> None:
    """Outside the image the folder is the repository: LICENSE and NOTICE."""
    assert edition.NOTICES_DIR == ROOT
    edition.read_notices.cache_clear()
    try:
        found = edition.read_notices(ROOT)
    finally:
        edition.read_notices.cache_clear()
    names = [notice.name for notice in found]
    assert names[:2] == ["LICENSE", "NOTICE"]
    assert found[0].text == (ROOT / "LICENSE").read_text(encoding="utf-8")
