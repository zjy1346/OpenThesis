"""Historical v21/r7 databases must be ready before model work is scheduled."""
import sqlite3
from unittest.mock import patch

import pytest

from openthesis.providers import ProviderError
from openthesis.research_execution import call_budget
from openthesis.storage import Storage, StorageSchemaError
from test_model_request_journal import _journal, _registry, _request, _scope, _store


TABLES = ("model_base_progress", "model_base_recovery_slots")


def _names(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


@pytest.mark.parametrize("missing", [(TABLES[0],), (TABLES[1],), TABLES])
def test_current_marker_repairs_only_missing_tables_and_preserves_unknown(tmp_path, missing):
    store = _store(tmp_path)
    journal = _journal(store)
    stage = "business-analyst"
    generation = journal.prepare(_registry((stage, ())), "m1")[stage]
    request = _request(stage)
    scope = _scope(journal, stage, generation)
    with pytest.raises(TimeoutError):
        journal.execute(request, lambda: (_ for _ in ()).throw(TimeoutError()), scope)
    with store.connect() as db:
        before = tuple(db.execute("SELECT * FROM model_request_journal").fetchone())
        assert db.execute("SELECT state FROM model_request_journal").fetchone()[0] == "unknown"
        db.execute("INSERT INTO model_base_progress VALUES('journal-run',?,1,2)", (stage,))
        db.execute("INSERT INTO model_base_recovery_slots VALUES('journal-run','route','r','a')")
        for table in missing:
            db.execute(f"DROP TABLE {table}")
    with patch.object(Storage, "_backfill_active_fact_generations", side_effect=AssertionError("full scan")):
        repaired = Storage(store.data_dir)
    assert repaired.migration_backup.is_file()
    with sqlite3.connect(repaired.migration_backup) as backup:
        assert set(TABLES) - _names(backup) == set(missing)
        assert tuple(backup.execute("SELECT * FROM model_request_journal").fetchone()) == before
    reopened = Storage(store.data_dir)
    assert reopened.migration_backup is None
    with reopened.connect() as db:
        assert set(TABLES) <= _names(db)
        for table in TABLES:
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == int(table not in missing)
        assert tuple(db.execute("SELECT * FROM model_request_journal").fetchone()) == before
    journal = _journal(reopened)
    with pytest.raises(ProviderError) as blocked:
        journal.execute(request, lambda: pytest.fail("resent unknown request"), scope)
    assert blocked.value.code == "MODEL_SUBMISSION_UNKNOWN"


def test_upgraded_store_allows_new_base_dispatch_and_records_progress(tmp_path):
    store = _store(tmp_path)
    with store.connect() as db:
        for table in TABLES:
            db.execute(f"DROP TABLE {table}")
    store = Storage(store.data_dir)
    journal = _journal(store)
    stage = "financial-analyst"
    generation = journal.prepare(_registry((stage, ())), "m1")[stage]
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        call_budget.prepare_plan(db, "journal-run", [stage])
        call_budget.reserve(db, "journal-run", {"source_question_route": "demo", "stage_id": stage,
            "generation": generation, "request_id": "q", "attempt_id": "a"},
            purpose="generation", input_estimate=10, output_limit=100)
    journal.record_base_progress(stage, generation, 3)
    with Storage(store.data_dir).connect() as db:
        assert db.execute("SELECT accepted_nodes FROM model_base_progress").fetchone()[0] == 3
        assert db.execute("SELECT count(*) FROM model_call_reservations").fetchone()[0] == 1


def test_interrupted_supplemental_migration_rolls_back_both_tables(tmp_path, monkeypatch):
    store = Storage(tmp_path)
    with store.connect() as db:
        for table in TABLES:
            db.execute(f"DROP TABLE {table}")
    with monkeypatch.context() as m:
        m.setattr(call_budget, "BASE_PROGRESS_SCHEMA", (call_budget.BASE_PROGRESS_SCHEMA[0], "bad DDL"))
        with pytest.raises(StorageSchemaError, match="STORAGE_BASE_PROGRESS_MIGRATION_FAILED"):
            Storage(tmp_path)
    with store.connect() as db:
        assert _names(db).isdisjoint(TABLES)
        assert not db.execute("SELECT 1 FROM model_request_journal").fetchall()
    with Storage(tmp_path).connect() as db:
        assert set(TABLES) <= _names(db)


def test_incompatible_progress_table_is_never_replaced(tmp_path):
    store = Storage(tmp_path)
    with store.connect() as db:
        db.execute("DROP TABLE model_base_progress")
        db.execute("CREATE TABLE model_base_progress(legacy TEXT)")
        db.execute("INSERT INTO model_base_progress VALUES('historical')")
    with pytest.raises(StorageSchemaError, match="INCOMPATIBLE"):
        Storage(tmp_path)
    with store.connect() as db:
        assert db.execute("SELECT legacy FROM model_base_progress").fetchone()[0] == "historical"


def test_schema_lost_while_running_blocks_planning_before_send_intent(tmp_path):
    store = _store(tmp_path)
    with store.connect() as db:
        db.execute("DROP TABLE model_base_recovery_slots")
    journal = _journal(store)
    journal.research_options = {"question_packets": True}
    with pytest.raises(StorageSchemaError, match="RESTART_REQUIRED"):
        journal.prepare(_registry(("financial-analyst", ())), "m1")
    with store.connect() as db:
        for table in ("model_run_call_plans", "model_request_journal", "model_call_reservations"):
            assert not db.execute(f"SELECT 1 FROM {table}").fetchall()
