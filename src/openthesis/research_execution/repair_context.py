"""Dependency-complete reading view for a named repair, not a prompt append."""
from __future__ import annotations

from copy import deepcopy
import json


_PARTITIONS = {
    "business_model": {"business_disclosures", "mda_disclosures"},
    "competitive_position": {"business_disclosures", "mda_disclosures"},
    "existing_growth_engines": {"quantitative_facts", "business_disclosures", "mda_disclosures"},
    "growth_opportunities": {"quantitative_facts", "business_disclosures", "mda_disclosures"},
    "opportunities": {"quantitative_facts", "business_disclosures", "mda_disclosures"},
    "financial_quality": {"quantitative_facts", "audit_disclosures", "mda_disclosures"},
    "balance_sheet": {"quantitative_facts", "audit_disclosures"},
    "accounting_risk": {"quantitative_facts", "audit_disclosures", "mda_disclosures"},
    "management_and_capital_allocation": {"quantitative_facts", "audit_disclosures", "mda_disclosures"},
    "industry_changes_and_value_allocation": {"quantitative_facts", "business_disclosures", "mda_disclosures"},
    "scenarios": {"quantitative_facts", "business_disclosures", "mda_disclosures"},
}


def scenario_source_ids(context):
    ids = set()
    for row in context.get("accepted_facts", ()):
        if (isinstance(row, dict) and isinstance(row.get("fact_id"), str)
                and row.get("concept") and row.get("value") is not None):
            ids.add(row["fact_id"])
            if row.get("evidence_id") == "fact:" + row["fact_id"]:
                ids.add(row["evidence_id"])
    for rows in context.get("evidence_partitions", {}).values():
        for row in rows:
            if isinstance(row, dict) and (row.get("excerpt") or row.get("raw_text")) and isinstance(row.get("evidence_id"), str):
                ids.add(row["evidence_id"])
    return ids


def repair_context(prompt, fields, *, contract_version=None):
    from .reference_aliases import RequestReferenceError
    from .request_planning import RequestCompilationError
    from .request_diagnostics import compilation_diagnostic
    try:
        return _repair_context(prompt, fields, contract_version=contract_version)
    except RequestReferenceError as error:
        raise RequestCompilationError(compilation_diagnostic(error, "local-section-repair", prompt,
            {"target_fields": list(fields)})) from error


