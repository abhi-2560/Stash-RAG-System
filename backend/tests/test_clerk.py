"""Token checks, using a locally generated key in place of Clerk's."""

import base64
import time
from urllib.error import URLError

import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from pydantic import ValidationError

from app.auth.clerk import ClerkUnavailable, ClerkUsers, InvalidToken, Profile, TokenVerifier
from app.config import ClerkSettings, Settings

ISSUER = "https://example.clerk.accounts.dev"
ORIGIN = "http://localhost:3001"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class LocalJwks(jwt.PyJWKClient):
    def fetch_data(self):
        jwk = RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
        return {"keys": [jwk | {"kid": "k1", "use": "sig", "alg": "RS256"}]}


class UnreachableJwks(jwt.PyJWKClient):
    def fetch_data(self):
        raise jwt.PyJWKClientConnectionError("down") from URLError("down")


def verifier(jwks=LocalJwks) -> TokenVerifier:
    return TokenVerifier(
        issuer=ISSUER, authorized_parties={ORIGIN}, jwks_client=jwks(f"{ISSUER}/jwks")
    )


def make_token(key=KEY, algorithm="RS256", kid="k1", drop=(), **changes) -> str:
    now = int(time.time())
    claims = {"sub": "user_1", "iss": ISSUER, "azp": ORIGIN, "nbf": now - 10, "exp": now + 60}
    claims = {k: v for k, v in (claims | changes).items() if k not in drop}
    return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": kid})


def test_valid_token() -> None:
    assert verifier().verify(make_token()) == "user_1"


def test_token_without_azp_is_accepted() -> None:
    assert verifier().verify(make_token(drop=["azp"])) == "user_1"


@pytest.mark.parametrize(
    "token",
    [
        pytest.param("not-a-jwt", id="garbage"),
        pytest.param("", id="empty"),
        pytest.param(make_token(key=OTHER_KEY), id="signed by another key"),
        pytest.param(make_token(kid="unknown"), id="unknown key id"),
        pytest.param(make_token(key=None, algorithm="none"), id="unsigned"),
        pytest.param(make_token(key="x" * 32, algorithm="HS256"), id="wrong algorithm"),
        pytest.param(make_token(exp=int(time.time()) - 60), id="expired"),
        pytest.param(make_token(nbf=int(time.time()) + 60), id="not valid yet"),
        pytest.param(make_token(iss="https://evil.example"), id="other issuer"),
        pytest.param(make_token(azp="https://evil.example"), id="other origin"),
        pytest.param(make_token(sts="pending"), id="sign-in incomplete"),
        pytest.param(make_token(drop=["exp"]), id="no expiry"),
        pytest.param(make_token(drop=["sub"]), id="no user"),
    ],
)
def test_bad_tokens_are_rejected(token: str) -> None:
    with pytest.raises(InvalidToken):
        verifier().verify(token)


def test_tampered_payload_is_rejected() -> None:
    header, _, signature = make_token().split(".")
    payload = make_token(sub="user_2").split(".")[1]
    with pytest.raises(InvalidToken):
        verifier().verify(f"{header}.{payload}.{signature}")


def test_unreachable_clerk_is_not_reported_as_a_bad_token() -> None:
    with pytest.raises(ClerkUnavailable):
        verifier(UnreachableJwks).verify(make_token())


def users_api(status: int, body: dict | None = None) -> ClerkUsers:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "https://api.clerk.com/v1/users/user_1"
        assert request.headers["authorization"] == "Bearer sk_test_x"
        return httpx2.Response(status, json=body or {})

    return ClerkUsers("sk_test_x", transport=httpx2.MockTransport(handler))


def test_profile_has_the_verified_primary_email() -> None:
    verified = {"status": "verified"}
    addresses = [
        {"id": "e1", "email_address": "old@example.com", "verification": verified},
        {"id": "e2", "email_address": "Main@Example.com", "verification": verified},
    ]
    user = {
        "primary_email_address_id": "e2",
        "email_addresses": addresses,
        "first_name": "Ada",
        "last_name": None,
        "image_url": "https://img.example.com/a",
    }
    assert users_api(200, user).profile("user_1") == Profile(
        email="main@example.com", name="Ada", avatar_url="https://img.example.com/a"
    )


@pytest.mark.parametrize(
    "user",
    [
        {"primary_email_address_id": None, "email_addresses": []},
        {
            "primary_email_address_id": "e1",
            "email_addresses": [
                {"id": "e1", "email_address": "a@example.com", "verification": None}
            ],
        },
        {
            "primary_email_address_id": "e1",
            "email_addresses": [
                {
                    "id": "e1",
                    "email_address": "a@example.com",
                    "verification": {"status": "unverified"},
                }
            ],
        },
    ],
)
def test_no_profile_without_a_verified_primary_email(user: dict) -> None:
    assert users_api(200, user).profile("user_1") is None


@pytest.mark.parametrize(
    ("status", "error"), [(404, InvalidToken), (401, ClerkUnavailable), (500, ClerkUnavailable)]
)
def test_users_api_errors(status: int, error: type[Exception]) -> None:
    with pytest.raises(error):
        users_api(status).profile("user_1")


def settings(monkeypatch, publishable: str, secret: str = "sk_test_x") -> ClerkSettings:
    monkeypatch.setenv("CLERK_SECRET_KEY", secret)
    monkeypatch.setenv("NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY", publishable)
    return ClerkSettings(_env_file=None)


def encode(host: str) -> str:
    return base64.b64encode(host.encode()).decode().rstrip("=")


def test_clerk_settings(monkeypatch) -> None:
    result = settings(monkeypatch, f"pk_test_{encode('example.clerk.accounts.dev$')}")
    assert result.issuer == ISSUER


def test_allowed_origins() -> None:
    result = Settings(
        database_url="postgresql://x", frontend_origins=f"{ORIGIN}/, https://app.example.com,"
    )
    assert result.allowed_origins == {ORIGIN, "https://app.example.com"}


@pytest.mark.parametrize(
    ("publishable", "secret"),
    [
        ("", "sk_test_x"),
        ("pk_test_!!!", "sk_test_x"),
        (f"sk_test_{encode('example.clerk.accounts.dev$')}", "sk_test_x"),
        (f"pk_test_{encode('example.clerk.accounts.dev')}", "sk_test_x"),
        (f"pk_test_{encode('example.clerk.accounts.dev$')}", ""),
    ],
)
def test_malformed_clerk_settings_are_rejected(monkeypatch, publishable, secret) -> None:
    with pytest.raises(ValidationError):
        settings(monkeypatch, publishable, secret)
