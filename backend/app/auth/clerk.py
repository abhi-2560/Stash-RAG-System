"""Everything that talks to Clerk. Clerk proves who someone is; our database decides
what they may do."""

from collections.abc import Set
from dataclasses import dataclass
from functools import lru_cache

import httpx2
import jwt

from app.config import get_clerk_settings, get_settings

USERS_URL = "https://api.clerk.com/v1/users/"
# Clerk sits behind a proxy that may reject Python's default User-Agent.
HEADERS = {"User-Agent": "rag-lab"}


class InvalidToken(Exception):
    """The caller did not prove who they are."""


class ClerkUnavailable(Exception):
    """Clerk could not be reached, so we can't tell who the caller is."""


class TokenVerifier:
    def __init__(
        self, *, issuer: str, authorized_parties: Set[str], jwks_client: jwt.PyJWKClient
    ) -> None:
        self._issuer = issuer
        self._authorized_parties = authorized_parties
        self._jwks_client = jwks_client

    def verify(self, token: str) -> str:
        """Return the Clerk user ID the session token was issued to."""
        try:
            key = self._jwks_client.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                issuer=self._issuer,
                leeway=5,
                options={"require": ["exp", "nbf", "iss", "sub"]},
            )
        except jwt.PyJWKClientConnectionError as exc:
            raise ClerkUnavailable("cannot fetch Clerk signing keys") from exc
        except jwt.PyJWTError as exc:
            raise InvalidToken(str(exc)) from exc

        # Clerk leaves azp out when the request that created the token had no Origin.
        azp = claims.get("azp")
        if azp is not None and azp not in self._authorized_parties:
            raise InvalidToken("token was issued to another origin")
        if claims.get("sts") == "pending":
            raise InvalidToken("sign-in is not complete")
        return claims["sub"]


@dataclass(frozen=True)
class Profile:
    """What Clerk knows about a person, read when they first sign in."""

    email: str
    name: str | None = None
    avatar_url: str | None = None


class ClerkUsers:
    """Session tokens carry no email by default, so it is read from Clerk's API."""

    def __init__(self, secret_key: str, transport: httpx2.BaseTransport | None = None) -> None:
        self._client = httpx2.Client(
            base_url=USERS_URL,
            headers=HEADERS | {"Authorization": f"Bearer {secret_key}"},
            timeout=10,
            transport=transport,
        )

    def profile(self, clerk_user_id: str) -> Profile | None:
        """None if the person has no verified primary email: invitations are matched by
        email, so it must be proven theirs."""
        try:
            response = self._client.get(clerk_user_id)
            if response.status_code == 404:
                raise InvalidToken("user no longer exists in Clerk")
            response.raise_for_status()
        except httpx2.HTTPError as exc:
            raise ClerkUnavailable("cannot read the user from Clerk") from exc
        user = response.json()
        for address in user["email_addresses"]:
            if address["id"] != user["primary_email_address_id"]:
                continue
            if (address.get("verification") or {}).get("status") != "verified":
                return None
            name = " ".join(filter(None, (user.get("first_name"), user.get("last_name"))))
            return Profile(
                email=address["email_address"].lower(),
                name=name or None,
                avatar_url=user.get("image_url"),
            )
        return None


@lru_cache
def get_token_verifier() -> TokenVerifier:
    settings = get_clerk_settings()
    return TokenVerifier(
        issuer=settings.issuer,
        authorized_parties=get_settings().allowed_origins,
        jwks_client=jwt.PyJWKClient(
            f"{settings.issuer}/.well-known/jwks.json", headers=HEADERS, timeout=10
        ),
    )


@lru_cache
def get_clerk_users() -> ClerkUsers:
    return ClerkUsers(get_clerk_settings().clerk_secret_key.get_secret_value())
