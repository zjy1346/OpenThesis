"""Uninterpreted, credential-free returned bodies, before business processing.

The observer is execution-local, never serialized into the provider request.
The journal owns persistence; gateways only announce the application body.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy

from .responses import ModelResponse, RESPONSE_SCHEMA, safe_response_content


SCHEMA = "openthesis.received-candidate.v1"
REFERENCE_SCHEMA = "openthesis.received-candidate-ref.v1"
SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS model_received_candidate_chunks (
        request_id TEXT NOT NULL, ordinal INTEGER NOT NULL, content TEXT NOT NULL,
        content_digest TEXT NOT NULL, PRIMARY KEY(request_id,ordinal),
        FOREIGN KEY(request_id) REFERENCES model_request_journal(request_id) ON DELETE CASCADE)""",
    """CREATE TABLE IF NOT EXISTS model_received_candidates (
        request_id TEXT PRIMARY KEY,record_json TEXT NOT NULL,record_digest TEXT NOT NULL,
        bindings_json TEXT NOT NULL,created_at REAL NOT NULL,
        FOREIGN KEY(request_id) REFERENCES model_request_journal(request_id) ON DELETE CASCADE)""",
)
_observer = ContextVar("openthesis_received_body_observer", default=None)


@contextmanager
def capture_to(callback):
    token = _observer.set(callback)
    try:
        yield
    finally:
        _observer.reset(token)


def announce_text(text, receipt, diagnostics):
    callback = _observer.get()
    if callback is not None:
        callback({"schema": SCHEMA, "format": "text", "body": text,
            "receipt": deepcopy(receipt), "diagnostics": deepcopy(diagnostics)})


def capture_value(value):
    issues = []
    clean = safe_response_content(value, issues)
    if not isinstance(clean, dict):
        raise ValueError("MODEL_STAGE_CANDIDATE_INVALID")
    if isinstance(value, ModelResponse):
        clean.pop("_response_meta", None)
        return {"schema": SCHEMA, "format": "response", "body": clean,
            "receipt": deepcopy(value.receipt), "diagnostics": [*value.diagnostics, *issues]}
    return {"schema": SCHEMA, "format": "legacy", "body": clean,
        "receipt": {"schema": RESPONSE_SCHEMA, "response_received": True}, "diagnostics": issues}


def process_received(record, bindings, input_digest):
    # These steps are deliberately after the raw candidate commit. They may
    # fail or be upgraded independently without changing the received bytes.
    from .responses import response_record
    from .reference_aliases import bind_response_record
    if (not isinstance(record, dict) or record.get("schema") != SCHEMA
            or not isinstance(record.get("receipt"), dict) or record["receipt"].get("response_received") is not True
            or not isinstance(record.get("diagnostics"), list)):
        raise ValueError("MODEL_RESPONSE_ENVELOPE_INVALID")
    body = record["body"]
    format_ = record.get("format")
    if format_ == "text" and isinstance(body, str):
        from ..providers import _parse_model_json
        body = ModelResponse(_parse_model_json(body), record["receipt"], record["diagnostics"])
    elif format_ == "response" and isinstance(body, dict):
        body = ModelResponse(body, record["receipt"], record["diagnostics"])
    elif format_ != "legacy" or not isinstance(body, dict):
        raise ValueError("MODEL_RESPONSE_ENVELOPE_INVALID")
    value, receipt = response_record(body)
    return bind_response_record(value, receipt, bindings, input_digest)
