"""One pure compatibility adapter for durable stage state and recovery actions.

This is a read model, not another executor. Only checkpoints/host receipts own
generation and validation; legacy model bodies cannot manufacture those bits.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any, Iterable

from ..resilience.contracts import digest


STAGE_ALIASES = {
    "growth": "growth-opportunities", "growth-opportunity-analyst": "growth-opportunities",
    "counterarguments": "counter-analysis", "skeptical-analyst": "counter-analysis",
    "scenarios": "forecast-scenarios", "forecast-analyst": "forecast-scenarios",
    "synthesis": "final-synthesis", "research-synthesizer": "final-synthesis",
}
ARTIFACT_STAGES = {"growth-opportunities": "growth-opportunities",
    "counter-analysis": "counter-analysis", "forecast-scenarios": "forecast-scenarios",
    "research-report": "final-synthesis"}
SUCCESS = frozenset({"completed_verified", "completed_partial", "reused_verified"})
EMPTY_ERRORS = frozenset({"empty_content", "MODEL_EMPTY_CONTENT", "STAGE_RESPONSE_UNAVAILABLE"})


def canonical_stage(stage: str) -> str:
    return STAGE_ALIASES.get(stage, stage)


@dataclass(frozen=True, slots=True)
class RecoveryAction:
    code: str
    stage_id: str
    reason: str
    expected_version: str = ""
    requires_provider: bool = False
    requires_confirmation: bool = False


@dataclass(frozen=True, slots=True)
class StageStatus:
    stage_id: str
    generation: int = 0
    generation_state: str = "missing"
    verification_state: str = "pending"
    candidate_ref: str = ""
    error_code: str = ""
    action: RecoveryAction | None = None
    input_digest: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _has_body(candidate: dict) -> bool:
    # Content classification is shared with report coverage, never inferred
    # from an error/sentinel or the mere existence of a candidate container.
    if candidate.get("_response_error") in EMPTY_ERRORS:
        return False
    from ..research_coverage import has_analysis
    return has_analysis(candidate)


def _action(status: StageStatus) -> StageStatus:
    code = status.error_code
    if status.verification_state in {"completed_verified", "reused_verified"} or status.generation_state == "legacy_complete":
        return status
    if status.generation_state in {"active", "remote_unknown"}:
        action = RecoveryAction("wait_remote", status.stage_id, code or "MODEL_REQUEST_IN_PROGRESS",
            requires_confirmation=status.generation_state == "remote_unknown")
    elif code == "MODEL_RESPONSE_BODY_NOT_SAVED" or any(part in code for part in ("AUTH", "UNAUTHORIZED", "CONFIGURATION", "CREDENTIAL", "QUOTA", "BUDGET")):
        action = RecoveryAction("change_configuration", status.stage_id, code)
    elif code.startswith(("SOURCE_", "FILING_")):
        action = RecoveryAction("repair_sources", status.stage_id, code)
    elif status.generation_state == "received_content" and status.verification_state not in {
            "completed_partial", "needs_action", "failed_internal"}:
        action = RecoveryAction("revalidate_local", status.stage_id, code or "VERIFICATION_PENDING")
    else:
        action = RecoveryAction("retry_generation", status.stage_id, code or "STAGE_CONTENT_MISSING",
            requires_provider=True)
    version = digest({key: value for key, value in asdict(status).items() if key != "action"})
    return replace(status, action=replace(action, expected_version=version))


def _adapt(item: dict) -> tuple[StageStatus, int] | None:
    kind, content = item.get("artifact_type"), _dict(item.get("content"))
    rank = 1
    legacy_complete = False
    if kind == "stage-content-flow" and isinstance(content.get("stage_status"), dict):
        raw = content["stage_status"]
        try:
            # This field is written only by the host publication adapter.
            fields = {key: raw[key] for key in StageStatus.__dataclass_fields__ if key in raw and key != "action"}
            return _action(StageStatus(**fields)), 4
        except (TypeError, ValueError):
            return None
    if kind in {"stage-checkpoint", "stage-candidate"}:
        result = _dict(content.get("result"))
        stage = canonical_stage(str(result.get("stage_id") or ""))
        candidate = _dict(result.get("candidate"))
        validation = _dict(result.get("validation"))
        state = str(validation.get("state") or "pending")
        code = str(candidate.get("_provider_error_code") or candidate.get("_response_error")
            or result.get("error_code") or next(iter(validation.get("issues") or ()), ""))
        generation = content.get("generation", 0)
        input_digest = str(result.get("input_digest") or "")
        rank = 3 if kind == "stage-checkpoint" else 2
    elif kind == "stage-outcome":
        stage = canonical_stage(str(content.get("stage") or content.get("agent_id") or ""))
        candidate, state, code = {}, "needs_action", str(content.get("error_code") or "")
        generation, input_digest, rank = content.get("generation", 0), "", 0
        legacy_complete = content.get("outcome") in {"complete", "completed"} or (
            stage == "base-agents" and type(content.get("completed")) is int and content["completed"] > 0
            and content.get("outcome") not in {"needs_action", "waiting_retryable", "failed_internal"})
        if legacy_complete:
            # An old aggregate count cannot identify missing roles or prove
            # all succeeded. It grants neither a replay nor financial trust.
            state, code = "legacy_partial", ""
    elif kind in ARTIFACT_STAGES or kind == "agent-analysis":
        stage = ARTIFACT_STAGES.get(kind, str(item.get("agent_id") or ""))
        audit = _dict(content.get("_audit"))
        candidate = _dict(audit.get("result")) or _dict(content.get("result")) or content
        validation = _dict(audit.get("verification")) or _dict(content.get("verification")) or _dict(content.get("_validation"))
        code = str(candidate.get("_provider_error_code") or candidate.get("_response_error") or "")
        state = str(content.get("trusted_state") or content.get("_verification_state") or
            ("completed_verified" if validation.get("passed") is True else "pending"))
        if kind == "research-report" and content.get("mode") in {"synthesis-incomplete", "staged-fallback"}:
            state = "needs_action"
            diagnostic = _dict(content.get("diagnostics"))
            code = str(diagnostic.get("provider_error_code") or
                ("MODEL_REQUEST_COMPILATION_FAILED" if diagnostic.get("processing_phase") == "request_compilation"
                 else "MODEL_CONTEXT_CAPACITY" if diagnostic.get("parse_error_class") == "context_budget_exceeded"
                 else "MODEL_PROVIDER_ERROR" if diagnostic.get("parse_error_class") == "provider_error"
                 else "MODEL_RESPONSE_INVALID"))
        generation, input_digest = content.get("generation", 0), ""
    else:
        return None
    if not stage:
        return None
    body = _has_body(candidate)
    return _action(StageStatus(stage, generation if type(generation) is int and generation >= 0 else 0,
        "legacy_complete" if legacy_complete else "received_content" if body else "received_empty" if code in EMPTY_ERRORS else "missing",
        state, str(item.get("artifact_id") or "") if body else "", code, input_digest=input_digest)), rank


def recorded_checkpoint_states(artifacts: Iterable[dict]) -> dict[tuple[str, str], int]:
    groups: dict[tuple[str, str], int] = {}
    for item in artifacts:
        if item.get("artifact_type") != "stage-checkpoint":
            continue
        adapted = _adapt(item)
        if adapted is None:
            continue
        status, _ = adapted
        state = status.verification_state
        if state == "pending":
            validation = _dict(_dict(_dict(item.get("content")).get("result")).get("validation"))
            state = "failed_verification" if validation.get("passed") is False else status.generation_state
        key = status.stage_id, state
        groups[key] = groups.get(key, 0) + 1
    return groups


def read_stage_statuses(artifacts: Iterable[dict], *, request_states: Iterable[dict] = ()) -> dict[str, StageStatus]:
    """Normalize once, ordered by bound generation then checkpoint precedence.

    An unbound legacy outcome cannot undo a canonical checkpoint. A newer
    canonical failure still supersedes an older success; no success is invented.
    """
    selected: dict[str, tuple[tuple[int, int, int], StageStatus]] = {}
    for index, item in enumerate(artifacts):
        if not isinstance(item, dict) or (adapted := _adapt(item)) is None:
            continue
        status, priority = adapted
        order = (status.generation, int(priority >= 2), index)
        if status.stage_id not in selected or order > selected[status.stage_id][0]:
            selected[status.stage_id] = (order, status)
    result = {stage: status for stage, (_order, status) in selected.items()}
    for wire in request_states:
        stage = canonical_stage(str(wire.get("stage_id") or ""))
        generation = wire.get("generation", 0)
        previous = result.get(stage, StageStatus(stage))
        if not stage or type(generation) is not int or generation < previous.generation:
            continue
        local_pending = wire.get("state") in {"running", "received", "local_processing_failed"} and wire.get("response_received")
        if not (wire.get("active") or wire.get("unknown")):
            if local_pending and not (generation == previous.generation and previous.verification_state in {"completed_verified", "reused_verified"}):
                result[stage] = _action(StageStatus(stage, generation,
                    "received_content" if wire.get("has_received_body") else "missing",
                    "pending", str(wire.get("id") or "") if wire.get("has_received_body") else "",
                    "MODEL_RESPONSE_LOCAL_PROCESSING_INTERRUPTED" if wire.get("has_received_body") else "MODEL_RESPONSE_BODY_NOT_SAVED"))
            continue
        result[stage] = _action(StageStatus(stage, generation,
            "active" if wire.get("active") else "remote_unknown", "pending", "",
            "MODEL_REQUEST_IN_PROGRESS" if wire.get("active") else "MODEL_SUBMISSION_UNKNOWN"))
    return result
