import pytest

from app.career import jobs


@pytest.fixture(autouse=True)
def fresh_job_store(monkeypatch):
    """Every test gets an empty in-memory job store: no database, nothing left from another test."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    store = jobs.MemoryStore()
    jobs.use_store(store)
    yield store
    jobs.use_store(None)
