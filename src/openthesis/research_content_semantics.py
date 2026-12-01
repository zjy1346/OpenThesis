"""One typed content view for adaptation, presentation and completeness.

Unknown fields remain in the durable candidate. They are not automatically
proof of analysis, nor permission to erase recognized independent siblings.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import re
from typing import Any

from .research_response import ROOT_METADATA_FIELDS


VERSION = "research-content-semantics-343-v1"
BODY_ALIASES = frozenset({"explanation", "rationale", "assessment", "commentary", "interpretation",
    "discussion", "finding", "findings", "分析", "正文", "结论", "結論", "摘要"})
BODY_FIELDS = frozenset({"text", "body", "summary", "analysis", "conclusion", "argument", "counterargument",
    "description", "mechanism", "condition", "indicator", "question", "reason", "narrative", *BODY_ALIASES})
CONTAINERS = frozenset({"report", "content", "stage", "claims", "opportunities", "growth_opportunities",
    "executive_summary", "business_model", "financial_quality", "balance_sheet", "competitive_position",
    "counterarguments", "scenarios", "thesis", "invalidation_conditions", "leading_indicators",
    "unresolved_questions", "implied_expectations", "management_and_capital_allocation", "existing_growth_engines",
    "industry_changes_and_value_allocation", "valuation_and_sensitivity", "evidence_and_methodology",
    "financial_analysis", "accounting_risk", "source_risk_review", "possible_moats", "risks", "unknowns",
    "strengths", "concerns", "risk_flags", "benign_explanations", "follow_up_questions", "assumptions",
    "strongest_counterarguments", "unsupported_assumptions", "missing_evidence", "information_gaps",
    "management", "capital_allocation", "industry_changes", "value_allocation", "methodology", "limitations",
    "sensitivity", "market_assumption", "sensitivity_note", "revenue_path", "evidence_basis", "base", "bear", "bull"})
_NON_CONTENT_ROLES = frozenset({"metadata", "source", "notice", "placeholder", "unknown"})
_PLACEHOLDERS = frozenset({"", "—", "-", "暂无", "暂无。", "暂无可显示内容。", "證據不足或尚未提供。",
    "证据不足或尚未提供。", "当前研究阶段未返回可验证的此章节内容。", "本研究階段未返回可驗證的此章節內容。",
    "insufficient evidence or not provided.", "this section was not returned with verifiable content in the current research stage.",
    "no displayable content.", "none.", "not available."})


@dataclass(frozen=True, slots=True)
class ContentBlock:
    path: str
    role: str
    body: Any


def analysis_text(value):
    if not isinstance(value, str):
        return False
    # Markdown decoration may surround an identifier; its internal underscores
    # are part of that identifier, not emphasis delimiters to concatenate away.
    text = re.sub(r"\s+", " ", re.sub(r"[`*>#\[\](){}]", "", value)).strip().strip("_").casefold()
    return (text not in _PLACEHOLDERS and not text.startswith(("insufficient evidence or not provided",
        "this section was not returned with verifiable content", "当前研究阶段未返回可验证", "本研究階段未返回可驗證"))
        and not re.fullmatch(r"(?:(?:fact|filing|evidence|artifact|run|source|claim|document):[\w.:/-]+|model_[a-z0-9_]+|[a-f0-9]{32,64})", text))


def semantic_field(name):
    key = str(name).casefold()
    if metadata_field(key):
        return False
    # Extensible professional shapes may name an analysis/risk rather than
    # using one rigid schema. Identity/status fields do not satisfy this test.
    return key in BODY_FIELDS | CONTAINERS or bool(re.search(
        r"(?:^|_)(?:analysis|assessment|rationale|explanation|discussion|interpretation|risks?|outlook|drivers?|implications?)(?:_|$)", key))


def metadata_field(name):
    key = str(name).casefold()
    return key.startswith("_") or key in ROOT_METADATA_FIELDS or bool(re.search(
        r"(?:^|_)(?:transport|revision|digest|hash|trace|schema|configuration|request_id|token_count|confidence_score)(?:_|$)", key))


def content_blocks(value, *, path="$", declared=True, include_claims=True):
    if isinstance(value, str):
        return (ContentBlock(path, "analysis" if declared else "metadata", value),)
    if isinstance(value, (list, tuple)):
        return tuple(block for index, child in enumerate(value)
            for block in content_blocks(child, path=f"{path}[{index}]", declared=declared, include_claims=include_claims))
    if not isinstance(value, dict):
        return ()
    role = str(value.get("role") or "").casefold()
    if role in _NON_CONTENT_ROLES:
        return (ContentBlock(path, "notice" if role in {"notice", "placeholder", "unknown"} else role, value),)
    result = []
    for key, child in value.items():
        name = str(key)
        if name == "claims" and not include_claims:
            # Explicit claims have their own body-bound verification. A
            # repeated inline claim does not erase a verified chapter body.
            continue
        if metadata_field(name):
            result.append(ContentBlock(path + "." + name, "metadata", child))
        else:
            result.extend(content_blocks(child, path=path + "." + name, declared=semantic_field(name), include_claims=include_claims))
    return tuple(result)


def _has_analysis_walk(value: Any, *, declared: bool, include_claims: bool) -> bool:
    if isinstance(value, str):
        return declared and analysis_text(value)
    if isinstance(value, (list, tuple)):
        return any(_has_analysis_walk(child, declared=declared, include_claims=include_claims) for child in value)
    if not isinstance(value, dict):
        return False
    role = str(value.get("role") or "").casefold()
    if role in _NON_CONTENT_ROLES:
        return False
    for key, child in value.items():
        name = str(key)
        if name == "claims" and not include_claims:
            continue
        if metadata_field(name):
            continue
        if _has_analysis_walk(child, declared=semantic_field(name), include_claims=include_claims):
            return True
    return False


def has_analysis(value, *, claim=False):
    if claim:
        if isinstance(value, (list, tuple)):
            return any(has_analysis(child, claim=True) for child in value)
        if not isinstance(value, dict):
            return analysis_text(value)
        if str(value.get("role") or "").casefold() in _NON_CONTENT_ROLES:
            return False
        return any(analysis_text(value.get(key)) for key in {"text", "body", "conclusion", "argument", *BODY_ALIASES})
    return _has_analysis_walk(value, declared=True, include_claims=True)


def normalize_content_aliases(value, *, path="$", claim=False, preserve_fields=frozenset(), declared=True):
    """Normalize derived content only; do not edit or replace the raw journal."""
    if isinstance(value, (list, tuple)):
        return [normalize_content_aliases(child, path=f"{path}[{index}]", claim=claim, declared=declared)
            for index, child in enumerate(value)]
    if not isinstance(value, dict):
        return deepcopy(value)
    if str(value.get("role") or "").casefold() in {"metadata", "source"}:
        return deepcopy(value)
    result = {}
    for key, child in value.items():
        if metadata_field(key):
            result[key] = deepcopy(child)
            continue
        canonical = key if key in preserve_fields or not declared else "text" if claim and key in {"body", "conclusion", "argument", *BODY_ALIASES} else "analysis" if key in BODY_ALIASES else key
        item = normalize_content_aliases(child, path=path + "." + key, claim=key == "claims", declared=semantic_field(key))
        if canonical in result and result[canonical] != item:
            # Multiple legitimate bodies remain separate, never scalarized.
            result[canonical] = [result[canonical], item]
        else:
            result[canonical] = item
    return result
