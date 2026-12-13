"""Versioned immutable report document and its format-only renderers.

Artifacts are adapted once at the report boundary.  The resulting document
contains presentation-neutral block nodes and structured claim/source views;
the two renderers below only lay those blocks out and escape them.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import copy
import hashlib
import json
from decimal import Decimal, InvalidOperation
from html import escape
import math
import re
from typing import Any, Sequence
from urllib.parse import urlsplit

from .i18n import EN, ZH_HANT, normalize_language
from .financial_metric_policy import apply_metric_policy, metric_profile, metric_applicable, bank_metric_notice
from .financials import (
    cash_conversion_definition,
    format_cash_conversion,
    format_growth,
    format_money,
    format_percent,
    read_metric_period,
    reverse_dcf_disclaimer,
    reverse_dcf_status_text,
)
from .report_content import (
    ValidationRecord,
    section_content_metadata,
    validation_record_for_artifact,
    read_trusted_snapshots,
    node_validation_record,
    minimum_presentation,
    unresolved_content_invalidations,
    invalidated_content_sections,
    project_financial_source_corrections,
)


@dataclass(frozen=True, slots=True)
class MoneyFact:
    concept: str
    value: float
    currency: str
    unit_scale: float = 1.0
    unit_provenance: str = "normalized"
    scope: str = "consolidated"
    period: str = ""
    generation_id: str = ""
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ReportNode:
    kind: str
    text: str = ""
    rows: tuple[tuple[str, ...], ...] = ()
    level: int = 0
    confidence_tier: str = ""
    money_facts: tuple[MoneyFact, ...] = ()
    # Appended defaults preserve positional construction and old serialized
    # nodes that contain only the original six fields.
    role: str = "unknown"
    source_ids: tuple[str, ...] = ()
    validation_record: ValidationRecord = ValidationRecord()
    materiality: str = "unknown"
    # Optional presentation link to a chapter-level verification note. Old
    # serialized nodes and positional constructors keep their prior defaults.
    verification_note_id: str = ""


def _financial_conflict_nodes(verification, evidence, locale):
    from .report_projection import report_field_label
    from .research import _claim_matches_financial_evidence

    def amount(value, unit):
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            return None
        if not number.is_finite():
            return None
        ratio = unit in {"ratio", "pure"}
        if ratio:
            sign, digits, exponent = number.as_tuple()
            number = Decimal((sign, digits, exponent + 2))
        text = format(number, ",f") if -20 <= number.adjusted() <= 30 else str(number)
        if "." in text and "E" not in text:
            text = text.rstrip("0").rstrip(".")
        return text + ("%" if ratio else f" {unit}")

    records = {item["evidence_id"]: item for item in evidence
               if item.get("evidence_id") and item.get("kind") == "financial_fact"}
    rows = verification.get("claim_verifications")
    nodes, seen = [], set()
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict) or row.get("state") != "contradicted" or row.get("issue_code") not in {
            "CLAIM_VALUE_CONFLICT", "CLAIM_EVIDENCE_AMBIGUOUS",
        }:
            continue
        claim = row.get("normalized_claim")
        if not isinstance(claim, dict) or not claim.get("concept") or claim.get("value") is None:
            continue
        identity = {key: claim[key] for key in ("concept", "company_cik", "scope", "consolidated_scope",
            "end_date", "start_date", "fiscal_year", "fiscal_period", "unit", "currency", "dimensions")
            if claim.get(key) not in (None, "")}
        refs = row.get("evidence_ids")
        for ref in refs if isinstance(refs, list) else ():
            record = records.get(ref) if isinstance(ref, str) else None
            if not record or not _claim_matches_financial_evidence(identity, record):
                continue
            unit = str(record.get("currency") or record.get("unit") or "")
            if re.fullmatch(r"(?:[A-Z]{3}|ratio|pure|shares|percent|%)", unit) is None:
                continue
            stated, sourced = amount(claim["value"], unit), amount(record.get("value"), unit)
            key = (ref, stated, sourced)
            if not stated or not sourced or stated == sourced or key in seen:
                continue
            seen.add(key)
            label = report_field_label(claim["concept"], locale)
            row_label = record.get("reported_concept")
            page = record.get("source_page")
            if locale == EN:
                text = f"{label} · Research claim {stated} · Disclosed {sourced}"
                text += f" · Page {page}" if type(page) is int else ""
            else:
                chinese = "研究結論" if locale == ZH_HANT else "研究结论"
                text = f"{label} · {chinese} {stated} · 披露 {sourced}"
                text += f" · 第 {page} 页" if type(page) is int and locale != ZH_HANT else (
                    f" · 第 {page} 頁" if type(page) is int else "")
            if isinstance(row_label, str) and row_label.strip():
                text += " · " + " ".join(row_label.split())
            nodes.append(ReportNode("list_item", text, role="notice", source_ids=(ref,)))
    return nodes


@dataclass(frozen=True, slots=True)
class SectionBlock:
    section_id: str
    title: str
    body: str
    nodes: tuple[ReportNode, ...]
    claim_ids: tuple[str, ...] = ()
    assumption_ids: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    state: str = "available"
    source_artifact_ids: tuple[str, ...] = ()
    verification_state: str = "unknown"
    is_substantive: bool | None = None
    diagnostic_code: str = ""
    is_visible: bool | None = None
    completeness: str = "unknown"

    def __post_init__(self) -> None:
        # Older serialized sections omit the new semantic fields. Derive them
        # from node metadata rather than reviving the prior length heuristic.
        if self.is_visible is None:
            object.__setattr__(
                self,
                "is_visible",
                bool(self.body.strip()) or any(_node_markdown(node).strip() for node in self.nodes),
            )
        if self.is_substantive is None:
            semantic_nodes = _section_node_semantics(self.section_id, self.nodes)
            object.__setattr__(
                self,
                "is_substantive",
                _section_is_substantive(self.section_id, semantic_nodes),
            )


@dataclass(frozen=True, slots=True)
class ClaimIdentity:
    company: str = ""
    concept: str = ""
    period: str = ""
    scope: str = ""
    currency: str = ""
    unit: str = ""


@dataclass(frozen=True, slots=True)
class ClaimView:
    claim_id: str
    text: str
    kind: str
    state: str
    identity: ClaimIdentity
    value: str | int | float | bool | None
    evidence_ids: tuple[str, ...] = ()
    assumption_id: str = ""
    confidence: float | None = None
    confidence_present: bool = False
    claim_channel: str = ""
    evidence_id: str = ""


@dataclass(frozen=True, slots=True)
class SourceRef:
    source_id: str
    document_id: str
    title: str
    url: str
    locators: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    evidence_locations: tuple[tuple[str, str], ...]
    document_only: bool = False


@dataclass(frozen=True, slots=True)
class DeliveryDiagnostic:
    code: str
    severity: str
    location: str
    affected_ids: tuple[str, ...] = ()
    action: str = "Review the affected item; other report content remains available."


@dataclass(frozen=True, slots=True)
class RunDigest:
    run_id: str
    artifact_count: int
    final_report_available: bool
    continuity_state: str = "unknown"
    run_status: str = ""


@dataclass(frozen=True, slots=True)
class ReadinessView:
    state: str = "unknown"
    complete: bool = False
    substantive_sections: tuple[str, ...] = ()
    missing_sections: tuple[str, ...] = ()
    missing_stages: tuple[str, ...] = ()
    issues: tuple[str, ...] = ()
    recovery_action: str = ""
    coverage: dict[str, Any] | None = None
    origin: str = ""

    def to_dict(self) -> dict[str, Any]:
        result = {
            "state": self.state,
            "complete": self.complete,
            "substantive_sections": list(self.substantive_sections),
            "missing_sections": list(self.missing_sections),
            "missing_stages": list(self.missing_stages),
            "issues": list(self.issues),
            "recovery_action": self.recovery_action,
        }
        if self.coverage is not None:
            result["coverage"] = copy.deepcopy(self.coverage)
        if self.origin:
            result["origin"] = self.origin
        return result


@dataclass(frozen=True, slots=True)
class ReportDocument:
    schema_version: str
    run_id: str
    company_name: str
    language: str
    sections: tuple[SectionBlock, ...]
    claims: tuple[ClaimView, ...]
    sources: tuple[SourceRef, ...]
    readiness: ReadinessView
    delivery_diagnostics: tuple[DeliveryDiagnostic, ...]
    run_digest: RunDigest
    include_technical: bool = False
    research_intensity: str = ""
    independent_review: dict[str, Any] | None = None


READING_DETAILS_SECTIONS = frozenset({
    "evidence-sources", "verification-results", "verification-summary", "research-process",
    "technical-details", "source-corrections",
})


def _adapt_nested_expectation_narrative(artifacts: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Lift explicitly supported scenario analysis prose into a typed field.

    Some older payloads kept narrative one layer below ``analysis`` under
    ``revenue_path``/``evidence_basis``.  These named fields are safe prose,
    unlike arbitrary nested protocol strings; copy and normalize only these
    known paths for the read-only presentation adapter.
    """
    adapted = list(artifacts)
    target_idx = next(
        (index for index in range(len(adapted) - 1, -1, -1) if adapted[index].get("artifact_type") == "research-report"),
        None,
    )
    if target_idx is None:
        return adapted
    target = adapted[target_idx]
    content = target.get("content") if isinstance(target, dict) else None
    report = content.get("report") if isinstance(content, dict) else None
    expectations = report.get("implied_expectations") if isinstance(report, dict) else None
    scenarios = expectations.get("scenarios") if isinstance(expectations, dict) else None
    if not isinstance(scenarios, dict):
        return adapted
    needs_adapt = any(
        scenario_name in {"base", "bear", "bull"}
        and isinstance(scenario, dict)
        and isinstance(scenario.get("analysis"), dict)
        and any(isinstance(scenario["analysis"].get(key), str) and scenario["analysis"].get(key).strip()
                for key in ("revenue_path", "evidence_basis"))
        for scenario_name, scenario in scenarios.items()
    )
    if not needs_adapt:
        return adapted
    adapted[target_idx] = copy.deepcopy(target)
    target = adapted[target_idx]
    scenarios = target["content"]["report"]["implied_expectations"]["scenarios"]
    for scenario_name, scenario in scenarios.items():
        if scenario_name not in {"base", "bear", "bull"} or not isinstance(scenario, dict):
            continue
        analysis = scenario.get("analysis")
        if not isinstance(analysis, dict):
            continue
        narrative = " ".join(
            value.strip()
            for key in ("revenue_path", "evidence_basis")
            if isinstance((value := analysis.get(key)), str) and value.strip()
        )
        if narrative:
            scenario["analysis"] = {"summary": narrative}
    return adapted


def _value(value: Any) -> str | int | float | bool | None:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return None


def _slug(title: str, ordinal: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")
    return slug or f"section-{ordinal}"


def _verification_note_number(node: ReportNode) -> str:
    value = node.verification_note_id
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]+", value) else ""


def _verification_marker_markdown(node: ReportNode) -> str:
    number = _verification_note_number(node)
    return f" [^{number}]" if number else ""


def _markdown_literal(value: str) -> str:
    return escape(value, quote=False).replace("`", r"\`").replace("[", r"\[").replace("]", r"\]")


def _node_markdown(node: ReportNode, language: str = EN) -> str:
    if node.kind == "verification_note":
        number = _verification_note_number(node)
        if not number:
            return ""
        source_label = "Sources" if language == EN else "來源" if language == ZH_HANT else "来源"
        source_ids = ", ".join(f"`{_markdown_literal(item)}`" for item in node.source_ids)
        sources = f" {source_label}: {source_ids}" if source_ids else ""
        return f"[^{number}]: {_markdown_literal(node.text)}{sources}"
    if node.kind in {"heading", "confidence_heading"}:
        level = 3 if node.kind == "confidence_heading" else min(6, max(1, node.level or 2))
        return f"{'#' * level} {node.text}{_verification_marker_markdown(node)}"
    if node.kind == "quote":
        return f"> {node.text}{_verification_marker_markdown(node)}"
    if node.kind == "list_item":
        return f"- {node.text}{_verification_marker_markdown(node)}"
    if node.kind == "table" and node.rows:
        header, *body = node.rows
        separator = tuple("---" for _ in header)

        def markdown_cell(cell: str) -> str:
            normalized = cell.replace("\r\n", "\n").replace("\r", "\n")
            return normalized.replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")

        rendered = "\n".join(
            "| " + " | ".join(markdown_cell(cell) for cell in row) + " |"
            for row in (header, separator, *body)
        )
        number = _verification_note_number(node)
        return rendered + (f"\n[^{number}]" if number else "")
    return node.text + _verification_marker_markdown(node)


def _nodes_markdown(nodes: Sequence[ReportNode], language: str = EN) -> str:
    return "\n\n".join(text for node in nodes if (text := _node_markdown(node, language)).strip())


def _localized_section_title(key: str, language: str) -> str:
    from .reporting import SECTION_LABELS_EN, SECTION_LABELS_HANT, SECTION_LABELS_ZH

    labels = SECTION_LABELS_EN if language == EN else SECTION_LABELS_HANT if language == ZH_HANT else SECTION_LABELS_ZH
    return labels.get(key, "Supplementary Research" if language == EN else
        "補充研究" if language == ZH_HANT else "补充研究")


def _scalar_text(value: Any, key: str | None, language: str) -> str:
    from .report_projection import format_report_semantic_value, report_display_value

    if value == "Additional nested analysis is pending review; the original candidate was retained but could not be projected past the safe nesting limit.":
        return value if language == EN else (
            "補充巢狀分析尚待檢查；原始候選已保留，但層級超過安全呈現上限。"
            if language == ZH_HANT else "补充嵌套分析尚待检查；原始候选已保留，但层级超过安全呈现上限。")

    # Historical node proofs store range endpoints as individual leaves.
    # The declared field still has fractional-rate semantics at that leaf.
    semantic_key = ('probability' if key in {'probability_range', 'revenue_cagr_range', 'operating_margin_range'}
                    and isinstance(value, (int, float)) and not isinstance(value, bool) else key)
    formatted = format_report_semantic_value(value, semantic_key)
    if formatted is not None:
        return formatted
    if isinstance(value, bool):
        return ("Yes" if value else "No") if language == EN else ("是" if value else "否")
    if isinstance(value, float):
        return f"{value:,.4f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, str):
        return report_display_value(value, language)
    return str(value)


def _semantic_nodes(value: Any, language: str, *, depth: int = 0, field: str | None = None) -> list[ReportNode]:
    from .report_projection import _INTERNAL_FIELDS, report_field_label

    if value is None or value == "":
        return []
    if isinstance(value, str):
        rendered = _scalar_text(value, field, language)
        if not rendered.strip():
            return []
        return [ReportNode("paragraph" if depth == 0 else "list_item", rendered)]
    if isinstance(value, (int, float, bool)):
        return [ReportNode("list_item", _scalar_text(value, field, language))]
    if isinstance(value, dict):
        nodes: list[ReportNode] = []
        for key, child in value.items():
            if str(key).startswith("_") or str(key) in _INTERNAL_FIELDS or child in (None, "", [], {}):
                continue
            if key == "evidence_count" and child == 0:
                continue
            label = report_field_label(key, language)
            generic = label in {"Other", "其他"}
            if isinstance(child, (dict, list, tuple)):
                nested = _semantic_nodes(child, language, depth=depth + 1, field=str(key))
                if nested and not generic:
                    nodes.append(ReportNode("heading", label, level=min(5, 3 + depth)))
                nodes.extend(nested)
            else:
                rendered = _scalar_text(child, str(key), language)
                if rendered.strip():
                    nodes.append(ReportNode("list_item", rendered if generic else f"**{label}:** {rendered}"))
        return nodes
    if isinstance(value, (list, tuple)):
        from .report_projection import format_report_semantic_value
        formatted = format_report_semantic_value(value, field)
        if formatted is not None:
            return [ReportNode("list_item", formatted)]
        nodes: list[ReportNode] = []
        for item in value:
            if isinstance(item, dict):
                item_nodes = _semantic_nodes(item, language, depth=depth + 1, field=field)
                if item_nodes:
                    nodes.extend(item_nodes)
            else:
                text = _scalar_text(item, field, language)
                if text:
                    nodes.append(ReportNode("list_item", text))
        return nodes
    return []


# Formal report sections use a declarative field order and explicit nested
# shapes.  `_semantic_nodes` remains for pre-contract staged artifacts only;
# model-controlled nested dictionaries must not define the report structure.
_SECTION_RENDER_ORDER: dict[str, tuple[str, ...]] = {
    "executive_summary": ("summary", "text", "body", "analysis", "conclusion"),
    "business_model": ("summary", "body", "analysis", "conclusion", "possible_moats", "strengths", "concerns", "risks", "unknowns"),
    "financial_quality": ("summary", "body", "analysis", "conclusion", "financial_analysis", "accounting_risk", "strengths", "concerns", "risks", "risk_flags", "benign_explanations", "follow_up_questions", "unknowns"),
    "balance_sheet": ("summary", "body", "analysis", "conclusion", "assets", "liabilities", "equity", "total_equity", "strengths", "concerns", "risks", "risk_flags", "benign_explanations", "follow_up_questions", "unknowns"),
    "competitive_position": ("summary", "body", "analysis", "conclusion", "possible_moats", "strengths", "concerns", "risks", "unknowns"),
    "counterarguments": ("title", "strongest_counterarguments", "counterargument", "argument", "text", "body", "unsupported_assumptions", "missing_evidence", "claims", "severity", "confidence"),
    "scenarios": ("summary", "body", "analysis", "conclusion", "base", "bear", "bull", "scenarios", "probability", "probability_range", "assumptions", "text", "extensions"),
    "implied_expectations": ("summary", "body", "analysis", "conclusion", "current_price", "share_price", "market_cap", "enterprise_value", "equity_value", "currency", "as_of", "valuation", "valuation_range", "implied_growth", "implied_revenue_growth", "required_growth", "required_return", "expected_return", "revenue_cagr_range", "operating_margin_range", "probability", "probability_range", "discount_rate", "wacc", "terminal_growth_rate", "margin_of_safety", "formula", "source", "evidence", "metrics", "horizon_years", "market_assumption", "sensitivity_note", "assumptions", "scenarios", "confidence"),
    "thesis": ("summary", "body", "analysis", "conclusion", "text", "claims", "assumptions", "confidence"),
    "invalidation_conditions": ("title", "condition", "text", "body", "trigger", "confidence"),
    "leading_indicators": ("title", "indicator", "metric", "text", "body", "confidence"),
    "unresolved_questions": ("title", "question", "text", "body", "confidence"),
}

_NESTED_RENDER_FIELDS: dict[str, tuple[str, ...]] = {
    "possible_moats": ("title", "kind", "description", "durability", "summary", "text"),
    "risks": ("title", "text", "body", "analysis", "conclusion", "description", "severity", "condition", "confidence", "evidence_count"),
    "risk_flags": ("title", "text", "body", "description", "severity", "confidence"),
    "unknowns": ("title", "question", "text", "body", "description", "confidence"),
    "strengths": ("title", "text", "body", "analysis", "description", "confidence"),
    "concerns": ("title", "text", "body", "analysis", "description", "severity", "confidence"),
    "benign_explanations": ("title", "text", "body", "description", "confidence"),
    "follow_up_questions": ("title", "question", "text", "body", "indicator", "metric"),
    "financial_analysis": ("summary", "text", "body", "analysis", "conclusion", "risks", "strengths", "concerns", "unknowns"),
    "accounting_risk": ("summary", "text", "body", "analysis", "conclusion", "risks", "risk_flags", "unknowns"),
    "strongest_counterarguments": ("title", "text", "body", "argument", "counterargument", "severity", "confidence", "evidence_count"),
    "key_counterarguments": ("title", "detail", "evidence_count"),
    "unsupported_assumptions": ("title", "text", "body", "assumption", "assumptions", "confidence"),
    "missing_evidence": ("title", "text", "body", "question", "description"),
    "claims": ("title", "text", "conclusion", "argument", "kind", "confidence"),
    "assumptions": ("title", "text", "body", "assumption", "description", "confidence"),
    "base": ("summary", "text", "body", "analysis", "conclusion", "probability", "probability_range", "revenue_cagr_range", "operating_margin_range", "assumptions", "invalidation_conditions", "leading_indicators"),
    "bear": ("summary", "text", "body", "analysis", "conclusion", "probability", "probability_range", "revenue_cagr_range", "operating_margin_range", "assumptions", "invalidation_conditions", "leading_indicators"),
    "bull": ("summary", "text", "body", "analysis", "conclusion", "probability", "probability_range", "revenue_cagr_range", "operating_margin_range", "assumptions", "invalidation_conditions", "leading_indicators"),
    "scenarios": ("title", "name", "base", "bear", "bull", "summary", "text", "body", "analysis", "conclusion", "probability", "probability_range", "cagr", "revenue_cagr_range", "operating_margin_range", "assumptions", "invalidation_conditions", "leading_indicators"),
    "extensions": ("field", "text", "context", "evidence_count"),
    "analysis": ("revenue_path", "evidence_basis", "summary", "text", "body", "conclusion"),
    "metrics": ("title", "metric", "summary", "text", "value", "current", "required", "unit", "source", "as_of", "confidence"),
    "evidence": ("title", "text", "description", "source", "as_of", "confidence"),
    "invalidation_conditions": ("title", "condition", "text", "body", "trigger", "confidence"),
    "leading_indicators": ("title", "indicator", "metric", "text", "body", "confidence"),
}

_UNLABELED_PROSE_FIELDS = frozenset({"summary", "body", "analysis", "conclusion", "text"})


