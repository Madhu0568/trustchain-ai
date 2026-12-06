"""Phase 1 smoke tests for the Flask app, health endpoint, and SQLite connectivity."""

from pathlib import Path

import pytest

from app import create_app
from database import check_db_connection


@pytest.fixture()
def client(tmp_path: Path):
    """Create a test client backed by an isolated temporary SQLite database."""
    db_path = tmp_path / "test_trustchain.db"
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(db_path),
        }
    )
    with app.test_client() as test_client:
        yield test_client


def test_home_route(client):
    """Home route should return HTTP 200 and render the Phase 1 page."""
    response = client.get("/")
    assert response.status_code == 200
    assert b"TrustChain AI" in response.data
    assert b"SNH-AI-05" in response.data


def test_health_check_endpoint(client):
    """Health check endpoint should return ok status and SQLite connectivity."""
    response = client.get("/api/health")
    assert response.status_code == 200

    payload = response.get_json()
    assert payload is not None
    assert payload["status"] == "ok"
    assert payload["service"] == "TrustChain AI"
    assert payload["problem_statement"] == "SNH-AI-05"
    assert payload["database"]["engine"] == "sqlite"
    assert payload["database"]["connected"] is True


def test_sqlite_connection_helper(tmp_path: Path):
    """Database connectivity helper should verify SQLite and create the file."""
    db_path = tmp_path / "direct_check.db"
    app = create_app({"TESTING": True, "DATABASE": str(db_path)})

    with app.app_context():
        assert check_db_connection() is True

    assert db_path.exists()
