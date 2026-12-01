"""Single-use permission for explicitly retrying a known failed stage.

Unlike an unknown-wire grant, this does not imply a possible duplicate charge.
It never changes semantic work identity or relaxes any user budget. Consumption
and the physical-call reservation share the caller's SQLite transaction.
"""
from __future__ import annotations

import time
from ..providers import ProviderError
from ..resilience.contracts import digest


SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS model_retry_intents (
        intent_id TEXT NOT NULL,run_id TEXT NOT NULL,stage_id TEXT NOT NULL,
        source_generation INTEGER NOT NULL,source_identity TEXT NOT NULL,
        source_request_id TEXT NOT NULL,source_attempt_id TEXT NOT NULL,
        route_identity TEXT NOT NULL,state_revision TEXT NOT NULL,created_at REAL NOT NULL,
        prepared_generation INTEGER,material_digest TEXT,new_request_id TEXT,
        consumed_attempt_id TEXT,PRIMARY KEY(intent_id,stage_id),
        FOREIGN KEY(run_id) REFERENCES research_runs(run_id) ON DELETE CASCADE)""",
)


def authorize_known_retry(store, run_id, stages, route, state_revision):
    """Host-only entry after a retry click; coalesce the exact same failure."""
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        bindings = []
        for stage in stages:
            head = db.execute("SELECT * FROM model_stage_request_heads WHERE run_id=? AND stage_id=?",
                (run_id, stage)).fetchone()
            if head is None:
                continue  # First generation needs no permission to repeat.
            wire = db.execute("""SELECT * FROM model_request_journal WHERE run_id=? AND stage_id=?
                AND generation=? AND purpose='generation' ORDER BY created_at DESC LIMIT 1""",
                (run_id, stage, head["generation"])).fetchone()
            if wire is None:
                continue
            if not wire["response_received"] and wire["state"] not in {"rejected"}:
                raise ProviderError("Unknown request needs separate permission", code="MODEL_SUBMISSION_UNKNOWN")
            bindings.append((stage, head["generation"], head["identity_digest"], wire["request_id"], wire["owner_id"]))
        if not bindings:
            return ""
        identity = "retry:" + digest([run_id, bindings, route, state_revision])
        db.executemany("""INSERT OR IGNORE INTO model_retry_intents
            (intent_id,run_id,stage_id,source_generation,source_identity,source_request_id,
             source_attempt_id,route_identity,state_revision,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            [(identity, run_id, *binding, route, state_revision, time.time()) for binding in bindings])
        return identity


def prepare_intent(db, intent_id, run_id, stage, prior, route, material_digest, proposed):
    row = db.execute("SELECT * FROM model_retry_intents WHERE intent_id=? AND run_id=? AND stage_id=?",
        (intent_id, run_id, stage)).fetchone()
    if row is None:
        return proposed
    if prior is None or row["route_identity"] != route:
        raise ProviderError("Retry intent is stale", code="MODEL_RETRY_INTENT_STALE")
    if row["prepared_generation"] is not None:
        if prior["generation"] != row["prepared_generation"] or row["material_digest"] != material_digest:
            raise ProviderError("Retry inputs changed", code="MODEL_RETRY_INTENT_STALE")
        return row["prepared_generation"]
    if prior["generation"] != row["source_generation"] or prior["identity_digest"] != row["source_identity"]:
        raise ProviderError("Retry source changed", code="MODEL_RETRY_INTENT_STALE")
    generation = max(proposed, prior["generation"] + 1)
    db.execute("UPDATE model_retry_intents SET prepared_generation=?,material_digest=? WHERE intent_id=? AND stage_id=?",
        (generation, material_digest, intent_id, stage))
    return generation


def bind_intent(db, intent_id, run_id, stage, generation, route, request_id):
    row = db.execute("SELECT * FROM model_retry_intents WHERE intent_id=? AND run_id=? AND stage_id=?",
        (intent_id, run_id, stage)).fetchone()
    if row is None:
        return False
    if (row["route_identity"] != route or row["prepared_generation"] != generation
            or row["new_request_id"] not in {None, request_id}):
        raise ProviderError("Retry request changed", code="MODEL_RETRY_INTENT_STALE")
    db.execute("UPDATE model_retry_intents SET new_request_id=? WHERE intent_id=? AND stage_id=?",
        (request_id, intent_id, stage))
    return True


def repeat_permission(db, context, *, consume=False):
    """Only a host-bound generation request may spend this permission once."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_request_journal'").fetchone():
        return False
    request = db.execute("SELECT authorization_id,purpose FROM model_request_journal WHERE request_id=?",
        (context["request_id"],)).fetchone()
    if request is None or request["purpose"] != "generation" or not request["authorization_id"]:
        return False
    identifier = request["authorization_id"]
    if not identifier.startswith("retry:"):
        # Existing unknown-wire grants remain separately confirmed and bound
        # to a single new request; no strategy/prompt mutation is necessary.
        return db.execute("""SELECT 1 FROM model_manual_attempt_grants WHERE authorization_id=?
            AND stage_id=? AND consumed_request_id=?""",
            (identifier, context["stage_id"], context["request_id"])).fetchone() is not None
    row = db.execute("SELECT * FROM model_retry_intents WHERE intent_id=? AND stage_id=?",
        (identifier, context["stage_id"])).fetchone()
    if (row is None or row["new_request_id"] != context["request_id"]
            or row["prepared_generation"] != context["generation"] or row["consumed_attempt_id"] is not None):
        raise ProviderError("Retry intent has already been used or changed", code="MODEL_RETRY_INTENT_STALE", not_sent=True)
    if consume:
        changed = db.execute("""UPDATE model_retry_intents SET consumed_attempt_id=?
            WHERE intent_id=? AND stage_id=? AND consumed_attempt_id IS NULL""",
            (context["attempt_id"], identifier, context["stage_id"]))
        if changed.rowcount != 1:
            raise ProviderError("Retry intent already spent", code="MODEL_RETRY_INTENT_STALE", not_sent=True)
    return True
