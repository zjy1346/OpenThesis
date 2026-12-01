"""Exact-input local verification memo; it cannot generate or admit new facts."""
from ..resilience.contracts import digest
from ..resilience.payloads import load_payload, store_payload
from .checkpoints import completed_checkpoint, _read_result

SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS local_verification_revisions (run_id TEXT PRIMARY KEY,revision INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS stage_local_verification_cache (run_id TEXT NOT NULL,stage_id TEXT NOT NULL,
        cache_key TEXT NOT NULL,payload_json TEXT NOT NULL,payload_digest TEXT NOT NULL,
        PRIMARY KEY(run_id,stage_id),FOREIGN KEY(run_id) REFERENCES research_runs(run_id) ON DELETE CASCADE)""",
    """CREATE TRIGGER IF NOT EXISTS verification_proof_insert AFTER INSERT ON model_assertion_proofs BEGIN
        INSERT INTO local_verification_revisions VALUES(NEW.run_id,1) ON CONFLICT(run_id) DO UPDATE SET revision=revision+1; END""",
    """CREATE TRIGGER IF NOT EXISTS verification_proof_update AFTER UPDATE ON model_assertion_proofs
        WHEN OLD.proof_json<>NEW.proof_json BEGIN INSERT INTO local_verification_revisions VALUES(NEW.run_id,1)
        ON CONFLICT(run_id) DO UPDATE SET revision=revision+1; END""",
    """CREATE TRIGGER IF NOT EXISTS verification_proof_delete AFTER DELETE ON model_assertion_proofs BEGIN
        INSERT INTO local_verification_revisions VALUES(OLD.run_id,1) ON CONFLICT(run_id) DO UPDATE SET revision=revision+1; END""",
    """CREATE TRIGGER IF NOT EXISTS verification_revocation AFTER INSERT ON artifacts
        WHEN NEW.artifact_type='trusted-content-invalidation' BEGIN
        INSERT INTO local_verification_revisions VALUES(NEW.run_id,1) ON CONFLICT(run_id) DO UPDATE SET revision=revision+1; END""",
    """CREATE TRIGGER IF NOT EXISTS verification_run_deleted AFTER DELETE ON research_runs BEGIN
        DELETE FROM local_verification_revisions WHERE run_id=OLD.run_id; END""",
)


def revision(db, run_id):
    row = db.execute("SELECT revision FROM local_verification_revisions WHERE run_id=?", (run_id,)).fetchone()
    return int(row[0]) if row else 0


def cache_key(spec, stage_input, candidate_hash, fingerprint, policy, proof_revision):
    return digest([spec.identity, stage_input, candidate_hash, fingerprint, policy])


def dependencies(db, run_id, result):
    identities = set()
    def visit(value):
        if isinstance(value, dict):
            if isinstance(value.get("assertion_id"), str):
                identities.add(value["assertion_id"])
            for child in value.values():
                visit(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                visit(child)
    visit(result.validation.record)
    visit(result.validation.trusted_output.get("_section_validation"))
    proofs = []
    keys = sorted(identities)
    for start in range(0, len(keys), 400):
        batch = keys[start:start + 400]
        proofs.extend(tuple(row) for row in db.execute(
            "SELECT assertion_id,protocol,proof_json FROM model_assertion_proofs WHERE run_id=? AND assertion_id IN (" +
            ",".join("?" for _ in batch) + ") ORDER BY assertion_id,protocol", (run_id, *batch)))
    revoked = [row[0] for row in db.execute("SELECT artifact_id FROM artifacts WHERE run_id=? AND artifact_type='trusted-content-invalidation' ORDER BY artifact_id", (run_id,))]
    return digest([keys, proofs, revoked])


def revocation_ids(db, run_id):
    return [row[0] for row in db.execute(
        "SELECT artifact_id FROM artifacts WHERE run_id=? AND artifact_type='trusted-content-invalidation' ORDER BY artifact_id",
        (run_id,))]


def stage_proofs_consistent(db, run_id, result):
    """Return True if no DB proof for assertions referenced by result changed mid-flight."""
    import json
    observed: dict[str, tuple[str, str]] = {}
    record = result.validation.record if isinstance(result.validation.record, dict) else {}
    for item in record.get("assertion_results", ()):
        if isinstance(item, dict) and isinstance(item.get("assertion_id"), str):
            observed[item["assertion_id"]] = (str(item.get("state") or ""), str(item.get("protocol") or ""))
    identities = set(observed)
    def visit(value):
        if isinstance(value, dict):
            if isinstance(value.get("assertion_id"), str):
                identities.add(value["assertion_id"])
            for child in value.values():
                visit(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                visit(child)
    visit(record)
    visit(result.validation.trusted_output.get("_section_validation"))
    if not identities:
        return True
    keys = sorted(identities)
    for start in range(0, len(keys), 400):
        batch = keys[start:start + 400]
        for aid, protocol, proof_json in db.execute(
            "SELECT assertion_id,protocol,proof_json FROM model_assertion_proofs WHERE run_id=? AND assertion_id IN ("
            + ",".join("?" for _ in batch) + ")",
            (run_id, *batch),
        ):
            try:
                proof = json.loads(proof_json)
                db_state = str(proof.get("state") or "") if isinstance(proof, dict) else ""
            except (ValueError, TypeError):
                return False
            seen = observed.get(aid)
            if seen is None or seen != (db_state, str(protocol or "")):
                return False
    return True


def read(db, run_id, stage_id, key):
    row = db.execute("SELECT * FROM stage_local_verification_cache WHERE run_id=? AND stage_id=? AND cache_key=?",
                     (run_id, stage_id, key)).fetchone()
    if row:
        try:
            payload = load_payload(db, row["payload_json"])
            if isinstance(payload, dict) and digest(payload) == row["payload_digest"] and payload.get("schema") == "local-verification-memo.v2":
                result = _read_result(payload["result"])
                if dependencies(db, run_id, result) == payload["dependencies"]:
                    return result
        except (ValueError, TypeError, KeyError):
            pass  # Corrupt derived metadata is a cache miss, not trusted prose.
    return None


def save(db, run_id, result, key):
    if result.validation.state not in {"completed_verified", "completed_partial", "reused_verified"}:
        return
    payload = {"schema": "local-verification-memo.v2", "result": completed_checkpoint(result),
               "dependencies": dependencies(db, run_id, result)}
    db.execute("INSERT OR REPLACE INTO stage_local_verification_cache VALUES(?,?,?,?,?)",
               (run_id, result.stage_id, key, store_payload(db, payload), digest(payload)))
