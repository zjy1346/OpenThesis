"""Production runners for the official and declarative research stage graphs."""
from __future__ import annotations

import json
import re
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any, Callable, Protocol

from ..domain import ResearchArtifact, ResearchRun
from ..growth import normalize_growth_output
from ..providers import ProviderError
from ..research_coverage import ResearchCoverageContract, obligation_production_plan
from ..research_materials import partition_evidence, material_capabilities, usable_disclosure
from ..research_assertions import validate_with_assertions
from ..research_content_flow import stage_flow
from ..report_readiness import assess_report_readiness
from ..resilience.contracts import digest as recovery_digest
from ..storage_research_publication import ResearchPublicationSnapshot
from ..valuation_claims import enforce_valuation_consistency
from .checkpoints import candidate_checkpoint, completed_checkpoint, checkpoint_artifact_id, read_checkpoints
from .durable import DurableStageVerifier
from .executor import (StageExecutionCancelled, StageExecutor, StageResult, StageValidation,
                       stage_generation_matches, stage_material_identities)
from .model import SynthesisContextLimitError
from .registry import (
    COMPACT_LOCAL_HANDLER, COMPACT_LOCAL_STAGES,
    SOURCE_ANALYSIS_STAGES, StageRegistry, is_compact_official_run,
)
from .request_planning import RoleRequestMaterials, plan_role_requests
from .source_compiler import FrozenSourceContext, packet_dispatch_group, read_source_context


def _local_validation_policy(bindings):
    from ..research_content_semantics import VERSION
    from ..research_assertions import VERSION as ASSERTION_VERSION
    from ..research_section_validation import SECTION_PROOF_VERSION
    return "local-verification-343-v3:" + recovery_digest([
        bindings.verification_version, bindings.coverage_version, VERSION, ASSERTION_VERSION, SECTION_PROOF_VERSION])


def _prepare_assertion_wave(workflow, journal, generations, validator, entries):
    """One ready-wave proof preparation; ordinary validators still own trust."""
    if not entries:
        return
    spec = entries[0][0]
    factory = getattr(workflow, "_model_stage_executor", None)
    if not callable(factory):
        return
    def collect():
        for stage, candidate, frozen_inputs in entries:
            validator(stage, candidate, frozen_inputs)
        # This result is a collection envelope, never a trusted candidate.
        return StageValidation(False, state="needs_action")
    wave_id = spec.stage_id + ":wave:" + recovery_digest(sorted(item[0].stage_id for item in entries))[:16]
    with workflow._bind_request_journal(journal), journal.bind(spec.stage_id, generations[spec.stage_id]):
        validate_with_assertions(collect, stage_id=wave_id, journal=journal,
            model_executor=factory(), allow_network=True, prepare_only=True)


@dataclass(frozen=True, slots=True)
class GraphBindings:
    """Research-layer functions and protocol versions used by graph production."""

    system_prompt: str
    coverage_version: str
    verification_version: str
    model_role_version: str
    required_synthesis_sections: frozenset[str]
    verify_agent_output: Callable[..., dict[str, Any]]
    trusted_stage_result: Callable[..., dict[str, Any]]
    gate_stage_output: Callable[..., tuple[dict[str, Any], dict[str, Any]]]
    skeptical_prior_artifacts: Callable[..., dict[str, Any]]
    validate_research_synthesis: Callable[..., dict[str, Any]]
    collect_stage_claims: Callable[..., list[dict[str, Any]]]
    presentation_stage_value: Callable[..., Any]
    cancelled_error: type[Exception]


def _save_stage_flow(workflow, run, result, sources, generation):
    compilation = result.diagnostics.get("request_compilation")
    if compilation:
        from .request_diagnostics import safe_compilation_diagnostic
        safe = safe_compilation_diagnostic(compilation)
        if safe is not None:
            workflow._save(run, "request-compilation-diagnostic", result.stage_id, safe,
                agent_id="local-request-compiler")
    with workflow.storage.connect() as db:
        rows = db.execute("""SELECT response_received,state FROM model_request_journal
            WHERE run_id=? AND stage_id=? AND generation=?
              AND purpose IN ('generation','material_coverage','section_delivery')""",
            (run.run_id, result.stage_id, generation)).fetchall()
    flow = stage_flow(result, sources, generation=generation, request_rows=rows)
    from .research_options import STANDARD_DELIVERY_GRAPH
    if run.research_configuration.get("official_graph") == STANDARD_DELIVERY_GRAPH:
        with workflow.storage.connect() as db:
            attempts = db.execute("""SELECT request_id,attempt_id,purpose,diagnostics_json
                FROM model_wire_diagnostics WHERE run_id=? AND stage_id=? ORDER BY created_at,attempt_id""",
                (run.run_id, result.stage_id)).fetchall()
        traces = []
        for row in attempts:
            data = json.loads(row["diagnostics_json"])
            if data.get("generation") == generation:
                traces.append({"request_id": row["request_id"], "attempt_id": row["attempt_id"], "purpose": row["purpose"],
                    "planned_output_tokens": (data.get("planned_request") or {}).get("output_limit"),
                    **{key: data.get(key) for key in ("input_bytes", "output_budget_wire_field", "applied_output_budget_tokens",
                        "transport_observation", "visible_response_bytes", "parsed_json_object", "finish_reason", "wire_state")}})
        flow["wire_attempts"] = traces
    from .stage_status import read_stage_statuses
    status_payload = completed_checkpoint(result)
    status_payload["generation"] = generation
    flow["stage_status"] = read_stage_statuses([{"artifact_type": "stage-checkpoint",
        "artifact_id": checkpoint_artifact_id(run.run_id, status_payload), "content": status_payload}])[result.stage_id].to_dict()
    coverage = result.candidate.get("_source_reading_coverage") if isinstance(result.candidate, dict) else None
    if isinstance(coverage, dict):
        flow["requested_materials"] = len(coverage.get("physically_supplied_evidence_ids", ()))
        flow["requested_materials_basis"] = "actual_complete_input_sources_not_host_inventory"
        flow["source_reading_coverage"] = {**coverage, "validation_state": result.validation.state,
            "completed": result.validation.passed and not coverage.get("missing_assigned_evidence_ids")}
    workflow._save(run, "stage-content-flow", result.stage_id, flow, agent_id="content-observability")


def _local_journal_candidates(journal, registry, saved, *, on_read_issues=None):
    """Adapt durable received bodies only; never import old validation flags."""
    candidates = dict(saved)
    received = journal.saved_generation_candidates()
    if journal.candidate_read_issues and on_read_issues is not None:
        on_read_issues(journal.candidate_read_issues)
    for spec in registry.stages:
        row = received.get(spec.stage_id)
        if row is not None and spec.stage_id in candidates:
            # Upgrade a historical checkpoint's formerly unhandled typed ID
            # fields only with the EXACT received response's host bindings.
            # Matching the entire business body prevents an old @E ordinal
            # from borrowing a different request's source catalog. No proof
            # flags survive this derivation; current local validation runs.
            from ..research_response import response_parts
            from .reference_aliases import decode_references
            response = row["candidate"]
            control = getattr(response, "receipt", {}).get("host_source_references", {})
            bindings = dict(control.get("bindings", ()))
            prior = candidates[spec.stage_id]
            adapted = decode_references(prior.candidate, bindings)
            if (prior.execution_fingerprint == row["configuration_fingerprint"]
                    and adapted != prior.candidate and response_parts(adapted)[0] == response_parts(response)[0]):
                candidates[spec.stage_id] = replace(prior, candidate=adapted, candidate_digest=recovery_digest(adapted),
                    validation=StageValidation(False, state="needs_action"))
        elif row is not None:
            body = row["candidate"]
            candidates[spec.stage_id] = StageResult(spec.stage_id, spec.identity, row["input_digest"],
                body, StageValidation(False, state="needs_action"), recovery_digest(body),
                execution_fingerprint=row["configuration_fingerprint"], has_candidate=True)
    return candidates


