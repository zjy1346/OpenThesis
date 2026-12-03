"""Versioned research obligations, evaluated from frozen inputs only.

The contract owns completeness, not display or execution. A notice, eighteen
headings, or model-provided completion flags cannot satisfy an obligation.
Reading an assessment never downloads data, calls a model, or changes history.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
import math
import re
from typing import Any, Mapping, Sequence

from .research_section_validation import proven_content_nodes, is_structural_content_path
from .financials import read_metric_period


CONTRACT_VERSION = "openthesis.research-coverage.v6-content-blocks"
EVIDENCE_CONTRACT_VERSION = "openthesis.research-coverage.v7-obligation-findings"
READ_COMPATIBLE_VERSIONS = frozenset({CONTRACT_VERSION, EVIDENCE_CONTRACT_VERSION,
                                     "openthesis.research-coverage.v5-local-retention"})


@dataclass(frozen=True, slots=True)
class ResearchObligation:
    obligation_id: str
    paths: tuple[str, ...]
    source_kind: str = "analysis"


OBLIGATIONS = (
    ResearchObligation("company_business_model", ("business_model",)),
    ResearchObligation("historical_financial_performance", (), "financial_history"),
    ResearchObligation("earnings_quality", ("financial_quality",)),
    ResearchObligation("balance_sheet_strength", ("balance_sheet",)),
    ResearchObligation("competitive_advantages", ("competitive_position",)),
    ResearchObligation("management_capital_allocation", ("management_and_capital_allocation", "business_model.management_and_capital_allocation")),
    ResearchObligation("existing_growth_engines", ("existing_growth_engines", "business_model.existing_growth_engines")),
    ResearchObligation("potential_growth_opportunities", ("growth_opportunities",)),
    ResearchObligation("industry_value_allocation", ("industry_changes_and_value_allocation", "growth_opportunities.industry_changes_and_value_allocation")),
    ResearchObligation("growth_counterarguments", ("counterarguments",)),
    ResearchObligation("operating_scenarios", ("scenarios",), "scenarios"),
    ResearchObligation("current_price_expectations", ("implied_expectations",), "valuation"),
    ResearchObligation("valuation_sensitivity", ("valuation_and_sensitivity", "implied_expectations.valuation_and_sensitivity"), "sensitivity"),
    ResearchObligation("investment_thesis", ("thesis",)),
    ResearchObligation("thesis_invalidation", ("invalidation_conditions",)),
    ResearchObligation("leading_indicators", ("leading_indicators",)),
    ResearchObligation("unresolved_questions", ("unresolved_questions",)),
    ResearchObligation("evidence_methodology", ("evidence_and_methodology",), "methodology"),
)
BRIEF_OBLIGATIONS = frozenset({
    "company_business_model", "historical_financial_performance", "growth_counterarguments",
    "investment_thesis", "thesis_invalidation", "unresolved_questions",
})


# Producers consume this SAME obligation catalogue as final completeness.
# Required sources describe the question, never a blanket stage success gate.
_PRODUCERS = {
    "company_business_model": ("business-analyst", "sourced_disclosures"),
    "historical_financial_performance": ("financial-analyst", "comparable_financial_periods"),
    "earnings_quality": ("financial-analyst", "quantitative_facts"),
    "balance_sheet_strength": ("financial-analyst", "quantitative_facts"),
    "competitive_advantages": ("business-analyst", "sourced_disclosures"),
    "management_capital_allocation": ("business-analyst", "sourced_disclosures"),
    "existing_growth_engines": ("business-analyst", "sourced_disclosures"),
    "potential_growth_opportunities": ("growth-opportunity-analyst", "sourced_disclosures"),
    "industry_value_allocation": ("growth-opportunity-analyst", "sourced_disclosures"),
    "growth_counterarguments": ("skeptical-analyst", "sourced_disclosures"),
    "operating_scenarios": ("forecast-analyst", "verified_premises"),
    "current_price_expectations": ("valuation-engine", "verified_price_and_cash_flow"),
    "valuation_sensitivity": ("valuation-engine", "verified_price_and_cash_flow"),
    "investment_thesis": ("research-synthesizer", "verified_premises"),
    "thesis_invalidation": ("research-synthesizer", "verified_premises"),
    "leading_indicators": ("research-synthesizer", "verified_premises"),
    "unresolved_questions": ("research-synthesizer", "research_gaps"),
    "evidence_methodology": ("research-synthesizer", "actual_research_methods"),
}


def obligation_production_plan(role: str = "") -> list[dict[str, Any]]:
    """No I/O; an extensible question-to-producer plan from canonical IDs."""
    if set(_PRODUCERS) != {item.obligation_id for item in OBLIGATIONS}:
        raise ValueError("RESEARCH_OBLIGATION_PRODUCER_MAPPING_INVALID")
    return [{"obligation_id": item.obligation_id, "report_paths": list(item.paths),
             "producer": _PRODUCERS[item.obligation_id][0],
             "necessary_input": _PRODUCERS[item.obligation_id][1],
             "optional_inputs": ["verified_previous_analysis"],
             "gap_action": "revalidate_sources" if item.source_kind in {"valuation", "sensitivity", "financial_history"}
                           else "expand_official_disclosure_retrieval",
             "instructions": "Answer this question from supplied sources; preserve independently supported parts. Missing inputs are a local gap, not non-applicability."}
            for item in OBLIGATIONS if not role or _PRODUCERS[item.obligation_id][0] == role]


def has_analysis(value: Any, *, claim=False) -> bool:
    from .research_content_semantics import has_analysis as content_has_analysis
    return content_has_analysis(value, claim=claim)


@dataclass(frozen=True, slots=True)
class ObligationCoverage:
    obligation_id: str
    state: str
    source_path: str = ""
    evidence_ids: tuple[str, ...] = ()
    issues: tuple[str, ...] = ()
    applicability_rule: str = ""
    findings: tuple[dict, ...] = ()


@dataclass(frozen=True, slots=True)
class ResearchCoverage:
    contract_version: str
    complete: bool
    obligations: tuple[ObligationCoverage, ...]

    @property
    def gaps(self) -> tuple[str, ...]:
        return tuple(item.obligation_id for item in self.obligations
                     if item.state not in {"fulfilled", "not_applicable", "method_restricted"})

    def to_dict(self) -> dict:
        value = asdict(self)
        if self.contract_version != EVIDENCE_CONTRACT_VERSION:
            for row in value["obligations"]:
                row.pop("findings")
        return {**value, "gaps": self.gaps, "counts": {
            "answered": sum(item.state == "fulfilled" for item in self.obligations),
            "restricted": sum(item.state in {"method_restricted", "not_applicable"} for item in self.obligations),
            "open": len(self.gaps),
        }}


def _path_value(report: Mapping[str, Any], path: str) -> Any:
    value: Any = report
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _references(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"evidence_ids", "source_ids", "source_evidence_ids", "supporting_evidence_ids", "contradicting_evidence_ids"}:
                if isinstance(child, (list, tuple)):
                    found.update(item for item in child if isinstance(item, str) and item)
            elif not str(key).startswith("_"):
                found.update(_references(child))
    elif isinstance(value, (list, tuple)):
        for child in value:
            found.update(_references(child))
    return found


def _unproven_analysis(value: Any, path: str, proven_paths: set[str]) -> bool:
    from .research_content_semantics import content_blocks, analysis_text
    return any(block.role == "analysis" and analysis_text(block.body)
        and not any(block.path == proof or block.path.startswith(proof + ".")
            or block.path.startswith(proof + "[") for proof in proven_paths)
        for block in content_blocks(value, path=path, include_claims=False))


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _metric_matches_fact(metric: dict, concept: str, money: dict, record: dict) -> bool:
    """A registered ID alone is not proof of the displayed financial value."""
    try:
        identity = read_metric_period(metric)
    except ValueError:
        return False
    if (record.get("kind") != "financial_fact" or record.get("concept") != concept
            or not _finite(record.get("value"))
            or record.get("fiscal_year") != identity.year):
        return False
    try:
        if Decimal(str(record["value"])) != Decimal(str(metric[concept])):
            return False
    except (ValueError, InvalidOperation, KeyError):
        return False
    currency = str(record.get("currency") or record.get("unit") or "").upper()
    if not currency or currency != str(money.get("currency") or "").upper():
        return False
    if money.get("unit_provenance") in (None, "", "unknown"):
        return False
    for metadata_key, source_keys in (
        ("period", ("fiscal_period",)), ("period_end", ("end_date",)),
        ("period_start", ("start_date",)), ("generation_id", ("generation_id",)),
        ("scope", ("consolidated_scope", "scope")),
    ):
        expected = next((record.get(key) for key in source_keys if record.get(key)), None)
        if expected is not None and str(money.get(metadata_key) or "") != str(expected):
            return False
    return True


def _verified_nonpositive_base(valuation, evidence_records) -> tuple[str, ...]:
    intrinsic = valuation.get("intrinsic_analysis") if isinstance(valuation, Mapping) else None
    if (not isinstance(intrinsic, Mapping) or intrinsic.get("reason") != "non_positive_annual_cash_flow"
            or not _finite(intrinsic.get("base_free_cash_flow")) or intrinsic["base_free_cash_flow"] > 0):
        return ()
    source_ids = intrinsic.get("evidence_ids")
    if not isinstance(source_ids, list) or len(source_ids) != 2:
        return ()
    records = [evidence_records.get(source_id, {}) for source_id in source_ids if isinstance(source_id, str)]
    if len(records) != 2 or any(record.get("fiscal_period") != "FY"
            or record.get("end_date") != intrinsic.get("period_end") for record in records):
        return ()
    inputs = {record.get("concept"): source_id for record, source_id in zip(records, source_ids)}
    if set(inputs) != {"operating_cash_flow", "capital_expenditure"}:
        return ()
    from .research_calculations import prove_calculation
    proof = prove_calculation({"kind": "calculation", "concept": "free_cash_flow",
        "formula": "free_cash_flow", "inputs": inputs, "evidence_ids": source_ids,
        "unit": intrinsic.get("currency"), "value": intrinsic["base_free_cash_flow"]}, records)
    return tuple(source_ids) if proof.record else ()


class ResearchCoverageContract:
    version = CONTRACT_VERSION
    obligations = OBLIGATIONS

    def assess(self, report: Any, verification: Any, *, evidence_records: Mapping[str, dict],
               metrics: Sequence[dict] = (), valuation: Mapping[str, Any] | None = None,
               company: Mapping[str, Any] | None = None,
               financial_period_coverage: Mapping[str, Any] | None = None,
               intensity: str = "standard", allow_method_restrictions: bool = False,
               explain_partials: bool = False) -> ResearchCoverage:
        value = report if isinstance(report, dict) else {}
        proof = verification if isinstance(verification, dict) else {}
        # Global counters describe the attempt, not each section's trust.
        # Consume only independently produced, body-bound local proofs.
        nodes = tuple(node for node in proven_content_nodes(value, proof.get("section_validation"))
                      if not is_structural_content_path(node["source_path"]))
        known = set(evidence_records)
        financial = {key for key, record in evidence_records.items()
                     if isinstance(record, dict) and record.get("kind") == "financial_fact"}
        fact_lookup = {str(record.get("fact_id")): key for key, record in evidence_records.items()
                       if key in financial and record.get("fact_id")}
        restriction = _verified_nonpositive_base(valuation, evidence_records) if allow_method_restrictions else ()
        rows = []
        for requirement in self.obligations:
            if intensity == "brief" and requirement.obligation_id not in BRIEF_OBLIGATIONS:
                continue
            if (restriction and requirement.source_kind in {"valuation", "sensitivity"}
                    and valuation.get("status") not in {"ok", "extreme_assumption"}
                    and (requirement.source_kind == "sensitivity"
                         or valuation.get("status") == "insufficient_data")):
                rows.append(ObligationCoverage(requirement.obligation_id, "method_restricted",
                            requirement.paths[0], restriction, (), "non_positive_annual_cash_flow"))
                continue
            if requirement.source_kind == "financial_history":
                sources = set()
                annual_revenues = set()
                invalid_bindings = False
                for metric in metrics:
                    metadata = metric.get("money_metadata", {}) if isinstance(metric, dict) else {}
                    if not isinstance(metadata, dict):
                        continue
                    for concept, money in metadata.items():
                        if not _finite(metric.get(concept)) or not isinstance(money, dict):
                            continue
                        fact_id = str(money.get("fact_id") or "")
                        reference = fact_lookup.get(fact_id, fact_id if fact_id in financial else "fact:" + fact_id)
                        # Formula outputs use input IDs rather than a direct fact ID.
                        # Their independent formula contract owns that validation.
                        if not fact_id:
                            continue
                        if reference in financial and _metric_matches_fact(metric, concept, money, evidence_records[reference]):
                            sources.add(reference)
                            identity = read_metric_period(metric)
                            if concept == "revenue" and identity.period == "FY":
                                annual_revenues.add((identity.year, identity.period_end))
                        else:
                            invalid_bindings = True
                required_periods = set()
                plan_invalid = False
                plan = (financial_period_coverage or {}).get("required_annual_periods", ())
                if not isinstance(plan, (list, tuple)):
                    plan_invalid = True
                    plan = ()
                for period in plan:
                    try:
                        identity = read_metric_period(period)
                        if identity.period != "FY" or not identity.period_end:
                            raise ValueError("annual_plan_identity_invalid")
                        required_periods.add((identity.year, identity.period_end))
                    except (ValueError, TypeError, AttributeError):
                        plan_invalid = True
                missing_periods = required_periods - annual_revenues
                history_present = len(annual_revenues) >= 2 and not missing_periods and not plan_invalid
                history_issues = (("financial_metric_source_mismatch",) if invalid_bindings else
                    ("financial_period_plan_invalid",) if plan_invalid else
                    tuple(f"verified_annual_period_missing:{year}:{end}" for year, end in sorted(missing_periods))
                    if missing_periods else () if history_present else ("verified_financial_history_missing",))
                rows.append(ObligationCoverage(requirement.obligation_id,
                            "verification_failed" if invalid_bindings or plan_invalid else "fulfilled" if history_present else "missing_source_data",
                            "context.metrics", tuple(sorted(sources)),
                            history_issues))
                continue

            path, analysis = "", None
            for alternate in requirement.paths:
                candidate = _path_value(value, alternate)
                if has_analysis(candidate):
                    path, analysis = alternate, candidate
                    break
            references = _references(analysis)
            accepted_paths = requirement.paths if explain_partials else (path,)
            local_nodes = [node for node in nodes if any(node["path"] == item
                           or node["path"].startswith(item + ".")
                           or node["path"].startswith(item + "[") for item in accepted_paths)]
            proven_refs = {ref for node in local_nodes for ref in node.get("evidence_ids", ())}
            sources, unknown = (references | proven_refs) & known, (references | proven_refs) - known
            issues = []
            if local_nodes and all(node.get("role") == "source_quote" for node in local_nodes):
                issues.append("source_quotation_without_analysis")
            if analysis is None:
                issues.append("substantive_analysis_missing")
            nonfactual_roles = ({"question"} if requirement.obligation_id == "unresolved_questions" else
                {"methodology"} if requirement.obligation_id == "evidence_methodology" else set())
            nonfactual_obligation = (nonfactual_roles and local_nodes
                and all(node.get("role") in nonfactual_roles for node in local_nodes))
            if not sources and not nonfactual_obligation:
                issues.append("source_links_missing")
            if unknown:
                issues.append("source_links_unregistered")
            unproven = (analysis is not None and _unproven_analysis(
                analysis, path, {node["path"] for node in local_nodes}))
            pending_validation = any(node.get("validation_state") == "partial" for node in local_nodes)
            if pending_validation:
                issues.append("generated_content_pending_verification")
            if analysis is not None and (not local_nodes or unproven):
                issues.append("local_content_proof_missing")

            if requirement.source_kind == "scenarios":
                cases = self._scenario_cases(analysis)
                if cases != {"bear", "base", "bull"}:
                    issues.append("bear_base_bull_analysis_missing")
            if requirement.source_kind in {"valuation", "sensitivity"}:
                is_beta = isinstance(company, dict) and company.get("industry_support") == "financial_beta"
                explicit_limit = (is_beta and isinstance(analysis, dict)
                                  and analysis.get("applicability") == "not_applicable"
                                  and analysis.get("method") == "ordinary_fcf_valuation"
                                  and has_analysis(analysis.get("reason")))
                if explicit_limit:
                    # The host's business applicability rule plus a proven
                    # reason can establish a limitation. It need not pretend
                    # to be an investment analysis in order to be inapplicable.
                    issues = [issue for issue in issues if issue != "source_quotation_without_analysis"]
                if explicit_limit and not issues:
                    rows.append(ObligationCoverage(requirement.obligation_id, "not_applicable", path,
                                tuple(sorted(sources)), (), "financial_beta_ordinary_fcf_valuation"))
                    continue
                from .valuation_claims import intrinsic_sensitivity_is_usable
                independent_sensitivity = (requirement.source_kind == "sensitivity" and isinstance(valuation, dict)
                    and intrinsic_sensitivity_is_usable(valuation.get("intrinsic_analysis")))
                if not independent_sensitivity and (not isinstance(valuation, dict) or valuation.get("status") not in {"ok", "extreme_assumption"}):
                    intrinsic = valuation.get("intrinsic_analysis") if isinstance(valuation, dict) else None
                    issues.append("verified_intrinsic_sensitivity_unavailable:" + str(intrinsic.get("reason", "inputs_missing"))
                        if requirement.source_kind == "sensitivity" and isinstance(intrinsic, dict) else "verified_valuation_unavailable")
                elif requirement.source_kind == "sensitivity":
                    sensitivity = valuation["intrinsic_analysis"]["sensitivity"] if independent_sensitivity else valuation.get("sensitivity")
                    if (not isinstance(sensitivity, (list, tuple)) or not sensitivity
                            or any(not isinstance(item, dict) or not _finite(item.get("equity_value"))
                                   or not _finite(item.get("fcf_growth")) for item in sensitivity)):
                        issues.append("verified_sensitivity_unavailable")
            state = ("fulfilled" if not issues else "missing_analysis" if analysis is None
                     else "missing_source_data" if any(issue.startswith("verified_") for issue in issues)
                     else "generated_unverified" if pending_validation
                     else "verification_failed" if unknown or not local_nodes or unproven
                     else "missing_evidence" if not sources else "missing_source_data")
            findings = ()
            if explain_partials:
                findings = tuple({"node_id": node.get("node_id"), "path": node["path"], "body": node["body"],
                    "evidence_ids": tuple(ref for ref in node.get("evidence_ids", ()) if ref in known)}
                    for node in local_nodes if node.get("validation_state") == "verified"
                    and node.get("role") in {"analysis", "verified_analysis"} and node.get("evidence_ids")
                    and all(ref in known for ref in node["evidence_ids"]))
                if issues and findings:
                    state = "partially_answered"
                elif state == "missing_analysis" and local_nodes:
                    state = "generated_unverified"
            rows.append(ObligationCoverage(requirement.obligation_id, state, path,
                                          tuple(sorted(sources)), tuple(issues), findings=findings))
        return ResearchCoverage(EVIDENCE_CONTRACT_VERSION if explain_partials else self.version,
                                all(row.state in {"fulfilled", "not_applicable", "method_restricted"} for row in rows), tuple(rows))

    @staticmethod
    def _scenario_cases(value: Any) -> set[str]:
        aliases = {"bear": "bear", "base": "base", "bull": "bull", "悲观": "bear", "悲觀": "bear",
                   "基准": "base", "基準": "base", "乐观": "bull", "樂觀": "bull"}
        cases = set()
        if isinstance(value, dict):
            for key, child in value.items():
                canonical = aliases.get(str(key).casefold())
                if canonical and has_analysis(child):
                    cases.add(canonical)
            value = value.get("scenarios", ())
        if isinstance(value, (list, tuple)):
            for item in value:
                if not isinstance(item, dict) or not has_analysis(item):
                    continue
                canonical = aliases.get(str(item.get("name") or item.get("scenario") or "").casefold())
                if canonical:
                    cases.add(canonical)
        return cases


def prompt_contract(*, compact: bool = False) -> dict:
    """Explicit obligations, not permission to generate filler or fake citations."""
    contract = {
        "schema": CONTRACT_VERSION,
        "production_plan": obligation_production_plan(),
        "obligations": [{"id": item.obligation_id, "report_paths": item.paths} for item in OBLIGATIONS],
        "instructions": (
            "Address all applicable obligations with substantive analysis. Preserve every supplied risk, "
            "counterargument and source link. Give each analysis section evidence_ids from supplied material; "
            "never invent IDs. Include management_and_capital_allocation, existing_growth_engines, "
            "industry_changes_and_value_allocation, valuation_and_sensitivity, and evidence_and_methodology. "
            "Give separate bear/base/bull assumptions and their evidence. Copy valuation and sensitivity only "
            "from verified deterministic inputs. Missing source data is a gap, not non-applicability. "
            "For financial_beta only, an ordinary FCF valuation limitation may use applicability=not_applicable, "
            "method=ordinary_fcf_valuation and an evidence-backed reason. Never fill missing obligations with placeholders."
        ),
    }
    if compact:
        # Same obligations with no repeated internal IDs/field names. The
        # complete machine-readable mapping remains the validator's contract.
        contract.pop("obligations")
        # Routing belongs to the host. The same assigned producer plan already
        # travels in assigned_research_obligations; repeating all 18 plans here
        # can make even the minimum merge envelope exceed a small context.
        # Required questions/paths and source/quality instructions remain whole.
        contract.pop("production_plan")
        contract["required_report_sections"] = [item.paths[0] for item in OBLIGATIONS if item.paths]
        contract["historical_financial_performance"] = "verified context.metrics"
        contract["alternate_paths"] = {item.paths[0]: item.paths[1:]
                                       for item in OBLIGATIONS if len(item.paths) > 1}
    return contract
