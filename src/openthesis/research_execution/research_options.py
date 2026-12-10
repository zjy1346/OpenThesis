"""Frozen choices for the official research workflow."""
from __future__ import annotations

import re
from typing import Any


DEPTH_GRAPH = "official-research-348-v1"
DELIVERY_GRAPH = "official-research-349-v1"
EVIDENCE_GRAPH = "official-research-350-v1"
_CUTOFF_DELIVERY_GRAPH = "official-research-351-v1"
_QUESTION_DELIVERY_GRAPH = "official-research-352-v1"
STANDARD_DELIVERY_GRAPH = "official-research-353-v1"
_QUESTION_GRAPHS = frozenset({_QUESTION_DELIVERY_GRAPH, STANDARD_DELIVERY_GRAPH})
EVIDENCE_GRAPHS = _QUESTION_GRAPHS | {EVIDENCE_GRAPH, _CUTOFF_DELIVERY_GRAPH}
DELIVERY_GRAPHS = EVIDENCE_GRAPHS | {DELIVERY_GRAPH}
DEPTH_GRAPHS = DELIVERY_GRAPHS | {DEPTH_GRAPH}
INTENSITIES = ("brief", "standard", "deep")
THINKING = ("auto", "off", "low", "medium", "high", "max")
_FIELDS = {"intensity", "thinking", "independent_review"}


class ResearchOptionsError(ValueError):
    def __init__(self, field: str, *, unknown: bool = False):
        self.field = field
        self.code = "RESEARCH_OPTIONS_UNKNOWN_FIELD" if unknown else "RESEARCH_OPTIONS_INVALID_FIELD"
        super().__init__(f"{self.code}: {field}")


def research_options(value: Any, *, official: bool, strict: bool = False) -> dict[str, Any]:
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ResearchOptionsError("research_options")
    if strict:
        unknown = next((field for field in value if field not in _FIELDS), None)
        if unknown is not None:
            location = (f"research_options.{unknown}" if isinstance(unknown, str)
                        and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,39}", unknown) else "research_options")
            raise ResearchOptionsError(location, unknown=True)
    intensity = value.get("intensity", "standard")
    thinking = value.get("thinking", "auto")
    review = value.get("independent_review", False)
    for field, valid in (("intensity", intensity in INTENSITIES), ("thinking", thinking in THINKING),
                         ("independent_review", type(review) is bool)):
        if not valid:
            raise ResearchOptionsError(f"research_options.{field}")
    if not official:
        if intensity != "standard" or review or thinking != "auto":
            raise ValueError("custom research packs use their own research and review policy")
        return {}
    return {"intensity": intensity, "thinking": thinking, "independent_review": review}


def depth_options(run: Any) -> dict[str, Any] | None:
    config = run.research_configuration or {}
    if config.get("official_graph") not in DEPTH_GRAPHS:
        return None
    options = research_options(config.get("research_options"), official=True)
    if config["official_graph"] in DELIVERY_GRAPHS:
        options["delivery"] = True
    if config["official_graph"] in EVIDENCE_GRAPHS:
        options["evidence_to_report"] = True
    if config["official_graph"] in _QUESTION_GRAPHS | {_CUTOFF_DELIVERY_GRAPH}:
        options["targeted_cutoff"] = True
    if config["official_graph"] in _QUESTION_GRAPHS and options["intensity"] == "standard":
        options["continue_missing_questions"] = True
        if config["official_graph"] == STANDARD_DELIVERY_GRAPH:
            options["question_packets"] = True
    return options
