"""Immutable receipts computed while serializing the actual final user text.

Receipts contain only sizes, boundaries and hashes. They are not cache/token
usage and do not retain a second copy of source material.
"""
from __future__ import annotations

from hashlib import sha256
import json
from types import MappingProxyType

from ..resilience.contracts import digest


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _content_only(value):
    if isinstance(value, dict):
        return {key: _content_only(child) for key, child in value.items()
            if not key.startswith("_") and key not in {"created_at", "updated_at", "attempt_id"}}
    if isinstance(value, list):
        return [_content_only(child) for child in value]
    return value


def _work(payload, text):
    material = {key: payload[key] for key in ("research_context", "material_registry", "common_core",
        "source_package", "late_evidence", "sources", "repair_material", "material") if key in payload}
    reading = payload.get("reading_assignment")
    if isinstance(reading, dict) and reading.get("current_research_state") is not None:
        material["current_research_state"] = reading["current_research_state"]
    sequence = lambda value: value if isinstance(value, (list, tuple)) else ()
    claims = [{"path": item.get("path"), "original_claim": item.get("original_claim")}
        for item in sequence(payload.get("targets")) if isinstance(item, dict) and "original_claim" in item]
    delivery = payload.get("sectional_delivery")
    targets = sequence(payload.get("target_fields")) or sequence(delivery.get("sections") if isinstance(delivery, dict) else None) or [
        item.get("assertion_id") for item in sequence(payload.get("assertions")) if isinstance(item, dict)]
    return MappingProxyType({"obligation": digest(payload["assigned_research_obligations"]) if "assigned_research_obligations" in payload else None,
        "targets": tuple(targets or ()), "source_version": digest(material) if material else digest(text),
        "completed_digest": digest(_content_only(claims or payload.get("prior_artifacts", {}))),
        "strategy_digest": digest({key: payload.get(key) for key in
            ("agent", "agent_role", "task_instructions", "output_schema", "claim_contract")})})


class CompiledPrompt(str):
    def __new__(cls, text, receipt, work):
        value = super().__new__(cls, text)
        value.receipt = MappingProxyType(receipt)
        value.work_descriptor = work
        return value

    def __setattr__(self, key, value):
        if hasattr(self, key):
            raise AttributeError("Compiled prompt receipt is immutable")
        super().__setattr__(key, value)

    def __deepcopy__(self, memo):
        return self


def encode_prompt(payload, *, verified_source_bindings=None):
    pieces, fields, cursor, prefix_end = ["{"], [], 1, None
    for index, (key, value) in enumerate(payload.items()):
        separator = "," if index else ""
        if key == "agent":
            prefix_end = cursor
        label, body = _json(key) + ":", _json(value)
        start = cursor + len((separator + label).encode())
        end = start + len(body.encode())
        pieces.extend((separator, label, body))
        fields.append((key, start, end, sha256(body.encode()).hexdigest()))
        cursor = end
    pieces.append("}")
    text = "".join(pieces)
    encoded = text.encode()
    packet = payload.get("source_package")
    receipt = {"schema": "compiled-user-receipt-342-v1", "user_sha256": sha256(encoded).hexdigest(),
        "user_bytes": len(encoded), "fields": tuple(fields),
        "prefix_end": prefix_end, "prefix_sha256": sha256(encoded[:prefix_end]).hexdigest() if prefix_end is not None else None,
        "packet_id": packet.get("packet_id", "non-research") if isinstance(packet, dict) else "non-research",
        "basis": "actual_final_user_utf8"}
    prompt = CompiledPrompt(text, receipt, _work(payload, text))
    # Host-only; not a field in the JSON or usage diagnostics. Dispatch
    # can reuse the closure checked against this exact immutable wire.
    if verified_source_bindings is not None:
        prompt.verified_source_bindings = tuple(sorted(verified_source_bindings.items()))
    return prompt


def inspect_prompt(text):
    if isinstance(text, CompiledPrompt):
        return text
    try:
        payload = json.loads(text)
    except (ValueError, TypeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    # Legacy/custom free-form prompts remain byte-for-byte unchanged. Their
    # top-level offsets are unknown, not reconstructed and called actual.
    return CompiledPrompt(text, {"schema": "compiled-user-receipt-342-v1", "user_sha256": sha256(text.encode()).hexdigest(),
        "user_bytes": len(text.encode()), "fields": (), "prefix_end": None, "prefix_sha256": None,
        "packet_id": "legacy-unmeasured", "basis": "legacy_boundaries_unknown"}, _work(payload, text))
