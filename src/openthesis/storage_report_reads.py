"""Revision-bound report reads; unrelated candidate history is never decoded.

Selections are derived metadata, not financial/research truth. They are frozen
in the publication transaction, with an on-demand adapter for legacy revisions.
"""
from __future__ import annotations

import json
import time

from .resilience.payloads import load_payload
from .storage_report_selection import (POLICY, SCHEMA_STATEMENTS as SELECTION_SCHEMA,
    freeze_selection, metadata, choose, bucket as _bucket)


SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS report_revision_artifact_selections (
        revision_id TEXT PRIMARY KEY,policy_version TEXT NOT NULL,artifact_ids_json TEXT NOT NULL,
        FOREIGN KEY(revision_id) REFERENCES report_revisions(revision_id) ON DELETE CASCADE)""",
) + SELECTION_SCHEMA
def _decode(db, rows, cache=None):
    result, issues, size = [], [], 0
    for row in rows:
        if cache is not None and row["artifact_id"] in cache:
            prior = cache[row["artifact_id"]]
            if prior is not None:
                result.append(prior)
            continue
        item = dict(row)
        item.pop("_row", None)
        try:
            encoded = item.pop("payload_json")
            item["content"], payload_bytes = load_payload(db, encoded, with_size=True)
            if not isinstance(item["content"], dict):
                raise ValueError("STORAGE_ARTIFACT_SHAPE_INVALID")
            size += payload_bytes
            result.append(item)
            if cache is not None:
                cache[row["artifact_id"]] = item
        except (ValueError, TypeError):
            if cache is not None:
                cache[row["artifact_id"]] = None
            issues.append({"code": "STORAGE_ARTIFACT_CONTENT_INVALID",
                "path": "artifacts/" + row["artifact_id"] + "/content",
                "artifact_id": row["artifact_id"], "artifact_type": row["artifact_type"], "impact_scope": "artifact"})
    return result, issues, size


def read_snapshot(db, run_id):
    started = time.perf_counter()
    decoded = {}
    head = db.execute("""SELECT r.* FROM latest_report_revisions l JOIN report_revisions r
        ON r.revision_id=l.revision_id WHERE l.run_id=?""", (run_id,)).fetchone()
    revision = dict(head) if head else None
    if revision:
        revision["payload"] = json.loads(revision.pop("payload_json"))
        binding = db.execute("SELECT * FROM report_revision_artifact_selections WHERE revision_id=?",
            (revision["revision_id"],)).fetchone()
        ids = json.loads(binding["artifact_ids_json"]) if binding and binding["policy_version"] == POLICY else freeze_selection(
            db, revision["revision_id"], run_id, revision["payload"])
        rows = []
        for offset in range(0, len(ids), 500):
            part = ids[offset:offset + 500]
            rows.extend(db.execute("SELECT rowid AS _row,* FROM artifacts WHERE run_id=? AND artifact_id IN (" +
                ",".join("?" for _ in part) + ")", (run_id, *part)).fetchall())
        rows.sort(key=lambda row: row["_row"])
    else:
        # No revision exists yet: adapt only latest known rendering roles and
        # proof records. Never decode transport or historical raw candidates.
        raw = metadata(db, run_id)
        report_id = next((row["artifact_id"] for row in reversed(raw) if row["artifact_type"] == "research-report"), None)
        binding = choose(raw, report_id)
        ids = sorted({key for values in binding.values() for key in values})
        rows = _selected_rows(db, run_id, ids)
    # A later source-confirmed revocation also applies to an older revision.
    extra_ids = [row[0] for row in db.execute("SELECT artifact_id FROM artifacts WHERE run_id=? AND artifact_type='trusted-content-invalidation'", (run_id,))]
    present = {row["artifact_id"] for row in rows}
    rows.extend(_selected_rows(db, run_id, [key for key in extra_ids if key not in present]))
    rows.sort(key=lambda row: row["_row"])
    records, issues, size = _decode(db, rows, decoded)
    from .report_content import read_content_invalidations
    if read_content_invalidations(records, run_id=run_id):
        # A financial publication can revoke a cell after an older qualitative
        # revision. Its contemporaneous deterministic table is relevant input,
        # not an unrelated newer model candidate. Project corrections below
        # per-cell; independently proven values must remain readable.
        financial = db.execute("""SELECT a.* FROM artifacts a WHERE a.run_id=?
            AND a.artifact_type='deterministic-financial-summary'
            AND a.created_at <= (SELECT max(created_at) FROM artifacts WHERE run_id=?
                AND artifact_type='trusted-content-invalidation') ORDER BY a.rowid DESC LIMIT 1""",
            (run_id, run_id)).fetchall()
        extra_financial, financial_issues, financial_size = _decode(db, financial, decoded)
        for item in extra_financial:
            records = [row for row in records if row["artifact_id"] != item["artifact_id"]]
            records.append(item)
        issues.extend(financial_issues)
        size += financial_size
    # Recovery metadata belongs to the current durable stage state, not an
    # older readable report revision. Read only the latest compact host flow.
    flows = db.execute("""SELECT a.* FROM artifacts a JOIN (
        SELECT max(rowid) AS newest FROM artifacts WHERE run_id=? AND artifact_type='stage-content-flow'
        GROUP BY title) s ON a.rowid=s.newest ORDER BY a.rowid""", (run_id,)).fetchall()
    recovery, flow_issues, flow_size = _decode(db, flows, decoded)
    extra_types = {"deterministic-financial-summary", "deterministic-valuation", "verified-research-dossier",
                   "source-reading-manifest"}
    if not any(isinstance(item["content"].get("stage_status"), dict) for item in recovery):
        extra_types.update({"agent-analysis", "stage-checkpoint", "stage-outcome",
            "growth-opportunities", "counter-analysis", "forecast-scenarios", "research-report"})
    current = {}
    for row in db.execute("SELECT rowid AS _row,artifact_id,artifact_type,agent_id,title FROM artifacts WHERE run_id=? AND artifact_type IN (" +
            ",".join("?" for _ in extra_types) + ") ORDER BY rowid", (run_id, *sorted(extra_types))):
        current[_bucket(row)] = row
    extra, extra_issues, extra_size = _decode(db, _selected_rows(db, run_id, [row["artifact_id"] for row in current.values()]), decoded)
    recovery.extend(extra)
    return {"revision": revision, "records": records, "issues": [*issues, *flow_issues, *extra_issues],
        "recovery_records": recovery, "metrics": {"decoded_artifacts": len(decoded),
            "decoded_payload_bytes": size + flow_size + extra_size, "selection_policy": POLICY,
            "read_seconds": time.perf_counter() - started}}


def _selected_rows(db, run_id, ids):
    rows = []
    for offset in range(0, len(ids), 400):
        part = ids[offset:offset + 400]
        rows.extend(db.execute("SELECT rowid AS _row,* FROM artifacts WHERE run_id=? AND artifact_id IN (" +
            ",".join("?" for _ in part) + ")", (run_id, *part)).fetchall())
    return sorted(rows, key=lambda row: row["_row"])


_PROGRESSIVE_PROOF_TYPES = frozenset({"deterministic-financial-summary", "stage-checkpoint",
    "research-report", "trusted-content-snapshot", "trusted-content-invalidation"})


def working_set(db, run_id, *, exclude_artifact_id=None, proof_only=False):
    """Current graph recovery inputs, not the immutable historical audit log."""
    rows = [row for row in metadata(db, run_id) if row["artifact_id"] != exclude_artifact_id]
    report_id = next((row["artifact_id"] for row in reversed(rows) if row["artifact_type"] == "research-report"), None)
    binding = choose(rows, report_id)
    ids = {key for values in binding.values() for key in values}
    if proof_only:
        # Read the same selected proof heads, prior proofs and revocations as
        # a normal render. Durable unverified candidates and compatibility
        # copies cannot add trusted nodes to a progressive revision.
        ids.intersection_update(row["artifact_id"] for row in rows
                                if row["artifact_type"] in _PROGRESSIVE_PROOF_TYPES)
        return _decode(db, _selected_rows(db, run_id, sorted(ids)))
    # Candidates are transport-independent durable graph bodies. Keep at most
    # the latest per stage; read_checkpoints decides whether a later checkpoint
    # supersedes them. Never read old provider/raw-response artifact history.
    ids.update(row[0] for row in db.execute("""SELECT a.artifact_id FROM artifacts a JOIN (
        SELECT max(rowid) AS head FROM artifacts WHERE run_id=? AND artifact_type='stage-candidate'
        GROUP BY title) s ON a.rowid=s.head""", (run_id,)))
    return _decode(db, _selected_rows(db, run_id, sorted(ids)))
