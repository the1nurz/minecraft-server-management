from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from src import database, main, seed


def test_database_health_endpoint_reports_unavailable_database(monkeypatch):
    health = Mock(return_value=False)
    monkeypatch.setattr(main, "is_database_available", health)

    with TestClient(main.app) as client:
        response = client.get("/health/db")

    health.assert_called_once_with()
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


def test_database_health_returns_false_with_incomplete_connection_settings(monkeypatch):
    monkeypatch.delenv("POSTGRES_USER", raising=False)
    database.get_engine.cache_clear()
    assert database.is_database_available() is False


@pytest.mark.parametrize(("failure", "hint"), [
    (seed.SeedConflictError("Data differs from the demo dataset."), "Data differs from the demo dataset."),
    (ValueError("private connection detail"), "Alembic"),
])
def test_seed_cli_returns_error_without_exposing_connection_details(monkeypatch, capsys, failure, hint):
    engine = object()
    write = Mock(side_effect=failure)
    monkeypatch.setattr(seed, "get_engine", lambda: engine)
    monkeypatch.setattr(seed, "seed_database", write)

    assert seed.main() == 1

    write.assert_called_once_with(engine)
    output = capsys.readouterr()
    assert output.out == ""
    assert hint in output.err
    assert "private connection detail" not in output.err
