"""Runtime settings, read from the environment (deploy/dokploy.json).

SECRET_KEY, FERNET_KEY and DATABASE_URL are required: without them the process
refuses to start. Error messages name the variable and never include a value.
"""

import base64
import binascii
import os
import re
from functools import lru_cache
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

DATABASE_URL_PREFIX = "postgresql+asyncpg://"
MIN_SECRET_KEY_LENGTH = 32
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
MAIL_DOMAIN_PATTERN = rf"(?:{_LABEL}\.)*{_LABEL}"

Role = Literal["web", "worker", "all"]
LogLevel = Literal["critical", "error", "warning", "info", "debug"]


class SettingsError(ValueError):
    """The environment does not describe a valid configuration."""


def _readable(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.R_OK)


class Settings(BaseSettings):
    """Every setting, one environment variable each (the name in upper case)."""

    model_config = SettingsConfigDict(case_sensitive=False, extra="ignore", frozen=True)

    secret_key: SecretStr
    fernet_key: SecretStr
    # The URL carries the database password, so it is a secret too.
    database_url: SecretStr
    base_url: str = "http://localhost:8080"
    role: Role = "all"
    port: int = Field(default=8080, ge=1, le=65535)
    smtp_port: int = Field(default=2525, ge=1, le=65535)
    # The domain of the inbox addresses (code@MAIL_DOMAIN); empty means the
    # host name of BASE_URL.
    mail_domain: str = Field(default="", max_length=253)
    # STARTTLS on the SMTP listener: the PEM certificate chain and key mounted
    # into the container. Both empty (the default) means no STARTTLS.
    smtp_tls_cert_file: str = ""
    smtp_tls_key_file: str = ""
    log_level: LogLevel = "info"
    # The commit the image was built from (Dockerfile ARG REVISION).
    revision: str = ""
    # Development and Stage seed (app/seed/accounts.py): the admin, then the
    # technician of DEV_SEED_ACCOUNTS, with their passwords.
    dev_seed: bool = False
    dev_seed_accounts: str = ""
    dev_seed_password_admin: SecretStr | None = None
    dev_seed_password_technician: SecretStr | None = None
    # Development and Stage demo data (app/seed/demo.py): 20 fictional clients
    # and 60 jobs with 14 days of history, seeded once by the worker. Same
    # host rule as the seed accounts.
    dev_demo_data: bool = False
    # Where the three notification channels of the demo data deliver
    # (app/seed/demo.py): the e-mail relay, and the URLs of the Slack and the
    # webhook channel (secrets: stored encrypted, never logged). Neutral
    # defaults on the reserved example.net names; Development points them at
    # its own receivers through a network alias, so no host name a user sees
    # tells where they run.
    dev_demo_relay_host: str = Field(default="smtp.example.net", max_length=255)
    dev_demo_relay_port: int = Field(default=25, ge=1, le=65535)
    dev_demo_slack_url: SecretStr = SecretStr(
        "https://hooks.example.net/services/operations"
    )
    dev_demo_webhook_url: SecretStr = SecretStr("https://hooks.example.net/ticketing")
    # Outbound HTTP (webhook channels, the heartbeat; app/security/ssrf.py):
    # private, loopback, link-local and metadata addresses are refused unless
    # ALLOW_PRIVATE_TARGETS is true or the host is exactly one of the
    # comma-separated OUTBOUND_ALLOWED_HOSTS.
    allow_private_targets: bool = False
    outbound_allowed_hosts: str = Field(default="", max_length=2000)
    # Operations (phase C10): the bearer token /metrics answers (empty: /metrics
    # always refuses), and the dead-man URL the worker GETs every minute
    # through the SSRF guard (empty: the watcher is off). Both are secrets:
    # the heartbeat URL usually carries its own, and neither may ever reach a
    # log line (they are in known_secrets for the redaction).
    metrics_token: SecretStr = SecretStr("")
    external_heartbeat_url: SecretStr = SecretStr("")

    @field_validator("secret_key")
    @classmethod
    def _secret_key_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(f"must be at least {MIN_SECRET_KEY_LENGTH} characters")
        return value

    @field_validator("fernet_key")
    @classmethod
    def _fernet_key_shape(cls, value: SecretStr) -> SecretStr:
        keys = [key.strip() for key in value.get_secret_value().split(",")]
        for key in keys:
            try:
                raw = base64.urlsafe_b64decode(key.encode())
            except binascii.Error, ValueError:
                raw = b""
            if len(raw) != 32:
                raise ValueError(
                    "must be one or more comma-separated URL-safe base64 encoded "
                    "32-byte Fernet keys (the new key first, phase C10 rotation)"
                )
        return value

    @field_validator("database_url")
    @classmethod
    def _database_url_driver(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(DATABASE_URL_PREFIX):
            raise ValueError(f"must start with {DATABASE_URL_PREFIX}")
        return value

    @field_validator("base_url")
    @classmethod
    def _base_url_scheme(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value.rstrip("/")

    @field_validator("mail_domain")
    @classmethod
    def _mail_domain_shape(cls, value: str) -> str:
        value = value.strip().lower()
        if value and not re.fullmatch(MAIL_DOMAIN_PATTERN, value):
            raise ValueError("must be a domain name such as mail.example.com")
        return value

    @model_validator(mode="after")
    def _smtp_tls_pair(self) -> Self:
        if bool(self.smtp_tls_cert_file) != bool(self.smtp_tls_key_file):
            raise ValueError(
                "SMTP_TLS_CERT_FILE and SMTP_TLS_KEY_FILE must be set together"
            )
        # The worker starts the SMTP listener: a missing file would leave port
        # 2525 closed while the process runs, so it refuses to start instead.
        files = (self.smtp_tls_cert_file, self.smtp_tls_key_file)
        worker = self.role != "web"
        if worker and files[0] and not all(map(_readable, files)):
            raise ValueError(
                "SMTP_TLS_CERT_FILE and SMTP_TLS_KEY_FILE must name readable files"
            )
        return self

    @property
    def inbox_domain(self) -> str:
        """The domain of the inbox addresses: MAIL_DOMAIN or BASE_URL's host."""
        return self.mail_domain or (urlsplit(self.base_url).hostname or "localhost")

    @property
    def allowed_hosts(self) -> frozenset[str]:
        """OUTBOUND_ALLOWED_HOSTS as lower-case host names (exact matches)."""
        listed = self.outbound_allowed_hosts.split(",")
        names = (name.strip().lower().rstrip(".") for name in listed)
        return frozenset(name for name in names if name)

    @property
    def fernet_keys(self) -> tuple[str, ...]:
        """FERNET_KEY as its comma-separated keys: the first encrypts, every
        one decrypts (the rotation of phase C10, D-6; python -m app
        rotate-fernet re-encrypts the stored secrets with the first)."""
        text = self.fernet_key.get_secret_value()
        return tuple(key.strip() for key in text.split(","))


def known_secrets(settings: Settings) -> list[str]:
    """Every secret value of the settings, for the log redaction (D-6)."""
    values = [
        settings.secret_key.get_secret_value(),
        settings.fernet_key.get_secret_value(),
        # A rotation names several keys; each is a secret of its own.
        *settings.fernet_keys,
    ]
    for secret in (
        settings.metrics_token,
        settings.external_heartbeat_url,
        settings.dev_demo_slack_url,
        settings.dev_demo_webhook_url,
    ):
        if secret.get_secret_value():
            values.append(secret.get_secret_value())
    try:
        password = make_url(settings.database_url.get_secret_value()).password
    except ArgumentError, ValueError:
        password = None
    if password:
        values.append(str(password))
    for seed_password in (
        settings.dev_seed_password_admin,
        settings.dev_seed_password_technician,
    ):
        if seed_password is not None and seed_password.get_secret_value():
            values.append(seed_password.get_secret_value())
    return values


def load_settings(**overrides: Any) -> Settings:
    """Build Settings from the environment; keyword overrides win.

    Raises SettingsError that lists every problem by variable name. The
    pydantic error is not chained because its text includes the input values.
    """
    try:
        return Settings(**overrides)
    except ValidationError as error:
        problems = [
            _problem(item["loc"], item["msg"])
            for item in error.errors(include_url=False, include_input=False)
        ]
    raise SettingsError("invalid configuration: " + "; ".join(problems))


# The prefixes pydantic puts before a validator's own text.
_PYDANTIC_PREFIXES = ("Value error, ", "Assertion failed, ")


def _problem(loc: tuple[int | str, ...], message: str) -> str:
    """One problem as a sentence: the variable's name and pydantic's text
    without its own prefix. A check of several settings together has no
    location; its text names the variables itself."""
    for prefix in _PYDANTIC_PREFIXES:
        message = message.removeprefix(prefix)
    name = "_".join(str(part) for part in loc).upper()
    return f"{name}: {message}" if name else message


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings; the first call validates the environment."""
    return load_settings()
