"""File-backed database with the production schema, without application seed data."""
import pytest
from test_production_contract import service as service

from media_gateway.admin_store import AdminStore


@pytest.fixture
def admin(tmp_path):
    store = AdminStore(tmp_path / "admin.sqlite3")
    store.open()
    try:
        yield store
    finally:
        store.close()