class ProductionWorkflowHost(Protocol):
    """Narrow host seam for existing model, storage, and publication behavior."""

    stage_registry: StageRegistry
    pack: Any
    storage: Any
    report_language: str
    ui_language: str
    model_config: Any
    parallel_agents: bool
    cancel_check: Callable[[], bool]

    def _new_request_journal(self, run: ResearchRun) -> Any: ...
    def _set_agent_state(self, agent_id: str, state: str) -> None: ...
    def _progress_text(self, chinese: str, **params: object) -> str: ...
    def _check_cancelled(self) -> None: ...
    def _run_agent_adaptive(self, *args: Any, **kwargs: Any) -> dict[str, Any]: ...
    def _run_synthesis_with_budget(self, *args: Any, **kwargs: Any) -> dict[str, Any]: ...
    def _bind_request_journal(self, journal: Any) -> Any: ...
    def _save(self, *args: Any, **kwargs: Any) -> Any: ...
    def _artifact(self, *args: Any, **kwargs: Any) -> Any: ...
    def _report_text(self, chinese: str, english: str) -> str: ...
    def _publish_report_result(self, *args: Any, **kwargs: Any) -> Any: ...


def _source_business_inputs(inputs: dict[str, Any], context_json: str,
                            evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """Same original snapshot for business, industry and source-risk reading.

    AST unit/title/classification and legal currency proofs are financial
    provenance, not new business disclosures. Reintroducing them here resets
    prompt identity after the early source task, causing duplicate generation.
    Keep the complete canonical filing bodies; never shrink them for cache fit.
    """
    source_evidence = []
    seen = set()
    for item in evidence:
        if (not isinstance(item, dict) or not usable_disclosure(item)
                or not (str(item.get("evidence_id", "")).startswith("filing:")
                        or item.get("kind") == "filing_text")):
            continue
        # Period/entity/scope metadata is part of disclosure attribution.
        # Keep it in actual prompts AND identity; only a compiler-generated
        # financial binding may be excluded from this original-reading lane.
        current = {key: deepcopy(value) for key, value in item.items()
                   if key != "compiled_disclosure_binding"}
        identity = recovery_digest(current)
        if identity not in seen:
            source_evidence.append(current)
            seen.add(identity)
    source_evidence.sort(key=lambda item: (str(item.get("evidence_id", "")), recovery_digest(item)))
    source_context = dict(read_source_context(context_json))
    for key in ("facts", "accepted_facts", "metrics", "latest_interim_metrics", "valuation", "market_snapshot",
                "financial_period_coverage", "financial_capabilities", "repair_observations", "issues",
                "compiled_disclosure_binding"):
        source_context.pop(key, None)
    source_context["evidence"] = source_evidence
    company = source_context.get("company", {})
    if isinstance(company, dict):
        company = source_context["company"] = dict(company)
        company.pop("reporting_currency", None)
    capabilities = material_capabilities({"evidence": source_evidence})
    if isinstance(company, dict) and company.get("cik") and company.get("ticker"):
        capabilities.add("company_identity")
    return {**inputs, "context_json": FrozenSourceContext(source_context),
        "available": sorted(item["evidence_id"] for item in source_evidence
        if item.get("evidence_id")), "evidence_records": {item["evidence_id"]: item for item in source_evidence
        if item.get("evidence_id")}, "capabilities": sorted(capabilities),
        "material_scope_policy": "source-independent-analysis-v4-canonical-originals"}


def stage_execution_plan(registry: StageRegistry, saved: dict[str, StageResult],
                         model_identity: str, invalidated: tuple[str, ...], *,
                         scoped_resume: bool, material_digest: str | dict[str, str],
                         legacy_material_digests: dict[str, str] | None = None) -> tuple[dict[str, str], tuple[str, ...]]:
    """Preserve independent stage identities, never mislabel a new model call.

    Downstream producers use the current configured model too. Their identity
    must therefore change with an explicitly resumed ancestor, even though a
    material-only retry can otherwise reuse identical validated dependencies.
    """
    affected = set(registry.descendants(invalidated))
    fingerprints = {}
    for spec in registry.stages:
        previous = saved.get(spec.stage_id)
        compatible = (previous is not None and previous.stage_identity == spec.identity
            and all(key in saved for key in spec.depends_on)
            and stage_generation_matches(
                spec, material_digest.get(spec.stage_id, "") if isinstance(material_digest, dict) else material_digest,
                previous.execution_fingerprint, saved, saved, previous.input_digest,
                legacy_material_identity=(legacy_material_digests or {}).get(spec.stage_id)))
        fingerprints[spec.stage_id] = (
            previous.execution_fingerprint
            if scoped_resume and spec.stage_id not in affected and previous is not None
            and previous.execution_fingerprint and compatible else model_identity
        )
    return fingerprints, tuple(spec.stage_id for spec in registry.stages if spec.stage_id in affected)


def run_declarative_ot_workflow(
    workflow: "ProductionWorkflowHost",
    bindings: "GraphBindings",
    run: ResearchRun,
    context: Any,
    evidence: list[dict[str, Any]],
    notify: Callable[[str, int], None],
    publication: ResearchPublicationSnapshot,
) -> ResearchRun:
    """Execute a non-official .ot dependency graph without hidden fixed agents."""
    registry = StageRegistry.from_ot(workflow.pack.workflow)
    registry = registry.bind_prompts(
        {
            spec.prompt_path: workflow.pack.prompt(spec.prompt_path)
            for spec in registry.stages
        },
        shared_instructions=bindings.system_prompt,
    )
    raw_steps = {str(item["id"]).strip(): item for item in workflow.pack.workflow["steps"]}
    context.source_reader_roles = tuple(sorted({spec.role for spec in registry.stages}))
    steps = {
        spec.stage_id: {**raw_steps[spec.stage_id], "id": spec.stage_id,
                        "prompt": spec.prompt_path, "role": spec.role,
                        "depends_on": list(spec.depends_on)}
        for spec in registry.stages
    }
    order = [spec.stage_id for spec in registry.stages]

    run.workflow_id = f"ot:{workflow.pack.pack_id}"
    run.research_configuration["ot_workflow"] = {
        "schema": workflow.pack.workflow.get("schema", ""),
        "step_ids": order,
        "roles": [steps[step_id]["role"] for step_id in order],
        "settings": workflow.pack.workflow.get("settings", {}),
        "stage_graph_hash": registry.graph_hash,
        "model_role_contract": bindings.model_role_version,
    }
    publication = workflow.storage.update_research_definition(publication,
        workflow_id=run.workflow_id, research_configuration=run.research_configuration)

    available = {item["evidence_id"] for item in evidence}
    evidence_records = {item["evidence_id"]: item for item in evidence}
    results: dict[str, dict[str, Any]] = {}
    verifications: dict[str, dict[str, Any]] = {}
    completed = 0

    def request_materials(spec, inputs, dependencies):
        return RoleRequestMaterials(spec.stage_id, inputs["context_json"],
            {"workflow_role": spec.role, "workflow_settings": inputs["workflow_settings"],
             "dependency_outputs": dependencies}, spec.role, spec.output_contract)

    def produce(spec, inputs, dependencies):
        packet = request_materials(spec, inputs, dependencies)
        return workflow._run_agent_adaptive(
            packet.agent_id, spec.prompt_path, packet.context_json,
            packet.prior_artifacts, run=run,
            role_id=packet.role_id, output_schema=packet.output_schema,
        )

    def validate(spec, candidate, inputs):
        verification = bindings.verify_agent_output(
            candidate, set(inputs["available"]), workflow.report_language,
            inputs["evidence_records"],
        )
        trusted = bindings.trusted_stage_result(candidate, verification, inputs["evidence_records"], workflow.report_language)
        state = trusted.get("_verification_state") or (
            "completed_verified" if verification["passed"] else "failed_verification"
        )
        return StageValidation(
            state == "completed_verified",
            trusted if state in {"completed_verified", "completed_partial"} else {},
            state, tuple(verification["issues"]), verification,
        )

    def persist_ot_candidate(spec, input_digest, candidate):
        workflow._check_cancelled()
        workflow._save(run, "stage-candidate", spec.stage_id,
                   candidate_checkpoint(spec, input_digest, candidate,
                       execution_fingerprint=workflow.model_config.public_id),
                   agent_id="research-execution")

    def completed_stage(result):
        nonlocal completed
        workflow._check_cancelled()
        verification = dict(result.validation.record)
        if not verification:
            verification = {"passed": False, "issues": [result.error_code],
                            "claim_count": 0, "verified_claim_count": 0}
        if "MODEL_OUTPUT_BUDGET_EXHAUSTED" in result.validation.issues:
            verification["passed"] = False
            verification["issues"] = list(dict.fromkeys([
                *verification.get("issues", ()), "MODEL_OUTPUT_BUDGET_EXHAUSTED"]))
        results[result.stage_id] = result.validation.trusted_output or {
            "_verification_state": result.validation.state,
            "_stage_error_code": result.error_code,
        }
        verifications[result.stage_id] = verification
        completed += 1
        step = steps[result.stage_id]
        workflow._save(run, "ot-agent-analysis", str(step["role"]),
                   {"step_id": result.stage_id, "role": step["role"],
                    "depends_on": step["depends_on"],
                    "output_schema": step.get("output_schema", ""),
                    "result": result.candidate, "verification": verification,
                    "stage_identity": result.stage_identity,
                    "input_digest": result.input_digest,
                    "error_code": result.error_code,
                    "trusted_state": result.validation.state},
                   agent_id=result.stage_id)
        _save_stage_flow(workflow, run, result, context.evidence, request_generations[result.stage_id])
        notify(workflow._progress_text("正在执行 .ot 工作流：{completed}/{total}",
                                   completed=completed, total=len(order)),
               20 + round(completed * 68 / len(order)))

    graph_inputs = {
        "context_json": FrozenSourceContext(context.compact_payload()), "available": sorted(available),
        "evidence_records": evidence_records,
        "workflow_settings": workflow.pack.workflow.get("settings", {}),
        "report_language": workflow.report_language,
        "research_coverage_contract": bindings.coverage_version,
        "research_verification_contract": bindings.verification_version,
        "model_role_contract": bindings.model_role_version,
    }
    request_journal = workflow._new_request_journal(run)
    received_candidates = (_local_journal_candidates(request_journal, registry, {},
        on_read_issues=lambda issues: workflow._save(run, "model-candidate-read-diagnostic", "Saved candidate integrity", {"issues": issues}, agent_id="local-revalidation"))
        if getattr(workflow, "local_revalidation", False) else {})
    compilation_errors = {}
    request_generations = request_journal.prepare(registry,
        stage_material_identities(registry, graph_inputs, {})[registry.stages[0].stage_id],
        local_only=bool(getattr(workflow, "local_revalidation", False)),
        planned_requests=plan_role_requests(workflow, registry, graph_inputs, request_materials=request_materials,
            compilation_errors=compilation_errors))
    publication = workflow.storage.bind_research_publication_stages(publication, request_generations)
    produce_unbound = produce

    def produce(spec, frozen_inputs, dependencies):
        if spec.stage_id in compilation_errors:
            raise compilation_errors[spec.stage_id]
        with workflow._bind_request_journal(request_journal), request_journal.bind(spec.stage_id, request_generations[spec.stage_id]):
            return produce_unbound(spec, frozen_inputs, dependencies)

    validate_candidate = validate

    def validate(spec, candidate, frozen_inputs):
        return validate_with_assertions(lambda: validate_candidate(spec, candidate, frozen_inputs),
            stage_id=spec.stage_id, journal=request_journal)

    saved = read_checkpoints(workflow.storage.read_research_working_set(run.run_id), registry)

    executor = StageExecutor(
        {"model-analysis": produce}, {"research-evidence-v1": validate},
        checkpoint=completed_stage, candidate_checkpoint=persist_ot_candidate,
        candidate_verifier=DurableStageVerifier(workflow.storage, run.run_id, cancel_check=workflow.cancel_check,
                                               validation_policy_version=_local_validation_policy(bindings),
                                               request_generations=request_generations),
        candidate_wave_preparer=lambda entries: _prepare_assertion_wave(workflow, request_journal,
            request_generations, validate_candidate, entries),
        dispatch_group=packet_dispatch_group,
        timing_observer=request_journal.record_stage_timing,
        cancel_check=workflow.cancel_check, progress=workflow._set_agent_state,
    )
    try:
        executor.execute(registry, graph_inputs, max_workers=2 if workflow.parallel_agents else 1,
           execution_fingerprint=workflow.model_config.public_id, previous=saved.results,
           local_only=bool(getattr(workflow, "local_revalidation", False)),
           revalidation_candidates={**received_candidates, **saved.revalidation_candidates})
    except StageExecutionCancelled as exc:
        raise bindings.cancelled_error() from exc


    sink_ids = [
        step_id
        for step_id in order
        if not any(step_id in steps[other]["depends_on"] for other in order)
    ]
    preferred = next(
        (
            step_id
            for step_id in reversed(order)
            if "synth" in str(steps[step_id]["role"]).lower()
        ),
        sink_ids[-1] if sink_ids else order[-1],
    )
    final_output = results[preferred]
    claims = bindings.collect_stage_claims(*results.values())
    aggregate = bindings.verify_agent_output(
        {"claims": claims}, available, workflow.report_language, evidence_records
    )
    issues = list(aggregate["issues"])
    for step_id in order:
        for issue in verifications[step_id]["issues"]:
            labelled = f"{step_id}: {issue}"
            if labelled not in issues:
                issues.append(labelled)
    aggregate["issues"] = issues
    aggregate["passed"] = not issues and all(
        item["passed"] for item in verifications.values()
    )

    if bindings.required_synthesis_sections.issubset(final_output):
        report_payload = final_output
        synthesis_verification = bindings.validate_research_synthesis(
            final_output, available, workflow.report_language, evidence_records, coverage_context=context
        )
        synthesis_verification["issues"] = list(dict.fromkeys(
            [*aggregate["issues"], *synthesis_verification["issues"]]
        ))
        synthesis_verification["passed"] = (
            aggregate["passed"] and not synthesis_verification["issues"]
        )
        verification = synthesis_verification
    else:
        visible_results = {
            step_id: {
                "role": steps[step_id]["role"],
                "output": bindings.presentation_stage_value(results[step_id], remove_claims=False),
            }
            for step_id in order
        }
        report_payload = {
            "narrative": "\n\n".join(
                f"{step_id} · {item['role']}\n"
                + json.dumps(item["output"], ensure_ascii=False, indent=2)
                for step_id, item in visible_results.items()
            ),
            "workflow_results": visible_results,
            "claims": claims,
        }
        verification = aggregate

    coverage = ResearchCoverageContract().assess(
        report_payload, verification, evidence_records=evidence_records,
        metrics=context.metrics, valuation=context.valuation, company=context.company.to_dict(),
        financial_period_coverage=context.financial_period_coverage)
    readiness = assess_report_readiness(report_payload, verification, coverage=coverage)
    verification["report_readiness"] = readiness.to_dict()
    if not readiness.complete:
        verification["passed"] = False
    report_artifact = workflow._artifact(
        run,
        "research-report",
        workflow._report_text(".ot 工作流研究报告", ".ot Workflow Research Report"),
        {
            "mode": "ot-workflow",
            "research_coverage_contract": bindings.coverage_version,
            "report": report_payload,
            "verification": verification,
            "readiness": readiness.to_dict(),
            "retryable": False,
            "workflow": {
                "pack_id": workflow.pack.pack_id,
                "pack_version": workflow.pack.version,
                "content_identity": workflow.pack.content_hash,
                "selected_output_step": preferred,
                "steps": order,
            },
        },
        agent_id=preferred,
    )
    thesis_content = (
            {
                "thesis": report_payload.get("thesis"),
                "claims": report_payload.get("claims", claims),
                "invalidation_conditions": report_payload.get("invalidation_conditions", []),
                "leading_indicators": report_payload.get("leading_indicators", []),
                "unresolved_questions": report_payload.get("unresolved_questions", []),
            } if report_payload.get("thesis") else None)
    workflow._publish_report_result(run, publication, report_artifact,
        complete=verification["passed"], thesis_content=thesis_content)
    notify(workflow._progress_text(".ot 工作流研究完成"), 100)
    return run


def execute_official_model_graph(
    workflow: "ProductionWorkflowHost",
    bindings: "GraphBindings",
    context: Any,
    run: ResearchRun,
    artifacts: list[dict[str, Any]],
    *,
    publication: ResearchPublicationSnapshot,
    resume_target: str = "model-stages",
    notify: Callable[[str, int], None] | None = None,
    stage_targets: tuple[str, ...] | None = None,
    invalidated_override: tuple[str, ...] | None = None,
    retain_upstream_locally: bool = False,
) -> tuple[dict[str, StageResult], ResearchPublicationSnapshot]:
    """Execute or continue the official graph from durable checkpoints."""
    compact = is_compact_official_run(run)
    from .research_options import depth_options
    options = depth_options(run)
    from .compact_official import focus_context, request_packet, split_candidate
    registry = workflow.stage_registry.bind_prompts(
        {
            spec.prompt_path: workflow.pack.prompt(spec.prompt_path)
            for spec in workflow.stage_registry.stages
        },
        shared_instructions=bindings.system_prompt,
    )
    workflow.stage_registry = registry
    context.source_reader_roles = tuple(sorted({spec.role for spec in registry.stages}))
    base_ids = tuple(
        spec.stage_id for spec in registry.stages if not spec.depends_on
    )
    context.source_reader_stages = base_ids
    from .reading_view import reading_manifest
    workflow._check_cancelled()
    if notify and resume_target == "model-stages":
        notify(workflow._progress_text("正在编制原始资料阅读清单"), 25)
    frozen_context_json = FrozenSourceContext(context.compact_payload(), check_cancelled=workflow._check_cancelled)
    frozen_context = read_source_context(frozen_context_json)
    partitions, _ = partition_evidence(frozen_context.get("evidence", []))
    manifest = reading_manifest({"evidence_partitions": partitions},
        readers=context.source_reader_roles, stages=base_ids, check_cancelled=workflow._check_cancelled)
    if compact:
        manifest["official_graph"] = run.research_configuration["official_graph"]
    if options:
        manifest["research_intensity"] = options["intensity"]
    workflow._save(run, "source-reading-manifest", workflow._report_text("原始材料阅读分工", "Frozen original reading assignments"), manifest,
        agent_id="host-source-compiler")
    workflow._check_cancelled()
    aliases = {
        "growth": "growth-opportunities",
        "synthesis": "final-synthesis",
    }
    target = aliases.get(resume_target, resume_target)
    review_only = bool(options and target == "independent-review")
    if compact:
        target = COMPACT_LOCAL_STAGES.get(target, target)
    # "Retry synthesis" authorizes the final role only. A reconstructed
    # historical snapshot or a new local proof policy may change dependency
    # identities; neither authorizes old producer calls or proof purchases.
    local_prerequisites = (
        tuple(spec.stage_id for spec in registry.stages if spec.stage_id != "final-synthesis")
        if target == "final-synthesis" and retain_upstream_locally
        else ()
    )
    if target == "base-agents":
        invalidated = base_ids
    elif target in {"model-stages", ""}:
        invalidated = ()
    elif target in {spec.stage_id for spec in registry.stages}:
        invalidated = (target,)
    else:
        # Unknown historical labels cannot authorize a partial reuse plan.
        invalidated = ()

    evidence = list(context.evidence)
    available = {
        str(item.get("evidence_id"))
        for item in evidence
        if isinstance(item, dict) and item.get("evidence_id")
    }
    evidence_records = {
        str(item.get("evidence_id")): item
        for item in evidence
        if isinstance(item, dict) and item.get("evidence_id")
    }
    inputs = {
        # Stored deterministic metrics are JSON-decoded with sorted object
        # keys. Canonicalize the exact prompt material here so replayed
        # stage inputs keep the same identity across that round-trip.
        "context_json": frozen_context_json,
        "available": sorted(available),
        "evidence_records": evidence_records,
        "report_language": workflow.report_language,
        "ui_language": workflow.ui_language,
        # StageSpec.identity binds this stage's actual prompt and shared rules.
        # A different, unused pack prompt is not a change to these materials.
        "research_coverage_contract": bindings.coverage_version,
        "research_verification_contract": bindings.verification_version,
        "capabilities": sorted([
            *material_capabilities(frozen_context),
            *( ["company_identity"] if context.company.cik and context.company.ticker else []),
        ]),
    }
    from .research_options import DELIVERY_GRAPHS
    if run.research_configuration.get("official_graph") in DELIVERY_GRAPHS and options["intensity"] != "brief":
        from ..financial_admission import official_core_admission
        executable, _ = official_core_admission(context.facts)
        if executable:
            inputs["capabilities"] = sorted([*inputs["capabilities"], "official_core_financials"])
    # Source-independent business work must use source-independent ACTUAL
    # inputs, not merely a narrower cache digest over a larger prompt.
    source_inputs = _source_business_inputs(inputs, frozen_context_json, evidence)
    stage_inputs = {spec.stage_id: source_inputs if spec.stage_id in SOURCE_ANALYSIS_STAGES and not spec.depends_on else inputs
                    for spec in registry.stages}
    if compact:
        for spec in registry.stages:
            scoped = focus_context(frozen_context_json, COMPACT_LOCAL_STAGES.get(spec.stage_id, spec.stage_id),
                                   options=options)
            stage_inputs[spec.stage_id] = {**inputs, "context_json": scoped,
                                          **({"research_intensity": options["intensity"],
                                              "requested_thinking": options["thinking"]} if options else {})}
    stage_material_digests = stage_material_identities(registry, inputs, stage_inputs)
    saved_artifacts = artifacts or []
    checkpoint_read = read_checkpoints(saved_artifacts, registry)
    previous = checkpoint_read.results
    if (getattr(workflow, "manual_authorization_id", "").startswith("retry:") and stage_targets is None
            and invalidated_override is None):
        # First settle only the explicitly retried roots. Descendant heads and
        # paid requests remain untouched until there is a new business result
        # or a changed dependency gap, not merely a new attempt identity.
        with workflow.storage.connect() as db:
            roots = tuple(row[0] for row in db.execute(
                "SELECT stage_id FROM model_retry_intents WHERE intent_id=? AND run_id=? ORDER BY stage_id",
                (workflow.manual_authorization_id, run.run_id)))
        if roots:
            partial, publication = execute_official_model_graph(workflow, bindings, context, run,
                saved_artifacts, publication=publication, resume_target=resume_target,
                notify=notify, stage_targets=roots)
            from .executor import dependency_findings
            def dependency_version(result):
                return recovery_digest({"body": dependency_findings(result.validation.trusted_output),
                    "state": result.validation.state, "issues": sorted(result.validation.issues)}) if result else ""
            changed = tuple(stage for stage in roots
                if dependency_version(partial.get(stage)) != dependency_version(previous.get(stage)))
            merged = {**previous, **partial}
            descendants = tuple(stage for stage in registry.descendants(changed) if stage not in roots)
            if not descendants:
                return merged, publication
            return execute_official_model_graph(workflow, bindings, context, run,
                workflow.storage.read_research_working_set(run.run_id), publication=publication,
                resume_target="model-stages", notify=notify, invalidated_override=descendants)
    legacy_material_digests = stage_material_identities(registry, inputs, stage_inputs, legacy=True) if previous else {}
    request_journal = workflow._new_request_journal(run)
    if review_only:
        request_journal.independent_review = True
    local_candidates = (_local_journal_candidates(request_journal, registry, checkpoint_read.revalidation_candidates,
        on_read_issues=lambda issues: workflow._save(run, "model-candidate-read-diagnostic", "Saved candidate integrity", {"issues": issues}, agent_id="local-revalidation"))
        if getattr(workflow, "local_revalidation", False) or target in {"model-stages", ""} or local_prerequisites
            or bool(options and options.get("evidence_to_report"))
        else checkpoint_read.revalidation_candidates)
    previous = {stage: local_candidates[stage] if stage in local_candidates and
        local_candidates[stage].candidate_digest != result.candidate_digest else result
        for stage, result in previous.items()}
    if target in {"model-stages", ""} and saved_artifacts:
        # Explicit continuation changes only missing/unverified stages and
        # their actual descendants. A replacement model is not permission to
        # rerun independent successful base work with the same materials.
        invalidated = tuple(spec.stage_id for spec in registry.stages
            if spec.stage_id not in local_candidates and (spec.stage_id not in previous or previous[spec.stage_id].validation.state not in
            {"completed_verified", "completed_partial", "reused_verified"}))
    if getattr(workflow, "budget_gap_resume", False):
        invalidated = ()
    if invalidated_override is not None:
        invalidated = invalidated_override
    fingerprints, invalidated = stage_execution_plan(
        registry, previous, workflow.model_config.public_id, tuple(invalidated),
        scoped_resume=bool(invalidated) or bool(saved_artifacts), material_digest=stage_material_digests,
        legacy_material_digests=legacy_material_digests)
    for stage_id in local_prerequisites:
        prior = local_candidates.get(stage_id) or previous.get(stage_id)
        if prior is not None and prior.execution_fingerprint:
            fingerprints[stage_id] = prior.execution_fingerprint
    if stage_targets is not None:
        selected = set(stage_targets)
        invalidated = tuple(stage for stage in invalidated if stage in selected)
        for stage, result in previous.items():
            if stage not in selected:
                fingerprints[stage] = result.execution_fingerprint
    completed_base: set[str] = set()

    def progress(stage_id: str, state: str) -> None:
        role = registry.get(stage_id).role
        workflow._set_agent_state(stage_id if stage_id in SOURCE_ANALYSIS_STAGES else role, state)
        if stage_id not in base_ids:
            if notify is None:
                return
            running_messages = {
                "growth-opportunities": ("正在研究公司与行业增长机会", 55),
                "counter-analysis": ("正在进行反方审查与压力测试", 68),
                "forecast-scenarios": ("正在生成长期经营情景", 78),
                "final-synthesis": ("正在合成最终长期研究报告", 90),
            }
            completion_messages = {
                "growth-opportunities": ("增长机会研究完成", 65),
                "counter-analysis": ("反方审查完成", 75),
                "forecast-scenarios": ("长期情景完成", 88),
            }
            message = (
                running_messages.get(stage_id) if state == "running"
                else completion_messages.get(stage_id)
                if state in {"completed_verified", "completed_partial", "reused_verified"}
                else None
            )
            if message is not None:
                notify(workflow._progress_text(message[0]), message[1])
            return
        if stage_id in completed_base or state not in {
            "completed_verified", "completed_partial", "failed_verification",
            "needs_action", "reused_verified",
        }:
            return
        completed_base.add(stage_id)
        if notify is None:
            return
        if state in {"failed_verification", "needs_action"}:
            message = workflow._progress_text(
                "基础分析 Agent 未完成 {completed}/{total}：{agent_id}；继续保留其他阶段",
                completed=len(completed_base),
                total=len(base_ids),
                agent_id=role,
            )
        else:
            message = workflow._progress_text(
                "基础分析 Agent 已完成 {completed}/{total}：{agent_id}",
                completed=len(completed_base),
                total=len(base_ids),
                agent_id=role,
            )
        notify(message, 25 + round(len(completed_base) * 21 / len(base_ids)))

    def dossier_from(dependencies: dict[str, Any]) -> dict[str, Any]:
        analyses = {
            stage_id: dependencies[stage_id]
            for stage_id in base_ids
            if stage_id in dependencies
        }
        return {
            "company": context.company.to_dict(),
            "metrics": context.metrics[:5],
            "analyses": analyses,
            "verified_analyses": {key: value for key, value in analyses.items()
                if value.get("_verification_state") == "completed_verified"},
            "source_analyses": {key: value for key, value in analyses.items()
                                if key in SOURCE_ANALYSIS_STAGES},
            "dependency_gaps": dependencies.get("_dependency_gaps", []),
            "unverified_supplement": [
                {
                    "agent_id": stage_id,
                    "state": value.get("_verification_state", "completed_verified"),
                    "claim_verifications": [],
                    "issues": [],
                }
                for stage_id, value in analyses.items()
                if value.get("_verification_state") not in (None, "completed_verified")
            ],
        }

    def request_materials(spec, frozen_inputs, dependencies):
        if compact:
            return request_packet(spec, frozen_inputs, dependencies, frozen_context_json, COMPACT_LOCAL_STAGES,
                                  options=options)
        if spec.stage_id in base_ids:
            assignment = {"assigned_research_obligations": obligation_production_plan(spec.role)}
            if spec.stage_id == "source-industry-analysis":
                assignment = {
                    "assigned_research_obligations": [item for item in obligation_production_plan(spec.role)
                        if item["obligation_id"] == "industry_value_allocation"],
                    "source_research_lane": spec.stage_id,
                    "scope_instructions": "Read the supplied original disclosures for industry structure, value allocation, competitive change and external constraints. This is an independent source-reading task, not final growth analysis. Do not invent accepted financial values, investment opportunities or absent industry benchmarks. Preserve sourced analysis and identify specific missing evidence; later growth analysis will use this result plus newly admitted financial facts.",
                }
            elif spec.stage_id == "source-risk-analysis":
                assignment = {
                    "source_research_lane": spec.stage_id,
                    "scope_instructions": "Independently examine the supplied originals for business-model vulnerabilities, competitive constraints, disclosure contradictions and governance risks. No growth thesis has been supplied yet: do not pretend to rebut one. Cite the original disclosures, separate interpretation from facts, and do not promote raw unadmitted amounts to financial facts. Later counter-analysis must challenge the actual growth hypotheses and newly admitted financial results, retaining this source-risk work without repeating it.",
                }
            return RoleRequestMaterials(spec.role, frozen_inputs["context_json"], assignment)
        dossier = dossier_from(dependencies)
        if spec.stage_id == "growth-opportunities":
            return RoleRequestMaterials(spec.role, frozen_inputs["context_json"],
                {"research_dossier": dossier,
                 "assigned_research_obligations": obligation_production_plan(spec.role)})
        growth = dependencies.get("growth-opportunities", {})
        if spec.stage_id == "counter-analysis":
            return RoleRequestMaterials(spec.role, frozen_inputs["context_json"],
                bindings.skeptical_prior_artifacts(context, dossier, growth))
        skeptic = dependencies.get("counter-analysis", {})
        if spec.stage_id == "forecast-scenarios":
            return RoleRequestMaterials(spec.role, frozen_inputs["context_json"],
                {
                    "research_dossier": dossier,
                    "growth_opportunities": growth,
                    "counter_analysis": skeptic,
                })
        forecast = dependencies.get("forecast-scenarios", {})
        from ..research import _synthesis_prior_artifacts
        return RoleRequestMaterials("research-synthesizer", frozen_inputs["context_json"],
            _synthesis_prior_artifacts(dossier, growth, skeptic, forecast))

    def produce_unbound(spec, frozen_inputs, dependencies):
        workflow._check_cancelled()
        if compact:
            if spec.stage_id in COMPACT_LOCAL_STAGES:
                owner = COMPACT_LOCAL_STAGES[spec.stage_id]
                candidate = dependencies.get(owner, {})
                result = split_candidate(spec.stage_id, candidate)
                return result or {"_response_error": "owner_content_unavailable",
                                  "_provider_error_code": "STAGE_OWNER_DUTY_MISSING"}
            packet = request_materials(spec, frozen_inputs, dependencies)
            result = workflow._run_agent(packet.agent_id, spec.prompt_path, packet.context_json,
                                         packet.prior_artifacts, output_schema=packet.output_schema)
            if result.get("material_requests") and not result.get("_response_error"):
                result = workflow._complete_material_questions(
                    packet.agent_id, spec.prompt_path, packet.context_json, packet.prior_artifacts,
                    result, run=run, compact_source=(frozen_context_json, spec.stage_id, options))
            if spec.stage_id == "final-synthesis":
                from .analysis_references import resolve_references
                result = resolve_references(result, packet.prior_artifacts, assemble_existing=True)
                if options.get("continue_missing_questions"):
                    from .model_output import cutoff_response, response_refused
                    from ..report_readiness import section_has_substance
                    # The verified financial history and valuation have their own
                    # host owners. Reuse the named upstream findings before asking
                    # for any investment judgment only synthesis can deliver.
                    sections = ("executive_summary", "thesis", "invalidation_conditions", "leading_indicators")
                    if options.get("question_packets"):
                        from ..research_coverage import OBLIGATIONS
                        from .base_questions import synthesis_targets
                        sections = tuple(dict.fromkeys((*sections, *(item.paths[0] for item in OBLIGATIONS
                            if item.paths and item.source_kind not in {"financial_history", "valuation", "sensitivity"}))))
                        sections = synthesis_targets(read_source_context(packet.context_json), sections)
                    open_paths = {str(issue.get("path", "")).removeprefix("$.").split(".", 1)[0].split("[", 1)[0]
                                  for issue in result.get("_output_normalization_issues", ())
                                  if isinstance(issue, dict) and issue.get("code") == "MODEL_OUTPUT_CONTAINER_INCOMPLETE"}
                    missing = tuple(section for section in sections if section in open_paths
                                    or not section_has_substance(section, result.get(section)))
                    if (missing and frozen_inputs["available"] and not response_refused(result)
                            and (cutoff_response(result) or not result.get("_response_error"))):
                        result = workflow._recover_synthesis_output_sections(packet.context_json,
                            packet.prior_artifacts, result, run=run, targets=missing)
                upstream_claims = [split_candidate(key, value) for key, value in dependencies.items()
                                   if key != "_dependency_gaps"]
                from .compact_official import source_bound_candidate
                known = set(frozen_inputs["available"])
                upstream_claims = [source_bound_candidate(item, known) or {} for item in upstream_claims]
                result["claims"] = bindings.collect_stage_claims(result, *upstream_claims)
                if options.get("question_packets") and frozen_inputs["available"]:
                    from .synthesis_gaps import recover_verified_gaps

                    def deliver_gaps(gaps):
                        prior = {**packet.prior_artifacts, "verification_gaps": gaps, "sectional_delivery": {
                            "schema": "research-section-delivery-v3", "sections": list(gaps)}}
                        return workflow._run_agent("research-synthesizer-verified-gaps", spec.prompt_path,
                            packet.context_json, prior, role_id="research-synthesizer",
                            output_schema="research-report-section-v1")

                    result = recover_verified_gaps(result, sections,
                        lambda item: validate(spec, item, frozen_inputs), deliver_gaps, bindings.collect_stage_claims,
                        evidence_records=frozen_inputs["evidence_records"], language=frozen_inputs["report_language"],
                        can_repair_facts=any(row.get("kind") == "financial_fact" and row.get("source_page")
                            and row.get("concept") in ("revenue", "net_income", "operating_cash_flow")
                            and row.get("value") is not None for row in context.evidence))
            return result
        if spec.stage_id != "final-synthesis":
            packet = request_materials(spec, frozen_inputs, dependencies)
            return workflow._run_agent_adaptive(packet.agent_id, spec.prompt_path,
                packet.context_json, packet.prior_artifacts, run=run)
        dossier = dossier_from(dependencies)
        growth = dependencies.get("growth-opportunities", {})
        skeptic = dependencies.get("counter-analysis", {})
        forecast = dependencies.get("forecast-scenarios", {})
        try:
            return workflow._run_synthesis_with_budget(
                context, dossier, growth, skeptic, forecast, run=run,
                frozen_context_json=frozen_inputs["context_json"],
            )
        except SynthesisContextLimitError as exc:
            return {
                "claims": [],
                "_response_error": "context_budget_exceeded",
                "_context_sections": exc.sections,
                "_context_required_bytes": exc.required_bytes,
                "_context_available_bytes": exc.available_bytes,
                "_context_counting_mode": exc.counting_mode,
            }
        except ProviderError as exc:
            return {
                "claims": [],
                "_response_error": (
                    "context_budget_exceeded"
                    if exc.code == "MODEL_CONTEXT_CAPACITY"
                    else "provider_error"
                ),
                "_provider_error_code": exc.code,
                "_provider_retryable": exc.retryable,
                "_context_counting_mode": "provider_error_code",
            }

    compilation_errors = {}
    default_material_digest = next(iter(stage_material_digests.values()))
    local_only = bool(getattr(workflow, "local_revalidation", False))
    def plan_requests(*args, **kwargs):
        if (options or {}).get("question_packets"):
            with workflow._bind_request_journal(request_journal):
                return plan_role_requests(*args, **kwargs)
        return plan_role_requests(*args, **kwargs)

    request_generations = request_journal.prepare(
        registry, default_material_digest, invalidated, stage_configurations=fingerprints,
        local_only=local_only, stage_material_digests=stage_material_digests,
        retained_stage_ids=local_prerequisites,
        planned_requests=[] if local_only else plan_requests(workflow, registry, inputs, previous,
            stage_inputs=stage_inputs, request_materials=request_materials, compilation_errors=compilation_errors,
            local_stage_ids=COMPACT_LOCAL_STAGES if compact else (), combined_verification=compact,
            plan_verification=request_journal.independent_review,
            reused_stage_ids=tuple(spec.stage_id for spec in registry.stages
                if spec.stage_id in local_prerequisites or (spec.stage_id not in invalidated and spec.stage_id in previous
                and previous[spec.stage_id].validation.state in {"completed_verified", "completed_partial", "reused_verified"}
                and previous[spec.stage_id].stage_identity == spec.identity
                and all(key in previous for key in spec.depends_on)
                and stage_generation_matches(spec, stage_material_digests[spec.stage_id],
                    fingerprints[spec.stage_id], previous, previous, previous[spec.stage_id].input_digest,
                    legacy_material_identity=legacy_material_digests.get(spec.stage_id))))))
    publication = workflow.storage.bind_research_publication_stages(publication, request_generations)

    def validate(spec, candidate, frozen_inputs):
        candidate_copy = split_candidate(spec.stage_id, candidate) if compact else deepcopy(candidate)
        corrections = []
        if options:
            from .local_corrections import local_corrections
            candidate_copy, corrections = local_corrections(candidate_copy, frozen_inputs["evidence_records"],
                                                             frozen_inputs["report_language"])
        if candidate_copy.get("_response_error"):
            # Transport/protocol failures are durable candidates for recovery,
            # not business findings. Keep their body in the candidate journal;
            # downstream stages receive a structured gap, never error prose.
            code = candidate_copy.get("_provider_error_code") or "STAGE_RESPONSE_UNAVAILABLE"
            if not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,95}", code):
                code = "STAGE_RESPONSE_UNAVAILABLE"
            return StageValidation(False, state="needs_action", issues=(code,),
                record={"response_error_code": code,
                        "provider_retryable": candidate_copy.get("_provider_retryable") is True})
        if (spec.stage_id in base_ids or spec.stage_id == "counter-analysis" or compact
                and spec.stage_id in {"accounting-risk-analyst", *SOURCE_ANALYSIS_STAGES}):
            verification = bindings.verify_agent_output(
                candidate_copy,
                set(frozen_inputs["available"]),
                frozen_inputs["report_language"],
                frozen_inputs["evidence_records"],
            )
            trusted = bindings.trusted_stage_result(candidate_copy, verification,
                frozen_inputs["evidence_records"], frozen_inputs["report_language"])
            if (options or {}).get("question_packets"):
                from .compact_official import recover_bound_section_claims
                projected = recover_bound_section_claims(spec.stage_id, candidate_copy, trusted)
                if projected is not None:
                    repaired = bindings.trusted_stage_result(projected, verification,
                        frozen_inputs["evidence_records"], frozen_inputs["report_language"])
                    if any(repaired.get(key) and not trusted.get(key) for key in projected if not key.startswith("_")
                           and key not in {"claims", "trusted_channels"}):
                        trusted = repaired
            state = trusted.get("_verification_state") or (
                "completed_verified" if verification.get("passed") else "failed_verification"
            )
            if state not in {"completed_verified", "completed_partial"}:
                trusted = {}
                state = "failed_verification"
            return StageValidation(
                state == "completed_verified",
                trusted,
                state,
                tuple(verification.get("issues", [])),
                {"verification": verification, "local_corrections": corrections},
            )

        if spec.stage_id == "growth-opportunities":
            normalized = normalize_growth_output(
                candidate_copy,
                set(frozen_inputs["available"]),
                frozen_inputs["report_language"],
            )
            trusted, verification = bindings.gate_stage_output(
                normalized.output,
                set(frozen_inputs["available"]),
                frozen_inputs["evidence_records"],
                frozen_inputs["report_language"],
            )
            verification["normalization_issues"] = list(normalized.issues)
            state = trusted.get("_verification_state", "failed_verification")
            if state not in {"completed_verified", "completed_partial"}:
                trusted = {}
                state = "failed_verification"
            return StageValidation(
                state == "completed_verified",
                trusted,
                state,
                tuple(verification.get("issues", [])),
                {"verification": verification, "normalized": normalized.output, "local_corrections": corrections},
            )

        if spec.stage_id == "final-synthesis":
            if candidate_copy.get("_response_error"):
                code = str(
                    candidate_copy.get("_provider_error_code")
                    or candidate_copy.get("_response_error")
                )
                return StageValidation(
                    False,
                    state="needs_action",
                    issues=(code,),
                    record={"response_error": candidate_copy},
                )
            checked, valuation_audit = enforce_valuation_consistency(
                candidate_copy, context.valuation, frozen_inputs["report_language"]
            )
            verification = bindings.validate_research_synthesis(
                checked,
                set(frozen_inputs["available"]),
                frozen_inputs["report_language"],
                frozen_inputs["evidence_records"],
                coverage_context=context,
                **({"intensity": options["intensity"]} if options else {}),
                **({"allow_method_restrictions": True} if options and options.get("delivery") else {}),
            )
            verification["valuation_consistency"] = valuation_audit
            supported = verification.get("trusted_report", {})
            state = ("completed_verified" if verification.get("passed") else "completed_partial"
                     if any(key != "claims" for key in supported) or supported.get("claims")
                     else "failed_verification")
            return StageValidation(
                state == "completed_verified",
                supported if state in {"completed_verified", "completed_partial"} else {},
                state,
                tuple(verification.get("issues", [])),
                {"verification": verification, "valuation_consistency": valuation_audit, "local_corrections": corrections},
            )

        trusted, verification = bindings.gate_stage_output(
            candidate_copy,
            set(frozen_inputs["available"]),
            frozen_inputs["evidence_records"],
            frozen_inputs["report_language"],
        )
        state = trusted.get("_verification_state", "failed_verification")
        if state not in {"completed_verified", "completed_partial"}:
            trusted = {}
            state = "failed_verification"
        return StageValidation(
            state == "completed_verified",
            trusted,
            state,
            tuple(verification.get("issues", [])),
            {"verification": verification, "local_corrections": corrections},
        )

    compatibility_artifacts = {
        "growth-opportunities": ("growth-opportunities", "增长机会", "Growth Opportunities"),
        "counter-analysis": ("counter-analysis", "反方审查", "Counter-analysis"),
        "forecast-scenarios": ("forecast-scenarios", "长期经营情景", "Long-term Operating Scenarios"),
    }

    def json_checkpoint(payload: dict[str, Any]) -> dict[str, Any]:
        # SQLite JSON round-tripping turns tuples into lists. Normalize
        # before artifact identity generation so replayed checkpoints are
        # byte/shape stable when an immutable record is written again.
        return json.loads(json.dumps(payload, ensure_ascii=False, sort_keys=True))

    def persist_candidate(spec, input_digest, candidate):
        workflow._check_cancelled()
        payload = candidate_checkpoint(
            spec,
            input_digest,
            candidate,
            execution_fingerprint=fingerprints[spec.stage_id],
        )
        workflow._save(
            run,
            "stage-candidate",
            spec.stage_id,
            json_checkpoint(payload),
            agent_id="research-execution",
        )

    def persist_result(result: StageResult) -> None:
        nonlocal publication
        workflow._check_cancelled()
        spec = registry.get(result.stage_id)
        if (options or {}).get("question_packets") and spec.stage_id in {
                "business-analyst", "financial-analyst", "growth-opportunities",
                "source-industry-analysis", "accounting-risk-analyst"}:
            from ..research_content_flow import accepted_source_nodes
            request_journal.record_base_progress(spec.stage_id, request_generations[spec.stage_id],
                                                 len(accepted_source_nodes(result.validation)))
        previous_generation = next((item.get("content", {}).get("generation", 0) for item in reversed(saved_artifacts)
            if item.get("artifact_type") == "stage-checkpoint" and item.get("title") == result.stage_id), None)
        if previous.get(result.stage_id) == result and previous_generation == request_generations[result.stage_id]:
            workflow._set_agent_state(spec.stage_id if spec.stage_id in SOURCE_ANALYSIS_STAGES else spec.role,
                result.validation.state)
            return  # same committed result, not a new compatibility/proof/report generation
        payload = json_checkpoint(completed_checkpoint(result))
        payload["generation"] = request_generations[result.stage_id]
        # The durable verifier and executor publish the same immutable object.
        # A second artifact identity would duplicate proof/snapshot commits.
        workflow.storage.save_artifact(ResearchArtifact(
            checkpoint_artifact_id(run.run_id, payload), run.run_id, "stage-checkpoint", spec.stage_id,
            payload, model_id=result.execution_fingerprint, agent_id="research-execution"))
        _save_stage_flow(workflow, run, result, context.evidence, request_generations[result.stage_id])
        state = result.validation.state
        workflow._set_agent_state(spec.stage_id if spec.stage_id in SOURCE_ANALYSIS_STAGES else spec.role, state)
        if (
            result.stage_id == "final-synthesis"
            and isinstance(result.candidate, dict)
            and result.candidate.get("_provider_retryable") is True
        ):
            workflow._set_agent_state(spec.role, "waiting_retryable")
        record = result.validation.record
        verification = record.get("verification", record) if isinstance(record, dict) else {}
        if result.stage_id in base_ids or (compact and result.stage_id in {
                "accounting-risk-analyst", *SOURCE_ANALYSIS_STAGES}):
            workflow._save(
                run,
                "agent-analysis",
                result.stage_id,
                {
                    "result": result.candidate,
                    "verification": verification,
                    "trusted_state": state,
                },
                agent_id=result.stage_id,
            )
        elif result.stage_id in compatibility_artifacts:
            artifact_type, chinese, english = compatibility_artifacts[result.stage_id]
            content = dict(result.validation.trusted_output)
            content["_audit"] = {
                "result": result.candidate,
                "verification": verification,
            }
            workflow._save(
                run,
                artifact_type,
                workflow._report_text(chinese, english),
                content,
                agent_id=spec.role,
            )
        if result.error_code or state in {"needs_action", "failed_verification"}:
            code = result.error_code or (
                result.validation.issues[0] if result.validation.issues else "MODEL_RESPONSE_INVALID"
            )
            retryable = result.retryable or state == "failed_verification" or (
                isinstance(record, dict) and record.get("provider_retryable") is True)
            legacy_stage = {
                "growth-opportunities": "growth-opportunities",
                "counter-analysis": "counterarguments",
                "forecast-scenarios": "scenarios",
                "final-synthesis": "synthesis",
            }.get(result.stage_id, result.stage_id)
            workflow._save(
                run,
                "stage-outcome",
                workflow._report_text("研究阶段未完成", "Research stage incomplete"),
                {
                    "stage": legacy_stage,
                    "generation": request_generations[result.stage_id],
                    "agent_id": spec.role,
                    "outcome": "waiting_retryable" if retryable else "needs_action",
                    "error_code": code,
                    "retryable": retryable,
                    "next_action": "resume_failed_model_stages",
                },
                agent_id="research-continuity",
            )
        # A local-only operation already has a readable published report.
        # Commit changed stage proofs now, then assemble once at graph finish;
        # do not re-assemble/re-verify all old chapters after each reused role.
        # Source-prefetch targets likewise cannot publish a full report here,
        # and final-synthesis immediately publishes the full research-report.
        if stage_targets is not None or getattr(workflow, "local_revalidation", False) or result.stage_id == "final-synthesis":
            return
        from ..report_content import assemble_trusted_report_payload
        local_payload = assemble_trusted_report_payload(
            workflow.storage.read_research_working_set(run.run_id, proof_only=True),
            run_id=run.run_id, input_digest=publication.input_digest)
        if local_payload is not None and stage_targets is None:
            local_payload["research_coverage_contract"] = bindings.coverage_version
            local_report = workflow._artifact(run, "research-report",
                workflow._report_text("已验证的阶段研究", "Verified stage research"), local_payload,
                agent_id="local-report-assembly")
            publication = workflow.storage.publish_research_progress(
                publication, local_report, cancel_check=workflow.cancel_check)

    validate_candidate = validate

    if (options or {}).get("question_packets"):
        def observe_base_candidate(stage, generation, candidate):
            from ..research_content_flow import accepted_source_nodes
            if stage not in {"business-analyst", "financial-analyst"} or candidate.get("_response_error"):
                return
            validation = validate_with_assertions(lambda: validate_candidate(registry.get(stage), candidate, stage_inputs[stage]),
                                                  stage_id=stage, journal=request_journal)
            count = len(accepted_source_nodes(validation))
            if count:
                request_journal.record_base_progress(stage, generation, count)
        request_journal.observe_base_candidate = observe_base_candidate

    def validate(spec, candidate, frozen_inputs):
        # DurableStageVerifier remains zero-provider. Reuse only source-bound
        # semantic observations already received through the request journal.
        return validate_with_assertions(lambda: validate_candidate(spec, candidate, frozen_inputs),
            stage_id=spec.stage_id, journal=request_journal)

    def produce(spec, frozen_inputs, dependencies):
        if spec.stage_id in compilation_errors:
            raise compilation_errors[spec.stage_id]
        with workflow._bind_request_journal(request_journal), request_journal.bind(spec.stage_id, request_generations[spec.stage_id]):
            return produce_unbound(spec, frozen_inputs, dependencies)

    produce_scoped = produce

    def produce(spec, frozen_inputs, dependencies):
        if spec.handler_id != COMPACT_LOCAL_HANDLER and fingerprints[spec.stage_id] != workflow.model_config.public_id:
            # Revalidation may reveal a changed dependency after planning.
            # Never charge a new provider under an old model/request identity.
            raise ProviderError("Stage configuration needs a fresh recovery plan",
                                code="MODEL_STAGE_CONFIGURATION_REPLAN_REQUIRED")
        return produce_scoped(spec, frozen_inputs, dependencies)

    deferred_assertions = {}

    def prepare_wave(entries):
        if options and not request_journal.independent_review:
            return
        if not compact:
            _prepare_assertion_wave(workflow, request_journal, request_generations, validate_candidate, entries)
            return
        deferred_assertions.update({spec.stage_id: (spec, candidate, scoped)
                                    for spec, candidate, scoped in entries})
        if "final-synthesis" in deferred_assertions and not getattr(workflow, "local_revalidation", False):
            for stage_id, result in previous.items():
                if result.has_candidate and stage_id not in deferred_assertions:
                    deferred_assertions[stage_id] = (registry.get(stage_id), result.candidate, stage_inputs[stage_id])
            review_entries = [entry for entry in deferred_assertions.values()
                              if not options or entry[0].stage_id in {"counter-analysis", "final-synthesis"}]
            _prepare_assertion_wave(workflow, request_journal, request_generations, validate_candidate, review_entries)

    verifier = DurableStageVerifier(workflow.storage, run.run_id, cancel_check=workflow.cancel_check,
                                    validation_policy_version=_local_validation_policy(bindings),
                                    request_generations=request_generations)
    executor = StageExecutor(
        {"model-analysis": produce, COMPACT_LOCAL_HANDLER: produce},
        {
            "research-evidence-v1": validate,
            "growth-evidence-v1": validate,
            "scenario-evidence-v1": validate,
            "report-coverage-v1": validate,
        },
        checkpoint=persist_result,
        candidate_checkpoint=persist_candidate,
        candidate_wave_preparer=prepare_wave,
        # Assigned originals use independent lanes, even when two roles
        # belonged to the same older, unassigned prefix family.
        dispatch_group=lambda spec: spec.stage_id if not spec.depends_on else packet_dispatch_group(spec),
        timing_observer=request_journal.record_stage_timing,
        candidate_verifier=verifier,
        local_handlers=frozenset({COMPACT_LOCAL_HANDLER}),
        cancel_check=workflow.cancel_check,
        progress=progress,
    )
    try:
        if review_only:
            entries = [(registry.get(stage), previous[stage].candidate, stage_inputs[stage])
                       for stage in ("final-synthesis", "counter-analysis")
                       if stage in previous and previous[stage].has_candidate]
            if not any(spec.stage_id == "final-synthesis" for spec, _, _ in entries):
                raise ValueError("RESEARCH_REVIEW_CANDIDATE_MISSING")
            _prepare_assertion_wave(workflow, request_journal, request_generations, validate_candidate, entries)
            refreshed = dict(previous)
            for spec in registry.stages:
                prior = previous.get(spec.stage_id)
                if prior is None or not prior.has_candidate:
                    continue
                checked = verifier(spec, prior.input_digest, prior.candidate, prior.execution_fingerprint,
                    lambda candidate: replace(prior, validation=validate(spec, candidate, stage_inputs[spec.stage_id])))
                if checked != prior:
                    persist_result(checked)
                    refreshed[spec.stage_id] = checked
            return refreshed, publication
        graph = executor.execute(
            registry,
            inputs,
            previous=previous,
            invalidated=tuple(invalidated),
            max_workers=2 if workflow.parallel_agents else 1,
            execution_fingerprint=workflow.model_config.public_id,
            execution_fingerprints=fingerprints,
            propagate_invalidation=False,
            local_only=bool(getattr(workflow, "local_revalidation", False)),
            local_stage_ids=local_prerequisites,
            revalidation_candidates=(local_candidates
                if getattr(workflow, "local_revalidation", False) or target in {"model-stages", ""} or local_prerequisites else None),
            stage_inputs=stage_inputs,
            targets=stage_targets,
        )
        if (compact and deferred_assertions and not getattr(workflow, "local_revalidation", False)
                and (stage_targets is None or "final-synthesis" in deferred_assertions)):
            if "final-synthesis" not in deferred_assertions:
                # A failed synthesis must not prevent independent complete
                # chapters from receiving the proofs they already earned.
                review_entries = [entry for entry in deferred_assertions.values()
                                  if not options or entry[0].stage_id == "counter-analysis"]
                _prepare_assertion_wave(workflow, request_journal, request_generations, validate_candidate, review_entries)
            for stage_id, result in graph.items():
                if stage_id == "final-synthesis" or not result.has_candidate or (result.validation.passed and not options):
                    continue
                spec = registry.get(stage_id)

                def verify_received(candidate):
                    checked = validate(spec, candidate, stage_inputs[stage_id])
                    if (candidate.get("_output_incomplete") or
                            str(candidate.get("_response_meta", {}).get("finish_reason", "")).lower()
                            in {"length", "max_tokens", "max_output_tokens"}):
                        return result
                    return replace(result, validation=checked, error_code="" if checked.passed else result.error_code)

                refreshed = verifier(spec, result.input_digest, result.candidate, result.execution_fingerprint,
                                     verify_received)
                if refreshed != result:
                    persist_result(refreshed)
                    graph[stage_id] = refreshed
        return graph, publication
    except StageExecutionCancelled as exc:
        raise bindings.cancelled_error() from exc


