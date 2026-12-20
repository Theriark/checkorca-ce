"""Command line: python -m app {web,worker,all,migrate,seed [demo [--refresh]],
rotate-fernet}.

Without a command the ROLE setting decides (web, worker or all). The image runs
"all": web and worker in one process, as Dokploy deploys it. web and all apply
the migrations and then the development seed before the HTTP port opens.
seed demo removes the demo data (DEV_DEMO_DATA=1, seed hosts only) so the
worker seeds it again, relative to that moment; seed demo --refresh adds the
demo runs that finished since the newest delivered one (the worker does the
same on every tick). rotate-fernet re-encrypts
the stored secrets with the first FERNET_KEY (app/security/rotation.py); run
it after the image that carries the new key is deployed, then drop the old
keys from the setting.
"""

import argparse
import asyncio
import logging
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.access import AllowAllPolicy
from app.clock import SystemClock
from app.db.engine import make_engine
from app.logging import configure_logging
from app.main import create_app
from app.security.crypto import SecretBox
from app.security.rotation import RotationError, RotationReport, rotate_stored_secrets
from app.seed.accounts import SeedError, ensure_seed_accounts
from app.seed.demo import (
    RefreshReport,
    ResetReport,
    check_demo_host,
    refresh_demo,
    reset_demo,
)
from app.settings import Settings, SettingsError, known_secrets, load_settings
from app.worker.loop import build_context, run_worker

ROOT = Path(__file__).resolve().parent.parent
COMMANDS = ("web", "worker", "all", "migrate", "seed", "rotate-fernet")

logger = logging.getLogger("app")


def alembic_config(settings: Settings) -> Config:
    """Alembic configuration; migrations/env.py reads the URL from attributes."""
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.attributes["database_url"] = settings.database_url.get_secret_value()
    # Keep the logging set up by this process.
    config.attributes["configure_logger"] = False
    return config


def migrate(settings: Settings) -> None:
    """Upgrade the database to the newest revision."""
    command.upgrade(alembic_config(settings), "head")
    logger.info("database migrated to head")


async def reseed_demo(settings: Settings) -> ResetReport:
    """python -m app seed demo: remove the demo data and clear demo_seeded;
    the worker seeds it again on its next tick, while it holds the worker
    lock, relative to that moment (app/seed/demo.py)."""
    if not settings.dev_demo_data:
        raise SeedError(
            "python -m app seed demo needs DEV_DEMO_DATA=1: the worker seeds the "
            "demo data again only then"
        )
    engine = make_engine(settings.database_url.get_secret_value())
    try:
        return await reset_demo(
            async_sessionmaker(engine, expire_on_commit=False),
            AllowAllPolicy(),
            SecretBox(*settings.fernet_keys),
            settings.base_url,
            SystemClock().now(),
        )
    finally:
        await engine.dispose()


async def refresh_demo_now(settings: Settings) -> RefreshReport:
    """python -m app seed demo --refresh: deliver the demo runs that finished
    since the newest delivered one (app/seed/demo.py refresh_demo); safe to
    run at any time, also while the worker runs."""
    if not settings.dev_demo_data:
        raise SeedError("python -m app seed demo --refresh needs DEV_DEMO_DATA=1")
    context = build_context(settings)
    try:
        return await refresh_demo(context, context.clock.now())
    finally:
        await context.engine.dispose()


def seed(settings: Settings) -> None:
    """Development seed: with DEV_SEED=1 the accounts of DEV_SEED_ACCOUNTS.

    Raises SeedError (the process exits with 2) when the seed or the demo data
    is switched on for a host that is not ce-dev-*, ce-stg-* or localhost, or
    the seed is incomplete. The worker seeds the demo data (DEV_DEMO_DATA=1,
    app/seed/demo.py) on its first tick, while it holds the worker lock.
    """
    if settings.dev_demo_data:
        check_demo_host(settings.base_url)
    if not settings.dev_seed:
        logger.info("seed: DEV_SEED is not 1, nothing to seed")
        return
    asyncio.run(ensure_seed_accounts(settings))


async def serve(settings: Settings, with_worker: bool) -> None:
    """Serve HTTP on settings.port; with_worker also runs the worker loop."""
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(settings),
            host="0.0.0.0",
            port=settings.port,
            log_level=settings.log_level,
            server_header=False,
            # Logging is JSON (app/logging.py); the middleware writes the access
            # log with route templates instead of raw paths.
            log_config=None,
            access_log=False,
        )
    )
    if not with_worker:
        await server.serve()
        return
    stop = asyncio.Event()
    worker = asyncio.create_task(run_worker(settings, stop))
    try:
        await server.serve()
    finally:
        stop.set()
        await worker


