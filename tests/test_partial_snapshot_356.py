"""Polling research progress must not turn an unfinished task into a write failure."""
import pytest

from openthesis.domain import ResearchArtifact
from openthesis.storage_report_reads import read_snapshot
from test_model_request_identity import setup


@pytest.mark.parametrize("index_state", ["empty", "present", "missing", "obsolete"])
def test_no_revision_read_does_not_compete_with_a_queue_writer(tmp_path, index_state):
    store, *_ = setup(tmp_path)
    run_id = "identity-run"
    if index_state != "empty":
        store.save_artifact(ResearchArtifact("partial-analysis", run_id, "agent-analysis",
            "Interim analysis", {"analysis": "A retained source observation."}, agent_id="financial-analyst"))
    with store.connect() as db:
        if index_state == "missing":
            db.execute("DELETE FROM report_artifact_roles")
        elif index_state == "obsolete":
            db.execute("UPDATE report_artifact_roles SET metadata_json='[]'")
        before = [tuple(row) for row in db.execute("SELECT * FROM report_artifact_roles")]
    with store.connect() as writer, store.connect() as reader:
        writer.execute("BEGIN IMMEDIATE")
        reader.execute("PRAGMA query_only = ON")
        reader.execute("BEGIN")
        snapshot = read_snapshot(reader, run_id)
        assert snapshot["revision"] is None
        assert [r["artifact_id"] for r in snapshot["records"]] == (
            [] if index_state == "empty" else ["partial-analysis"])
        assert [tuple(row) for row in reader.execute("SELECT * FROM report_artifact_roles")] == before
        assert reader.total_changes == 0
    assert store.read_report_snapshot(run_id)["records"] == snapshot["records"]
