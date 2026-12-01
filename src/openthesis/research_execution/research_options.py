"""Frozen choices for the official research workflow."""
from __future__ import annotations

from typing import Any


DEPTH_GRAPH = "official-research-348-v1"
DELIVERY_GRAPH = "official-research-349-v1"
DEPTH_GRAPHS = frozenset({DEPTH_GRAPH, DELIVERY_GRAPH})
INTENSITIES = ("brief", "standard", "deep")
THINKING = ("auto", "off", "low", "medium", "high", "max")


def research_options(value: Any, *, official: bool) -> dict[str, Any]:
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("invalid research options")
    intensity = value.get("intensity", "standard")
    thinking = value.get("thinking", "auto")
    review = value.get("independent_review", False)
    if intensity not in INTENSITIES or thinking not in THINKING or type(review) is not bool:
        raise ValueError("invalid research options")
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
    if config["official_graph"] == DELIVERY_GRAPH:
        options["delivery"] = True
    return options
