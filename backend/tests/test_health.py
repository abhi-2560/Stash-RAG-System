from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.main import app


def get_health(session: Session):
    app.dependency_overrides[get_session] = lambda: session
    try:
        return TestClient(app).get("/health")
    finally:
        app.dependency_overrides.clear()


def test_health_ok(session: Session) -> None:
    response = get_health(session)
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_health_reports_database_down() -> None:
    unreachable = create_engine("postgresql+psycopg://x:x@127.0.0.1:1/x")
    with Session(unreachable) as session:
        assert get_health(session).status_code == 503
