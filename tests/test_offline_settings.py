import pytest

from backend.services.runtime import Runtime
from scripts.measure_lexical_memory import fixture_settings


@pytest.mark.parametrize("source", ["pytest", "lexical_probe"])
async def test_offline_storage_ignores_deployment_environment(monkeypatch, request, tmp_path, source):
    monkeypatch.setenv("DATABASE_URL", "postgresql://database.invalid/research")
    monkeypatch.setenv("OBJECT_STORE_BACKEND", "s3")
    monkeypatch.setenv("OBJECT_STORE_ENDPOINT", "https://storage.invalid")
    settings = request.getfixturevalue("settings") if source == "pytest" else fixture_settings(tmp_path)
    assert settings.database_url == ""
    assert settings.object_store_backend == "filesystem"

    runtime = await Runtime(settings).start()
    try:
        assert (tmp_path / "research.sqlite3").is_file()
        assert (tmp_path / "checkpoints.sqlite3").is_file()
        await runtime.documents.store.put("uploads", "fixture", b"offline")
        assert (tmp_path / "uploads" / "fixture").read_bytes() == b"offline"
    finally:
        await runtime.close()
