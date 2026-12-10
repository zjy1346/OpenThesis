"""Shared, evidence-aware readiness contract for generated research reports."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable

from .i18n import EN, ZH_HANT, normalize_language
from .research_coverage import CONTRACT_VERSION, READ_COMPATIBLE_VERSIONS, ResearchCoverage, ResearchCoverageContract, has_analysis


REQUIRED_REPORT_SECTIONS = (
    "executive_summary",
    "claims",
    "business_model",
    "financial_quality",
    "balance_sheet",
    "competitive_position",
    "growth_opportunities",
    "counterarguments",
    "scenarios",
    # This section must contain either a deterministic reverse-DCF result or
    # an explicit statement that the data/method is not applicable.  Omitting
    # valuation silently would violate the report's minimum investment logic.
    "implied_expectations",
    "thesis",
    "invalidation_conditions",
    "leading_indicators",
    "unresolved_questions",
)
BRIEF_REPORT_SECTIONS = (
    "executive_summary", "claims", "business_model", "counterarguments",
    "thesis", "invalidation_conditions", "unresolved_questions",
)
REQUIRED_RESEARCH_ARTIFACTS = (
    "deterministic-financial-summary",
    "verified-research-dossier",
    "growth-opportunities",
    "counter-analysis",
    "forecast-scenarios",
)

_RECOVERY_STAGE_ORDER = (
    "deterministic-financial-summary", "financial-analyst", "accounting-risk-analyst",
    "business-analyst", "source-risk-analysis", "source-industry-analysis",
    "verified-research-dossier", "growth-opportunities", "counter-analysis", "forecast-scenarios",
)


def order_research_blockers(stages):
    present = {str(stage) for stage in stages if stage}
    return tuple(stage for stage in _RECOVERY_STAGE_ORDER if stage in present) + tuple(sorted(
        present.difference(_RECOVERY_STAGE_ORDER)))



def section_has_substance(section: str, value: Any) -> bool:
    """Whether a section carries user-readable meaning instead of a shell.

    Claims have a stricter contract: metadata, numeric values, and IDs cannot
    make the section substantive without at least one actual string body.
    """

    return has_analysis(value, claim=section == "claims")


@dataclass(frozen=True, slots=True)
class ReportReadiness:
    state: str
    complete: bool
    substantive_sections: tuple[str, ...]
    missing_sections: tuple[str, ...]
    missing_stages: tuple[str, ...]
    issues: tuple[str, ...]
    recovery_action: str
    coverage: ResearchCoverage | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        if self.coverage is None:
            result.pop("coverage")
        else:
            result["coverage"] = self.coverage.to_dict()
        return result


def assess_report_readiness(
    report: Any,
    verification: Any,
    *,
    missing_stages: Iterable[str] = (),
    financial_evidence_count: int | None = None,
    allow_complete: bool = True,
    failed: bool = False,
    coverage: ResearchCoverage | None = None,
    intensity: str = "standard",
) -> ReportReadiness:
    """Assess report substance, verification, and prerequisite-stage coverage.

    This is deliberately a semantic completeness check, not a count threshold:
    each named required section must contain human-readable analysis, and the
    report must have at least one verifiable claim and no unresolved fact error.
    """

    value = report if isinstance(report, dict) else {}
    verification_value = verification if isinstance(verification, dict) else {}
    required = BRIEF_REPORT_SECTIONS if intensity == "brief" else REQUIRED_REPORT_SECTIONS
    restricted_sections = {item.source_path for item in coverage.obligations
                           if item.state == "method_restricted"} if coverage else set()
    substantive = tuple(
        key for key in required
        if section_has_substance(key, value.get(key))
    )
    missing_sections = tuple(
        key for key in required if key not in substantive and key not in restricted_sections
    )
    missing_stage_values = order_research_blockers(missing_stages)
    issues: list[str] = []
    if missing_sections:
        issues.append("missing_substantive_sections:" + ",".join(missing_sections))
    if missing_stage_values:
        issues.append("missing_research_stages:" + ",".join(missing_stage_values))
    if int(verification_value.get("verified_claim_count", 0) or 0) <= 0:
        issues.append("no_verifiable_claims")
    if int(verification_value.get("unsupported_fact_count", 0) or 0) > 0:
        issues.append("unsupported_quantitative_facts")
    if not bool(verification_value.get("passed")):
        issues.append("verification_not_passed")
    if financial_evidence_count is not None and financial_evidence_count <= 0:
        issues.append("no_verified_financial_source_evidence")
    if coverage is not None and not coverage.complete:
        issues.append("research_obligations_incomplete:" + ",".join(coverage.gaps))

    if failed:
        state = "failed"
        recovery = "review_run_diagnostics"
    elif not substantive:
        state = "action_required"
        recovery = "resume_or_repair_missing_research_stages"
    elif not issues and allow_complete:
        state = "complete"
        recovery = ""
    else:
        state = "substantive_partial"
        recovery = ("resume_or_repair_missing_research_stages" if missing_stage_values
                    else "complete_missing_or_unverified_sections")
    return ReportReadiness(
        state=state,
        complete=state == "complete",
        substantive_sections=substantive,
        missing_sections=missing_sections,
        missing_stages=missing_stage_values,
        issues=tuple(issues),
        recovery_action=recovery,
        coverage=coverage,
    )


def missing_research_stages(artifacts: Iterable[Any], *, accept_local_proofs: bool = False) -> tuple[str, ...]:
    """Artifact presence is not proof that its prerequisite analyses finished."""

    available: set[str] = set()
    stage_states = {}
    known_stages = {"financial-analyst", "accounting-risk-analyst", "business-analyst",
        "source-risk-analysis", "source-industry-analysis", "growth-opportunities",
        "counter-analysis", "forecast-scenarios"}
    for index, artifact in enumerate(artifacts):
        if isinstance(artifact, dict):
            artifact_type = str(artifact.get("artifact_type", ""))
            content = artifact.get("content")
        else:
            artifact_type = str(getattr(artifact, "artifact_type", ""))
            content = getattr(artifact, "content", None)
        if artifact_type in REQUIRED_RESEARCH_ARTIFACTS and isinstance(content, dict) and content:
            available.add(artifact_type)
        if (artifact_type == "stage-checkpoint" and isinstance(content, dict)
                and content.get("schema") == "openthesis.stage-checkpoint.v1"):
            result = content.get("result")
            if isinstance(result, dict) and result.get("stage_id") in known_stages:
                validation = result.get("validation")
                if isinstance(validation, dict):
                    stage = result["stage_id"]
                    generation = content.get("generation")
                    order = (generation if type(generation) is int and generation >= 0 else 0, index)
                    if stage not in stage_states or order > stage_states[stage][0]:
                        trusted = validation.get("trusted_output")
                        stage_states[stage] = (order, (validation.get("passed") is True
                            and validation.get("state") in {"completed_verified", "reused_verified"})
                            or (accept_local_proofs and validation.get("state") == "completed_partial"
                                and isinstance(trusted, dict) and bool(trusted)))
    missing = [item for item in REQUIRED_RESEARCH_ARTIFACTS if item not in available]
    missing.extend(stage for stage, (_, finished) in stage_states.items() if not finished)
    return order_research_blockers(missing)


def financial_source_evidence_count(artifacts: Iterable[Any]) -> int:
    """Count distinct accepted-fact evidence entries in the financial artifact."""

    for artifact in artifacts:
        if isinstance(artifact, dict):
            artifact_type = str(artifact.get("artifact_type", ""))
            content = artifact.get("content")
        else:
            artifact_type = str(getattr(artifact, "artifact_type", ""))
            content = getattr(artifact, "content", None)
        if artifact_type != "deterministic-financial-summary" or not isinstance(content, dict):
            continue
        evidence = content.get("evidence")
        if not isinstance(evidence, list):
            return 0
        return len({
            str(item.get("evidence_id") or item.get("fact_id"))
            for item in evidence
            if isinstance(item, dict)
            and item.get("kind") == "financial_fact"
            and (item.get("evidence_id") or item.get("fact_id"))
        })
    return 0


def report_readiness_notice(readiness: Any, language: str) -> tuple[str, str] | None:
    """Localized, non-technical status copy shared by report renderers."""

    if not isinstance(readiness, dict):
        return None
    state = str(readiness.get("state", ""))
    if state == "complete":
        return None
    locale = normalize_language(language)
    if state == "failed":
        simplified = ("研究未能完成", "本次研究遇到无法自动恢复的问题。已保留可用阶段结果，请根据研究状态和恢复提示处理。")
        traditional = ("研究未能完成", "本次研究遇到無法自動恢復的問題。已保留可用階段結果，請依據研究狀態和恢復提示處理。")
        english = ("Research could not be completed", "This run encountered an issue that could not be recovered automatically. Available stage results were preserved; review the recovery guidance before continuing.")
    elif state == "action_required":
        simplified = ("研究尚未形成可用报告", "目前没有足够的实质研究内容可作为报告。请继续研究或根据恢复提示修复未完成阶段。")
        traditional = ("研究尚未形成可用報告", "目前沒有足夠的實質研究內容可作為報告。請繼續研究或依據恢復提示修復未完成階段。")
        english = ("No usable report is available yet", "There is not enough substantive research to present a report. Continue the research or repair the incomplete stages using the recovery guidance.")
    else:
        simplified = ("阶段性研究，尚未达到完整报告条件", "已保留有实质内容的研究结果；部分必要章节、来源或验证仍未完成。请查看章节提示并继续补充或验证。")
        traditional = ("階段性研究，尚未達到完整報告條件", "已保留具實質內容的研究結果；部分必要章節、來源或驗證仍未完成。請查看章節提示並繼續補充或驗證。")
        english = ("Substantive partial research", "Substantive results have been preserved, but some required sections, sources, or verification remain incomplete. Review the section notices and continue the missing work.")
    return english if locale == EN else traditional if locale == ZH_HANT else simplified


def no_final_report_notice(
    language: str, *, has_stage_materials: bool = True
) -> tuple[str, str]:
    """Explain that saved stage outputs are not yet a synthesized report."""
    locale = normalize_language(language)
    if has_stage_materials:
        simplified = (
            "尚未生成最终综合报告",
            "本次运行尚未生成最终综合报告。已保存的财务或研究阶段材料仍可查看；请完成或继续未完成阶段后再导出完整报告。",
        )
        traditional = (
            "尚未產生最終綜合報告",
            "本次執行尚未產生最終綜合報告。已儲存的財務或研究階段材料仍可查看；請完成或繼續未完成階段後再匯出完整報告。",
        )
        english = (
            "Final synthesis has not been generated",
            "This run has no final synthesized report yet. Saved financial or research-stage material remains available; finish or resume the incomplete stages before exporting a complete report.",
        )
    else:
        simplified = (
            "研究尚未形成可用报告",
            "本次运行没有保存可用的研究材料，因此不能导出完整报告。请根据运行诊断修复失败环节后重新继续研究。",
        )
        traditional = (
            "研究尚未形成可用報告",
            "本次執行沒有儲存可用的研究材料，因此無法匯出完整報告。請依據執行診斷修復失敗環節後重新繼續研究。",
        )
        english = (
            "No usable research report is available",
            "This run preserved no usable research material, so a complete report cannot be exported. Review the run diagnostics, recover the failed stage, and then continue the research.",
        )
    return english if locale == EN else traditional if locale == ZH_HANT else simplified


def readiness_for_report_artifact(
    artifact: Any,
    artifacts: Iterable[Any],
    *,
    failed: bool = False,
    run_status: str = "",
    trusted_nodes=None,
) -> dict[str, Any] | None:
    """Use the persisted shared result, or conservatively assess legacy data."""
    if not isinstance(artifact, dict):
        return None
    content = artifact.get("content")
    if not isinstance(content, dict):
        content = {}
    artifacts = tuple(artifacts)
    readiness = content.get("readiness")
    origin = "recorded_revision" if isinstance(readiness, dict) else "reconstructed_legacy"
    from .research_execution.research_options import DELIVERY_GRAPHS, EVIDENCE_GRAPHS
    recorded_delivery = (content.get("official_graph") in DELIVERY_GRAPHS
        and isinstance(readiness, dict) and isinstance(readiness.get("coverage"), dict)
        and readiness["coverage"].get("contract_version") in READ_COMPATIBLE_VERSIONS
        and not any((item.get("artifact_type") if isinstance(item, dict) else getattr(item, "artifact_type", ""))
                    == "trusted-content-invalidation" for item in artifacts))
    if isinstance(readiness, dict):
        readiness = dict(readiness)
    else:
        verification = content.get("verification")
        if not isinstance(verification, dict):
            verification = {}
        readiness = verification.get("report_readiness")
    current_contract = content.get("research_coverage_contract")
    if current_contract is not None and not isinstance(readiness, dict):
        # A current artifact remains current even if optional cached metadata
        # was lost. Never downgrade its obligations to the legacy contract.
        readiness = {}
    if isinstance(readiness, dict):
        readiness = dict(readiness)
        coverage_value = readiness.get("coverage")
        has_recorded_coverage = "coverage" in readiness
        if not recorded_delivery and ("coverage" in readiness or current_contract is not None):
            # Current reports are re-evaluated from the immutable local snapshot.
            # Persisted `complete` and model-written obligation flags are not proof.
            sources = {}
            metrics = ()
            valuation = None
            company = None
            financial_period_coverage = None
            for item in artifacts:
                item_type = item.get("artifact_type") if isinstance(item, dict) else getattr(item, "artifact_type", "")
                payload = item.get("content") if isinstance(item, dict) else getattr(item, "content", None)
                if not isinstance(payload, dict):
                    continue
                if item_type == "deterministic-financial-summary":
                    metrics = payload.get("metrics") if isinstance(payload.get("metrics"), (list, tuple)) else ()
                    company = payload.get("company")
                    financial_period_coverage = (payload.get("financial_quality") or {}).get("period_coverage")
                    evidence = payload.get("evidence")
                    sources = {str(record["evidence_id"]): record for record in evidence
                               if isinstance(record, dict) and record.get("evidence_id")} if isinstance(evidence, list) else {}
                elif item_type == "deterministic-valuation":
                    valuation = payload
            from .report_content import coverage_content_view
            coverage_report, verification = coverage_content_view(artifact, artifacts, trusted_nodes=trusted_nodes)
            intensity = content.get("research_intensity", "standard")
            coverage = ResearchCoverageContract().assess(
                coverage_report, verification,
                evidence_records=sources, metrics=metrics, valuation=valuation, company=company,
                financial_period_coverage=financial_period_coverage,
                intensity=intensity,
                allow_method_restrictions=content.get("official_graph") in DELIVERY_GRAPHS,
                explain_partials=content.get("official_graph") in EVIDENCE_GRAPHS,
            )
            mode = str(content.get("mode", ""))
            readiness = assess_report_readiness(
                coverage_report, verification,
                missing_stages=() if mode == "ot-workflow" or intensity == "brief" else missing_research_stages(
                    artifacts, accept_local_proofs="research_intensity" in content),
                financial_evidence_count=financial_source_evidence_count(artifacts),
                allow_complete=mode in {"synthesized", "ot-workflow"}, coverage=coverage, intensity=intensity,
            ).to_dict()
            recorded_version = coverage_value.get("contract_version") if isinstance(coverage_value, dict) else None
            # The v5 read adapter re-assesses saved content and original local
            # proofs with today's contract above. It never trusts old counters.
            if (has_recorded_coverage and recorded_version not in READ_COMPATIBLE_VERSIONS
                    or current_contract is not None and current_contract not in READ_COMPATIBLE_VERSIONS):
                readiness["complete"] = False
                if readiness["state"] == "complete":
                    readiness["state"] = "substantive_partial"
                readiness["issues"] = (*readiness["issues"], "research_coverage_contract_invalid")
                readiness["recovery_action"] = "complete_missing_or_unverified_sections"
        status = str(run_status).casefold()
        if failed or status == "failed":
            readiness["state"] = "failed"
            readiness["complete"] = False
            readiness["recovery_action"] = "review_run_diagnostics"
            issues = readiness.get("issues", ())
            issues = list(issues) if isinstance(issues, (list, tuple)) else []
            if "research_run_failed" not in issues:
                issues.append("research_run_failed")
            readiness["issues"] = issues
        elif status and status != "completed" and (
            readiness.get("complete") is True or readiness.get("state") == "complete"
        ):
            readiness["state"] = "substantive_partial"
            readiness["complete"] = False
            readiness["recovery_action"] = "resume_or_repair_missing_research_stages"
            issues = readiness.get("issues", ())
            issues = list(issues) if isinstance(issues, (list, tuple)) else []
            if "research_run_not_completed" not in issues:
                issues.append("research_run_not_completed")
            readiness["issues"] = issues
        return {**readiness, "origin": origin}
    mode = str(content.get("mode", ""))
    report = content.get("report", content)
    return {**assess_report_readiness(
        report,
        verification,
        missing_stages=(
            () if mode == "ot-workflow" else missing_research_stages(artifacts)
        ),
        financial_evidence_count=financial_source_evidence_count(artifacts),
        allow_complete=(mode in {"synthesized", "ot-workflow"})
        and (not run_status or str(run_status).casefold() == "completed"),
        failed=failed or str(run_status).casefold() == "failed",
    ).to_dict(), "origin": origin}
