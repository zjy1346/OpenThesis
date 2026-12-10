"""One bounded continuation for questions still open after local verification."""
from ..providers import ProviderError
from ..research_coverage import OBLIGATIONS
from .model import SynthesisContextLimitError
from .model_output import response_refused


def _attach_named_actions(candidate, fields):
    """Offer separately cited questions and monitoring actions to the usual validator."""
    kinds = {"leading_indicators": {"indicator", "monitoring", "forecast"},
             "unresolved_questions": {"open_question", "question", "unknown"}}
    claims = candidate.get("claims")
    if not isinstance(claims, list):
        return candidate
    result = dict(candidate)
    for field in sorted(fields & kinds.keys()):
        section = result.get(field, {})
        if not isinstance(section, dict) or "items" in section:
            continue
        items = []
        for claim in claims:
            if not isinstance(claim, dict) or claim.get("section_id") != field or str(claim.get("kind")) not in kinds[field]:
                continue
            text, refs = claim.get("text"), claim.get("evidence_ids")
            if isinstance(text, str) and text.strip() and isinstance(refs, list) and refs:
                items.append({"summary": text, "evidence_ids": refs})
        if items:
            result[field] = {**section, "items": items}
    return result


def recover_verified_gaps(candidate, eligible_sections, verify, deliver, merge_claims, *, can_repair_facts=True,
                          evidence_records=None, language="zh-CN"):
    if (candidate.get("_response_error") or response_refused(candidate)
            or (candidate.get("_sectional_delivery") or {}).get("route_hold")):
        return candidate

    def assessment(result):
        return verify(result).record.get("verification", {})

    def coverage(assessment):
        return assessment.get("report_readiness", {}).get("coverage") or {}

    initial = assessment(candidate)
    before = coverage(initial)
    open_before = set(before.get("gaps", ()))
    # All questions can have substantive answers while every historical claim
    # is still unverified. Ask for a sourced observation and check it normally.
    needs_fact = (can_repair_facts and not open_before and bool(before.get("obligations"))
                  and initial.get("verified_claim_count") == 0)
    if not open_before and not needs_fact:
        return candidate
    sections = {item.obligation_id: item.paths[0] for item in OBLIGATIONS if item.paths}
    proposed = _attach_named_actions(candidate, open_before & {"leading_indicators", "unresolved_questions"})
    method_nodes = initial.get("section_validation", {}).get("nodes", ())
    if ("evidence_methodology" in open_before and evidence_records
            and not any(str(node.get("path", "")).startswith("evidence_and_methodology.")
                        and node.get("role") == "methodology" and node.get("validation_state") != "partial"
                        for node in method_nodes)):
        from .local_corrections import verified_financial_method
        method = verified_financial_method(initial, evidence_records, language)
        if method:
            proposed = {**proposed, "evidence_and_methodology": method}
    if proposed != candidate:
        revised = coverage(assessment(proposed))
        if "gaps" in revised and set(revised["gaps"]) < open_before:
            candidate, before, open_before = proposed, revised, set(revised["gaps"])
    gaps = {"claims": ["no_verifiable_claims"]} if needs_fact else {}
    for row in before["obligations"]:
        section = sections.get(row["obligation_id"])
        issues = row.get("issues", ())
        answerable = (row["state"] in {"missing_analysis", "generated_unverified"}
                      or section == "scenarios" and tuple(issues) == ("bear_base_bull_analysis_missing",))
        if (row["obligation_id"] in open_before and section in eligible_sections and answerable
                and not any("unavailable" in issue or "source_data_missing" in issue for issue in issues)):
            gaps[section] = list(issues)
    if not gaps:
        return candidate
    try:
        part = deliver(gaps)
    except (ProviderError, SynthesisContextLimitError) as exc:
        return {**candidate, "_verified_gap_delivery": {"fields": list(gaps), "code": exc.code}}
    if part.get("_response_error") or response_refused(part):
        return candidate
    from ..report_readiness import section_has_substance
    from .model_output import cutoff_response
    from ..research_response import response_parts
    body, _, _ = response_parts(part)
    issues = part.get("_output_normalization_issues") or ()
    blocked_paths = {issue["path"] for issue in issues if isinstance(issue, dict)
                     and isinstance(issue.get("path"), str)}
    cutoff = cutoff_response(part)
    if (cutoff and not blocked_paths and part.get("structured_output_valid") is not True
            or not cutoff and part.get("structured_output_valid") is False):
        return candidate

    def closed(path):
        return not any(issue == path or issue.startswith((path + ".", path + "[")) for issue in blocked_paths)

    delta = {key: body[key] for key in gaps if key != "claims" and (not cutoff or key in part) and closed("$." + key)
             and section_has_substance(key, body.get(key))}
    if not delta and not needs_fact:
        return candidate
    # Keep claims from this delivery within the same section boundary as its prose.
    claim_ids = set()
    for section in delta.values():
        if isinstance(section, dict):
            ids = section.get("claim_ids")
            if isinstance(ids, list):
                claim_ids.update(item for item in ids if isinstance(item, str))
    returned_claims = body.get("claims")
    claims = []
    if isinstance(returned_claims, list):
        claims = [claim for index, claim in enumerate(returned_claims) if isinstance(claim, dict)
                  and closed(f"$.claims[{index}]")
                  and (str(claim.get("section_id")) in delta or str(claim.get("claim_id")) in claim_ids
                       or needs_fact and claim.get("kind") in ("fact", "source_quote")
                       and claim.get("section_id") == "financial_quality"
                       and section_has_substance("financial_quality", candidate.get("financial_quality")))]
    if needs_fact and not claims:
        return candidate
    merged = {**candidate, **delta, "claims": merge_claims(candidate, {**delta, "claims": claims})}
    merged = _attach_named_actions(merged, set(delta))
    final = assessment(merged)
    after = coverage(final)
    if (needs_fact and "gaps" in after and not after["gaps"] and final.get("claim_integrity_passed") is True):
        return {**merged, "_verified_gap_delivery": {"fields": ["claims"], "closed": ["no_verifiable_claims"]}}
    if "gaps" in after and set(after["gaps"]) < open_before:
        return {**merged, "_verified_gap_delivery": {"fields": list(delta), "closed": sorted(open_before - set(after["gaps"]))}}
    return candidate
