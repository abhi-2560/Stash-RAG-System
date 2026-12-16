"""Everything that talks to Clerk. Clerk proves who someone is; our database decides
what they may do."""

from collections.abc import Set
from dataclasses import dataclass
from functools import lru_cache

import httpx2
import jwt

from app.config import get_clerk_settings, get_settings

API_URL = "https://api.clerk.com/v1/"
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


class ClerkRejected(Exception):
    """Clerk refused a request, for example an invitation for someone it already knows. The
    message is Clerk's own, and safe to show."""


class ClerkApi:
    """Clerk's Backend API: people's details, and invitation emails."""

    def __init__(self, secret_key: str, transport: httpx2.BaseTransport | None = None) -> None:
        self._client = httpx2.Client(
            base_url=API_URL,
            headers=HEADERS | {"Authorization": f"Bearer {secret_key}"},
            timeout=10,
            transport=transport,
        )

    def profile(self, clerk_user_id: str) -> Profile | None:
        """None if the person has no verified primary email: invitations are matched by
        email, so it must be proven theirs. Session tokens carry no email by default."""
        try:
            response = self._client.get(f"users/{clerk_user_id}")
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

    def invite(self, email: str, *, redirect_url: str, expires_in_days: int) -> str:
        """Have Clerk email a sign-up link. Returns Clerk's invitation ID. Clerk refuses
        (ClerkRejected) if the email already has an account or an open Clerk invitation."""
        body = {
            "email_address": email,
            "redirect_url": redirect_url,
            "expires_in_days": expires_in_days,
            "notify": True,
            # Never email a sign-up link to someone who already has an account.
            "ignore_existing": False,
        }
        return self._post("invitations", body).json()["id"]

    def revoke_invitation(self, invitation_id: str) -> None:
        """Make the emailed link unusable. An invitation that was already accepted, revoked,
        or expired is left as it is."""
        try:
            self._post(f"invitations/{invitation_id}/revoke")
        except ClerkRejected:
            pass

    def _post(self, path: str, body: dict | None = None) -> httpx2.Response:
        try:
            response = self._client.post(path, json=body)
        except httpx2.HTTPError as exc:
            raise ClerkUnavailable(f"cannot reach Clerk: POST {path}") from exc
        if response.status_code in (400, 404, 409, 422):
            raise ClerkRejected(_error_message(response))
        if response.status_code >= 400:
            # A wrong secret key (401, 403) is a setup problem, not the caller's.
            raise ClerkUnavailable(f"Clerk answered {response.status_code} to POST {path}")
        return response


def _error_message(response: httpx2.Response) -> str:
    """Clerk's errors look like {"errors": [{"message", "long_message", "code"}]}."""
    try:
        error = response.json()["errors"][0]
        return error.get("long_message") or error["message"]
    except (ValueError, KeyError, IndexError, TypeError):
        return f"Clerk refused the request ({response.status_code})."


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
def get_clerk_api() -> ClerkApi:
    return ClerkApi(get_clerk_settings().clerk_secret_key.get_secret_value())