async def work(settings: Settings) -> None:
    """Run the worker loop until SIGTERM or SIGINT."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stop.set)
    await run_worker(settings, stop)


async def rotate(settings: Settings) -> RotationReport:
    """Re-encrypt every stored secret with the first FERNET_KEY, or nothing:
    one transaction, rolled back when a row cannot be read (RotationError)."""
    engine = make_engine(settings.database_url.get_secret_value())
    box = SecretBox(*settings.fernet_keys)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            report = await rotate_stored_secrets(db, box)
            await db.commit()
    finally:
        await engine.dispose()
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app", description="Checkorca-CE")
    parser.add_argument(
        "command",
        nargs="?",
        choices=COMMANDS,
        help="what to run (default: the ROLE setting)",
    )
    parser.add_argument(
        "target",
        nargs="?",
        choices=("demo",),
        help="seed demo: remove the demo data; the worker seeds it again",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="seed demo --refresh: add the demo runs that finished since the "
        "newest delivered one, keeping the rest",
    )
    args = parser.parse_args(argv)
    if args.target is not None and args.command != "seed":
        parser.error("only seed takes a target (seed demo)")
    if args.refresh and args.target != "demo":
        parser.error("--refresh goes with seed demo")
    try:
        settings = load_settings()
    except SettingsError as error:
        print(f"checkorca: {error}", file=sys.stderr)
        return 2
    configure_logging(settings.log_level, known_secrets(settings))
    name: str = args.command or settings.role
    try:
        if name == "migrate":
            migrate(settings)
        elif name == "seed" and args.target == "demo" and args.refresh:
            refreshed = asyncio.run(refresh_demo_now(settings))
            if refreshed.reason:
                logger.info("seed demo --refresh: nothing added (%s)", refreshed.reason)
            else:
                logger.info(
                    "seed demo --refresh: added %d mails and %d pings",
                    refreshed.mails,
                    refreshed.pings,
                )
            if refreshed.channels:
                logger.warning(
                    "seed demo --refresh: no notification channels yet: %s",
                    refreshed.channels,
                )
            print(
                f"checkorca: added {refreshed.mails} demo mails and "
                f"{refreshed.pings} pings"
                + (f" ({refreshed.reason})" if refreshed.reason else "")
                + (
                    f"; no notification channels yet: {refreshed.channels}"
                    if refreshed.channels
                    else ""
                )
            )
        elif name == "seed" and args.target == "demo":
            reset = asyncio.run(reseed_demo(settings))
            logger.info(
                "seed demo: removed %d demo clients, %d demo messages, %d results "
                "and %d notification channels",
                reset.clients,
                reset.messages,
                reset.results,
                reset.channels,
            )
            print(
                f"checkorca: removed {reset.clients} demo clients, "
                f"{reset.messages} demo messages, {reset.results} results and "
                f"{reset.channels} notification channels; the worker seeds the "
                "demo data again on its next tick"
            )
        elif name == "seed":
            seed(settings)
        elif name == "worker":
            asyncio.run(work(settings))
        elif name == "rotate-fernet":
            report = asyncio.run(rotate(settings))
            logger.info(
                "rotate-fernet: %d inbox, %d channel and %d settings rows "
                "re-encrypted with the new FERNET_KEY",
                report.inboxes,
                report.channels,
                report.settings,
            )
            print(
                f"checkorca: rotated {report.total} stored credential(s) "
                "to the new FERNET_KEY"
            )
        else:
            migrate(settings)
            seed(settings)
            asyncio.run(serve(settings, with_worker=name == "all"))
    except SeedError as error:
        logger.error("seed refused: %s", error)
        print(f"checkorca: {error}", file=sys.stderr)
        return 2
    except RotationError as error:
        logger.error("rotate-fernet refused: %s", error)
        print(f"checkorca: {error}", file=sys.stderr)
        return 2
    except Exception as error:
        # Through the JSON log: class and frames, never the exception text, which
        # can hold SQL parameters or addresses (D-6). No default traceback.
        logger.error("%s failed", name, exc_info=error)
        print(f"checkorca: {name} failed ({type(error).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