def _typed_section_nodes(section: str, value: Any, language: str) -> tuple[ReportNode, ...]:
    """Render a declared report section without recursively trusting its shape."""
    from .report_projection import report_field_label, typed_section_fields

    allowed = typed_section_fields(section)
    order = _SECTION_RENDER_ORDER.get(section, ())
    if not allowed:
        return ()

    sensitivity_currency = ""
    if section == "valuation_and_sensitivity" and isinstance(value, dict):
        candidate_currency = str(value.get("currency") or "").strip().upper()
        sensitivity_currency = candidate_currency if re.fullmatch(r"[A-Z]{3}", candidate_currency) else "XXX"

    def sensitivity_nodes(item: Any) -> list[ReportNode]:
        if not isinstance(item, (list, tuple)):
            return []
        rows: list[tuple[str, str]] = []
        extra_nodes: list[ReportNode] = []
        for candidate in item:
            if not isinstance(candidate, dict):
                extra_nodes.extend(_semantic_nodes(candidate, language, field="sensitivity"))
                continue
            equity_value = candidate.get("equity_value")
            fcf_growth = candidate.get("fcf_growth")
            if (isinstance(equity_value, bool) or not isinstance(equity_value, (int, float))
                    or not math.isfinite(float(equity_value))
                    or isinstance(fcf_growth, bool) or not isinstance(fcf_growth, (int, float))
                    or not math.isfinite(float(fcf_growth))):
                extra_nodes.extend(_semantic_nodes(candidate, language, field="sensitivity"))
                continue
            rows.append((format_percent(float(fcf_growth)), format_money(float(equity_value), sensitivity_currency)))
            extra_nodes.extend(_semantic_nodes({key: value for key, value in candidate.items()
                if key not in {"equity_value", "fcf_growth"}}, language, field="sensitivity"))
        if not rows:
            return extra_nodes
        headers = (
            ("FCF growth", "Equity value") if language == EN else
            ("自由現金流增速", "權益價值") if language == ZH_HANT else
            ("自由现金流增速", "权益价值")
        )
        return [ReportNode("table", rows=(headers, *rows)), *extra_nodes]

    def ordered_keys(item: dict[str, Any], fields: tuple[str, ...] | frozenset[str]) -> tuple[str, ...]:
        preferred = order if fields is allowed else fields
        effective_fields = {*fields, "extensions"}
        return tuple(
            key for key in dict.fromkeys((*preferred, *sorted(effective_fields)))
            if key in effective_fields and key in item
        )

    def scalar_node(item: Any, field: str, depth: int) -> list[ReportNode]:
        if item is None or item == "":
            return []
        if field == "status" and section in {"implied_expectations", "valuation_and_sensitivity"}:
            return []
        if section == "source_risk_review" and field in {"body", "text", "summary"} and isinstance(item, str) and item.strip().casefold() == "acknowledged":
            return []
        if section == "valuation_and_sensitivity" and field == "sensitivity":
            return sensitivity_nodes(item)
        label = report_field_label(field, language)
        if isinstance(item, (list, tuple)):
            from .report_projection import format_report_semantic_value
            formatted = format_report_semantic_value(item, field)
            if formatted is not None:
                return [ReportNode("list_item", formatted)]
        if isinstance(item, (dict, list, tuple)):
            child_fields = _NESTED_RENDER_FIELDS.get(field)
            if child_fields is None:
                return []
            nested = render_value(item, field, child_fields, depth + 1)
            if not nested:
                return []
            return [ReportNode("heading", label, level=min(5, 3 + depth)), *nested]
        rendered = _scalar_text(item, field, language)
        if not rendered.strip():
            return []
        if field == "title":
            return [ReportNode("heading", rendered, level=min(5, 3 + depth))]
        if depth == 0 and field in _UNLABELED_PROSE_FIELDS:
            return [ReportNode("paragraph", rendered)]
        if depth > 0 and field in _UNLABELED_PROSE_FIELDS:
            return [ReportNode("list_item", rendered)]
        separator = ":" if language == EN else "："
        return [ReportNode("list_item", f"**{label}{separator}** {rendered}")]

    def render_mapping(item: dict[str, Any], fields: tuple[str, ...] | frozenset[str], depth: int) -> list[ReportNode]:
        nodes: list[ReportNode] = []
        for key in ordered_keys(item, fields):
            nodes.extend(scalar_node(item[key], key, depth))
        return nodes

    def render_value(item: Any, field: str, fields: tuple[str, ...], depth: int) -> list[ReportNode]:
        if isinstance(item, dict):
            return render_mapping(item, fields, depth)
        if isinstance(item, (list, tuple)):
            from .report_projection import format_report_semantic_value
            formatted = format_report_semantic_value(item, field)
            if formatted is not None:
                return [ReportNode("list_item", formatted)]
            nodes: list[ReportNode] = []
            for child in item:
                if isinstance(child, dict):
                    child_nodes = render_mapping(child, fields, depth)
                    if child_nodes:
                        nodes.extend(child_nodes)
                elif child not in (None, ""):
                    nodes.append(ReportNode("list_item", _scalar_text(child, field, language)))
            return nodes
        return scalar_node(item, field, depth)

    if isinstance(value, dict):
        return tuple(render_mapping(value, allowed, 0))
    if isinstance(value, (list, tuple)):
        return tuple(render_value(value, section, order or tuple(allowed), 0))
    if value in (None, ""):
        return ()
    return (ReportNode("paragraph", _scalar_text(value, section, language)),)


def _model_confidence(claim):
    value = claim.get("confidence") if isinstance(claim, dict) else None
    return float(value) if type(value) in (int, float) and 0 <= value <= 1 else None


def _claim_nodes(claims: Sequence[ClaimView], raw_claims: Any, language: str) -> tuple[ReportNode, ...]:
    from .report_projection import report_display_value

    raw_by_id = {
        str(item.get("claim_id", f"claim-{index + 1}")): item
        for index, item in enumerate(raw_claims if isinstance(raw_claims, list) else ())
        if isinstance(item, dict)
    }
    grouped: dict[str, dict[str, list[ClaimView]]] = {"high": {}, "medium": {}, "low": {}, "unknown": {}}
    for claim in claims:
        confidence = claim.confidence if claim.confidence is not None else -1.0
        tier = "high" if confidence >= 0.8 else "medium" if confidence >= 0.55 else "low" if confidence >= 0 else "unknown"
        confidence_key = f"{confidence:.2f}" if confidence >= 0 else ""
        grouped[tier].setdefault(confidence_key, []).append(claim)
    labels = {
        "high": ("High confidence", "高置信度", "高信心程度"),
        "medium": ("Medium confidence", "中等置信度", "中等信心程度"),
        "low": ("Low confidence", "低置信度", "低信心程度"),
        "unknown": ("Confidence not provided", "置信度未提供", "信心程度未提供"),
    }
    nodes: list[ReportNode] = []
    for tier in ("high", "medium", "low", "unknown"):
        confidence_groups = grouped[tier]
        ordered_confidences = sorted(confidence_groups, key=lambda item: float(item) if item else -1, reverse=True)
        for confidence_key in ordered_confidences:
            items = confidence_groups[confidence_key]
            if tier != "unknown":
                title = labels[tier][0] if language == EN else labels[tier][2] if language == ZH_HANT else labels[tier][1]
                if language == EN:
                    heading = f"{title} · {confidence_key} · {len(items)} conclusions" if confidence_key else f"{title} · {len(items)}"
                else:
                    count_unit = "條" if language == ZH_HANT else "条"
                    heading = f"{title} · {confidence_key} · {len(items)} {count_unit}" if confidence_key else f"{title} · {len(items)} {count_unit}"
                nodes.append(ReportNode("confidence_heading", heading, confidence_tier=tier))
            for claim in items:
                if not claim.text:
                    warning = (
                        "Claim text has an invalid structure and was not displayed."
                        if language == EN else
                        "結論正文欄位格式錯誤，內容未顯示。"
                        if language == ZH_HANT else
                        "正文文本字段类型错误，内容未显示。"
                    )
                    nodes.append(ReportNode("list_item", warning, confidence_tier=tier))
                    continue
                raw = raw_by_id.get(claim.claim_id, {})
                kind = report_display_value(claim.kind, language)
                line = f"**{kind}** · {claim.text}"
                period = _claim_period_label(raw, language)
                if period and not re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", claim.text):
                    line += f" ({period})" if language == EN else f"（{period}）"
                evidence_count = raw.get("evidence_count")
                if isinstance(evidence_count, int) and evidence_count > 0:
                    note = f" · {evidence_count} valid references" if language == EN else f" · {evidence_count} 條有效引用" if language == ZH_HANT else f" · {evidence_count} 条有效引用"
                    line += note
                nodes.append(ReportNode("list_item", line, confidence_tier=tier))
    return tuple(nodes)


