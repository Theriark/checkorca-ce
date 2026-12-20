"""The AuthProvider seam (rnd-report-2 5.3): sign-in through another identity
system (single sign-on).

CE signs users in with an e-mail address and a password (docs/auth.md) and
registers no AuthProvider: COMMUNITY_AUTH_PROVIDERS is empty. An edition that
adds single sign-on registers a provider (app/ext/loader.py) together with the
routes that call it; the provider only turns the identity system's answer into
an ExternalIdentity. Who that identity is in Checkorca (an existing user found
by e-mail address, never created by the provider) stays the caller's decision,
so the last-admin and disabled-user rules of docs/auth.md hold for every way in.
Frozen in phase C12 (EXTENSION_API_LEVEL 1).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Protocol


@dataclass(frozen=True, slots=True)
class ExternalIdentity:
    """Who the identity system says signed in. email is the address Checkorca
    looks the user up by; subject is the identity system's own stable id."""

    provider: str
    subject: str
    email: str


class AuthProviderError(Exception):
    """The identity system refused or did not answer; detail is one readable
    sentence without tokens or secrets."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class AuthProvider(Protocol):
    """One way to sign in besides the password."""

    # A short stable id (lower case), part of the sign-in URL of the provider.
    name: str
    # The sign-in button's text ("Sign in with Example ID").
    label: str

    async def begin(self, state: str, redirect_uri: str) -> str:
        """The URL to send the browser to. state is the caller's anti-forgery
        value and must come back unchanged in the answer."""
        ...

    async def complete(
        self, answer: Mapping[str, str], redirect_uri: str
    ) -> ExternalIdentity:
        """The identity in the identity system's answer (the query of the
        redirect back); AuthProviderError when it is not a valid sign-in."""
        ...


# CE: password sign-in only.
COMMUNITY_AUTH_PROVIDERS: Final[tuple[AuthProvider, ...]] = ()
