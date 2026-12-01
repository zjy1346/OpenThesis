"""Pure dependency planner for model-stage recovery.

The planner does not call providers, mutate storage, or know about UI routes.
It converts append-only artifacts and continuity attempts into one minimal,
hashable plan that every compatibility retry endpoint must execute through.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Iterable
from .research_execution.registry import (
    COMPACT_LOCAL_STAGES, COMPACT_OFFICIAL_GRAPH, compact_official_registry, standard_model_registry,
)
from .research_execution.stage_status import canonical_stage, read_stage_statuses
from .research_materials import material_capabilities
from .resilience.contracts import digest


BASE_AGENTS = (
    "financial-analyst",
    "business-analyst",
    "accounting-risk-analyst",
)


@dataclass(frozen=True, slots=True)
class RecoveryPlan:
    target: str
    stages: tuple[str, ...]
    reason: str
    input_artifact_ids: tuple[str, ...]
    request_state_digest: str = ""

    @property
    def available(self) -> bool:
        return bool(self.stages)

    @property
    def plan_hash(self) -> str:
        encoded = json.dumps(
            {
                "target": self.target,
                "stages": self.stages,
                "reason": self.reason,
                "inputs": self.input_artifact_ids,
                "request_state_digest": self.request_state_digest,
            },
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "available": self.available,
            "stages": list(self.stages),
            "reason": self.reason,
            "input_artifact_ids": list(self.input_artifact_ids),
            "plan_hash": self.plan_hash,
        }


class ResearchRecoveryPlanner:
    """Plan from the same normalized stage actions used by every caller."""

    _TARGET_STAGE = {"growth": "growth-opportunities", "counter-analysis": "counter-analysis",
        "forecast-scenarios": "forecast-scenarios", "synthesis": "final-synthesis"}
    _ORDER = ("growth-opportunities", "counter-analysis", "forecast-scenarios", "final-synthesis")

    @staticmethod
    def _latest(items, kind):
        return next((item for item in reversed(items) if item.get("artifact_type") == kind), None)

    @classmethod
    def _prerequisites(cls, stage, items):
        summary = cls._latest(items, "deterministic-financial-summary")
        content = summary.get("content") if isinstance(summary, dict) else None
        if not isinstance(content, dict):
            return False
        company = content.get("company")
        capabilities = set(material_capabilities({"evidence": content.get("evidence", [])}))
        if isinstance(company, dict) and company.get("cik") and company.get("ticker"):
            capabilities.add("company_identity")
        try:
            return not standard_model_registry().get(stage).missing_capabilities(capabilities)
        except KeyError:
            return False

    def plan(self, artifacts, continuity=None, *, target="auto", request_states=()):
        items = tuple(item for item in artifacts if isinstance(item, dict))
        manifest = self._latest(items, "source-reading-manifest") or {}
        from .research_execution.research_options import DEPTH_GRAPHS
        graph_version = (manifest.get("content") or {}).get("official_graph")
        compact = graph_version in DEPTH_GRAPHS | {COMPACT_OFFICIAL_GRAPH}
        intensity = (manifest.get("content") or {}).get("research_intensity", "standard")
        registry = compact_official_registry(graph_version, intensity=intensity) if compact else standard_model_registry()
        wires = tuple(request_states)
        statuses = read_stage_statuses(items, request_states=wires)
        inputs = {status.candidate_ref for status in statuses.values() if status.candidate_ref}
        for kind in ("deterministic-financial-summary", "deterministic-valuation", "verified-research-dossier"):
            latest = self._latest(items, kind)
            if latest and latest.get("artifact_id"):
                inputs.add(str(latest["artifact_id"]))
        identities = tuple(sorted(inputs))
        state_identity = digest({"requests": wires,
            "statuses": {key: value.to_dict() for key, value in sorted(statuses.items())}})
        def make(name, stages=(), reason="no_recoverable_stage"):
            return RecoveryPlan(name, tuple(stages), reason, identities, state_identity)
        def remote(status):
            return bool(status and status.action and status.action.code in {
                "retry_generation", "change_configuration"} or status and status.action
                and status.action.code == "wait_remote" and status.action.requires_confirmation)
        if target in {"auto", "model-stages", "base-agents"}:
            aggregate = statuses.get("base-agents")
            explicit_failure = remote(aggregate) or any(remote(statuses.get(agent)) for agent in BASE_AGENTS)
            material = self._latest(items, "deterministic-financial-summary") or {}
            ready = isinstance(material.get("content"), dict) and material["content"].get("research_ready") is True
            if explicit_failure or ready:
                if any(item.get("artifact_type") == "agent-analysis" and not item.get("agent_id") for item in items):
                    return make(target, reason="unbound_agent_artifact_requires_review")
                missing = tuple(agent for agent in BASE_AGENTS if agent not in statuses or remote(statuses[agent]))
                if missing:
                    roots = {COMPACT_LOCAL_STAGES.get(stage, stage) for stage in missing} if compact else missing
                    return make("model-stages", registry.descendants(roots), "base_stage_incomplete")
            if target in {"model-stages", "base-agents"}:
                return make("model-stages")
        stage = canonical_stage(target)
        if target == "auto":
            stage = next((key for key in self._ORDER if remote(statuses.get(key))), "")
        if stage not in self._ORDER:
            return make(target)
        status = statuses.get(stage)
        if status is not None and not remote(status):
            return make(target, reason="saved_content_requires_local_revalidation" if status.action
                and status.action.code == "revalidate_local" else "stage_already_complete_or_active")
        if not self._prerequisites(stage, items):
            return make(target, reason="stage_capabilities_unavailable")
        label = {"growth-opportunities": "growth", "final-synthesis": "synthesis"}.get(stage, stage)
        root = COMPACT_LOCAL_STAGES.get(stage, stage) if compact else stage
        return make(label, registry.descendants((root,)), "stage_incomplete")

    def failure_code(self, artifacts, target):
        statuses = read_stage_statuses(artifacts)
        stage = canonical_stage(target)
        if stage == "model-stages":
            stage = next((key for key in BASE_AGENTS if statuses.get(key) and statuses[key].error_code), "base-agents")
        return statuses[stage].error_code if stage in statuses else ""

    def describe(self, artifacts, continuity=None, *, target="auto", request_states=()):
        items, wires = tuple(artifacts), tuple(request_states)
        statuses = read_stage_statuses(items, request_states=wires)
        plan = self.plan(items, continuity, target=target, request_states=wires)
        relevant = [status for stage, status in statuses.items() if not plan.stages or stage in plan.stages]
        unknown = sorted(status.stage_id for status in relevant if status.generation_state == "remote_unknown")
        active = any(status.generation_state == "active" for status in relevant)
        saved = sorted(status.stage_id for status in statuses.values() if status.action
            and status.action.code == "revalidate_local")
        operations = []
        if saved:
            operations.append({"code": "revalidate_saved_content", "stages": saved,
                "requires_provider": False, "requires_confirmation": False})
        if plan.available:
            operations.append({"code": "authorize_new_attempt_for_unknown" if unknown else "resume_missing_analysis",
                "stages": list(plan.stages), "requires_provider": True,
                "requires_confirmation": bool(unknown), "possible_duplicate_charge": bool(unknown)})
        return {**plan.to_dict(), "available": plan.available, "error_code": self.failure_code(items, plan.target),
            "requires_new_attempt_authorization": bool(unknown), "unknown_stages": unknown,
            "request_in_progress": active, "operations": operations,
            "stage_statuses": {stage: status.to_dict() for stage, status in statuses.items()},
            "actions": [status.to_dict()["action"] for status in statuses.values() if status.action]}