def _claim_period_label(claim: Any, language: str) -> str:
    """Build a user-facing period only from explicit claim dates/period fields."""
    if not isinstance(claim, dict):
        return ""
    explicit = claim.get("period")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    end_date = str(claim.get("end_date") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", end_date):
        return ""
    year = end_date[:4]
    fiscal_period = str(claim.get("fiscal_period") or "").upper()
    if fiscal_period == "FY" and str(claim.get("fiscal_year") or year).isdigit():
        fiscal_year = claim.get("fiscal_year") or year
        return f"FY {fiscal_year}" if language == EN else f"{fiscal_year}年度"
    if claim.get("start_date") != f"{year}-01-01":
        return end_date
    if end_date.endswith("-09-30"):
        return f"first nine months of {year}" if language == EN else f"{year}年前三季度"
    if end_date.endswith("-06-30"):
        return f"first half of {year}" if language == EN else f"{year}年上半年"
    return end_date


def _verified_report_cells(report_claims, verification, financial, *, section=None):
    """Join each verified claim back to its original and its current financial cell."""
    if not isinstance(report_claims, list) or not isinstance(verification, dict) or not isinstance(financial, dict):
        return {}
    rows, evidence = verification.get("claim_verifications"), financial.get("evidence")
    if not isinstance(rows, list) or not isinstance(evidence, list):
        return {}
    cells = {}
    for cell in evidence:
        if isinstance(cell, dict) and cell.get("kind") == "financial_fact" and isinstance(cell.get("evidence_id"), str):
            ref = cell["evidence_id"]
            cells[ref] = cell if ref not in cells else None
    verified = {}
    for row in rows:
        if (not isinstance(row, dict) or row.get("state") != "numeric_verified"
                or row.get("display_state") != "verified" or row.get("display_eligible") is not True
                or row.get("calculation_eligible") is not True):
            continue
        index, refs = row.get("index"), row.get("evidence_ids")
        if (type(index) is not int or not 0 <= index < len(report_claims) or not isinstance(refs, list)
                or len(refs) != 1 or not isinstance(refs[0], str)):
            continue
        original, claim, cell = report_claims[index], row.get("normalized_claim"), cells.get(refs[0])
        if not isinstance(original, dict) or not isinstance(claim, dict) or not cell:
            continue
        sections = claim.get("section_ids")
        if section and claim.get("section_id") != section and not (
                isinstance(sections, list) and section in sections):
            continue
        fields = ("concept", "company_cik", "currency", "unit", "scope", "value", "start_date", "end_date", "fiscal_period")
        if (row.get("claim_id") and original.get("claim_id") == claim.get("claim_id") == row["claim_id"]
                and original.get("kind") == claim.get("kind") == "fact"
                and original.get("evidence_ids") == claim.get("evidence_ids") == refs
                and cell.get("usage_status") in ("canonical_research", "comparator")
                and cell.get("scope") == "consolidated" and not cell.get("dimensions") and cell.get("source_url")
                and all(cell.get(k) == claim.get(k) == original.get(k) for k in fields)):
            verified[refs[0]] = cell
    return verified


def _verified_financial_quality_comparisons(report_claims, verification, financial, language):
    """Use verified report cells and the same comparison proofs as the overview."""
    from .research_calculations import prove_calculation

    cells = _verified_report_cells(report_claims, verification, financial, section="financial_quality")
    if not cells:
        return []
    evidence, verified = financial["evidence"], set(cells)

    labels = {"revenue": ("revenue", "營業收入", "营业收入"),
              "net_income": ("net income", "淨利潤", "净利润"),
              "operating_cash_flow": ("operating cash flow", "經營現金流", "经营现金流")}
    loc = 0 if language == EN else 1 if language == ZH_HANT else 2
    comparisons = []
    for collection in ("metrics", "interim_metrics"):
        subset = {"company": financial.get("company"), collection: financial.get(collection)}
        result = _financial_change_to_explain(subset, evidence, allowed_ids=verified)
        if result is None:
            continue
        _, _, changes, refs, _ = result
        period = _claim_period_label(cells[refs[0]], language)
        pairs, parts = {}, []
        for position, (concept, change) in enumerate(changes):
            pairs[concept] = refs[2 * position:2 * position + 2]
            name = labels[concept][loc]
            if change == 0:
                parts.append(name + (" was flat", "同比持平", "同比持平")[loc])
            else:
                direction = ((" rose ", "同比增長", "同比增长") if change > 0
                             else (" fell ", "同比下降", "同比下降"))[loc]
                parts.append(name + direction + format_percent(abs(change)))
        text = (f"In {period}, " + ", ".join(parts) + " year over year." if language == EN
                else period + "，" + "，".join(parts) + "。")
        if "operating_cash_flow" in pairs and "net_income" in pairs:
            ratios = []
            for cash, profit in zip(pairs["operating_cash_flow"], pairs["net_income"]):
                proof = prove_calculation({"formula": "cash_conversion", "concept": "cash_conversion",
                    "unit": "ratio", "evidence_ids": [cash, profit], "inputs": {"numerator": cash, "denominator": profit}},
                    [cells[cash], cells[profit]], derive_value=True)
                if proof.record:
                    ratios.append(format_percent(float(proof.record["value"])))
            if len(ratios) == 2:
                now, before = ratios
                text += (f" Operating cash flow as a share of net income moved from {before} to {now}.",
                         f"經營現金流與淨利潤之比由上年同期的 {before} 變為 {now}。",
                         f"经营现金流与净利润之比由上年同期的 {before} 变为 {now}。")[loc]
        comparisons.append((text, refs))
    return comparisons


def _section_financial_refs(section, cells, source_ids, language):
    """Select only a unique, latest set of cells actually cited by this section."""
    concepts = {"balance_sheet": ("assets", "liabilities"),
                "management_and_capital_allocation": ("capital_expenditure",)}.get(section)
    if not concepts:
        return []
    groups = {}
    for ref, cell in cells.items():
        if (ref not in source_ids or cell.get("usage_status") != "canonical_research"
                or cell.get("concept") not in concepts or not cell.get("currency")
                or not cell.get("company_cik") or not cell.get("accession_number")
                or not _claim_period_label(cell, language)
                or type(cell.get("value")) not in (float, int)):
            continue
        try:
            if not math.isfinite(cell["value"]):
                continue
        except OverflowError:
            continue
        identity = tuple(str(cell.get(k) or "") for k in ("end_date", "company_cik", "accession_number", "currency"))
        groups.setdefault(identity, {}).setdefault(cell["concept"], []).append(ref)
    if not groups:
        return []
    period = max(key[0] for key in groups)
    matches = [group for key, group in groups.items() if key[0] == period]
    if len(matches) != 1 or any(len(matches[0].get(k, ())) != 1 for k in concepts):
        return []
    return tuple(matches[0][k][0] for k in concepts)


def _section_financial_facts(section, cells, source_ids, language):
    from .research_calculations import prove_calculation

    refs = _section_financial_refs(section, cells, source_ids, language)
    if not refs:
        return []
    first = cells[refs[0]]
    period = str(first.get("end_date") or "")
    def amount_for(cell):
        if language != EN and cell["currency"] == "CNY" and abs(cell["value"]) >= 100_000_000:
            return f'{cell["value"] / 100_000_000:,.2f}' + (" 億元" if language == ZH_HANT else " 亿元")
        return format_money(cell["value"], cell["currency"])
    amount = amount_for(first)
    loc = 0 if language == EN else 1 if language == ZH_HANT else 2
    if section == "management_and_capital_allocation":
        label = _claim_period_label(first, language)
        text = (f"Capital expenditure for {label} was {amount}.",
                f"{label}，資本支出為 {amount}。", f"{label}，资本支出为 {amount}。")[loc]
    else:
        assets, liabilities = refs
        proof = prove_calculation({"formula": "debt_ratio", "concept": "debt_ratio", "unit": "ratio",
            "evidence_ids": [liabilities, assets], "inputs": {"numerator": liabilities, "denominator": assets}},
            [cells[liabilities], first], derive_value=True)
        if not proof.record:
            return []
        ratio = format_percent(float(proof.record["value"]))
        liability = amount_for(cells[liabilities])
        text = (f"At {period}, liabilities of {liability} represented {ratio} of total assets of {amount}.",
                f"截至 {period}，總資產為 {amount}，負債合計 {liability}，資產負債率為 {ratio}。",
                f"截至 {period}，总资产为 {amount}，负债合计 {liability}，资产负债率为 {ratio}。")[loc]
    return [(text, refs)]


def _capital_expenditure_note(current, financial, citations, language):
    """Explain a verified section's disputed baseline without changing a saved claim."""
    from .financial_comparatives import capital_expenditure_context

    evidence = financial.get("evidence")
    metrics = financial.get("interim_metrics")
    if not isinstance(evidence, list) or not isinstance(metrics, list):
        return None
    rows = [dict(row, fact_id=row["evidence_id"][5:]) for row in evidence
            if isinstance(row, dict) and row.get("kind") == "financial_fact"
            and row.get("concept") == "capital_expenditure"
            and isinstance(row.get("evidence_id"), str) and row["evidence_id"].startswith("fact:")
            and row.get("fact_id", row["evidence_id"][5:]) == row["evidence_id"][5:]]
    anchor = next((r for r in rows if r["evidence_id"] == current.get("evidence_id")), None)
    if not anchor or any(anchor.get(k) != v for k, v in current.items()):
        return None
    context = capital_expenditure_context(anchor, rows)
    if not context:
        return None
    # Reconcile against the saved metric too. A missing version, a changed
    # frozen link or a partial refresh cannot upgrade an old statement.
    matches = [m for m in metrics if isinstance(m, dict) and m.get("period_end") == anchor.get("end_date")
               and m.get("period_start") == anchor.get("start_date") and m.get("period") == anchor.get("fiscal_period")
               and m.get("capital_expenditure") == anchor["value"]]
    if len(matches) != 1:
        return None
    versions = matches[0].get("comparison_versions")
    versions = versions.get("capital_expenditure") if isinstance(versions, dict) else None
    if not isinstance(versions, list) or len(versions) != 2:
        return None
    comparative, original = context["same_filing_comparator"], context["independent_historical"]
    fields = ("fact_id", "value", "start_date", "end_date", "company_cik", "currency", "scope",
              "accession_number", "source_url", "source_page", "validation_status")
    for cell in (comparative, original):
        if not any(isinstance(v, dict) and all(v.get(k) == cell.get(k) for k in fields) for v in versions):
            return None

    def cited(cell):
        locations = citations.get(cell["evidence_id"], ())
        return bool(locations) and all(url.split("#", 1)[0] == cell["source_url"].split("#", 1)[0]
            and _report_locator_pages(locator) == (str(cell["source_page"]),) for _, locator, url in locations)

    if not all(cited(cell) for cell in (anchor, comparative, original)):
        return None
    loc = 0 if language == EN else 1 if language == ZH_HANT else 2
    def amount(cell):
        number = f'{cell["value"]:,.2f}'.removesuffix(".00")
        if language != EN and cell["currency"] == "CNY":
            return number + " 元"
        return f'{cell["currency"]} {number}'
    period = _claim_period_label(comparative, language)
    a, b = amount(comparative), amount(original)
    text = (f"**Filing check** · Capital expenditure for the {period} was {a} in the current filing’s comparative column and {b} in the earlier filing. "
            "The difference is unexplained. Neither amount establishes a comparable growth rate. This line alone cannot establish free cash flow or total capital allocation.",
            f"**財報核對** · {period}資本支出，本期報告比較欄為 {a}，同期原報為 {b}。"
            "兩份披露的差異原因尚未核實，暫不計算同比。單憑此項無法判斷自由現金流或整體資本配置。",
            f"**财报核对** · {period}资本支出，本期报告比较列为 {a}，同期原报为 {b}。"
            "两份披露的差异原因尚未核实，暂不计算同比。单凭此项无法判断自由现金流或整体资本配置。")[loc]
    ids = [comparative["evidence_id"], original["evidence_id"]]
    annual = context.get("annual_context")
    if annual and cited(annual):
        label, value = _claim_period_label(annual, language), amount(annual)
        text += (f" Capital expenditure for {label} was {value}, a separate full-year figure.",
                 f"{label}資本支出為 {value}，全年數與上述期間分列。",
                 f"{label}资本支出为 {value}，全年数与上述期间分列。")[loc]
        ids.append(annual["evidence_id"])
    return text, tuple(ids)


def _bound_report_claim(node, artifact_id, claims, records):
    """Associate a trusted text node with its own claim, never a neighbouring score or verdict."""
    path = re.fullmatch(r"claims\[(\d+)\]\.(text|conclusion|argument)", str(node.get("source_path", "")))
    if not path or not artifact_id or node.get("source_artifact_id") != artifact_id or not isinstance(claims, list):
        return None
    index = int(path[1])
    record = records.get(index)
    if not record or index >= len(claims) or not isinstance(claims[index], dict):
        return None
    original, claim = claims[index], record.get("normalized_claim")
    refs = record.get("evidence_ids")
    if (not isinstance(refs, list) or not refs or not all(isinstance(ref, str) for ref in refs)
            or not isinstance(claim, dict) or record.get("display_eligible") is not True
            or record.get("display_state") != "verified" or node.get("validation_state") != "verified"
            or not record.get("claim_id") or record["claim_id"] not in node.get("claim_ids", ())
            or not original.get("claim_id") == claim.get("claim_id") == record["claim_id"]
            or not original.get(path[2]) == claim.get(path[2]) == node.get("body")
            or not original.get("evidence_ids") == claim.get("evidence_ids") == refs
            or original.get("section_ids") != claim.get("section_ids")
            or original.get("section_id") != claim.get("section_id")
            or set(node.get("evidence_ids", ())) != set(refs)):
        return None
    return original


def _section(
    ordinal: int,
    section_id: str,
    title: str,
    nodes: Sequence[ReportNode],
    *,
    claim_ids: tuple[str, ...] = (),
    assumption_ids: tuple[str, ...] = (),
    evidence_ids: tuple[str, ...] = (),
    source_artifact_ids: tuple[str, ...] = (),
    verification_state: str = "unknown",
    diagnostic_code: str = "",
    is_substantive: bool | None = None,
    completeness: str = "unknown",
    language: str = EN,
) -> SectionBlock:
    immutable_nodes = _section_node_semantics(section_id, tuple(nodes))
    visible = any(_node_markdown(node, language).strip() for node in immutable_nodes)
    return SectionBlock(
        section_id=section_id or _slug(title, ordinal),
        title=title,
        body=_nodes_markdown(immutable_nodes, language),
        nodes=immutable_nodes,
        claim_ids=claim_ids,
        assumption_ids=assumption_ids,
        evidence_ids=evidence_ids,
        state="available" if visible else "needs_review",
        source_artifact_ids=source_artifact_ids,
        verification_state=verification_state,
        is_substantive=(
            _section_is_substantive(section_id, immutable_nodes)
            if is_substantive is None else is_substantive
        ),
        diagnostic_code=diagnostic_code,
        is_visible=visible,
        completeness=completeness,
    )


_NON_SUBSTANTIVE_SECTION_IDS = {
    "report-identity", "research-status", "financial-refresh-status",
    "staged-report-status", "context-capacity-status", "ai-research-status",
    "financial-data-quality", "verification-results", "evidence-sources",
    "research-process", "methodology", "technical-details",
}


def _section_is_substantive(section_id: str, nodes: Sequence[ReportNode]) -> bool:
    """Count typed material content; rendered length and arbitrary cells do not count."""
    if section_id in _NON_SUBSTANTIVE_SECTION_IDS:
        return False
    if section_id not in {
        "financial-overview", "deterministic-balance-sheet", "deterministic-valuation",
        "executive_summary", "claims", "business_model", "financial_quality",
        "balance_sheet", "competitive_position", "growth_opportunities",
        "counterarguments", "scenarios", "thesis", "invalidation_conditions",
        "leading_indicators", "unresolved_questions", "opposing-views",
    }:
        # Registry membership determines labels/order, not whether an
        # independently committed custom-pack analysis is substantive. An
        # unknown section without a body-bound host proof remains unverified;
        # provider-supplied roles and nonempty strings cannot promote it.
        return any(
            _node_is_substantive(node)
            and (node.validation_record.state == "verified" and node.validation_record.passed is True
                 or node.role == "analysis" and node.validation_record.state == "partial"
                 and node.validation_record.validator_version == "evidence-bound-sections-v9-analysis-presentation"
                 and bool(node.validation_record.evidence_ids))
            and bool(node.validation_record.node_id)
            and bool(node.validation_record.body_sha256)
            for node in nodes
        )
    return any(_node_is_substantive(node) for node in nodes)


def _node_is_substantive(node: ReportNode) -> bool:
    if node.role not in {"analysis", "verified_analysis", "analysis_hypothesis", "assumption", "fact_table"}:
        return False
    if node.materiality != "material":
        return False
    if node.role == "verified_analysis" and (
        not isinstance(node.validation_record, ValidationRecord)
        or node.validation_record.state != "verified"
        or node.validation_record.passed is not True
    ):
        return False
    if node.role == "fact_table" or node.kind == "table":
        # Tables count only when the typed fact projection carries actual
        # numeric facts. A year, currency, unit, or arbitrary non-empty cell
        # is display metadata, not a fact by itself.
        return node.kind == "table" and any(
            isinstance(fact, MoneyFact)
            and fact.concept
            and fact.period
            and math.isfinite(fact.value)
            for fact in node.money_facts
        )
    return node.kind in {"paragraph", "list_item", "quote"} and bool(node.text.strip())


def _section_node_semantics(
    section_id: str,
    nodes: tuple[ReportNode, ...],
) -> tuple[ReportNode, ...]:
    """Fill semantic metadata for deterministic nodes with typed provenance."""
    result: list[ReportNode] = []
    for node in nodes:
        role = node.role
        materiality = node.materiality
        source_ids = node.source_ids
        if node.kind in {"heading", "confidence_heading"}:
            role = "unknown"
            materiality = "non_material"
        elif role == "unknown" and section_id in _NON_SUBSTANTIVE_SECTION_IDS:
            role = "source" if section_id == "evidence-sources" else "notice"
            materiality = "non_material"
        elif role == "unknown" and node.kind == "table":
            role = "fact_table"
            materiality = "material" if node.money_facts else "non_material"
            if not source_ids:
                source_ids = tuple(dict.fromkeys(
                    evidence_id
                    for fact in node.money_facts
                    for evidence_id in fact.evidence_ids
                ))
        elif role == "unknown" and section_id == "financial-overview":
            role = "notice"
            materiality = "non_material"
        elif role == "unknown" and section_id == "deterministic-valuation":
            role = "analysis"
            materiality = "material"
        result.append(replace(
            node,
            role=role,
            materiality=materiality,
            source_ids=source_ids,
        ))
    return tuple(result)


def _apply_section_content_metadata(
    nodes: Sequence[ReportNode],
    *,
    role: str,
    source_ids: tuple[str, ...],
    record: ValidationRecord,
    materiality: str,
) -> tuple[ReportNode, ...]:
    annotated: list[ReportNode] = []
    if role == "verified_analysis" and record.state != "verified":
        role = "analysis"
    for node in nodes:
        is_heading = node.kind in {"heading", "confidence_heading"}
        annotated.append(replace(
            node,
            role="unknown" if is_heading else role,
            source_ids=() if is_heading else source_ids or node.source_ids,
            validation_record=record,
            materiality="non_material" if is_heading else materiality,
        ))
    return tuple(annotated)


def _money_cell(
    concept: str,
    value: Any,
    metadata: Any,
    currency: str,
    period: str,
    language: str,
    generations: dict[str, str],
) -> tuple[str, MoneyFact | None]:
    if value is None:
        return "—", None
    meta = metadata if isinstance(metadata, dict) else {}
    stated_currency = str(meta.get("currency") or currency or "").upper()
    provenance = str(meta.get("unit_provenance") or "")
    if not provenance and stated_currency:
        # Historical deterministic-summary artifacts predate per-value
        # provenance. Their values were produced by the normalized metrics
        # engine; preserve that compatibility contract explicitly.
        provenance = "legacy_deterministic_summary_contract"
    if not stated_currency or provenance == "unknown":
        missing = (
            "Unit pending verification" if language == EN else
            "單位待核實" if language == ZH_HANT else
            "单位待核实"
        )
        fact = MoneyFact(
            concept=concept, value=float(value), currency=stated_currency,
            unit_scale=1.0, unit_provenance="unknown",
            scope=str(meta.get("scope") or "unknown"), period=period,
            generation_id=str(meta.get("generation_id") or generations.get(str(meta.get("accession_number", "")), "")),
            evidence_ids=tuple(str(item) for item in meta.get("evidence_ids", ()) if item),
        )
        return missing, fact
    fact = MoneyFact(
        concept=concept,
        value=float(value),
        currency=stated_currency,
        unit_scale=1.0,
        unit_provenance=provenance,
        scope=str(meta.get("scope") or "consolidated"),
        period=period,
        generation_id=str(meta.get("generation_id") or generations.get(str(meta.get("accession_number", "")), "")),
        evidence_ids=tuple(str(item) for item in meta.get("evidence_ids", ()) if item),
    )
    return format_money(float(value), stated_currency), fact


def _free_cash_flow_gap_label(reason: Any, language: str) -> str:
    english = {
        "missing_operating_cash_flow": "operating cash flow is missing",
        "missing_capital_expenditure": "capital expenditure is missing",
        "missing_source_metadata": "source currency, scope, period, or provenance is missing",
        "currency_mismatch": "input currencies differ",
        "scope_mismatch": "input consolidation scopes differ",
        "generation_mismatch": "inputs come from different accepted data generations",
        "period_mismatch": "inputs do not cover the same annual period",
        "period_end_mismatch": "input fiscal year-end dates differ",
        "missing_currency": "input currency metadata is missing",
        "missing_scope": "input consolidation scope is missing",
        "missing_generation_id": "accepted data-generation identity is missing",
        "missing_period": "annual-period metadata is missing",
        "missing_period_end": "fiscal year-end metadata is missing",
        "unit_unverified": "one or more input units are unverified",
        "missing_source_fact": "source fact identity is missing",
        "inputs_not_comparable": "inputs could not be verified as comparable",
    }
    simplified = {
        "missing_operating_cash_flow": "缺少已验证的经营现金流",
        "missing_capital_expenditure": "缺少已验证的资本开支",
        "missing_source_metadata": "缺少币种、合并口径、期间或来源属性",
        "currency_mismatch": "输入币种不一致",
        "scope_mismatch": "输入合并口径不一致",
        "generation_mismatch": "输入来自不同的有效数据代次",
        "period_mismatch": "输入不属于同一完整财年",
        "period_end_mismatch": "财年截止日期不一致",
        "missing_currency": "缺少输入币种",
        "missing_scope": "缺少输入合并口径",
        "missing_generation_id": "缺少有效数据代次标识",
        "missing_period": "缺少年度期间信息",
        "missing_period_end": "缺少财年截止日期",
        "unit_unverified": "至少一项输入的单位尚未验证",
        "missing_source_fact": "缺少来源事实标识",
        "inputs_not_comparable": "无法确认输入数据具备可比性",
    }
    traditional = {
        "missing_operating_cash_flow": "缺少已驗證的經營現金流",
        "missing_capital_expenditure": "缺少已驗證的資本開支",
        "missing_source_metadata": "缺少幣別、合併範圍、期間或來源屬性",
        "currency_mismatch": "輸入幣別不一致",
        "scope_mismatch": "輸入合併範圍不一致",
        "generation_mismatch": "輸入來自不同的有效資料代次",
        "period_mismatch": "輸入不屬於同一完整財年",
        "period_end_mismatch": "財年截止日期不一致",
        "missing_currency": "缺少輸入幣別",
        "missing_scope": "缺少輸入合併範圍",
        "missing_generation_id": "缺少有效資料代次標識",
        "missing_period": "缺少年度期間資訊",
        "missing_period_end": "缺少財年截止日期",
        "unit_unverified": "至少一項輸入的單位尚未驗證",
        "missing_source_fact": "缺少來源事實標識",
        "inputs_not_comparable": "無法確認輸入資料具備可比性",
    }
    mapping = english if language == EN else traditional if language == ZH_HANT else simplified
    return mapping.get(str(reason or ""), mapping["inputs_not_comparable"])


def _restated_version_nodes(metric, labels, language):
    """Keep original and comparable bases visible alongside the source of the adjustment."""
    english, traditional = language == EN, language == ZH_HANT
    resolved = metric.get("restated_comparisons")
    if not isinstance(resolved, dict):
        return []
    items = []
    for concept, pair in resolved.items():
        if concept not in labels or not isinstance(pair, dict):
            continue
        try:
            proof = pair["proof"]
            original = next(v for v in pair["versions"] if v["source_url"] != proof["source_url"])
            adjusted = next(v for v in pair["versions"] if v["fact_id"] == pair["adjusted_fact_id"])
            urls = [original["source_url"], proof["source_url"]]
            if any(urlsplit(url).scheme not in {"http", "https"} or not urlsplit(url).netloc
                   or urlsplit(url).username or re.search(r"[\s()<>]", url) for url in urls):
                continue
            page, reason = int(proof["table_page"]), int(proof["reason_page"])
            if page <= 0 or reason != page + 1:
                continue
            before, after = Decimal(str(original["value"])), Decimal(str(adjusted["value"]))
            growth = Decimal(str(metric[concept + "_growth"]))
            if not all(value.is_finite() for value in (before, after, growth)):
                continue
            year = int(original["fiscal_year"])
            ids = (pair["current_fact_id"], original["fact_id"], adjusted["fact_id"])
            old_url = urls[0].split("#")[0] + f"#page={int(original['source_page'])}"
            new_url = urls[1].split("#")[0]
        except (KeyError, TypeError, ValueError, InvalidOperation, StopIteration):
            continue
        label = labels[concept][0 if english else 1 if traditional else 2]
        text = (f"**{label} · {year} Q3** [Original]({old_url}) CNY {before:,.2f}, "
                f"[adjusted]({new_url}#page={page}) CNY {after:,.2f}. "
                f"[Comparable change]({new_url}#page={reason}) {growth:.2%}." if english else
                f"**{label} · {year} Q3** [原報]({old_url}) {before:,.2f} 元，"
                f"[重述後]({new_url}#page={page}) {after:,.2f} 元，[可比同比]({new_url}#page={reason}) {growth:.2%}。"
                if traditional else
                f"**{label} · {year} Q3** [原报]({old_url}) {before:,.2f} 元，"
                f"[重述后]({new_url}#page={page}) {after:,.2f} 元，[可比同比]({new_url}#page={reason}) {growth:.2%}。")
        items.append(ReportNode("list_item", text, role="fact",
            source_ids=tuple("fact:" + str(key) for key in ids)))
    if not items:
        return []
    period = f"{metric.get('year', '')} Q3"
    title = (f"{period} · Restated for a combination under common control" if english else
             f"{period} · 同一控制下企業合併重述口徑" if traditional else f"{period} · 同一控制下企业合并重述口径")
    return [ReportNode("heading", title, level=3), *items]


def _comparison_version_nodes(metrics, language, currency):
    """Expose differing official versions without selecting or averaging them."""
    english, traditional = language == EN, language == ZH_HANT
    labels = {
        "revenue": ("Revenue", "營業收入", "营业收入"),
        "cost_of_revenue": ("Cost of revenue", "營業成本", "营业成本"),
        "operating_income": ("Operating profit", "營業利潤", "营业利润"),
        "net_income": ("Group net profit", "合併淨利潤", "合并净利润"),
        "parent_net_income": ("Profit attributable to owners", "歸母淨利潤", "归母净利润"),
        "operating_cash_flow": ("Operating cash flow", "經營現金流", "经营现金流"),
        "capital_expenditure": ("Capital expenditure", "資本開支", "资本开支"),
        "assets": ("Assets", "總資產", "总资产"),
        "liabilities": ("Liabilities", "總負債", "总负债"),
        "equity": ("Owners' equity", "歸母權益", "归母权益"),
        "total_equity": ("Group equity", "合併總權益", "合并总权益"),
    }
    nodes, seen, restated = [], set(), []
    for metric in metrics:
        if isinstance(metric, dict):
            restated.extend(_restated_version_nodes(metric, labels, language))
        versions = metric.get("comparison_versions") if isinstance(metric, dict) else None
        if not isinstance(versions, dict):
            continue
        for concept, candidates in versions.items():
            if not isinstance(candidates, list):
                continue
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                identity = (concept, str(candidate.get("fact_id")), str(candidate.get("value")))
                if identity in seen:
                    continue
                seen.add(identity)
                try:
                    amount = Decimal(str(candidate.get("value")))
                    if not amount.is_finite():
                        continue
                except InvalidOperation:
                    continue
                names = labels.get(concept)
                label = names[0 if english else 1 if traditional else 2] if names else (
                    "Financial value" if english else "財務數值" if traditional else "财务数值")
                # The hidden comparator lane also stores historical original filings.
                comparative = str(candidate.get("usage_status", "")).casefold() == "comparator"
                metadata = metric.get("money_metadata")
                current = metadata.get(concept) if isinstance(metadata, dict) else None
                if (isinstance(current, dict) and current.get("accession_number")
                        and candidate.get("accession_number") and isinstance(current.get("period_end"), str)
                        and isinstance(candidate.get("end_date"), str) and candidate["end_date"] < current["period_end"]):
                    comparative = candidate["accession_number"] == current["accession_number"]
                elif candidate.get("source_document") and candidate.get("fiscal_period") == "Q3":
                    title_year = re.search(r"(20\d\d)\s*年第三季度报告", candidate["source_document"])
                    if title_year:
                        comparative = title_year[1] != str(candidate.get("fiscal_year"))
                version = ("Comparative column" if comparative else "Original report") if english else (
                    "比較欄" if comparative else "原報") if traditional else ("比较列" if comparative else "原报")
                stated_currency = str(candidate.get("currency") or candidate.get("unit") or currency or "").upper()
                value = f"{stated_currency} {amount:,.2f}" if stated_currency else (
                    "Currency pending verification" if english else "幣種待核實" if traditional else "币种待核实")
                period = f"{candidate.get('fiscal_year', '')} {candidate.get('fiscal_period', '')}"
                source = str(candidate.get("accession_number") or candidate.get("source_document") or "")
                page = candidate.get("source_page")
                if page:
                    source += f" · page {page}" if english else f" · 第{page}頁" if traditional else f" · 第{page}页"
                url = str(candidate.get("source_url") or "")
                try:
                    parsed = urlsplit(url)
                    if parsed.scheme in {"http", "https"} and parsed.netloc and not parsed.username:
                        if type(page) is int and page > 0:
                            url = url.split("#", 1)[0] + f"#page={page}"
                        source = f"[{source or version}]({url})"
                except ValueError:
                    pass
                nodes.append(ReportNode("list_item", f"**{label} · {period} · {version}:** {value} · {source}",
                    role="fact", source_ids=(f"fact:{candidate['fact_id']}",) if candidate.get("fact_id") else ()))
    if not nodes:
        return restated
    return [*restated, ReportNode("heading", "Official source versions pending reconciliation" if english else
        "待釐清的官方版本差異" if traditional else "待澄清的官方版本差异", level=3),
        ReportNode("paragraph", "Both official values are retained below. Only calculations depending on the disputed baseline are paused; other verified data remains usable." if english else
            "以下並列保留官方原報與比較欄。僅暫停依賴爭議基數的計算，其他已核驗資料仍可使用。" if traditional else
            "以下并列保留官方原报与比较列。仅暂停依赖争议基数的计算，其他已核验数据仍可使用。"), *nodes]


def _financial_nodes(
    content: dict[str, Any], language: str, *, show_comparison_base: bool = False,
    opening_period: str | None = None, opening_concepts: frozenset[str] = frozenset(),
) -> tuple[tuple[ReportNode, ...], tuple[ReportNode, ...]]:
    metrics = content.get("metrics")
    if not isinstance(metrics, list):
        return (), ()
    profile_id = metric_profile(content.get("company"))
    metrics = apply_metric_policy(metrics, profile_id=profile_id)
    is_bank = profile_id == "bank" or any(
        isinstance(row, dict) and not metric_applicable(row, "free_cash_flow") for row in metrics)
    period_diagnostics: list[str] = []
    metric_periods: dict[int, Any] = {}
    valid_metrics: list[dict[str, Any]] = []
    for metric in metrics:
        if not isinstance(metric, dict):
            period_diagnostics.append("METRIC_PERIOD_INVALID")
            continue
        try:
            period_identity = read_metric_period(metric)
        except ValueError as error:
            period_diagnostics.append(str(error))
            continue
        if period_identity.period != "FY":
            period_diagnostics.append("METRIC_PERIOD_EXPECTED_FY")
            continue
        valid_metrics.append(metric)
        metric_periods[id(metric)] = period_identity
    metrics = valid_metrics
    currency = str(content.get("currency", "") or "").upper()
    generations = content.get("financial_generations", {})
    if not isinstance(generations, dict):
        generations = {}
    generations = {str(key): str(value) for key, value in generations.items()}
    english = language == EN
    traditional = language == ZH_HANT
    column_labels = {
        "revenue": ("Revenue", "營業收入", "营业收入"),
        "revenue_growth": ("Revenue growth", "收入增長", "收入增长"),
        "operating_income": ("Operating profit", "營業利潤", "营业利润"),
        "operating_margin": ("Operating margin", "營業利潤率", "营业利润率"),
        "net_income": ("Net income", "淨利潤", "净利润"),
        "parent_net_income": ("Profit attributable to owners", "歸母淨利潤", "归母净利润"),
        "operating_cash_flow": ("Operating cash flow", "經營現金流", "经营现金流"),
        "capital_expenditure": ("Capital expenditure (reported scope)", "資本開支（披露口徑）", "资本开支（披露口径）"),
        "free_cash_flow": ("Free cash flow", "自由現金流", "自由现金流"),
    }
    annual_concepts = ["revenue"]
    annual_concepts.append("revenue_growth")
    for concept in ("operating_income", "operating_margin", "net_income", "parent_net_income", "operating_cash_flow", "capital_expenditure", "free_cash_flow"):
        if any(
            isinstance(item, dict)
            and (item.get(concept) is not None or item.get(f"{concept}_status"))
            for item in metrics
        ):
            annual_concepts.append(concept)
    year_label = "Fiscal year" if english else "財年" if traditional else "财年"
    headers = (year_label, *(column_labels[key][0 if english else 1 if traditional else 2] for key in annual_concepts))
    rows: list[tuple[str, ...]] = []
    money_facts: list[MoneyFact] = []
    interim_money_facts: list[MoneyFact] = []
    balance_rows: list[tuple[str, ...]] = []
    balance_facts: list[MoneyFact] = []
    for metric in metrics:
        period_identity = metric_periods[id(metric)]
        year = period_identity.year
        period = f"{period_identity.period}{year}"
        row = [str(year)]
        for concept in annual_concepts:
            value = metric.get(concept)
            if concept == "revenue_growth":
                row.append(format_growth(value, metric.get("revenue_growth_status"), language))
            elif concept == "operating_margin":
                row.append(format_percent(value))
            elif concept == "free_cash_flow" and metric.get("free_cash_flow_gap"):
                row.append(_free_cash_flow_gap_label(metric.get("free_cash_flow_gap"), language))
            else:
                cell, fact = _money_cell(
                    concept, value,
                    metric.get("money_metadata", {}).get(concept)
                    if isinstance(metric.get("money_metadata"), dict) else None,
                    currency, period, language, generations,
                )
                row.append(cell)
                if fact is not None:
                    money_facts.append(MoneyFact(
                        fact.concept, fact.value, fact.currency, fact.unit_scale,
                        fact.unit_provenance, fact.scope, fact.period,
                        fact.generation_id, fact.evidence_ids,
                    ))
        rows.append(tuple(row))
        balance_row = [str(year)]
        for concept in ("assets", "liabilities", "equity", "total_equity"):
            value = metric.get(concept)
            metadata = metric.get("money_metadata", {})
            cell, fact = _money_cell(
                concept, value,
                metadata.get(concept) if isinstance(metadata, dict) else None,
                currency, period, language, generations,
            )
            balance_row.append(cell)
            if fact is not None:
                balance_facts.append(fact)
        if any(value != "—" for value in balance_row[1:]):
            balance_rows.append(tuple(balance_row))

    visible_annual_indexes = [0] + [
        index for index in range(1, len(headers))
        if any(row[index] not in {"", "—"} for row in rows)
    ]
    headers = tuple(headers[index] for index in visible_annual_indexes)
    rows = [tuple(row[index] for index in visible_annual_indexes) for row in rows]
    visible_annual_concepts = {
        annual_concepts[index - 1]
        for index in visible_annual_indexes if index > 0
    }
    money_facts = [fact for fact in money_facts if fact.concept in visible_annual_concepts]
    nodes = (
        [
            ReportNode("paragraph", "以下为通过确定性财务引擎整理的年度指标。" if not english else "Annual metrics below are assembled by the deterministic financial engine." if not traditional else "以下為由確定性財務引擎整理的年度指標。"),
            ReportNode("table", rows=(headers, *rows), money_facts=tuple(money_facts)),
        ]
        if rows and len(headers) > 1 else []
    )
    if is_bank:
        nodes.insert(0, ReportNode("quote", bank_metric_notice(language)))
    raw_interim = content.get("interim_metrics")
    if isinstance(raw_interim, list):
        raw_interim = apply_metric_policy(raw_interim, profile_id=profile_id)
    interim: list[dict[str, Any]] = []
    interim_periods: dict[int, Any] = {}
    if isinstance(raw_interim, list):
        for item in raw_interim:
            if not isinstance(item, dict):
                period_diagnostics.append("METRIC_PERIOD_INVALID")
                continue
            try:
                period_identity = read_metric_period(item)
            except ValueError as error:
                period_diagnostics.append(str(error))
                continue
            if period_identity.period == "FY":
                period_diagnostics.append("METRIC_PERIOD_EXPECTED_INTERIM")
                continue
            interim.append(item)
            interim_periods[id(item)] = period_identity
    if isinstance(raw_interim, list):
        interim_rows: list[tuple[str, ...]] = []
        interim_concepts = ["revenue"]
        if show_comparison_base:
            interim_concepts.append("prior_revenue")
            column_labels["prior_revenue"] = ("Prior-year comparable revenue", "上年同期收入基數", "上年同期收入基数")
        interim_concepts.append("revenue_growth")
        interim_concepts.extend(concept for concept in ("net_income", "parent_net_income")
                                if any(isinstance(item, dict) and item.get(concept) is not None for item in interim))
        interim_concepts.append("operating_cash_flow")
        source_fact_rows = {str(row.get("fact_id") or row.get("evidence_id") or "").removeprefix("fact:"): row
                            for row in content.get("evidence", ())
                            if isinstance(row, dict) and row.get("kind") == "financial_fact"}
        for item in interim:
            period_identity = interim_periods[id(item)]
            period = f"{period_identity.year} {period_identity.period}"
            growth = item.get("revenue_growth")
            prior = next((binding for binding in item.get("comparison_bindings", ())
                          if isinstance(binding, dict) and binding.get("concept") == "revenue"
                          and binding.get("status") == "available"), {})
            prior_source = source_fact_rows.get(prior.get("prior_fact_id"), {})
            if show_comparison_base and not prior_source:
                growth = None
            interim_cells: list[str] = []
            for concept in interim_concepts:
                if concept == "revenue_growth":
                    interim_cells.append(format_growth(growth, item.get("revenue_growth_status"), language))
                    continue
                if concept == "prior_revenue":
                    cell, fact = _money_cell("revenue", prior.get("prior_value") if prior_source else None,
                        {**prior_source, "evidence_ids": [prior_source.get("evidence_id")]},
                        currency, str(prior.get("prior_end") or ""), language, generations)
                    interim_cells.append(f"{prior['prior_end']} · {cell}" if fact else cell)
                    if fact is not None:
                        interim_money_facts.append(fact)
                    continue
                metadata = item.get("money_metadata", {})
                cell, fact = _money_cell(
                    concept, item.get(concept), metadata.get(concept) if isinstance(metadata, dict) else None, currency, period,
                    language, generations,
                )
                interim_cells.append(cell)
                if fact is not None:
                    interim_money_facts.append(fact)
            interim_rows.append((period, *interim_cells))
        if interim_rows:
            interim_title = "Latest interim and quarterly data" if english else "最新季度及中期數據" if traditional else "最新季度及中期数据"
            interim_headers = (("Period" if english else "期間" if traditional else "期间"),
                               *(column_labels[key][0 if english else 1 if traditional else 2] for key in interim_concepts))
            nodes.append(ReportNode("heading", interim_title, level=3))
            interim_period = f"{interim_periods[id(interim[0])].year} {interim_periods[id(interim[0])].period}"
            nodes.append(ReportNode("quote", f"{interim_period} is cumulative period data and is not mixed with full fiscal years." if english else f"{interim_period} 為累計期間資料，不與完整財年混算。" if traditional else f"{interim_period} 为累计期间数据，不与完整财年混算。"))
            comparison = next((item.get("comparison_period") for item in interim if isinstance(item, dict) and item.get("comparison_period")), None)
            comparison_gap = next((item.get("comparison_gap") for item in interim if isinstance(item, dict) and item.get("comparison_gap")), None)
            if comparison:
                comparison_note = (
                    f"Compared with {comparison}." if english else
                    f"對比 {comparison}。" if traditional else
                    f"对比 {comparison}。"
                )
                nodes.append(ReportNode("paragraph", comparison_note))
            elif comparison_gap:
                nodes.append(ReportNode("paragraph", "Revenue growth: prior-year comparable disclosure is missing or did not pass validation." if english else "同期收入增長：缺少或未通過校驗的上年同期披露。" if traditional else "同期收入增长：缺少或未通过校验的上年同期披露。"))
            nodes.append(ReportNode("table", rows=(interim_headers, *interim_rows), money_facts=tuple(interim_money_facts)))

    nodes.extend(_comparison_version_nodes([*metrics, *interim], language, currency))
    latest = metrics[0] if metrics else None
    gap_notes = [
        f"Metric period row skipped: {code}."
        for code in dict.fromkeys(period_diagnostics)
    ]
    if latest is not None:
        detail_items: list[tuple[str, str, bool]] = [
            (("Cash conversion" if english else "現金利潤轉化率" if traditional else "现金利润转化率"), format_cash_conversion(latest, language), metric_applicable(latest, "cash_conversion") and "cash_conversion_status" in latest),
            (("Definition" if english else "計算口徑" if traditional else "计算口径"), cash_conversion_definition(latest, language), metric_applicable(latest, "cash_conversion") and "cash_conversion_status" in latest),
            (("Gross margin" if english else "毛利率"), format_percent(latest.get("gross_margin")), latest.get("gross_margin") is not None),
            (("Net income growth" if english else "淨利潤增長" if traditional else "净利润增长"), format_growth(latest.get("net_income_growth"), latest.get("net_income_growth_status"), language), latest.get("net_income_growth") is not None or latest.get("net_income_growth_status") is not None),
            (("Operating cash-flow growth" if english else "經營現金流增長" if traditional else "经营现金流增长"), format_growth(latest.get("operating_cash_flow_growth"), latest.get("operating_cash_flow_growth_status"), language), latest.get("operating_cash_flow_growth") is not None or latest.get("operating_cash_flow_growth_status") is not None),
        ]
        visible_details = [(label, value) for label, value, visible in detail_items if visible]
        if visible_details:
            period = metric_periods[id(latest)]
            heading = ("Growth metrics" if english else "增長指標" if traditional else "增长指标") if is_bank else (
                "Growth and quality metrics" if english else "增長與品質指標" if traditional else "增长与质量指标")
            nodes.extend((
                ReportNode("heading", f"{heading} · {period.year} {period.period}", level=3),
                *(ReportNode("list_item", f"**{label}:** {value}" if english else f"**{label}：** {value}") for label, value in visible_details),
            ))
        tensions = [
            tension
            for metric in metrics
            if (metric_periods[id(metric)].period_end != opening_period
                or not {"net_income", "operating_cash_flow"} <= opening_concepts)
            for tension in metric.get("financial_tensions", [])
            if isinstance(tension, dict)
            and isinstance(tension.get("observations"), dict)
        ]
        if tensions:
            nodes.append(ReportNode(
                "heading",
                "Earnings and cash-flow divergence" if english else "盈利與現金流背離" if traditional else "盈利与现金流背离",
                level=3,
            ))
            for tension in tensions:
                observations = tension["observations"]
                year = tension.get("period", "")
                net_growth = format_percent(observations.get("net_income_growth"))
                cash_growth = format_percent(observations.get("operating_cash_flow_growth"))
                nodes.append(ReportNode(
                    "quote",
                    f"FY{year}: net income grew {net_growth}, while operating cash flow changed {cash_growth}." if english else
                    f"{year} 財年：淨利潤增長 {net_growth}，經營現金流變動 {cash_growth}。" if traditional else
                    f"{year} 财年：净利润增长 {net_growth}，经营现金流变动 {cash_growth}。",
                ))
                nodes.append(ReportNode(
                    "paragraph",
                    "The cause is not established by the verified inputs used in this report; no causal explanation is inferred." if english else
                    "本報告已核驗的輸入尚未確認背離原因，因此不推斷具體成因。" if traditional else
                    "本报告已验证的输入尚未确认背离原因，因此不推断具体成因。",
                ))
        for metric in metrics[:5]:
            if not isinstance(metric, dict) or metric.get("revenue_growth") is not None:
                continue
            year = metric_periods[id(metric)].year
            gap = str(metric.get("comparison_gap") or "")
            if gap.startswith("missing_"):
                previous_year = gap.removeprefix("missing_")
                gap_notes.append(
                    f"Fiscal {year} revenue growth is missing verified fiscal {previous_year} revenue." if english else
                    f"{year} 財年收入增長缺少 {previous_year} 財年已驗證收入" if traditional else
                    f"{year} 财年收入增长缺少 {previous_year} 财年已验证收入"
                )
        for metric in metrics[:5]:
            if not isinstance(metric, dict) or not metric_applicable(metric, "free_cash_flow") or not metric.get("free_cash_flow_gap"):
                continue
            year = metric_periods[id(metric)].year
            period = f"FY{year}" if english else f"{year} 財年" if traditional else f"{year} 财年"
            gap_notes.append(
                f"{period} free cash flow was not calculated: {_free_cash_flow_gap_label(metric['free_cash_flow_gap'], language)}"
                if english else
                f"{period} 自由現金流未計算：{_free_cash_flow_gap_label(metric['free_cash_flow_gap'], language)}"
                if traditional else
                f"{period} 自由现金流未计算：{_free_cash_flow_gap_label(metric['free_cash_flow_gap'], language)}"
            )
        if latest.get("return_on_equity") is None:
            reasons = {
                "missing_net_income": ("net income is missing", "缺少淨利潤資料", "缺少净利润数据"),
                "missing_equity": ("equity data is missing", "缺少權益資料", "缺少权益数据"),
                "non_positive_equity": ("equity is zero or negative; not applicable", "權益為零或負數，不適用", "权益为零或负数，不适用"),
                "unresolved_restatement": ("opening equity has unresolved official source versions", "期初權益官方版本差異待釐清", "期初权益官方版本差异待澄清"),
            }
            reason = reasons.get(str(latest.get("return_on_equity_gap") or ""))
            if reason:
                gap_notes.append(
                    f"Return on equity could not be calculated: {reason[0]}" if english else
                    f"淨資產收益率無法計算：{reason[1]}" if traditional else
                    f"净资产收益率无法计算：{reason[2]}"
                )
    if gap_notes:
        nodes.append(ReportNode("heading", "Financial data gaps" if english else "財務數據缺口" if traditional else "财务数据缺口", level=3))
        nodes.extend(ReportNode("list_item", note) for note in gap_notes)
    overview_nodes = tuple(
        replace(
            node,
            money_facts=(
                tuple(money_facts)
                if node.kind == "table" and node.rows and node.rows[0] == headers
                else node.money_facts
            ),
        )
        for node in nodes
    )
    balance_concepts = ["assets", "liabilities", "equity", "total_equity"]
    visible_balance_indexes = [
        index for index, concept in enumerate(balance_concepts, 1)
        if any(row[index] != "—" for row in balance_rows)
    ]
    # Equity attributable to parent and total equity are distinct concepts;
    # collapse them only when every observed value and provenance record is
    # literally identical, which indicates a duplicated source projection.
    equity_duplicate = bool(metrics) and all(
        not isinstance(metric, dict)
        or metric.get("equity") is None and metric.get("total_equity") is None
        or metric.get("equity") == metric.get("total_equity")
        and (metric.get("money_metadata", {}).get("equity") if isinstance(metric.get("money_metadata"), dict) else None)
        == (metric.get("money_metadata", {}).get("total_equity") if isinstance(metric.get("money_metadata"), dict) else None)
        for metric in metrics
    )
    if equity_duplicate and 4 in visible_balance_indexes:
        visible_balance_indexes.remove(4)
        balance_facts = [fact for fact in balance_facts if fact.concept != "total_equity"]
    visible_balance_concepts = {
        balance_concepts[index - 1] for index in visible_balance_indexes
    }
    balance_facts = [fact for fact in balance_facts if fact.concept in visible_balance_concepts]
    balance_rows = [
        tuple(row[index] for index in [0, *visible_balance_indexes])
        for row in balance_rows
    ]
    balance_nodes: list[ReportNode] = []
    if balance_rows:
        balance_title = "Balance-sheet data" if english else "資產負債表數據" if traditional else "资产负债表数据"
        all_balance_headers = (
            ("Fiscal year", "Assets", "Liabilities", "Equity attributable to parent", "Total equity")
            if english else
            ("財年", "資產", "負債", "歸屬母公司權益", "權益合計")
            if traditional else
            ("财年", "资产", "负债", "归属于母公司权益", "所有者权益合计")
        )
        balance_headers = tuple(all_balance_headers[index] for index in [0, *visible_balance_indexes])
        balance_nodes.extend((
            ReportNode("heading", balance_title, level=3),
            ReportNode("table", rows=(balance_headers, *balance_rows), money_facts=tuple(balance_facts)),
        ))
    return overview_nodes, tuple(balance_nodes)


def _artifact_label(artifact: dict[str, Any], language: str) -> str:
    from .reporting import ARTIFACT_LABELS

    labels = ARTIFACT_LABELS.get(str(artifact.get("artifact_type", "")), ("研究资料", "Research material"))
    return labels[1] if language == EN else labels[0]


def _process_status_label(status: str, language: str) -> str:
    labels = {
        "completed_verified": ("已核验", "已核驗", "Verified"),
        "completed_partial": ("部分完成", "部分完成", "Partially complete"),
        "reused_verified": ("复用已核验结果", "複用已核驗結果", "Reused verified result"),
        "complete": ("已完成", "已完成", "Completed"),
        "completed": ("已完成", "已完成", "Completed"),
        "partial": ("部分完成", "部分完成", "Partially complete"),
        "running": ("进行中", "進行中", "In progress"),
        "failed": ("失败", "失敗", "Failed"),
        "failed_internal": ("执行失败", "執行失敗", "Execution failed"),
        "failed_verification": ("核验未通过", "核驗未通過", "Verification failed"),
        "validation_passed": ("核验通过", "核驗通過", "Verification passed"),
        "validation_failed": ("核验未通过", "核驗未通過", "Verification failed"),
        "needs_action": ("需处理", "需處理", "Action required"),
        "waiting_retryable": ("等待重试", "等待重試", "Retry pending"),
        "cancelled": ("已取消", "已取消", "Cancelled"),
        "local_failure": ("本地处理失败", "本地處理失敗", "Local processing failed"),
    }
    label = labels.get(status.casefold(), ("状态未记录", "狀態未記錄", "Status not recorded"))
    if language == EN:
        return label[2]
    if language == ZH_HANT:
        return label[1]
    return label[0]


def _financial_change_to_explain(content, evidence, *, allowed_ids=None):
    """Derive the opening comparison from the same accepted cells shown in the report."""
    from .financial_comparatives import comparison_binding
    from .research_calculations import prove_calculation

    bank = metric_profile(content.get("company")) == "bank"
    concepts = ("revenue", "net_income") if bank else ("revenue", "net_income", "operating_cash_flow")
    accepted = {item["evidence_id"]: {**item, "fact_id": item["evidence_id"].removeprefix("fact:")}
                for item in evidence if isinstance(item, dict) and item.get("kind") == "financial_fact"
                and isinstance(item.get("evidence_id"), str) and item["evidence_id"].startswith("fact:")}
    records = tuple(accepted.values())
    comparisons = []
    newest = ""
    for rows in (content.get("metrics"), content.get("interim_metrics")):
        if not isinstance(rows, (list, tuple)):
            continue
        for row in rows:
            try:
                period = read_metric_period(row)
            except (ValueError, TypeError, AttributeError):
                continue
            if not period.period_end:
                continue
            newest = max(newest, period.period_end)
            metadata = row.get("money_metadata") or {}
            changes, identifiers = [], []
            for concept in concepts:
                entry = metadata.get(concept) or {}
                current = "fact:" + str(entry.get("fact_id") or "")
                if current not in accepted or allowed_ids is not None and current not in allowed_ids:
                    continue
                comparison = comparison_binding(accepted[current], records)
                prior = "fact:" + str(comparison.prior_fact_id or "")
                if comparison.status != "available" or prior not in accepted:
                    continue
                if allowed_ids is not None and prior not in allowed_ids:
                    continue
                proof = prove_calculation({"concept": concept + "_growth", "formula": concept + "_growth", "unit": "ratio",
                    "evidence_ids": [current, prior], "inputs": {"current": current, "previous": prior}},
                    records, derive_value=True)
                if not proof.record:
                    continue
                changes.append((concept, float(proof.record["value"])))
                identifiers.extend((current, prior))
            if len(changes) >= 2:
                comparisons.append((period.period_end, changes, tuple(identifiers)))
    if comparisons:
        end, changes, identifiers = max(comparisons, key=lambda item: (item[0], len(item[1])))
        return end, newest, changes, identifiers, bank
    return None


def _report_locator_pages(locator: str) -> tuple[str, ...]:
    """Read explicit page labels and lists without treating section numbers as pages."""
    result = []
    for match in re.finditer(
        r"(?:\b(?:pages?\s*:|pp?\.)\s*(?P<en>[1-9]\d{0,5}(?:\s*[,、–-]\s*[1-9]\d{0,5})*)"
        r"|第\s*(?P<zh>[1-9]\d{0,5}(?:\s*[,、–-]\s*[1-9]\d{0,5})*)\s*[页頁])",
        locator, re.IGNORECASE,
    ):
        for part in re.split(r"\s*[,、]\s*", match.group("en") or match.group("zh")):
            limits = re.split(r"\s*[–-]\s*", part)
            first, last = int(limits[0]), int(limits[-1])
            if 0 <= last - first <= 30:
                result.extend(map(str, range(first, last + 1)))
    return tuple(dict.fromkeys(result))


def _report_sources(evidence, frozen_sources, locale):
    # A historical frozen citation sometimes has only a URL and a locator.
    # Use the original's title when its URL identifies one document. Never
    # replace a frozen citation's URL or page with a newer financial record.
    records = [row for row in evidence if isinstance(row, dict)] if isinstance(evidence, list) else []
    frozen_ids = {row["evidence_id"] for row in frozen_sources}
    visible = [row for row in records if row.get("evidence_id") not in frozen_ids] + frozen_sources
    def document_url(row):
        url = str(row.get("source_url") or row.get("url") or "").strip()
        return re.sub(r"#page=[1-9]\d*$", "", url, flags=re.IGNORECASE)

    document_ids = {}
    titles = {}
    for row in (*records, *frozen_sources):
        url = document_url(row)
        doc = str(row.get("document_id") or "")
        if doc:
            document_ids.setdefault(url, set()).add(doc)
        title = str(row.get("source_document") or row.get("title") or "").strip()
        if title and title.casefold() not in {"source", "来源", "來源"}:
            priority = 2 if row.get("source_document") else 1
            if priority > titles.get((url, doc), (0, ""))[0]:
                titles[url, doc] = (priority, title)

    groups = {}
    for row in visible:
        url = document_url(row)
        if not url:
            continue
        known = document_ids.get(url, ())
        doc = str(row.get("document_id") or (next(iter(known)) if len(known) == 1 else ""))
        locations = groups.setdefault((url, doc), {})
        locator = str(row.get("locator") or "").strip()
        if not locator:
            page = row.get("source_page") or row.get("page")
            if page is None:
                fragment = re.search(r"#page=([1-9]\d*)$", str(row.get("source_url") or row.get("url") or ""), re.I)
                page = fragment.group(1) if fragment else None
            if page is not None and re.fullmatch(r"[1-9]\d{0,5}", str(page)):
                locator = f"page:{page}"
        locations[str(row.get("evidence_id") or ""), locator] = None

    fallback = "Original disclosure" if locale == EN else "原始披露文件"
    sources = []
    for index, ((url, doc), locations) in enumerate(groups.items(), 1):
        _, title = titles.get((url, doc), (0, ""))
        if len(document_ids.get(url, ())) <= 1:
            title = max(titles.get((url, doc), (0, "")), titles.get((url, ""), (0, "")))[1]
        locators = tuple(dict.fromkeys(loc for _, loc in locations if loc))
        sources.append(SourceRef(f"source-{index}", doc or url, title or fallback, url, locators,
            tuple(dict.fromkeys(key for key, _ in locations if key)), tuple(locations), not bool(locators)))
    return tuple(sources), visible


_REPORT_SECTION_KEYS = (
    "executive_summary", "claims", "business_model", "financial_quality",
    "balance_sheet", "competitive_position", "growth_opportunities",
    "counterarguments", "scenarios", "implied_expectations", "thesis",
    "invalidation_conditions", "leading_indicators", "unresolved_questions",
    "management_and_capital_allocation", "existing_growth_engines",
    "industry_changes_and_value_allocation", "source_risk_review", "valuation_and_sensitivity", "evidence_and_methodology",
)


def _stage_section_fallbacks(
    artifacts: Sequence[dict[str, Any]],
    *,
    run_id: str = "",
) -> dict[str, Any]:
    """Project known completed-stage payloads when final synthesis is absent/incomplete.

    This adapter deliberately routes only named report fields. Stage artifacts
    remain typed inputs; arbitrary protocol keys are still filtered later by
    ``project_report_value``.
    """
    collected: dict[str, list[Any]] = {}
    growth_artifacts: list[tuple[dict[str, Any], dict[str, Any]]] = []
    forecast_body = None

    def add(section: str, value: Any) -> None:
        if section not in _REPORT_SECTION_KEYS or value in (None, "", [], {}):
            return
        collected.setdefault(section, []).append(value)

    for artifact in artifacts:
        content = artifact.get("content")
        if not isinstance(content, dict):
            continue
        artifact_type = artifact.get("artifact_type")
        if artifact_type == "verified-research-dossier":
            # The dossier is an evidence boundary: do not render compatibility
            # payloads that were never recorded as passing verification.
            analyses = content.get("verified_analyses", {})
            if isinstance(analyses, dict):
                for agent_id, analysis in analyses.items():
                    if not isinstance(analysis, dict):
                        continue
                    for key in _REPORT_SECTION_KEYS:
                        value = analysis.get(key)
                        if value in (None, "", [], {}):
                            continue
                        if key == "growth_opportunities":
                            growth_content = value if isinstance(value, dict) else {"opportunities": value}
                            growth_artifacts.append((artifact, growth_content))
                            continue
                        if key == "claims" and isinstance(value, list):
                            normalized_claims = []
                            for index, claim in enumerate(value):
                                if not isinstance(claim, dict):
                                    continue
                                normalized = dict(claim)
                                normalized.setdefault("claim_id", f"{agent_id}-claim-{index + 1}")
                                normalized_claims.append(normalized)
                            add(key, normalized_claims)
                        else:
                            add(key, value)
        elif artifact_type == "growth-opportunities":
            growth_artifacts.append((artifact, content))
        elif artifact_type == "counter-analysis":
            if content.get("counterarguments") not in (None, "", [], {}):
                add("counterarguments", content["counterarguments"])
            elif any(content.get(key) not in (None, "", [], {}) for key in (
                "strongest_counterarguments", "unsupported_assumptions", "missing_evidence"
            )):
                add("counterarguments", content)
        elif artifact_type == "forecast-scenarios":
            forecast_body = content.get("scenarios", content)
        elif artifact_type == "thesis-snapshot":
            snapshot = content.get("content", content)
            if isinstance(snapshot, dict):
                for key in _REPORT_SECTION_KEYS:
                    add(key, snapshot.get(key))

    # Compatibility for callers holding an unbound old artifact sequence.
    # Normal reads already arrive role-selected. Scenario weights are one
    # alternative set, never concatenated across historical generations.
    if forecast_body not in (None, "", [], {}):
        collected["scenarios"] = [forecast_body]
    result: dict[str, Any] = {}
    for key, values in collected.items():
        if key in {"claims", "counterarguments"}:
            flattened: list[Any] = []
            for value in values:
                flattened.extend(value if isinstance(value, list) else [value])
            result[key] = flattened
        elif len(values) == 1:
            result[key] = values[0]
        else:
            result[key] = values

    if growth_artifacts:
        selected: dict[str, tuple[dict[str, Any], dict[str, Any], str]] = {}
        legacy_keys: dict[str, tuple[tuple[str, ...], set[str]]] = {}
        shadowed: list[dict[str, str]] = []
        latest_usable_artifact: dict[str, Any] | None = None
        for artifact, content in reversed(growth_artifacts):
            artifact_run_id = str(artifact.get("run_id") or "")
            if run_id and artifact_run_id and artifact_run_id != run_id:
                continue
            validation = content.get("_validation")
            if (content.get("_response_error")
                    or isinstance(validation, dict) and validation.get("passed") is False):
                continue
            latest_usable_artifact = latest_usable_artifact or artifact
            raw_opportunities = content.get("opportunities")
            if isinstance(raw_opportunities, list):
                opportunities = raw_opportunities
            elif isinstance(content.get("title"), str) and isinstance(content.get("mechanism"), str):
                opportunities = [content]
            else:
                opportunities = []
            for opportunity in opportunities:
                if not isinstance(opportunity, dict):
                    continue
                title = opportunity.get("title")
                mechanism = opportunity.get("mechanism")
                if (not isinstance(title, str) or not title.strip()
                        or not isinstance(mechanism, str) or not mechanism.strip()):
                    continue
                opportunity_id = str(opportunity.get("opportunity_id") or "").strip()
                # The normalizer historically assigned positional IDs. They
                # are not stable when a later generation reorders candidates.
                stable_id = bool(opportunity_id and not re.fullmatch(
                    r"growth-\d+", opportunity_id, re.IGNORECASE
                ))
                if stable_id:
                    identity = "id:" + opportunity_id
                else:
                    identity_fields = (
                        "title", "category", "mechanism", "evidence_grade",
                        "maturity_stage", "time_horizon_years", "probability_range",
                        "supporting_evidence_ids", "contradicting_evidence_ids",
                        "capital_requirements", "leading_indicators",
                        "invalidation_conditions", "scenario_eligibility",
                    )
                    identity_payload = {key: opportunity[key] for key in identity_fields if key in opportunity}
                    encoded = json.dumps(
                        identity_payload, ensure_ascii=False, sort_keys=True,
                        separators=(",", ":"), default=str,
                    )
                    identity = "content:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()
                    # Old growth-N labels were positional, not durable IDs.
                    # Link a revision only when a distinct technical/product
                    # anchor AND an original evidence identity agree, and the
                    # match is unique. Never merge solely by title, position,
                    # broad evidence overlap or fuzzy prose similarity.
                    anchors = tuple(sorted(set(re.findall(
                        r"\d+(?:\.\d+)?\s*(?:nm|英寸|inch)|[a-z][a-z0-9]*(?:[-/][a-z0-9]+)*",
                        title.casefold(), re.IGNORECASE))))
                    if not any(re.search(r"\d", anchor) for anchor in anchors):
                        anchors = ()  # Ordinary shared words are not product identities.
                    source_ids = {str(source) for field in (
                        "supporting_evidence_ids", "contradicting_evidence_ids")
                        for source in opportunity.get(field, []) if isinstance(source, str)}
                    matches = [key for key, (current_anchors, current_sources) in legacy_keys.items()
                               if anchors and anchors == current_anchors and source_ids & current_sources]
                    if len(matches) == 1:
                        shadowed.append({"artifact_id": str(artifact.get("artifact_id") or ""),
                            "title": title, "replaced_by": matches[0],
                            "basis": "unique_product_anchor_and_source_identity"})
                        continue
                    legacy_keys[identity] = (anchors, source_ids)
                if identity in selected:
                    continue
                generation_id = str(
                    artifact.get("generation_id") or content.get("generation_id")
                    or content.get("generation") or ""
                )
                selected[identity] = (artifact, copy.deepcopy(opportunity), generation_id)

        if selected:
            lineage_items = [
                {
                    "identity": identity,
                    "artifact_id": str(artifact.get("artifact_id") or ""),
                    "generation_id": generation_id,
                }
                for identity, (artifact, _opportunity, generation_id) in selected.items()
            ]
            result["growth_opportunities"] = {
                "opportunities": [value[1] for value in selected.values()],
                "_stage_lineage": {
                    "current_artifact_id": str(latest_usable_artifact.get("artifact_id") or "")
                    if latest_usable_artifact else "",
                    "opportunities": lineage_items,
                    "superseded_items": shadowed,
                },
            }
        else:
            matching_growth = [
                content for artifact, content in growth_artifacts
                if not run_id or not artifact.get("run_id") or str(artifact.get("run_id")) == run_id
            ]
            if matching_growth:
                result["growth_opportunities"] = matching_growth[-1]
    return result


def _select_growth_content_nodes(nodes, selection):
    """Apply the item lineage to committed snapshot leaves too, not only raw fallback.

    Proof records remain bound to their original bodies. Only byte-identical
    current item fields are deduplicated. New/unclassifiable analysis survives;
    a historical snapshot is never promoted merely by being the newest one.
    """
    opportunities = selection.get('opportunities', [])
    if not opportunities:
        return nodes
    by_title = {}
    for index, item in enumerate(opportunities):
        by_title.setdefault(item.get('title'), []).append((index, item))
    obsolete_titles = {item.get('title') for item in selection.get('_stage_lineage', {}).get('superseded_items', [])}
    chosen, unclassified = {}, []
    for node in nodes:
        match = re.search(r'(?:opportunities|growth_opportunities)\[\d+\](?:\.(.*))?$', node.get('source_path', ''))
        titles = [item.get('text') for item in node.get('context', ()) if item.get('field') == 'title']
        title = titles[-1] if titles else None
        items = by_title.get(title, [])
        if not match or not title:
            unclassified.append(node)
            continue
        if title in obsolete_titles and not items:
            continue
        if not items:
            unclassified.append(node)  # New synthesis-only opportunity is not a known old revision.
            continue
        relative_path = match.group(1) or ''
        matches = []
        for index, item in items:
            value = item
            try:
                for name, ordinal in re.findall(r'([^.\[\]]+)|\[(\d+)\]', relative_path):
                    value = value[int(ordinal)] if ordinal else value[name]
                if value == node.get('body'):
                    matches.append(index)
            except (KeyError, IndexError, TypeError):
                continue
        if len(matches) != 1:
            if len(items) > 1:
                unclassified.append(node)  # Same-title distinct IDs are not a merge permission.
            continue
        index = matches[0]
        identity = (index, relative_path, node.get('body_sha256'))
        current = chosen.get(identity)
        if current is None or (node.get('validation_state') == 'verified' and current.get('validation_state') != 'verified'):
            chosen[identity] = {**node, '_display_opportunity_identity': index}
    return sorted(chosen.values(), key=lambda node: node['_display_opportunity_identity']) + unclassified


def _growth_status_nodes(content: Any, language: str) -> tuple[ReportNode, ...]:
    def notice(text: str) -> tuple[ReportNode, ...]:
        return (ReportNode("paragraph", text, role="notice", materiality="non_material"),)

    if isinstance(content, dict):
        if content.get("opportunities"):
            return ()
        response_error = content.get("_response_error")
        validation = content.get("_validation")
        if response_error in {"empty_content", "invalid_json", "invalid_shape"}:
            text = (
                "The growth-opportunity model returned no usable content. You can retry only this stage."
                if language == EN else
                "增長機會模型未返回有效內容，可單獨重試該階段。"
                if language == ZH_HANT else
                "增长机会模型未返回有效内容，可单独重试该阶段。"
            )
            return notice(text)
        if isinstance(validation, dict) and validation.get("passed") is False:
            text = (
                "The growth-opportunity output did not pass structure or evidence validation. You can retry only this stage."
                if language == EN else
                "增長機會輸出未通過結構或證據校驗，可單獨重試該階段。"
                if language == ZH_HANT else
                "增长机会输出未通过结构或证据校验，可单独重试该阶段。"
            )
            return notice(text)
    text = (
        "Current evidence is insufficient to present a growth opportunity."
        if language == EN else
        "目前證據不足，未形成可展示的增長機會。"
        if language == ZH_HANT else
        "当前证据不足，未形成可展示的增长机会。"
    )
    return notice(text)


def assemble_report_document(
    run_id: str,
    artifacts: Sequence[Any],
    continuity: Any = None,
    language: str = "zh-CN",
    *,
    company_name: str = "",
    include_technical: bool = False,
    run_status: str = "",
) -> ReportDocument:
    """Adapt persisted artifacts into the immutable v1 document contract."""
    from .growth import (
        evidence_grade_label,
        format_evidence_summary,
        format_probability_range,
        growth_field_label,
        normalize_growth_output,
        scenario_label,
    )
    from .report_projection import (
        normalize_report_sections,
        project_report_diagnostics,
    )
    # Keep the public projection seam shared with the legacy entry module so
    # adapters remain independently testable and malformed sections isolate.
    from .reporting import project_report_value
    from .report_readiness import missing_research_stages, readiness_for_report_artifact
    from .report_revisions import resolve_report_artifact

    adapted_artifacts = _adapt_nested_expectation_narrative(
        project_financial_source_corrections([item for item in artifacts if isinstance(item, dict)], run_id=run_id)
    )
    safe_artifacts = tuple(adapted_artifacts)
    trusted_nodes = read_trusted_snapshots(artifacts, run_id=run_id)
    invalidations = unresolved_content_invalidations(artifacts, run_id=run_id, trusted_nodes=trusted_nodes)
    revoked_sections = invalidated_content_sections(artifacts, run_id=run_id)
    trusted_by_section: dict[str, list[dict[str, Any]]] = {}
    for node in trusted_nodes:
        trusted_by_section.setdefault(node.get("display_section_id", node["section_id"]), []).append(node)
    locale = normalize_language(language)
    from .report_projection import resolve_report_identity
    identity = resolve_report_identity(list(safe_artifacts), explicit_name=company_name)
    company_name = identity["name"]
    stage_fallback_error = False
    try:
        stage_fallbacks = _stage_section_fallbacks(safe_artifacts, run_id=run_id)
    except Exception:
        stage_fallbacks = {}
        stage_fallback_error = True
    if isinstance(stage_fallbacks.get('growth_opportunities'), dict) and 'growth_opportunities' in trusted_by_section:
        trusted_by_section['growth_opportunities'] = _select_growth_content_nodes(
            trusted_by_section['growth_opportunities'], stage_fallbacks['growth_opportunities'])
    final = resolve_report_artifact(list(safe_artifacts))
    raw_report: Any = {}
    intensity = ""
    review = None
    if isinstance(final, dict):
        content = final.get("content")
        if isinstance(content, dict):
            raw_report = content.get("report", content)
            intensity = str(content.get("research_intensity") or "")
            if isinstance(content.get("independent_review"), dict):
                review = content["independent_review"]
    latest_artifacts = {
        str(item.get("artifact_type") or ""): item
        for item in safe_artifacts
        if item.get("artifact_type")
    }

    def artifact_ids_for_section(section_id: str) -> tuple[str, ...]:
        canonical_section = "counterarguments" if section_id == "opposing-views" else section_id
        if canonical_section in trusted_by_section:
            # A normalizer wrapper is not the source of its host proof.
            # Preserve the actual snapshot/checkpoint lineage used to render.
            return tuple(dict.fromkeys(str(node["source_artifact_id"]) for node in trusted_by_section[canonical_section]
                                       if node.get("source_artifact_id")))
        if (section_id == "growth_opportunities"
                and isinstance(raw_report, dict)
                and raw_report.get(section_id) in (None, "", [], {})
                and isinstance(stage_fallbacks.get(section_id), dict)):
            lineage = stage_fallbacks[section_id].get("_stage_lineage")
            items = lineage.get("opportunities", []) if isinstance(lineage, dict) else []
            source_ids = tuple(dict.fromkeys(
                str(item.get("artifact_id") or "") for item in items
                if isinstance(item, dict) and item.get("artifact_id")
            )) if isinstance(items, list) else ()
            if source_ids:
                return source_ids
        artifact_types = {
            "financial-overview": ("deterministic-financial-summary",),
            "deterministic-balance-sheet": ("deterministic-financial-summary",),
            "financial-data-quality": ("deterministic-financial-summary",),
            "deterministic-valuation": ("deterministic-valuation",),
            "growth_opportunities": ("growth-opportunities",),
            "counterarguments": ("counter-analysis",),
            "opposing-views": ("counter-analysis",),
            "scenarios": ("forecast-scenarios",),
            "claims": ("research-report", "verified-research-dossier"),
        }.get(
            section_id,
            ("research-report", "verified-research-dossier")
            if section_id in _REPORT_SECTION_KEYS else (),
        )
        ids = []
        for artifact_type in artifact_types:
            artifact = latest_artifacts.get(artifact_type)
            artifact_id = str(artifact.get("artifact_id") or "") if isinstance(artifact, dict) else ""
            if artifact_id and artifact_id not in ids:
                ids.append(artifact_id)
        return tuple(ids)

    def verification_for_section(section_id: str) -> str:
        return validation_record_for_section(section_id).state

    def validation_record_for_section(section_id: str) -> ValidationRecord:
        artifact_types = {
            "financial-overview": ("deterministic-financial-summary",),
            "deterministic-balance-sheet": ("deterministic-financial-summary",),
            "financial-data-quality": ("deterministic-financial-summary",),
            "deterministic-valuation": ("deterministic-valuation",),
            "growth_opportunities": ("growth-opportunities",),
            "counterarguments": ("counter-analysis",),
            "opposing-views": ("counter-analysis",),
            "scenarios": ("forecast-scenarios",),
            "claims": ("research-report", "verified-research-dossier"),
        }.get(
            section_id,
            ("research-report", "verified-research-dossier")
            if section_id in _REPORT_SECTION_KEYS else (),
        )
        for artifact_type in artifact_types:
            artifact = latest_artifacts.get(artifact_type)
            if isinstance(artifact, dict):
                return validation_record_for_artifact(artifact, artifact_type=artifact_type)
        return ValidationRecord()
    diagnostics: list[DeliveryDiagnostic] = []
    if stage_fallback_error:
        diagnostics.append(DeliveryDiagnostic("section_projection_failed", "presentation", "stage-fallbacks"))
    for item in safe_artifacts:
        if item.get("artifact_type") != "verified-research-dossier":
            continue
        content = item.get("content")
        if isinstance(content, dict) and isinstance(content.get("analyses"), dict) and not isinstance(content.get("verified_analyses"), dict):
            diagnostics.append(DeliveryDiagnostic(
                "legacy_dossier_unverified", "local_unverified", "verified-research-dossier.analyses",
                action="Legacy analyses without a verification projection were withheld; re-verify before relying on them.",
            ))
    if isinstance(raw_report, dict):
        known_nested_narratives = (".revenue_path", ".evidence_basis")
        diagnostics.extend(
            DeliveryDiagnostic("unknown_protocol_field", "presentation", path)
            for path in project_report_diagnostics(raw_report, include_technical=include_technical)
            if not (path.startswith("implied_expectations.scenarios.") and path.endswith(known_nested_narratives))
        )
    try:
        display_report = normalize_report_sections(raw_report, locale)
    except Exception:
        display_report = {}
        diagnostics.append(DeliveryDiagnostic("section_projection_failed", "presentation", "research-report"))
    financial = next((item for item in reversed(safe_artifacts) if item.get("artifact_type") == "deterministic-financial-summary"), None)
    financial_content = financial.get("content", {}) if isinstance(financial, dict) and isinstance(financial.get("content"), dict) else {}
    evidence = financial_content.get("evidence", [])
    available_evidence = {
        str(item.get("evidence_id")) for item in evidence
        if isinstance(item, dict) and item.get("evidence_id")
    } if isinstance(evidence, list) else set()
    claims: list[ClaimView] = []
    raw_claims = raw_report.get("claims", []) if isinstance(raw_report, dict) else []
    if raw_claims in (None, "", [], {}):
        raw_claims = display_report.get("claims") or stage_fallbacks.get("claims", [])
    final_verification = (
        final.get("content", {}).get("verification")
        if isinstance(final, dict) and isinstance(final.get("content"), dict)
        else None
    )
    verification_by_claim = {}
    rows = final_verification.get("claim_verifications") if isinstance(final_verification, dict) else None
    if (isinstance(rows, list) and isinstance(raw_report, dict) and raw_claims is raw_report.get("claims")
            and isinstance(raw_claims, list)):
        for row in rows:
            if not isinstance(row, dict) or not row.get("claim_id"):
                continue
            index = row.get("index")
            if type(index) is not int or not 0 <= index < len(raw_claims):
                continue
            original = raw_claims[index]
            if isinstance(original, dict) and original.get("claim_id") == row["claim_id"]:
                verification_by_claim[index] = row if index not in verification_by_claim else None
    source_claims = raw_claims
    if isinstance(raw_claims, list) and verification_by_claim:
        enriched_claims: list[Any] = []
        for index, original in enumerate(raw_claims):
            if not isinstance(original, dict):
                enriched_claims.append(original)
                continue
            enriched = dict(original)
            record = verification_by_claim.get(index)
            normalized = record.get("normalized_claim") if isinstance(record, dict) else None
            if isinstance(record, dict):
                if record.get("display_eligible") is True:
                    enriched["state"] = str(record.get("display_state") or "unverified")
                elif record.get("state") in {"contradicted", "rejected", "invalid"}:
                    enriched["state"] = "rejected"
                else:
                    enriched["state"] = "unverified"
                if isinstance(normalized, dict) and normalized.get("claim_id") == original.get("claim_id"):
                    for field in (
                        "confidence", "evidence_id", "claim_channel", "fiscal_year",
                        "fiscal_period", "start_date", "end_date", "filed_at",
                        "form_type", "scope", "market", "company_cik", "source_document",
                    ):
                        if field not in enriched and field in normalized:
                            enriched[field] = normalized[field]
                    if "evidence_ids" not in enriched and isinstance(normalized.get("evidence_ids"), list):
                        enriched["evidence_ids"] = normalized["evidence_ids"]
            enriched_claims.append(enriched)
        source_claims = enriched_claims
    safe_claims = project_report_value(
        source_claims,
        include_technical=include_technical,
        section="claims",
        available_evidence=available_evidence,
    )
    if isinstance(source_claims, list) and isinstance(safe_claims, list):
        # Presentation projection intentionally strips identifiers and
        # identity fields. Restore those only into the typed audit object;
        # renderers consume the separately sanitized prose and never display
        # these metadata fields as claim text.
        raw_claims = []
        for index, original in enumerate(source_claims):
            if not isinstance(original, dict):
                raw_claims.append(original)
                continue
            projected = safe_claims[index] if index < len(safe_claims) and isinstance(safe_claims[index], dict) else {}
            restored = dict(projected)
            for field in (
                "claim_id", "company", "concept", "period", "scope", "currency",
                "unit", "evidence_id", "evidence_ids", "assumption_id", "value",
                "state", "confidence", "claim_channel", "fiscal_year", "fiscal_period",
                "start_date", "end_date", "filed_at", "form_type", "market",
                "company_cik", "source_document",
            ):
                if field in original:
                    restored[field] = original[field]
            raw_claims.append(restored)
    else:
        raw_claims = safe_claims
    if isinstance(raw_claims, list):
        seen: set[tuple[Any, ...]] = set()
        for index, raw in enumerate(raw_claims):
            if not isinstance(raw, dict):
                diagnostics.append(DeliveryDiagnostic("claim_not_object", "local_unverified", f"claims[{index}]"))
                continue
            text = raw.get("text")
            valid = isinstance(text, str)
            confidence = _model_confidence(raw)
            claim_identity = ClaimIdentity(
                company=str(raw.get("company", "") or ""), concept=str(raw.get("concept", "") or ""),
                period=_claim_period_label(raw, locale), scope=str(raw.get("scope", "") or ""),
                currency=str(raw.get("currency", "") or ""), unit=str(raw.get("unit", "") or ""),
            )
            evidence_ids = tuple(dict.fromkeys(str(item) for item in raw.get("evidence_ids", []) if isinstance(item, (str, int)))) if isinstance(raw.get("evidence_ids", []), list) else ()
            claim_id = str(raw.get("claim_id", f"claim-{index + 1}"))
            state = str(raw.get("state", "unverified")) if valid else "rejected"
            value = _value(raw.get("value"))
            key = (claim_identity, value, evidence_ids, text if valid else "")
            if key in seen:
                continue
            seen.add(key)
            claims.append(ClaimView(
                claim_id, text if valid else "", str(raw.get("kind", "claim")), state,
                claim_identity, value, evidence_ids, str(raw.get("assumption_id", "") or ""),
                confidence, "confidence" in raw, str(raw.get("claim_channel", "") or ""),
                str(raw.get("evidence_id", "") or ""),
            ))
            if not valid:
                diagnostics.append(DeliveryDiagnostic("claim_text_not_string", "presentation", f"claims[{index}].text", (claim_id,), "This claim was isolated; repair its text field before relying on it."))

    # Financial source records describe current metrics. Committed qualitative
    # nodes keep their own frozen links: reusing an evidence ID in a later
    # financial refresh must not silently redirect an existing conclusion.
    frozen_sources = [source for unit in trusted_nodes for source in unit.get("sources", ())]
    sources, display_evidence = _report_sources(evidence, frozen_sources, locale)
    citations = {}
    for source in sources:
        for evidence_id, locator in source.evidence_locations:
            citations.setdefault(evidence_id, []).append((source.title, locator, source.url))

    def source_link(label, url, page=None):
        if not url.startswith(("https://", "http://")):
            return label
        destination = url.split("#", 1)[0] + f"#page={page}" if page else url
        return f"[{label}]({destination})"

    def locator_links(title, url, locator):
        pages = _report_locator_pages(locator)
        if include_technical and locator:
            return [source_link(" · ".join(filter(None, (title, locator))), url, page)
                    for page in pages or (None,)]
        if pages:
            labels = [f"page {page}" if locale == EN else f"第 {page} 頁" if locale == ZH_HANT
                      else f"第 {page} 页" for page in pages]
            return [source_link(" · ".join(filter(None, (title, label))), url, page)
                    for page, label in zip(pages, labels)]
        detail = re.sub(r"(?:[;/]\s*)?\b(?:characters?|chars?)\s*:\s*\d+(?:\s*-\s*\d+)?", "", locator, flags=re.I).strip()
        label = " · ".join(filter(None, (title, detail)))
        return [source_link(label, url)] if label else []

    def citation_note(evidence_ids):
        labels = []
        for evidence_id in evidence_ids:
            for title, locator, url in citations.get(evidence_id, ()):
                labels.extend(locator_links(title, url, locator))
        return " · ".join(dict.fromkeys(labels))

    def original_page_links(evidence_ids):
        wanted = set(evidence_ids)
        links = []
        for source in sources:
            if not source.url.startswith(("https://", "http://")):
                continue
            for evidence_id, locator in source.evidence_locations:
                if evidence_id not in wanted:
                    continue
                for page in _report_locator_pages(locator):
                    label = (f"Original, page {page}" if locale == EN else f"原頁第 {page} 頁" if locale == ZH_HANT
                             else f"原件第 {page} 页")
                    links.append(source_link(label, source.url, page))
        return " · ".join(dict.fromkeys(links))

    try:
        readiness_value = readiness_for_report_artifact(
            final, safe_artifacts, run_status=str(run_status), trusted_nodes=trusted_nodes
        ) if final else None
    except Exception:
        readiness_value = None
        diagnostics.append(DeliveryDiagnostic("section_projection_failed", "presentation", "report-readiness"))
    readiness = ReadinessView(
        state=str(readiness_value.get("state", "unknown")),
        complete=readiness_value.get("complete") is True,
        substantive_sections=tuple(str(item) for item in readiness_value.get("substantive_sections", []) if isinstance(item, str)) if isinstance(readiness_value.get("substantive_sections", []), (list, tuple)) else (),
        missing_sections=tuple(str(item) for item in readiness_value.get("missing_sections", []) if isinstance(item, str)) if isinstance(readiness_value.get("missing_sections", []), (list, tuple)) else (),
        missing_stages=tuple(str(item) for item in readiness_value.get("missing_stages", []) if isinstance(item, str)) if isinstance(readiness_value.get("missing_stages", []), (list, tuple)) else (),
        issues=tuple(str(item) for item in readiness_value.get("issues", []) if isinstance(item, str)) if isinstance(readiness_value.get("issues", []), (list, tuple)) else (),
        recovery_action=str(readiness_value.get("recovery_action", "")),
        coverage=copy.deepcopy(readiness_value.get("coverage")) if isinstance(readiness_value.get("coverage"), dict) else None,
        origin=str(readiness_value.get("origin") or ""),
    ) if isinstance(readiness_value, dict) else ReadinessView(
        state="action_required",
        missing_stages=missing_research_stages(safe_artifacts),
        issues=("research_report_artifact_missing",),
        recovery_action="resume_or_repair_missing_research_stages",
    )

    qualitative_required = (
        "executive_summary", "claims", "business_model", "financial_quality",
        "balance_sheet", "competitive_position", "growth_opportunities",
        "counterarguments", "scenarios", "thesis", "invalidation_conditions",
        "leading_indicators", "unresolved_questions",
    )
    if intensity == "brief":
        from .report_readiness import BRIEF_REPORT_SECTIONS
        qualitative_required = BRIEF_REPORT_SECTIONS
    semantic_missing_sections = tuple(
        key
        for key in qualitative_required
        if (
            display_report.get(key, raw_report.get(key)) in (None, "", [], {})
            and key not in stage_fallbacks
        )
        or (
            key in stage_fallbacks
            and isinstance(stage_fallbacks[key], dict)
            and str(stage_fallbacks[key].get("role") or "").casefold()
            in {"notice", "placeholder", "source", "unknown"}
        )
        or (
            isinstance(display_report.get(key, raw_report.get(key)), dict)
            and str(display_report.get(key, raw_report.get(key)).get("role") or "").casefold()
            in {"notice", "placeholder", "source", "unknown"}
        )
    ) if isinstance(raw_report, dict) else qualitative_required

    def guard_report_completeness(value: ReadinessView) -> ReadinessView:
        if invalidations:
            value = replace(value, state="substantive_partial", complete=False,
                issues=tuple(dict.fromkeys((*value.issues, "source_confirmed_fact_correction"))),
                recovery_action="reverify_corrected_fact_dependencies")
        validation = validation_record_for_artifact(final, artifact_type="research-report")
        local_complete = (isinstance(value.coverage, dict) and value.coverage.get("complete") is True
                          and bool(trusted_nodes))
        if not value.complete or (local_complete and not semantic_missing_sections):
            return value
        missing = tuple(dict.fromkeys((*value.missing_sections, *semantic_missing_sections)))
        issues = tuple(dict.fromkeys((
            *value.issues,
            *(("report_verification_unknown",) if validation.state == "unknown" else ()),
            *(("report_section_content_missing",) if semantic_missing_sections else ()),
        )))
        return replace(
            value,
            state="substantive_partial" if value.substantive_sections else "action_required",
            complete=False,
            missing_sections=missing,
            issues=issues,
            recovery_action="complete_missing_or_unverified_sections",
        )

    readiness = guard_report_completeness(readiness)

    # All report sections are assembled from the versioned artifact contract.
    # Format renderers consume these immutable nodes; Markdown is no longer
    # rendered and parsed back to recover section meaning or evidence links.
    blocks: list[SectionBlock] = []
    ordinal = 0
    pending_verification_item_count = 0
    pending_verification_chapter_count = 0
    next_verification_note_number = 1

    def add_section(
        section_id: str,
        title: str,
        nodes: Sequence[ReportNode],
        *,
        section_claim_ids: tuple[str, ...] = (),
        assumption_ids: tuple[str, ...] = (),
        evidence_ids: tuple[str, ...] = (),
        diagnostic_code: str = "",
        is_substantive: bool | None = None,
        role: str = "",
        source_ids: tuple[str, ...] = (),
        validation_record: ValidationRecord | None = None,
        materiality: str = "",
        completeness: str = "unknown",
    ) -> None:
        nonlocal ordinal
        section_record = validation_record or validation_record_for_section(section_id)
        section_nodes = tuple(nodes)
        if section_nodes and section_nodes[0].kind == "heading" and section_nodes[0].text == title:
            section_nodes = section_nodes[1:]
        if not any(node.kind not in {"heading", "confidence_heading"} and
                   (node.text.strip() or node.rows) for node in section_nodes):
            return
        ordinal += 1
        if role:
            section_nodes = _apply_section_content_metadata(
                section_nodes,
                role=role,
                source_ids=source_ids,
                record=section_record,
                materiality=materiality or "material",
            )
        else:
            section_nodes = _section_node_semantics(section_id, section_nodes)
        section_nodes = tuple(
            node if node.validation_record != ValidationRecord() else replace(
                node, validation_record=section_record
            )
            for node in section_nodes
        )
        blocks.append(_section(
            ordinal, section_id, title,
            (ReportNode("heading", title, level=1 if section_id == "report-identity" else 2), *section_nodes),
            claim_ids=section_claim_ids,
            assumption_ids=assumption_ids,
            evidence_ids=evidence_ids,
            source_artifact_ids=artifact_ids_for_section(section_id),
            verification_state=(section_record.state if validation_record is not None
                                else verification_for_section(section_id)),
            diagnostic_code=diagnostic_code,
            is_substantive=is_substantive,
            completeness=completeness,
            language=locale,
        ))

    title = company_name or ("OpenThesis Research Report" if locale == EN else
                             "OpenThesis 研究報告" if locale == ZH_HANT else "OpenThesis 研究报告")
    if not company_name and final is not None and not readiness.complete:
        title = ("OpenThesis Staged Research" if locale == EN else
                 "OpenThesis 階段研究報告" if locale == ZH_HANT else "OpenThesis 阶段研究报告")
    if company_name and identity.get("ticker") and identity["ticker"] not in company_name:
        title = f"{company_name} · {identity['ticker']}"
    disclaimer = (
        "Research assistance only; not investment advice or a trade instruction."
        if locale == EN
        else "本報告用於研究輔助，不構成投資建議或交易指令。"
        if locale == ZH_HANT
        else "本报告用于研究辅助，不构成投资建议或交易指令。"
    )
    identity_nodes = [ReportNode("paragraph", disclaimer)]
    if include_technical:
        label = "Research run" if locale == EN else "研究運行" if locale == ZH_HANT else "研究运行"
        identity_nodes.append(ReportNode("paragraph", f"{label} · {run_id}"))
    if identity.get("market"):
        from .markets import market_profile
        try:
            profile = market_profile(identity["market"])
            label = profile.label_en if locale == EN else profile.label_zh_hant if locale == ZH_HANT else profile.label_zh
            identity_nodes.append(ReportNode("paragraph", label))
        except ValueError:
            if include_technical:
                identity_nodes.append(ReportNode("paragraph", identity["market"]))
    add_section(
        "report-identity",
        title,
        identity_nodes,
    )

    if invalidations:
        message = ("New source evidence corrected financial facts. Related previous conclusions were withdrawn; "
                   "independent verified content remains available. Re-verify affected conclusions before relying on them."
                   if locale == EN else
                   "新來源證據更正了財務事實。相關舊結論已撤回，無關的可信內容仍可閱讀；請重新核驗受影響結論。"
                   if locale == ZH_HANT else
                   "新来源证据更正了财务事实。相关旧结论已撤回，无关的可信内容仍可阅读；请重新核验受影响结论。")
        diagnostics.append(DeliveryDiagnostic("source_confirmed_fact_correction", "evidence", "trusted-content"))
        add_section("source-corrections", "Source corrections" if locale == EN else
                    "來源更正" if locale == ZH_HANT else "来源更正", (ReportNode("paragraph", message),),
                    role="notice", materiality="non_material", is_substantive=False,
                    diagnostic_code="source_confirmed_fact_correction")
    status = str(run_status).casefold()
    status_title = "Research status" if locale == EN else "研究狀態" if locale == ZH_HANT else "研究状态"
    if not safe_artifacts or status in {"created", "running"}:
        if status in {"created", "running"}:
            message = ("Research is in progress. View the existing task for progress and available actions."
                if locale == EN else "研究進行中。可開啟目前任務查看進度與可用操作。"
                if locale == ZH_HANT else "研究进行中。可打开当前任务查看进度与可用操作。")
        elif status in {"partial", "interrupted", "cancelled", "failed"}:
            message = ("This research has no report text yet. Open the existing task to check available recovery actions."
                if locale == EN else "此研究尚無正文。請開啟原任務查看可用的恢復操作。"
                if locale == ZH_HANT else "此研究尚无正文。请打开原任务查看可用的恢复操作。")
        else:
            message = (
                "No usable research report is available. Start a company research run to build one."
                if locale == EN else "尚未形成研究報告。請先發起公司研究。"
                if locale == ZH_HANT else "研究尚未形成可用报告。请先发起公司研究。"
            )
        add_section("research-status", status_title, (ReportNode("paragraph", message),))
    elif final is None or not readiness.complete:
        final_content = final.get("content") if isinstance(final, dict) else None
        final_verification = final_content.get("verification") if isinstance(final_content, dict) else None
        integrated_partial = (isinstance(final_content, dict) and (
            final_content.get("report", {}).get("cross_section_synthesis_status") == "generated_pending_verification"
            or readiness.coverage is not None and isinstance(final_verification, dict)
            and final_verification.get("claim_integrity_passed") is True))
        message = (
            "Integrated analysis has been preserved, but some required research obligations remain incomplete."
            if locale == EN else "已保留綜合分析，但部分必要研究義務尚未完成。"
            if locale == ZH_HANT else "已保留综合分析，但部分必要研究义务尚未完成。"
        ) if integrated_partial else (
            "No final integrated report has been generated. Completed research stages are preserved below."
            if locale == EN else
            "尚未產生最終綜合報告，以下保留已完成的研究階段。"
            if locale == ZH_HANT else
            "尚未生成最终综合报告，以下保留已完成的研究阶段。"
        )
        if integrated_partial and (readiness.coverage or {}).get("complete") is True:
            message = ("The report covers the research questions. Final verification is pending."
                       if locale == EN else "本稿已涵蓋研究問題，仍待完成核驗。" if locale == ZH_HANT
                       else "本稿已覆盖研究问题，仍待完成核验。")
            if isinstance(final_verification, dict) and final_verification.get("claim_integrity_passed") is False:
                message += (" The factual claims still require verification against the sources." if locale == EN
                            else "其中的事實聲明仍需與原件核對。" if locale == ZH_HANT
                            else "其中的事实声明仍需与原件核对。")
        status_nodes = [ReportNode("quote", message)]
        mode = final_content.get("mode") if isinstance(final_content, dict) else ""
        if mode == "deterministic-only":
            status_nodes = [ReportNode("quote", "Configure a model and continue the research to add qualitative analysis."
                if locale == EN else "請設定模型並繼續研究，以補充定性分析。" if locale == ZH_HANT else
                "请配置模型并继续研究，以补充定性分析。")]
        if readiness.missing_stages:
            blocker_labels = {
                "deterministic-financial-summary": ("financial evidence", "财务证据", "財務證據"),
                "financial-analyst": ("financial analysis", "基础财务分析", "基礎財務分析"),
                "accounting-risk-analyst": ("accounting risk", "会计风险分析", "會計風險分析"),
                "business-analyst": ("business model", "商业模式分析", "商業模式分析"),
                "source-risk-analysis": ("disclosure risk", "原始披露风险分析", "原始披露風險分析"),
                "source-industry-analysis": ("industry analysis", "原始披露行业分析", "原始披露行業分析"),
                "verified-research-dossier": ("verification", "研究核验", "研究核驗"),
                "growth-opportunities": ("growth opportunities", "增长机会", "增長機會"),
                "counter-analysis": ("counterarguments", "反方分析", "反方分析"),
                "forecast-scenarios": ("scenarios", "情景分析", "情景分析"),
            }
            labels = blocker_labels.get(readiness.missing_stages[0])
            if labels:
                step = (f"Resume from {labels[0]}." if locale == EN else
                        f"請從{labels[2]}繼續。" if locale == ZH_HANT else f"请从{labels[1]}继续。")
                status_nodes.append(ReportNode("paragraph", step))
        if not include_technical and readiness.coverage is None and semantic_missing_sections:
            pending = (", " if locale == EN else "、").join(
                _localized_section_title(key, locale) for key in semantic_missing_sections)
            summary = (
                f"Verified qualitative analysis is still missing for {pending}. Continue the existing research task to add these findings."
                if locale == EN else
                f"以下定性分析尚未形成可核驗結論：{pending}。請繼續原研究任務補齊這些判斷。"
                if locale == ZH_HANT else
                f"以下定性分析尚未形成可核验结论：{pending}。请继续原研究任务补齐这些判断。"
            )
            add_section(
                "research-content-gaps",
                "Research still needed" if locale == EN else "尚待補全的研究內容" if locale == ZH_HANT else "尚待补全的研究内容",
                (ReportNode("paragraph", summary, role="notice"),),
                role="notice",
                materiality="non_material",
                is_substantive=False,
                completeness="incomplete",
            )
        add_section("research-status", "Staged research" if locale == EN else "階段性研究" if locale == ZH_HANT else "阶段性研究", tuple(status_nodes))
    elif status in {"", "completed"}:
        message = "Research completed." if locale == EN else "研究已完成。"
        add_section("research-status", status_title, (ReportNode("paragraph", message, role="notice"),))

    if isinstance(readiness.coverage, dict) and readiness.coverage.get("gaps"):
        coverage_labels = {
            "company_business_model": ("公司与商业模式", "公司與商業模式", "Company and Business Model"),
            "historical_financial_performance": ("历史财务表现", "歷史財務表現", "Historical Financial Performance"),
            "earnings_quality": ("盈利质量", "盈利品質", "Earnings Quality"),
            "balance_sheet_strength": ("资产负债表稳健性", "資產負債表穩健性", "Balance-sheet Strength"),
            "competitive_advantages": ("竞争优势", "競爭優勢", "Competitive Advantages"),
            "management_capital_allocation": ("管理层与资本配置", "管理層與資本配置", "Management and Capital Allocation"),
            "existing_growth_engines": ("现有增长引擎", "現有增長引擎", "Existing Growth Engines"),
            "potential_growth_opportunities": ("潜在增长机会", "潛在增長機會", "Potential Growth Opportunities"),
            "industry_value_allocation": ("行业变化与价值分配", "行業變化與價值分配", "Industry Changes and Value Allocation"),
            "growth_counterarguments": ("增长机会反方审查", "增長機會反方審查", "Growth-opportunity Counterarguments"),
            "operating_scenarios": ("悲观、基准与乐观情景", "悲觀、基準與樂觀情境", "Bear, Base and Bull Scenarios"),
            "current_price_expectations": ("当前价格隐含预期", "目前價格隱含預期", "Current-price Implied Expectations"),
            "valuation_sensitivity": ("估值与敏感性", "估值與敏感性", "Valuation and Sensitivity"),
            "investment_thesis": ("投资逻辑", "投資邏輯", "Investment Thesis"),
            "thesis_invalidation": ("逻辑失效条件", "邏輯失效條件", "Thesis Invalidation"),
            "leading_indicators": ("领先指标", "領先指標", "Leading Indicators"),
            "unresolved_questions": ("未解决问题", "未解決問題", "Unresolved Questions"),
            "evidence_methodology": ("证据与研究方法", "證據與研究方法", "Evidence and Methodology"),
        }
        position = 2 if locale == EN else 1 if locale == ZH_HANT else 0
        coverage_states = {item["obligation_id"]: item.get("state")
                           for item in readiness.coverage.get("obligations", ()) if isinstance(item, dict)}
        state_labels = {
            "generated_unverified": ("已生成待核验", "已產生待核驗", "Generated, pending verification"),
            "partially_answered": ("已有核验发现，仍需补证", "已有核驗發現，仍需補證", "Verified findings with open questions"),
            "missing_analysis": ("未生成", "未產生", "Not generated"),
            "missing_source_data": ("缺关键研究依据", "缺關鍵研究依據", "Key research inputs missing"),
            "missing_evidence": ("缺必要证据", "缺必要證據", "Necessary evidence missing"),
            "verification_failed": ("需局部核对", "需局部核對", "Local verification required"),
        }
        from .report_readiness import section_has_substance
        staged_sections = set(trusted_by_section) | {key for key, value in stage_fallbacks.items()
                                                     if section_has_substance(key, value)}
        from .research_coverage import OBLIGATIONS
        displayed = {item.obligation_id for item in OBLIGATIONS
                     if any(path.split(".")[0] in staged_sections for path in item.paths)}
        gap_nodes = tuple(ReportNode("list_item", coverage_labels[item][position] + " · " + state_labels.get(
            "generated_unverified" if item in displayed and coverage_states.get(item) == "missing_analysis"
            else coverage_states.get(item), state_labels["missing_source_data"])[position])
            for item in readiness.coverage["gaps"] if item in coverage_labels)
        if gap_nodes:
            add_section("research-coverage-gaps", "Remaining Research Obligations" if locale == EN
                        else "尚待完成的研究義務" if locale == ZH_HANT else "尚待完成的研究义务",
                        gap_nodes, role="notice", materiality="non_material", is_substantive=False,
                        completeness="incomplete")

    if isinstance(final, dict):
        final_content = final.get("content") if isinstance(final.get("content"), dict) else {}
        mode = str(final_content.get("mode") or "")
        if mode in {"staged-fallback", "synthesis-incomplete"}:
            from .reporting import staged_compilation_notice
            notice = staged_compilation_notice(final_content.get("report"), locale)
            if notice:
                add_section("local-compilation-status", notice["title"],
                    tuple(ReportNode("paragraph", notice[key]) for key in ("summary", "retry")),
                    role="notice", materiality="non_material", is_substantive=False,
                    diagnostic_code="MODEL_REQUEST_COMPILATION_FAILED")
        if mode == "financial-refresh":
            add_section(
                "financial-refresh-status",
                "Financial Refresh Status" if locale == EN else "財務刷新狀態" if locale == ZH_HANT else "财务刷新状态",
                (ReportNode("quote", "Financial tables and deterministic metrics were refreshed without a model call. Qualitative research below is retained from the prior synthesis; regenerate synthesis if material figures changed." if locale == EN else "財務表格與確定性指標已在不呼叫模型的情況下更新；下方定性研究保留自原綜合結果，若關鍵數字發生變化，請重新生成綜合報告。" if locale == ZH_HANT else "财务表格与确定性指标已在不调用模型的情况下更新；下方定性研究保留自原综合结果，若关键数字发生变化，请重新生成综合报告。"),),
            )
        if mode == "staged-fallback":
            from .reporting import staged_context_capacity_notice
            notice = staged_context_capacity_notice(final_content.get("report"), locale)
            if notice:
                add_section(
                    "context-capacity-status", notice["title"],
                    tuple(ReportNode("paragraph", notice[key]) for key in ("summary", "budget", "counting", "retry")),
                )

    if isinstance(financial, dict):
        content = financial.get("content") if isinstance(financial.get("content"), dict) else {}
        signal = _financial_change_to_explain(content, evidence) if not include_technical and isinstance(evidence, list) else None
        if signal is not None:
            end, newest, changes, identifiers, bank = signal
            links = original_page_links(identifiers)
            labels = {"revenue": ("revenue", "營業收入", "营业收入"), "net_income": ("net income", "淨利潤", "净利润"),
                      "operating_cash_flow": ("operating cash flow", "經營現金流", "经营现金流")}
            loc = 0 if locale == EN else 1 if locale == ZH_HANT else 2
            figures = (", " if locale == EN else "、").join(f"{labels[key][loc]} {format_percent(value)}" for key, value in changes)
            text = (f"Through {end}, year-over-year changes were {figures}.",
                    f"截至 {end}，同比變動為{figures}。", f"截至 {end}，同比变动为{figures}。")[loc]
            if newest > end:
                adjusted = any(isinstance(row, dict) and row.get("period_end") == newest
                               and row.get("restated_comparisons") for row in financial_content.get("interim_metrics") or ())
                if adjusted:
                    text += (f" For {newest}, see the restated comparisons in the interim table.",
                             f" {newest} 的可比同比見中期資料下方的重述說明。",
                             f" {newest} 的可比同比见中期数据下方的重述说明。")[loc]
                else:
                    text += (f" The {newest} data do not yet support the same comparison.",
                             f" {newest} 的資料尚不足以做同口徑比較。", f" {newest} 的数据尚不足以做同口径比较。")[loc]
            follow = (("In the next filing, check whether net interest income, fees or credit costs explain the change.",
                       "下期請核對利息淨收入、手續費與信用成本能否解釋變動。", "下期请核对利息净收入、手续费与信用成本能否解释变动。") if bank else
                      ("To establish the cause and whether it can persist, check the next filing's cash-flow reconciliation and changes in receivables, inventory and payables.",
                       "要確認原因及能否持續，下期請核對現金流調節附註和應收、存貨與應付項目的變動。",
                       "要确认原因及能否持续，下期请核对现金流调节附注和应收、存货与应付项目的变动。"))[loc]
            add_section("company-financial-change", "Key financial change" if locale == EN else "主要財務變化" if locale == ZH_HANT else "主要财务变化",
                (ReportNode("paragraph", " ".join(filter(None, (text, links))), source_ids=identifiers), ReportNode("paragraph", follow)),
                evidence_ids=identifiers)
        financial_title = (
            f"{company_name} Financial Overview" if locale == EN and company_name
            else f"{company_name} 財務概覽" if locale == ZH_HANT and company_name
            else f"{company_name} 财务概览" if company_name
            else "Deterministic Financial Overview" if locale == EN
            else "確定性財務概覽" if locale == ZH_HANT
            else "确定性财务概览"
        )
        if not content.get("currency"):
            # Historical deterministic summaries use USD when they omit the
            # currency field; preserve that established input contract.
            content = {**content, "currency": "USD"}
        # Financial quality can be the only surviving deterministic material
        # when every metric row was rejected.  Establish the evidence
        # identity from the summary's accepted source records before any
        # branch-specific section is built; otherwise the quality section
        # would reference an uninitialised local (and, worse, have no stable
        # evidence boundary to project against).
        all_financial_ids = tuple(dict.fromkeys(
            str(item.get("evidence_id")) for item in evidence
            if isinstance(item, dict) and item.get("evidence_id")
        )) if isinstance(evidence, list) else ()
        try:
            metric_nodes, balance_nodes = _financial_nodes(content, locale, show_comparison_base=bool(intensity),
                opening_period=signal[0] if signal else None,
                opening_concepts=frozenset(key for key, _ in signal[2]) if signal else frozenset())
        except Exception:
            metric_nodes, balance_nodes = (), ()
            diagnostics.append(DeliveryDiagnostic("section_projection_failed", "presentation", "financial-overview"))
        if metric_nodes:
            add_section("financial-overview", financial_title, metric_nodes, evidence_ids=all_financial_ids)
        if balance_nodes:
            balance_ids = tuple(dict.fromkeys(
                evidence_id
                for node in balance_nodes
                for fact in node.money_facts
                for evidence_id in fact.evidence_ids
            ))
            add_section(
                "deterministic-balance-sheet",
                "Balance sheet data" if locale == EN else "資產負債表數據" if locale == ZH_HANT else "资产负债表数据",
                balance_nodes,
                evidence_ids=balance_ids,
            )
        financial_quality = content.get("financial_quality")
        if isinstance(financial_quality, dict):
            projected_quality = project_report_value(
                financial_quality, include_technical=include_technical,
                available_evidence=set(all_financial_ids),
            )
            quality_nodes = _semantic_nodes(projected_quality, locale)
            rejected = financial_quality.get("rejected_periods", [])
            continuity = financial_quality.get("period_continuity", [])
            def is_annual_quality_item(item: Any) -> bool:
                if not isinstance(item, dict):
                    return False
                fiscal_period = str(item.get("fiscal_period") or "").upper()
                if fiscal_period:
                    return fiscal_period == "FY"
                form_type = str(item.get("form_type") or "").upper()
                if form_type:
                    return form_type in {"ANNUAL_REPORT", "10-K", "20-F", "40-F"}
                # Older rejected-period records were annual by contract; for
                # continuity records, unknown period type is not evidence of
                # an annual failure and must not create a broad warning.
                return item in rejected

            annual_rejected = [item for item in rejected if is_annual_quality_item(item)] if isinstance(rejected, list) else []
            annual_continuity = [item for item in continuity if is_annual_quality_item(item)] if isinstance(continuity, list) else []
            if annual_rejected or any(item.get("status") != "accepted" for item in annual_continuity):
                quality_nodes.insert(0, ReportNode(
                    "paragraph",
                    "Some annual data failed validation and was quarantined; it was not used for metrics or model analysis." if locale == EN else
                    "部分年度資料未通過校驗，已隔離且未用於計算或模型分析。" if locale == ZH_HANT else
                    "部分年度数据校验未通过，已隔离且未用于计算或模型分析。",
                ))
            coverage = financial_quality.get("period_coverage")
            if isinstance(coverage, dict):
                actual_years = coverage.get("displayed_annual_years", [])
                missing_years = coverage.get("missing_or_rejected_years", [])
                hidden_years = coverage.get("hidden_comparator_years", [])
                coverage_lines = []
                if actual_years:
                    coverage_lines.append(("Annual years actually used: " if locale == EN else "實際採用年度：" if locale == ZH_HANT else "实际采用年度：") + ", ".join(map(str, actual_years)))
                if hidden_years:
                    coverage_lines.append(("Hidden comparator years: " if locale == EN else "隱藏比較年度：" if locale == ZH_HANT else "隐藏比较年度：") + ", ".join(map(str, hidden_years)))
                if coverage.get("latest_official_fy") is not None:
                    coverage_lines.append(("Latest valid official fiscal year: " if locale == EN else "最新有效官方財年：" if locale == ZH_HANT else "最新有效官方财年：") + str(coverage["latest_official_fy"]))
                if coverage.get("interim_periods"):
                    coverage_lines.append(("Interim periods (not a substitute for FY): " if locale == EN else "中期期間（不替代完整財年）：" if locale == ZH_HANT else "中期期间（不替代完整财年）：") + ", ".join(map(str, coverage["interim_periods"])))
                if missing_years:
                    missing_label = "No valid official annual report was available" if locale == EN else "截至研究日未取得有效官方年報" if locale == ZH_HANT else "截至研究日未获取到有效官方年报"
                    years = ", ".join(str(item.get("year")) for item in missing_years if isinstance(item, dict) and item.get("year") is not None)
                    coverage_lines.append(missing_label + (f" (years: {years})" if years and locale == EN else f"（年度：{years}）" if years else "." if locale == EN else "。"))
                if coverage_lines:
                    quality_nodes.extend((
                        ReportNode("heading", "Annual disclosure coverage" if locale == EN else "年度披露範圍" if locale == ZH_HANT else "年度披露范围", level=3),
                        *(ReportNode("list_item", line) for line in coverage_lines),
                    ))
            if quality_nodes:
                add_section(
                    "financial-data-quality",
                    "Annual Data Continuity" if locale == EN and (annual_rejected or annual_continuity) else "Financial data quality" if locale == EN else "年度數據連續性" if locale == ZH_HANT and (annual_rejected or annual_continuity) else "財務資料品質" if locale == ZH_HANT else "年度数据连续性" if annual_rejected or annual_continuity else "财务数据质量",
                    quality_nodes,
                    evidence_ids=all_financial_ids,
                )

    valuation = next((item for item in reversed(safe_artifacts) if item.get("artifact_type") == "deterministic-valuation"), None)
    if isinstance(valuation, dict) and isinstance(valuation.get("content"), dict):
        value = valuation["content"]
        valuation_nodes: list[ReportNode] = []
        if value.get("status") == "ok":
            currency = str(value.get("currency", "USD"))
            snapshot = value.get("market_snapshot") if isinstance(value.get("market_snapshot"), dict) else {}
            period = str(value.get("base_fcf_period") or "—")
            horizon = int(value.get("horizon_years", 5))
            items = (
                ("Equity market value", format_money(value.get("equity_market_value", value.get("market_cap")), currency)),
                (f"FCFE proxy ({period})", format_money(value.get("base_free_cash_flow"), currency)),
                (f"{horizon}-year implied FCFE growth", format_percent(value.get("implied_fcf_growth"))),
                ("Discount rate", format_percent(value.get("discount_rate"))),
                ("Terminal growth", format_percent(value.get("terminal_growth"))),
                ("Market snapshot", f"{snapshot.get('source') or value.get('source') or '—'} · {snapshot.get('as_of') or value.get('market_as_of') or '—'}"),
            ) if locale == EN else (
                ("权益市值", format_money(value.get("equity_market_value", value.get("market_cap")), currency)),
                (f"FCFE 近似（{period}）", format_money(value.get("base_free_cash_flow"), currency)),
                (f"前 {horizon} 年隐含 FCFE 增速", format_percent(value.get("implied_fcf_growth"))),
                ("折现率", format_percent(value.get("discount_rate"))),
                ("永续增长率", format_percent(value.get("terminal_growth"))),
                ("行情快照", f"{snapshot.get('source') or value.get('source') or '—'}；截至 {snapshot.get('as_of') or value.get('market_as_of') or '—'}"),
            )
            valuation_nodes.extend(ReportNode("list_item", f"**{label}:** {rendered}" if locale == EN else f"**{label}：** {rendered}") for label, rendered in items)
        else:
            valuation_nodes.append(ReportNode(
                "paragraph",
                ("Implied growth could not be calculated: " if locale == EN else "無法給出隱含增速：" if locale == ZH_HANT else "无法给出隐含增速：") + reverse_dcf_status_text(value.get("status"), locale),
            ))
        coverage_rows = (readiness.coverage or {}).get("obligations", ())
        restrictions = [item for item in coverage_rows if isinstance(item, dict)
                        and item.get("state") == "method_restricted"]
        if restrictions:
            intrinsic = value.get("intrinsic_analysis") or {}
            annual_base = format_money(intrinsic.get("base_free_cash_flow"), intrinsic.get("currency"))
            base_period = str(intrinsic.get("base_fcf_period") or "")
            roles = {item.get("obligation_id") for item in restrictions}
            sources_for_limit = tuple(dict.fromkeys(ref for item in restrictions for ref in item.get("evidence_ids", ())))
            text = (
                f"The {base_period} FCFE proxy is {annual_base}. A non-positive base prevents the positive-base cash-flow methods from estimating implied growth or equity sensitivity."
                if locale == EN else
                f"{base_period} 股東現金流近似值為 {annual_base}。基數不為正，依賴正基數的現金流方法無法估計隱含增長或權益價值敏感性。"
                if locale == ZH_HANT else
                f"{base_period} 股东现金流近似值为 {annual_base}。基数不为正，依赖正基数的现金流方法无法估计隐含增长或权益价值敏感性。"
            )
            if "current_price_expectations" not in roles:
                text = (
                    f"The {base_period} FCFE proxy is {annual_base}, so the positive-base equity sensitivity cannot be calculated."
                    if locale == EN else
                    f"{base_period} 股東現金流近似值為 {annual_base}，無法計算依賴正基數的權益價值敏感性。"
                    if locale == ZH_HANT else
                    f"{base_period} 股东现金流近似值为 {annual_base}，无法计算依赖正基数的权益价值敏感性。"
                )
            valuation_nodes.append(ReportNode("paragraph", text, source_ids=sources_for_limit, role="notice"))
        valuation_nodes.extend(ReportNode("list_item", ("Limitation: " if locale == EN else "限制：") + reverse_dcf_disclaimer(locale) if locale == EN else reverse_dcf_disclaimer(locale)) for _ in range(1))
        add_section("deterministic-valuation", "Reverse DCF Implied Expectations" if locale == EN else "反向 DCF 隱含預期" if locale == ZH_HANT else "反向 DCF 隐含预期", valuation_nodes)

    # Render growth from the registry-backed normalizer, not model-provided
    # evidence counts. Identifier strings stay in the document metadata and
    # optional technical view; ordinary prose gets only verified counts.
    def growth_nodes(value: Any) -> tuple[ReportNode, ...]:
        normalized = normalize_growth_output(value, available_evidence, locale).output
        opportunities = normalized.get("opportunities", [])
        nodes: list[ReportNode] = []
        for opportunity in opportunities if isinstance(opportunities, list) else ():
            if not isinstance(opportunity, dict):
                continue
            title = str(opportunity.get("title") or "")
            nodes.append(ReportNode("heading", title or ("Growth opportunity" if locale == EN else "增长机会"), level=3))
            nodes.append(ReportNode("list_item", format_evidence_summary(
                int(opportunity.get("supporting_evidence_count", 0) or 0),
                int(opportunity.get("contradicting_evidence_count", 0) or 0), locale,
            )))
            fields = (
                ("category", opportunity.get("category")),
                ("mechanism", opportunity.get("mechanism")),
                ("evidence_grade", evidence_grade_label(opportunity.get("evidence_grade"), locale)),
                ("maturity_stage", opportunity.get("maturity_stage")),
                ("time_horizon_years", opportunity.get("time_horizon_years")),
                ("probability_range", format_probability_range(opportunity.get("probability_range"), locale)),
                ("capital_requirements", opportunity.get("capital_requirements")),
                ("leading_indicators", opportunity.get("leading_indicators")),
                ("invalidation_conditions", opportunity.get("invalidation_conditions")),
                ("scenario_eligibility", opportunity.get("scenario_eligibility")),
            )
            for key, item in fields:
                if item in (None, "", [], {}):
                    continue
                label = growth_field_label(key, locale)
                if key == "scenario_eligibility" and isinstance(item, list):
                    rendered = ", ".join(scenario_label(part, locale) for part in item)
                elif isinstance(item, list):
                    rendered = ", ".join(str(part) for part in item)
                else:
                    rendered = str(item)
                nodes.append(ReportNode("list_item", f"**{label}:** {rendered}" if locale == EN else f"**{label}：** {rendered}"))
        return tuple(nodes)

    # Extensible, independently proven sections share the SAME commit/read
    # path. Registration controls preferred order/labels, never factual trust.
    section_keys = tuple(dict.fromkeys((*_REPORT_SECTION_KEYS, *trusted_by_section))) if safe_artifacts else ()
    final_id = final.get("artifact_id") if final else None
    # The presentation projection strips section IDs. Bind only against the
    # unmodified claims on the selected final artifact, never a display row.
    committed_claims = raw_report.get("claims") if isinstance(raw_report, dict) else None
    bound_claims = {unit["node_id"]: _bound_report_claim(unit, final_id, committed_claims, verification_by_claim)
                    for unit in trusted_by_section.get("claims", ())}
    verified_cells = _verified_report_cells(committed_claims, final_verification, financial_content)
    capital_section = "management_and_capital_allocation"
    capital_units = [unit for unit in trusted_by_section.get(capital_section, ())
                     if final_id and unit.get("source_artifact_id") == final_id]
    capital_refs = {ref for unit in capital_units for ref in unit.get("evidence_ids", ())}
    capital_ids = _section_financial_refs(capital_section, verified_cells, capital_refs, locale)
    capital_note = None
    if capital_ids and capital_section not in revoked_sections and "claims" not in revoked_sections:
        capital_note = _capital_expenditure_note(verified_cells[capital_ids[0]], financial_content, citations, locale)
    for key in section_keys:
        if key in trusted_by_section:
            # The normal and emergency lanes consume the same commit-time
            # nodes. Neither an artifact-wide passed bit nor another section
            # can promote this body's validation state.
            proven_nodes = []
            comparison_ids = []
            section_refs = {ref for unit in trusted_by_section[key] if unit.get("source_artifact_id") == final_id
                            for ref in unit.get("evidence_ids", ())}
            if (key in {"balance_sheet", "management_and_capital_allocation", "existing_growth_engines"}
                    and key not in revoked_sections and "claims" not in revoked_sections and final_id
                    and not any(unit.get("validation_state") == "verified" for unit in trusted_by_section[key])):
                for text, ids in _section_financial_facts(key, verified_cells, section_refs, locale):
                    links = citation_note(ids)
                    if links and all(ref in citations for ref in ids):
                        comparison_ids.extend(ids)
                        proven_nodes.append(ReportNode("paragraph", f"{text} · {links}", role="fact", source_ids=ids,
                            validation_record=ValidationRecord(state="verified", passed=True,
                                validator="financial-calculation", evidence_ids=ids, source_artifact_id=final_id)))
                # Keep the original quote and its own proof separate from the
                # model's limitation. A shared page alone cannot assign a quote.
                seen_quotes = set()
                for unit in trusted_by_section.get("claims", ()):
                    claim = bound_claims.get(unit["node_id"])
                    if not claim or unit.get("role") != "source_quote":
                        continue
                    sections = claim.get("section_ids")
                    if claim.get("section_id") != key and not (isinstance(sections, list) and key in sections):
                        continue
                    ids = tuple(unit["evidence_ids"])
                    links = citation_note(ids)
                    if (not links or not set(ids) <= section_refs or not all(ref in citations for ref in ids)
                            or (unit["body"], links) in seen_quotes):
                        continue
                    seen_quotes.add((unit["body"], links))
                    comparison_ids.extend(ids)
                    proven_nodes.append(ReportNode("quote", f'{unit["body"]} · {links}', role="source_quote",
                        source_ids=ids, validation_record=node_validation_record(unit)))
            if (key == "financial_quality" and key not in revoked_sections and final
                    and not any(unit.get("role") in {"fact", "analysis"} and unit.get("validation_state") == "verified"
                                for unit in trusted_by_section[key])):
                for text, ids in _verified_financial_quality_comparisons(
                        raw_report.get("claims") if isinstance(raw_report, dict) else None,
                        final_verification, financial_content, locale):
                    links = citation_note(ids)
                    if not links or not all(ref in citations for ref in ids):
                        continue
                    comparison_ids.extend(ids)
                    proven_nodes.append(ReportNode("paragraph", f"{text} · {links}", role="fact", source_ids=ids,
                        validation_record=ValidationRecord(state="verified", passed=True,
                            validator="financial-calculation", evidence_ids=ids,
                            source_artifact_id=str(final.get("artifact_id") or ""))))
            if key == capital_section and capital_note:
                text, ids = capital_note
                comparison_ids.extend(ids)
                proven_nodes.append(ReportNode("paragraph", f"{text} · {citation_note(ids)}", role="notice",
                    source_ids=ids, materiality="non_material"))
            pending_units = [
                unit for unit in trusted_by_section[key]
                if unit.get("role") == "analysis" and unit.get("validation_state") == "partial"
            ]
            if intensity and not include_technical:
                pending_units = []
            note_groups: dict[str, dict[str, Any]] = {}
            unit_note_groups: dict[str, dict[str, Any]] = {}
            if pending_units:
                pending_verification_item_count += len(pending_units)
                pending_verification_chapter_count += 1
                chapter_summary = (
                    f"This chapter contains {len(pending_units)} items pending verification."
                    if locale == EN else
                    f"本章含 {len(pending_units)} 項待核驗內容。"
                    if locale == ZH_HANT else
                    f"本章含 {len(pending_units)} 项待核验内容。"
                )
                proven_nodes.append(ReportNode(
                    "paragraph",
                    chapter_summary,
                    role="notice",
                    materiality="non_material",
                ))
                for unit in pending_units:
                    issue_code = unit.get("issue_code")
                    reason = (
                        issue_code.strip()
                        if isinstance(issue_code, str) and issue_code.strip()
                        else "CONTENT_PENDING_VERIFICATION"
                    )
                    reason_key = reason.casefold()
                    record = node_validation_record(unit)
                    group = note_groups.get(reason_key)
                    if group is None:
                        group = {
                            "id": str(next_verification_note_number),
                            "reason": reason,
                            "source_ids": [],
                            "validation_record": record,
                        }
                        next_verification_note_number += 1
                        note_groups[reason_key] = group
                    group["source_ids"].extend(
                        source_id for source_id in record.evidence_ids
                        if source_id not in group["source_ids"]
                    )
                    unit_note_groups[str(unit["node_id"])] = group
            emitted_context = set()
            displayed_quotes = set()
            for unit in trusted_by_section[key]:
                if intensity and unit.get("role") == "analysis" and unit.get("validation_state") == "partial":
                    continue
                record = node_validation_record(unit)
                claim = bound_claims.get(unit["node_id"]) if key == "claims" else None
                score = _model_confidence(claim)
                if key == "claims" and not include_technical and unit.get("role") == "source_quote":
                    links = citation_note(record.evidence_ids)
                    if links and isinstance(unit["body"], str):
                        identity = (" ".join(unit["body"].split()), links, score)
                        if identity in displayed_quotes:
                            continue
                        displayed_quotes.add(identity)
                for context_label in unit.get("context", ()):
                    identity = (context_label.get("path"), context_label.get("field"), context_label.get("text"))
                    if key == 'growth_opportunities' and '_display_opportunity_identity' in unit and context_label.get('field') == 'title':
                        identity = ('opportunity', unit['_display_opportunity_identity'], context_label.get('text'))
                    if identity not in emitted_context:
                        emitted_context.add(identity)
                        proven_nodes.append(ReportNode("heading", str(context_label["text"]),
                            level=3, role="notice", materiality="non_material"))
                field = re.sub(r"\[\d+\]", "", unit["source_path"].split(".")[-1])
                body = unit["body"]
                # Retain the leaf's semantic field label (and original list
                # position) rather than turn every assumption into an
                # indistinguishable paragraph. The proof remains body-bound.
                def simple_nodes():
                    minimum = minimum_presentation(unit, locale, context_nodes=trusted_by_section[key])
                    return [ReportNode("table", rows=minimum["rows"])] if minimum["kind"] == "table" else [
                        ReportNode("paragraph", minimum["text"])]
                try:
                    from .report_projection import MONEY_FIELDS
                    if isinstance(body, (dict, list)) or field in MONEY_FIELDS:
                        formatted = simple_nodes()
                    elif field in {"analysis", "summary", "text", "body", "conclusion", "reason"}:
                        formatted = _semantic_nodes(body, locale, field=field)
                    else:
                        formatted = _semantic_nodes({field: body}, locale)
                except Exception:
                    # Presentation failure changes only layout. The exact
                    # committed body/proof and its siblings remain readable.
                    formatted = simple_nodes()
                    diagnostics.append(DeliveryDiagnostic("trusted_node_presentation_fallback", "presentation",
                        unit["source_path"], (unit["node_id"],)))
                annotated = list(_apply_section_content_metadata(formatted,
                    role=unit["role"], source_ids=record.evidence_ids, record=record, materiality="material"))
                if intensity and unit["role"] == "analysis_hypothesis":
                    marker = "Analysis hypothesis" if locale == EN else "分析假設" if locale == ZH_HANT else "分析假设"
                    if (capital_note and key in (capital_section, "financial_quality") and isinstance(body, str)
                            and capital_ids[0] in record.evidence_ids
                            and any(other.get("body") == body and set(other.get("evidence_ids", ())) == set(record.evidence_ids)
                                    for other in capital_units)
                            and re.search(r"资本支出|资本开支|資本支出|資本開支|capital expenditure|capex", body, re.I)
                            and re.search(r"缺少|缺乏|未提供|missing|unavailable|lack", body, re.I)):
                        marker = ("Original assessment · see the filing check in Management and capital allocation" if locale == EN else
                                  "原分析假設 · 同期數已披露，口徑差異見「管理層與資本配置」" if locale == ZH_HANT else
                                  "原分析假设 · 同期数已披露，口径差异见“管理层与资本配置”")
                    annotated = [replace(node, text=f"**{marker}** · {node.text}")
                                 if node.kind in {"paragraph", "list_item"} else node for node in annotated]
                if intensity and (citation := citation_note(record.evidence_ids)):
                    index = next((i for i in range(len(annotated) - 1, -1, -1)
                                  if annotated[i].kind in {"paragraph", "list_item"}), None)
                    if index is not None:
                        annotated[index] = replace(annotated[index], text=f"{annotated[index].text} · {citation}")
                if score is not None:
                    label = "Model confidence" if locale == EN else "模型信心程度" if locale == ZH_HANT else "模型置信度"
                    for i, node in enumerate(annotated):
                        if node.kind in {"paragraph", "list_item"}:
                            annotated[i] = replace(node, text=f"{node.text} · {label} {format_percent(score)}")
                            break
                note_group = unit_note_groups.get(str(unit.get("node_id") or ""))
                if note_group is not None:
                    marker_index = next((index for index in range(len(annotated) - 1, -1, -1)
                        if annotated[index].kind not in {"heading", "confidence_heading"}), None)
                    if marker_index is not None:
                        annotated[marker_index] = replace(
                            annotated[marker_index], verification_note_id=note_group["id"]
                        )
                proven_nodes.extend(annotated)
            for note_group in note_groups.values():
                if note_group["reason"] == "CONTENT_MIXED_ASSUMPTION_PENDING":
                    reason_label = (
                        "The projection is an assumption; historical amounts in the same item still need source verification."
                        if locale == EN else
                        "預測部分是假設；同一項中的歷史數字仍待核對來源。"
                        if locale == ZH_HANT else
                        "预测部分是假设；同一项中的历史数字仍待核对来源。")
                else:
                    reason_label = (
                    f"Reason: {note_group['reason']}"
                    if locale == EN else
                    f"原因：{note_group['reason']}"
                    )
                proven_nodes.append(ReportNode(
                    "verification_note",
                    reason_label,
                    role="notice",
                    source_ids=tuple(note_group["source_ids"]),
                    validation_record=note_group["validation_record"],
                    materiality="non_material",
                    verification_note_id=note_group["id"],
                ))
            refs = tuple(dict.fromkeys(comparison_ids + [
                ref for unit in trusted_by_section[key] for ref in unit.get("evidence_ids", ())]))
            verified_section = all(unit.get("validation_state") == "verified" for unit in trusted_by_section[key])
            add_section("opposing-views" if key == "counterarguments" else key,
                        _localized_section_title(key, locale), proven_nodes, evidence_ids=refs,
                        validation_record=ValidationRecord(state="verified" if verified_section else "partial",
                            passed=verified_section, validator="section-content-proof",
                            validator_version=trusted_by_section[key][0]["validator_version"], evidence_ids=refs),
                        completeness="incomplete" if not readiness.complete else "complete")
            continue
        if key in revoked_sections:
            # A withdrawn last node must not reappear via the legacy fallback.
            continue
        raw_source_value = raw_report.get(key) if isinstance(raw_report, dict) else None
        used_stage_fallback = raw_source_value in (None, "", [], {}) and key in stage_fallbacks
        if used_stage_fallback:
            raw_value = stage_fallbacks[key]
        else:
            raw_value = display_report.get(key, raw_source_value)
        semantic_source = stage_fallbacks[key] if used_stage_fallback else raw_source_value
        generated_placeholder = (
            not used_stage_fallback
            and raw_source_value in (None, "", [], {})
            and display_report.get(key, raw_source_value) in (None, "", [], {})
            and key in {
                "executive_summary", "claims", "business_model", "financial_quality",
                "balance_sheet", "competitive_position", "growth_opportunities",
                "counterarguments", "scenarios", "thesis", "invalidation_conditions",
                "leading_indicators", "unresolved_questions",
            }
        )
        if generated_placeholder and (readiness.coverage is not None or not include_technical and final is not None):
            continue
        section_record = validation_record_for_section(key)
        role, source_ids, materiality_level, completeness = section_content_metadata(
            semantic_source,
            validation=section_record,
            generated_placeholder=generated_placeholder,
        )
        try:
            projected = project_report_value(
                raw_value,
                include_technical=include_technical,
                section=key,
                available_evidence=available_evidence,
            )
            claim_ids: tuple[str, ...] = ()
            assumptions: tuple[str, ...] = ()
            if key == "claims":
                nodes = _claim_nodes(tuple(claims), projected, locale)
                claim_ids = tuple(item.claim_id for item in claims)
                assumptions = tuple(item.assumption_id for item in claims if item.assumption_id)
                if not source_ids:
                    source_ids = tuple(dict.fromkeys(
                        evidence_id for item in claims for evidence_id in item.evidence_ids
                    ))
            elif key == "growth_opportunities":
                nodes = growth_nodes(raw_value)
            else:
                nodes = _typed_section_nodes(key, projected, locale)
            nodes = _apply_section_content_metadata(
                nodes,
                role=role,
                source_ids=source_ids,
                record=section_record,
                materiality=materiality_level,
            )
            if key == "growth_opportunities" and not nodes:
                nodes = _growth_status_nodes(raw_value, locale)
                role = "notice"
                materiality_level = "non_material"
                completeness = "incomplete"
            if not nodes:
                continue
            section_evidence = tuple(dict.fromkeys(
                evidence_id for claim in claims for evidence_id in claim.evidence_ids
            )) if key in {"claims", "growth_opportunities", "counterarguments"} else ()
            add_section(
                "opposing-views" if key == "counterarguments" else key,
                _localized_section_title(key, locale),
                nodes,
                section_claim_ids=claim_ids,
                assumption_ids=assumptions,
                evidence_ids=section_evidence,
                role=role,
                source_ids=source_ids,
                validation_record=section_record,
                materiality=materiality_level,
                completeness=completeness,
            )
        except Exception:
            diagnostics.append(DeliveryDiagnostic("section_projection_failed", "presentation", key))
            error_text = "This section could not be displayed; the other report sections remain available." if locale == EN else "本章節目前無法顯示，其他報告章節仍可查看。" if locale == ZH_HANT else "本章节暂时无法显示，其他报告章节仍可查看。"
            add_section(
                "opposing-views" if key == "counterarguments" else key,
                _localized_section_title(key, locale),
                (ReportNode("paragraph", error_text),),
                diagnostic_code="section_projection_failed",
                is_substantive=False,
            )

    if isinstance(raw_report, dict):
        verification = final.get("content", {}).get("verification") if isinstance(final, dict) and isinstance(final.get("content"), dict) else None
        if isinstance(verification, dict):
            verified = verification.get("passed") is True
            yes = "Yes" if locale == EN and verified else "No" if locale == EN else "是" if verified else "否"
            if locale == EN:
                title = "Verification Results"
                nodes = [ReportNode("list_item", f"Passed: {yes}")]
                nodes.extend(ReportNode("list_item", f"{label}: {verification.get(field, 0)}") for field, label in (("claim_count", "Claims"), ("verified_claim_count", "Verified claims"), ("unsupported_fact_count", "Unsupported facts")))
            else:
                title = "驗證結果" if locale == ZH_HANT else "验证结果"
                nodes = [ReportNode("list_item", f"是否通過：{yes}" if locale == ZH_HANT else f"是否通过：{yes}")]
                nodes.extend(ReportNode("list_item", f"{label}：{verification.get(field, 0)}") for field, label in ((("claim_count", "結論數量"), ("verified_claim_count", "已驗證結論"), ("unsupported_fact_count", "無證據事實")) if locale == ZH_HANT else (("claim_count", "结论数量"), ("verified_claim_count", "已验证结论"), ("unsupported_fact_count", "无证据事实"))))
            pending_risks = sum(
                1 for index, row in verification_by_claim.items()
                if row and row.get("state") == "reference_only" and row.get("display_state") == "pending_verification"
                and source_claims[index].get("kind") == "risk")
            if pending_risks:
                message = (f"{pending_risks} risk statements have references and still need verification." if locale == EN
                           else f"另有 {pending_risks} 條風險判斷附有出處，仍待核驗。" if locale == ZH_HANT
                           else f"另有 {pending_risks} 条风险判断附有出处，仍待核验。")
                nodes.append(ReportNode("list_item", message, role="notice"))
            # Match the verification ledger's denominator before deduplicating display rows.
            scores = ([_model_confidence(row) for row in source_claims] if isinstance(source_claims, list)
                      else [claim.confidence for claim in claims])
            scored = sum(score is not None for score in scores)
            if scores and not scored:
                message = ("The model supplied no valid confidence scores for these claims." if locale == EN
                           else "模型未提供這些結論的有效信心分數。" if locale == ZH_HANT
                           else "模型未提供这些结论的有效置信度分数。")
                nodes.append(ReportNode("list_item", message, role="notice"))
            elif scores:
                message = (f"The model scored {scored} of {len(scores)} claims. These self-assessments are separate from evidence checks."
                           if locale == EN else
                           f"{len(scores)} 條結論中有 {scored} 條提供有效的模型信心分數。模型自評與證據核驗分開記錄。"
                           if locale == ZH_HANT else
                           f"{len(scores)} 条结论中有 {scored} 条提供有效的模型置信度。模型自评与证据核验分开记录。")
                nodes.append(ReportNode("list_item", message, role="notice"))
            if include_technical and isinstance(verification.get("issues"), list):
                nodes.extend(ReportNode("list_item", str(issue)) for issue in verification["issues"])
            nodes.extend(_financial_conflict_nodes(verification, display_evidence, locale))
            add_section("verification-results", title, nodes)

    if sources:
        title = "Evidence Sources" if locale == EN else "證據來源" if locale == ZH_HANT else "证据来源"
        source_nodes: list[ReportNode] = []
        for source in sources:
            label = source_link(source.title, source.url)
            if source.locators:
                locations = dict.fromkeys(link for locator in source.locators
                                          for link in locator_links("", source.url, locator))
                if locations:
                    label += " · " + " · ".join(locations)
            source_nodes.append(ReportNode(
                "list_item",
                label,
                role="source",
                source_ids=source.evidence_ids,
                materiality="non_material",
            ))
            if not source.url.startswith(("https://", "http://")):
                source_nodes.append(ReportNode(
                    "paragraph",
                    source.url,
                    role="source",
                    source_ids=source.evidence_ids,
                    materiality="non_material",
                ))
        add_section("evidence-sources", title, source_nodes, evidence_ids=tuple(dict.fromkeys(item for source in sources for item in source.evidence_ids)))

    if safe_artifacts:
        from .reporting import _artifact_title
        process_title = "Research Process" if locale == EN else "研究過程" if locale == ZH_HANT else "研究过程"
        process_nodes: list[ReportNode] = []
        from .research_execution.stage_status import read_stage_statuses, recorded_checkpoint_states
        checkpoints = recorded_checkpoint_states(safe_artifacts)
        latest = read_stage_statuses(safe_artifacts)
        for stage_id, status in latest.items():
            if not any(stage == stage_id for stage, _ in checkpoints):
                state = status.verification_state if status.verification_state != "pending" else status.generation_state
                checkpoints[(stage_id, state)] = 1
        for (stage_id, display_state), count in sorted(checkpoints.items()):
            stage_title = _artifact_title({"artifact_type": "stage-checkpoint", "title": stage_id,
                "agent_id": stage_id, "content": {"result": {"stage_id": stage_id}}}, locale).strip() or stage_id
            repetitions = f" × {count}" if count > 1 else ""
            process_nodes.append(ReportNode("list_item", f"{stage_title} · {_process_status_label(display_state, locale)}{repetitions}"))
        # Full artifact history belongs to diagnostics, not hundreds of
        # repetitive "preserved" rows in the ordinary investment report.
        for kind in ("deterministic-financial-summary", "deterministic-valuation"):
            item = latest_artifacts.get(kind)
            if item:
                process_nodes.append(ReportNode("list_item",
                    f"{_artifact_title(item, locale)} · {'Preserved' if locale == EN else '已保留'}"))
        if include_technical:
            add_section("research-process", process_title, process_nodes)
        method_title = "Methodology" if locale == EN else "方法說明" if locale == ZH_HANT else "方法说明"
        method = (
            "Financial values come from structured facts and deterministic calculations. Model-generated content distinguishes evidence, assumptions, and information gaps; the user makes the final investment judgment."
            if locale == EN else
            "財務數值來自結構化事實並由確定性程式計算。模型內容須區分證據、假設與未知事項；最終投資判斷由使用者自行作出。"
            if locale == ZH_HANT else
            "财务数值来自结构化事实并由确定性程序计算。模型生成内容应区分证据、假设和未知项；最终投资判断由用户自行作出。"
        )
        add_section("methodology", method_title, (ReportNode("paragraph", method),))
        if include_technical:
            details = [
                ReportNode("list_item", f"{_artifact_label(item, locale)} · `{item.get('agent_id', '')}` · `{item.get('model_id', '')}`")
                for item in safe_artifacts
            ]
            for item in safe_artifacts:
                if item.get("artifact_type") != "growth-opportunities":
                    continue
                content = item.get("content")
                opportunities = content.get("opportunities", []) if isinstance(content, dict) else []
                if not isinstance(opportunities, list):
                    continue
                for index, opportunity in enumerate(opportunities, 1):
                    if not isinstance(opportunity, dict):
                        continue
                    for field, label in (
                        ("supporting_evidence_ids", "supporting evidence IDs"),
                        ("contradicting_evidence_ids", "contradicting evidence IDs"),
                    ):
                        identifiers = opportunity.get(field)
                        if isinstance(identifiers, list) and identifiers:
                            details.append(ReportNode(
                                "list_item",
                                f"Growth opportunity {index} {label}: "
                                + ", ".join(str(value) for value in identifiers),
                            ))
            add_section("technical-details", "Technical Details" if locale == EN else "技術詳情" if locale == ZH_HANT else "技术详情", details)

    saved_judgments = {}
    flow_diagnostics = {}
    for artifact in safe_artifacts:
        if artifact.get('artifact_type') != 'stage-checkpoint':
            continue
        content = artifact.get('content')
        result = content.get('result') if isinstance(content, dict) else None
        validation = result.get('validation') if isinstance(result, dict) else None
        record = validation.get('record') if isinstance(validation, dict) else None
        if not isinstance(record, dict):
            continue
        for judgment in record.get('assertion_results', ()):
            if (isinstance(judgment, dict) and isinstance(judgment.get('assertion_id'), str)
                    and judgment.get('state') in {'supported', 'contradicted'}):
                saved_judgments[judgment['assertion_id']] = judgment['state']
        flow = record.get('source_flow', {})
        code = flow.get('diagnostic_code') if isinstance(flow, dict) else None
        if isinstance(code, str) and re.fullmatch(r'(?:MODEL|ASSERTION)_[A-Z0-9_]{1,80}', code):
            flow_diagnostics[str(result.get('stage_id') or '')] = code
    if (pending_verification_item_count and not intensity) or (include_technical and (pending_verification_item_count or saved_judgments or flow_diagnostics)):
        summary_title = (
            "Verification Summary" if locale == EN else
            "核驗摘要" if locale == ZH_HANT else
            "核验摘要"
        )
        summary_text = (
            f"{pending_verification_item_count} items pending verification across "
            f"{pending_verification_chapter_count} chapters."
            if locale == EN else
            f"{pending_verification_item_count} 項內容待核驗，涉及 {pending_verification_chapter_count} 個章節。"
            if locale == ZH_HANT else
            f"{pending_verification_item_count} 项内容待核验，涉及 {pending_verification_chapter_count} 个章节。"
        )
        summary_nodes = [ReportNode("paragraph", summary_text, role="notice", materiality="non_material")] if pending_verification_item_count else []
        if saved_judgments:
            supported = sum(state == 'supported' for state in saved_judgments.values())
            contradicted = sum(state == 'contradicted' for state in saved_judgments.values())
            judgment_text = (f"Saved source judgments: {supported} supported; {contradicted} contradicted. These are not a count of financial facts or completed research obligations."
                if locale == EN else f"已存來源判定：{supported} 項有支持，{contradicted} 項有衝突；不是財務事實或研究義務完成數。"
                if locale == ZH_HANT else f"已存来源判定：{supported} 项有支持，{contradicted} 项有冲突；不是财务事实或研究义务完成数。")
            summary_nodes.append(ReportNode('paragraph', judgment_text, role='notice', materiality='non_material'))
        if include_technical and flow_diagnostics:
            prefix = 'Verification preparation/transport reasons: ' if locale == EN else '核驗準備／傳輸原因：' if locale == ZH_HANT else '核验准备／传输原因：'
            summary_nodes.append(ReportNode('paragraph', prefix + ', '.join(sorted(set(flow_diagnostics.values()))),
                                           role='notice', materiality='non_material'))
        add_section(
            "verification-summary",
            summary_title,
            tuple(summary_nodes),
            is_substantive=False,
        )

    if intensity:
        review_labels = {
            "disabled": ("Independent AI review off", "獨立 AI 複核已關閉", "独立 AI 复核已关闭"),
            "pending": ("Independent AI review incomplete", "獨立 AI 複核尚未完成", "独立 AI 复核尚未完成"),
            "completed": ("Independent AI review completed", "獨立 AI 複核已完成", "独立 AI 复核已完成"),
            "unknown": ("Independent AI review result unknown", "獨立 AI 複核結果未知", "独立 AI 复核结果未知"),
        }
        loc = 0 if locale == EN else 1 if locale == ZH_HANT else 2
        findings = review or {}
        label = review_labels.get(findings.get("state"), review_labels["disabled"])[loc]
        if findings.get("state") == "pending" and findings.get("submission_state") == "not_submitted":
            label = ("Independent AI review not submitted", "尚未提交獨立 AI 複核", "尚未提交独立 AI 复核")[loc]
        report_kinds = {
            "brief": ("Research brief", "研究簡報", "研究简报"),
            "standard": ("Standard research", "標準研究", "标准研究"),
            "deep": ("Deep research", "深入研究", "深入研究"),
        }
        review_nodes = [ReportNode("paragraph", label, role="notice")]
        if findings.get("state") == "unknown":
            pending = findings.get("unresolved_claims", 0)
            impact = (f"{pending} judgments in the investment case and counterarguments still await review.",
                      f"投資邏輯與反方分析中有 {pending} 項判斷仍待複核。",
                      f"投资逻辑与反方分析中有 {pending} 项判断仍待复核。")[loc]
            review_nodes.append(ReportNode("paragraph", impact, role="notice"))
        elif findings.get("state") == "completed" and findings.get("unresolved_claims") == 0:
            review_nodes.append(ReportNode("paragraph", ("No judgments remain unresolved.",
                "沒有仍待複核的判斷。", "没有仍待复核的判断。")[loc], role="notice"))
        add_section("independent-review-status", report_kinds.get(intensity, report_kinds["standard"])[loc],
                    review_nodes, is_substantive=False)
        admission = ((final or {}).get("content") or {}).get("financial_admission")
        if isinstance(admission, dict):
            labels = {
                "revenue": ("revenue", "營業收入", "营业收入"),
                "earnings": ("net income", "淨利潤", "净利润"),
                "balance_sheet": ("balance-sheet facts", "資產負債表事實", "资产负债表事实"),
                "operating_cash_flow": ("operating cash flow", "經營現金流", "经营现金流"),
            }
            missing = ", ".join(labels[key][loc] for key in admission.get("missing", ()) if key in labels)
            if missing:
                add_section("financial-inputs-to-complete", ("Financial sources to complete", "待補財報原件", "待补财报原件")[loc],
                    [ReportNode("paragraph", (
                        f"Find the same-period consolidated statements for {missing}, then retry financial preparation.",
                        f"請補取同口徑的合併報表（{missing}），再重試財務資料準備。",
                        f"请补取同口径的合并报表（{missing}），再重试财务资料准备。")[loc], role="notice")],
                    is_substantive=False)
        corrections = []
        seen = set()
        for item in reversed(safe_artifacts):
            if item.get("artifact_type") != "stage-checkpoint":
                continue
            record = (((item.get("content") or {}).get("result") or {}).get("validation") or {}).get("record") or {}
            for correction in record.get("local_corrections", ()):
                body = correction.get("replacement")
                if body and body not in seen:
                    seen.add(body)
                    source_ids = tuple(correction.get("evidence_ids", ()))
                    citation = citation_note(source_ids)
                    corrections.append(ReportNode("list_item", f"{body} · {citation}" if citation else body,
                        source_ids=source_ids, role="source"))
        if findings.get("contradictions"):
            message = (
                ("Independent review identified conflicting findings. Affected claims were withdrawn.",
                 "獨立複核發現有衝突的判斷，受影響的主張已撤回。",
                 "独立复核发现有冲突的判断，受影响的主张已撤回。")[loc])
            add_section("review-corrections-impact", review_labels["completed"][loc],
                        [ReportNode("paragraph", message, role="notice")], is_substantive=False)
        if corrections:
            add_section("source-corrections", ("Source corrections", "來源更正", "来源更正")[loc],
                        corrections, is_substantive=False)
        priority = {"report-identity": -3, "research-status": -2, "company-financial-change": -1,
                    "executive_summary": 0, "thesis": 1,
                    "invalidation_conditions": 2, "leading_indicators": 3, "review-corrections-impact": 4}
        blocks.sort(key=lambda section: priority.get(section.section_id, 5))

    readiness = ReadinessView(
        state=str(readiness_value.get("state", "unknown")),
        complete=readiness_value.get("complete") is True,
        substantive_sections=tuple(str(item) for item in readiness_value.get("substantive_sections", []) if isinstance(item, str)) if isinstance(readiness_value.get("substantive_sections", []), (list, tuple)) else (),
        missing_sections=tuple(str(item) for item in readiness_value.get("missing_sections", []) if isinstance(item, str)) if isinstance(readiness_value.get("missing_sections", []), (list, tuple)) else (),
        missing_stages=tuple(str(item) for item in readiness_value.get("missing_stages", []) if isinstance(item, str)) if isinstance(readiness_value.get("missing_stages", []), (list, tuple)) else (),
        issues=tuple(str(item) for item in readiness_value.get("issues", []) if isinstance(item, str)) if isinstance(readiness_value.get("issues", []), (list, tuple)) else (),
        recovery_action=str(readiness_value.get("recovery_action", "")),
        coverage=copy.deepcopy(readiness_value.get("coverage")) if isinstance(readiness_value.get("coverage"), dict) else None,
        origin=str(readiness_value.get("origin") or ""),
    ) if isinstance(readiness_value, dict) else ReadinessView(
        state="action_required",
        issues=("research_report_artifact_missing",),
        recovery_action="resume_or_repair_missing_research_stages",
    )
    readiness = guard_report_completeness(readiness)
    continuity_state = str(continuity.get("state", "unknown")) if isinstance(continuity, dict) else "unknown"
    from .report_projection import resolve_report_identity

    identity = resolve_report_identity(list(safe_artifacts), explicit_name=company_name)["name"]
    return ReportDocument(
        schema_version="1",
        run_id=str(run_id),
        company_name=identity,
        language=locale,
        sections=blocks,
        claims=tuple(claims),
        sources=sources,
        readiness=readiness,
        delivery_diagnostics=tuple(diagnostics),
        run_digest=RunDigest(str(run_id), len(safe_artifacts), final is not None, continuity_state, str(run_status)),
        include_technical=include_technical,
        research_intensity=intensity,
        independent_review=review,
    )


def render_markdown(document: ReportDocument) -> str:
    """Lay out semantic section blocks as Markdown without revisiting artifacts."""
    return "\n\n".join(
        section.body.rstrip()
        for section in document.sections
        if section.is_visible and section.body.strip()
    ).rstrip() + "\n"


def _inline(text: str) -> str:
    escaped = escape(text, quote=True)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", escaped)
    escaped = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', escaped)
    return escaped


def _verification_marker_html(node: ReportNode, language: str) -> str:
    number = _verification_note_number(node)
    if not number:
        return ""
    label = (
        f"Verification note {number}" if language == EN else
        f"核驗註記 {number}" if language == ZH_HANT else
        f"核验注记 {number}"
    )
    target = escape(f"verification-note-{number}", quote=True)
    return (f'<a class="verification-marker" href="#{target}" '
            f'aria-label="{escape(label, quote=True)}"><sup>{escape(number)}</sup></a>')


def _render_blocks(nodes: tuple[ReportNode, ...], language: str = EN) -> str:
    html: list[str] = []
    items: list[str] = []
    index = 0
    while index < len(nodes):
        node = nodes[index]
        if node.kind == "confidence_heading":
            if items:
                html.append("<ul class=\"list\">" + "".join(f"<li>{item}</li>" for item in items) + "</ul>")
                items = []
            end = index + 1
            while end < len(nodes) and nodes[end].kind != "confidence_heading":
                end += 1
            contents = _render_blocks(nodes[index + 1:end], language)
            html.append(
                f'<div class="confidence-group confidence-{node.confidence_tier}">'
                f'<div class="confidence-heading">{_inline(node.text)}</div>{contents}</div>'
            )
            index = end
            continue
        if node.kind != "list_item" and items:
            html.append("<ul class=\"list\">" + "".join(f"<li>{item}</li>" for item in items) + "</ul>")
            items = []
        if node.kind == "heading":
            level = min(6, max(1, node.level))
            html.append(f"<h{level}>{_inline(node.text)}{_verification_marker_html(node, language)}</h{level}>")
        elif node.kind == "paragraph":
            marker = _verification_marker_html(node, language)
            html.append(f"<p>{_inline(node.text)}{marker}</p>")
        elif node.kind == "quote":
            marker = _verification_marker_html(node, language)
            html.append(f"<blockquote>{_inline(node.text)}{marker}</blockquote>")
        elif node.kind == "list_item":
            items.append(_inline(node.text) + _verification_marker_html(node, language))
        elif node.kind == "table":
            if node.rows:
                header, *body = node.rows
                head = "".join(f"<th>{_inline(cell)}</th>" for cell in header)
                rows = "".join(
                    "<tr>" + "".join(f"<td>{_inline(cell)}</td>" for cell in row) + "</tr>"
                    for row in body
                )
                table = (
                    '<table class="data-table"><thead><tr>' + head +
                    "</tr></thead><tbody>" + rows + "</tbody></table>"
                )
                html.append(table + _verification_marker_html(node, language))
        elif node.kind == "verification_note":
            number = _verification_note_number(node)
            if number:
                note_id = escape(f"verification-note-{number}", quote=True)
                summary = (
                    f"Verification note {number}" if language == EN else
                    f"核驗註記 {number}" if language == ZH_HANT else
                    f"核验注记 {number}"
                )
                source_label = "Sources" if language == EN else "來源" if language == ZH_HANT else "来源"
                source_values = ", ".join(f"<code>{escape(source_id)}</code>" for source_id in node.source_ids)
                sources = (f"<p><strong>{escape(source_label)}:</strong> {source_values}</p>"
                           if source_values else "")
                html.append(
                    f'<details class="verification-note" id="{note_id}">'
                    f'<summary>{escape(summary)}</summary><p>{_inline(node.text)}</p>{sources}</details>'
                )
        index += 1
    if items:
        html.append("<ul class=\"list\">" + "".join(f"<li>{item}</li>" for item in items) + "</ul>")
    return "".join(html)


def render_html(document: ReportDocument) -> str:
    """Lay out the same immutable section nodes as an escaped HTML report."""
    from .report_html import _document

    def section_html(section):
        body = _render_blocks(section.nodes, document.language)
        if section.section_id == "research-coverage-gaps":
            # One visible summary, full obligations still available on demand
            # and in the same canonical Markdown/diagnostic payload.
            count = sum(node.kind == "list_item" for node in section.nodes)
            body = f'<details><summary>{escape(section.title)} ({count})</summary>{body}</details>'
        return f'<section id="{escape(section.section_id, quote=True)}">{body}</section>'
    identity = next((section for section in document.sections if section.section_id == "report-identity"), None)
    visible = [section for section in document.sections if section.is_visible and section is not identity]
    if document.research_intensity:
        sections = "".join(section_html(section) for section in visible if section.section_id not in READING_DETAILS_SECTIONS)
        details = "".join(section_html(section) for section in visible if section.section_id in READING_DETAILS_SECTIONS)
        if details:
            label = ("Sources and corrections" if document.language == EN else
                     "來源與更正記錄" if document.language == ZH_HANT else "来源与更正记录")
            sections += f"<details><summary>{escape(label)}</summary>{details}</details>"
    else:
        sections = "".join(section_html(section) for section in visible)
    title = identity.title if identity is not None else document.company_name
    header = f'<header class="hero">{_render_blocks(identity.nodes, document.language)}</header>' if identity else ""
    return _document(title, header + f"<main>{sections}</main>", document.language)

