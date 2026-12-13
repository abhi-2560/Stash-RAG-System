import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

FRONTEND = sorted(get_settings().allowed_origins)[0]


def preflight(origin: str):
    headers = {
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    return TestClient(app).options("/tenants/a/query", headers=headers)


def test_the_frontend_may_call_the_api() -> None:
    response = preflight(FRONTEND)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == FRONTEND


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost:3000", "null"])
def test_other_sites_may_not(origin: str) -> None:
    assert "access-control-allow-origin" not in preflight(origin).headers


def test_the_frontend_can_read_error_responses() -> None:
    headers = {"Origin": FRONTEND}
    client = TestClient(app)
    for response in (
        client.get("/me", headers=headers),
        client.post("/me", headers=headers | {"Content-Length": str(10**9)}),
    ):
        assert response.status_code in (401, 413)
        assert response.headers["access-control-allow-origin"] == FRONTEND


def test_the_frontends_api_description_is_current() -> None:
    """If this fails, run `pnpm gen:api` in frontend/ and commit the result."""
    path = Path(__file__).parents[2] / "frontend" / "openapi.json"
    assert json.loads(path.read_text()) == app.openapi()