def _repair_context(prompt, fields, *, contract_version=None):
    try:
        original = json.loads(prompt)
    except (TypeError, ValueError):
        # Unstructured legacy tasks have no proven dependency boundary. Do
        # not pretend the instruction-only subset contains its source records.
        raise ValueError("MODEL_REPAIR_DEPENDENCY_BOUNDARY_UNKNOWN")
    if not isinstance(original, dict):
        raise ValueError("MODEL_REPAIR_DEPENDENCY_BOUNDARY_UNKNOWN")
    if original.get("packet_schema") == "source-question-v1":
        from .base_questions import followup
        return followup(original, fields, _PARTITIONS)
    # Repairs are independent requests. Expand path aliases against this full
    # frozen input *before* selecting partitions, so a removed sibling cannot
    # strand references into a previous request or the relocated common core.
    from .reference_aliases import _expand_request_paths, RequestReferenceError
    original = _expand_request_paths(original)
    duties = (original.get("compact_output_contract") or {}).get("duties", {})
    scenario_continuation = (
        contract_version == "official-role-continuation-v2"
        and fields == ("scenarios",)
        and original.get("agent") == "skeptical-analyst"
        and isinstance(duties, dict)
        and isinstance(duties.get("counter-analysis"), dict)
        and "counterarguments" in duties["counter-analysis"].get("sections", ())
        and isinstance(duties.get("forecast-scenarios"), dict)
        and "scenarios" in duties["forecast-scenarios"].get("sections", ())
    )
    context = deepcopy(original.get("research_context", {}))
    all_partitions = context.get("evidence_partitions", {})
    selected = {"risk_disclosures", "audit_disclosures", "other_disclosures"}
    known = all(field in _PARTITIONS for field in fields)
    if known:
        selected.update(*( _PARTITIONS[field] for field in fields))
        partitions = context.get("evidence_partitions", {})
        context["evidence_partitions"] = {key: value for key, value in partitions.items() if key in selected}
        ids = {item.get("evidence_id") for items in context["evidence_partitions"].values()
               for item in items if isinstance(item, dict)}
        context["evidence"] = [item for item in context.get("evidence", [])
                               if isinstance(item, str) and item in ids]
        if isinstance(context.get("source_blocks"), list):
            context["source_blocks"] = [item for item in context["source_blocks"] if item.get("evidence_ref") in ids]
        # Accepted facts are the compact numeric/period/unit boundary, not
        # parser audit or an ancestor report. Even a business/risk patch may
        # depend on them; retaining them avoids an unprovable dependency cut.
    result = {key: deepcopy(original[key]) for key in (
        "output_language", "output_language_instruction", "claim_contract", "request_reference_contract", "late_evidence") if key in original}
    result.update({"research_context": context, "target_fields": list(fields),
        "dependency_scope": "named_fields_and_risk_counterevidence" if known else "expanded_role_material_unknown_field_dependencies",
        "acceptance": "Return only target patches; preserve source identity, period, units and opposing evidence. Unknown facts stay unknown."})
    assigned = {duty: {"sections": [name for name in fields if name in definition["sections"]],
                       "obligations": [item for item in definition.get("obligations", ()) if any(
                           path.partition(".")[0] in fields for path in item.get("report_paths", ()))]}
                for duty, definition in duties.items() if any(name in definition["sections"] for name in fields)}
    if assigned:
        result["assigned_duties"] = assigned
    if not known or any(field in {"scenarios", "growth_opportunities", "opportunities"} for field in fields) or original.get("sectional_delivery"):
        from .analysis_references import section_dependencies
        result["prior_artifacts"] = section_dependencies(original.get("prior_artifacts", {}), fields)
        result["dependency_scope"] += ":cross_stage_findings_retained"
    if scenario_continuation:
        # The compact graph combines skeptical review and forecast output in
        # one request. Rebuild its scenario patch from period-matched facts,
        # but retain every cited upstream support/counterevidence original.
        from .base_questions import _scenario_followup_facts
        from .reference_aliases import iter_citations

        prior = result.get("prior_artifacts", {})
        cited = {identity for _path, identity in iter_citations(prior)}
        all_facts = context.get("accepted_facts", ())
        selected_facts = _scenario_followup_facts(context)

        def fact_refs(row):
            refs = {row.get("evidence_id")}
            fact_id = row.get("fact_id")
            if isinstance(fact_id, str) and fact_id:
                refs.update((fact_id, "fact:" + fact_id))
            return refs

        fact_ids = set()
        for row in all_facts:
            if isinstance(row, dict) and fact_refs(row) & cited and row.get("fact_id"):
                fact_ids.add(row["fact_id"])
        selected_fact_ids = {row.get("fact_id") for row in selected_facts}
        selected_fact_ids.update(fact_ids)
        context["accepted_facts"] = [row for row in all_facts if isinstance(row, dict)
                                      and row.get("fact_id") in selected_fact_ids]

        source_rows = {}
        for partition, rows in all_partitions.items():
            if not isinstance(rows, list):
                continue
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("evidence_id"), str):
                    source_rows.setdefault(row["evidence_id"], (partition, row))
        selected_rows = {row.get("evidence_id") for rows in context.get("evidence_partitions", {}).values()
                         for row in rows if isinstance(row, dict)}
        unavailable = set()
        for identity in cited:
            if identity in selected_rows or any(identity in fact_refs(row) for row in context["accepted_facts"]):
                continue
            match = source_rows.get(identity)
            if match is None:
                unavailable.add(identity)
                continue
            partition, row = match
            context["evidence_partitions"].setdefault(partition, []).append(deepcopy(row))
            selected_rows.add(identity)
        context["evidence"] = [item for item in original["research_context"].get("evidence", [])
                               if isinstance(item, str) and item in selected_rows]
        if isinstance(context.get("source_blocks"), list):
            context["source_blocks"] = [item for item in original["research_context"].get("source_blocks", [])
                                         if item.get("evidence_ref") in selected_rows]
        if unavailable:
            result["unavailable_originals"] = sorted(unavailable)
        result["_repair_route"] = "compact-counter-analysis-scenario-v2"
    # Include only reachable interned text. No dangling references or implicit
    # lookup into the preceding request's prompt/cache are permitted.
    registry = original.get("material_registry", {})
    references = set()
    visited = set()
    def visit(value):
        if isinstance(value, (dict, list)):
            if id(value) in visited:
                return
            visited.add(id(value))
        if isinstance(value, dict):
            if isinstance(value.get("material_ref"), str):
                references.add(value["material_ref"])
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(result)
    if references - set(registry):
        raise ValueError("MODEL_REPAIR_SOURCE_REFERENCE_UNRESOLVED")
    result["material_registry"] = {key: deepcopy(registry[key]) for key in sorted(references)}
    checked = set()
    def check(value):
        if isinstance(value, (dict, list)):
            if id(value) in checked:
                return
            checked.add(id(value))
        if isinstance(value, dict):
            if "finding_ref" in value:
                finding = result.get("prior_artifacts", {}).get("findings_registry", {}).get(value["finding_ref"])
                if not isinstance(finding, dict) or not isinstance(finding.get("text"), str):
                    raise ValueError("MODEL_REPAIR_SOURCE_REFERENCE_UNRESOLVED")
            for child in value.values():
                check(child)
        elif isinstance(value, list):
            for child in value:
                check(child)
    check(result)
    # Expanding paths was necessary for safe selection, not permission to send
    # another uncompressed copy of every admitted row in a tiny field patch.
    # The same lossless table contract applies to these independent requests.
    from .source_compiler import compact_record_table
    raw_result = dict(result)
    context = dict(context)
    context["evidence_partitions"] = dict(context.get("evidence_partitions", {}))
    result["research_context"] = context
    for key in ("accepted_facts", "repair_observations", "repair_catalog"):
        if key in context:
            context[key] = compact_record_table(context[key])
    for key, records in context.get("evidence_partitions", {}).items():
        context["evidence_partitions"][key] = compact_record_table(records)
    if "record_table_contract" in original:
        result["record_table_contract"] = original["record_table_contract"]
    from ..research_materials import intern_request_values
    result = intern_request_values(result)
    # Validate the NEW request layout with the shared addressing semantics;
    # send its compact representation, not this local expanded audit graph.
    try:
        _expand_request_paths(result)
    except RequestReferenceError as error:
        if not error.kind.startswith("invalid_record_table"):
            raise
        # The source tree was already expanded and verified before selection.
        # An optional presentation codec cannot make those originals unusable.
        # Rebuild only this local request without tables, then revalidate;
        # the caller still performs its ordinary physical/context planning.
        result = intern_request_values(raw_result)
        _expand_request_paths(result)
        result["local_compilation_recovery"] = {
            "schema": "lossless-record-recovery-v1", "same_frozen_source": True,
            "representation": "original_records", "provider_called": False}
    return result
