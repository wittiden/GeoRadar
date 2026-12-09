import pytest

from app.models import CollectionRun
from app.services.collections import run_collection

pytestmark = pytest.mark.integration


def test_run_collection_persists_result_and_conflicts(db):
    outcome = run_collection(db, "demo", trigger="test")
    run = db.get(CollectionRun, outcome.run_id)
    assert run is not None
    assert run.status == "success"
    assert run.inserted == 3
    assert run.conflicts == 0
    assert run.errors is None
