"""Source packets and output ownership for the four-producer official graph."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from copy import deepcopy

from ..research_coverage import obligation_production_plan
from ..research_calculations import prove_calculation
from ..financial_comparatives import comparison_binding
from ..research_materials import TOPIC_PARTITION, usable_disclosure
from .reference_aliases import iter_citations
from .request_planning import RoleRequestMaterials
from .source_compiler import FrozenSourceContext, read_source_context, source_evidence_closure


OWNED_SECTIONS = {
    "financial-analyst": ("financial_quality", "balance_sheet"),
    "accounting-risk-analyst": ("accounting_risk", "management_and_capital_allocation"),
    "business-analyst": ("business_model", "competitive_position", "existing_growth_engines"),
    "source-industry-analysis": ("industry_changes_and_value_allocation",),
    "growth-opportunities": ("growth_opportunities",),
    "counter-analysis": ("counterarguments", "invalidation_conditions"),
    "source-risk-analysis": ("source_risk_review",),
    "forecast-scenarios": ("scenarios",),
    "final-synthesis": ("executive_summary", "thesis", "invalidation_conditions", "leading_indicators",
                        "unresolved_questions", "evidence_and_methodology"),
}
TOPICS = {
    "financial-analyst": ("audit_disclosures", "mda_disclosures", "risk_disclosures"),
    "business-analyst": ("business_disclosures", "mda_disclosures", "risk_disclosures"),
    "counter-analysis": ("risk_disclosures", "audit_disclosures", "business_disclosures"),
    "final-synthesis": ("risk_disclosures", "mda_disclosures"),
}

QUESTION_TERMS = {
    "audit_disclosures": ("restat", "impairment", "audit", "重述", "减值", "审计"),
    "mda_disclosures": ("utilization", "capacity", "cash flow", "产能", "利用率", "现金流"),
    "business_disclosures": ("segment", "customer", "competition", "产品", "客户", "竞争", "分部"),
    "risk_disclosures": ("concentration", "restriction", "substitut", "集中", "限制", "替代"),
}


def _source_priority(topic, row):
    text = str(row.get("raw_text") or row.get("excerpt") or row.get("text") or "").casefold()
    return (
        sum(term in text for term in QUESTION_TERMS[topic]),
        str(row.get("filed", row.get("filing_date", ""))),
        str(row.get("evidence_id", "")),
    )


def question_source_priority(row, requests):
    text = str(row.get("raw_text") or row.get("excerpt") or row.get("text") or "").casefold()
    questions = " ".join(str(request.get("question") or "") for request in requests).casefold()
    terms = set(re.findall(r"[a-z][a-z0-9_-]{3,}", questions))
    for phrase in re.findall(r"[\u3400-\u9fff]{2,}", questions):
        terms.update(phrase[index:index + 2] for index in range(len(phrase) - 1))
    return (sum(term in text for term in terms),
            str(row.get("end_date") or row.get("filed") or row.get("filing_date") or ""),
            str(row.get("source_url") or ""), text)


def _fact_series(facts, source_index):
    fields = ("fiscal_year", "fiscal_period", "start_date", "end_date", "value")
    grouped = {}
    for row in facts:
        identity = (*[row.get(field) for field in ("concept", "unit", "currency", "scope")],
                    json.dumps(row.get("dimensions") or {}, ensure_ascii=False, sort_keys=True))
        if not row.get("fact_id"):
            continue
        evidence_id = "fact:" + row["fact_id"]
        source = source_index.get(evidence_id, {})
        location = source.get("locator") or source.get("source_page") or source.get("page")
        grouped.setdefault(identity, []).append({"evidence_id": evidence_id,
            **{field: row.get(field) for field in fields},
            **({"source_location": location} if location is not None else {}),
            **({"source_document": source["title"]} if source.get("title") else {})})
    return [
        {"concept": concept, "unit": unit, "currency": currency, "scope": scope,
         "dimensions": json.loads(dimensions), "periods": values}
        for (concept, unit, currency, scope, dimensions), values in grouped.items()]


def _comparisons(facts):
    records = {row["fact_id"]: row for row in facts if row.get("fact_id")}
    relevant = [row for row in records.values()
                if not row.get("dimensions") and row.get("concept") in
                   {"revenue", "net_income", "operating_cash_flow"}]
    comparisons = []
    for now in relevant:
        if now.get("usage_status") == "comparator":
            continue
        comparison = comparison_binding(now, relevant)
        before = records.get(comparison.prior_fact_id)
        if comparison.status != "available" or before is None:
            continue
        formula = now["concept"] + "_growth"
        inputs = {"current": "fact:" + now["fact_id"], "previous": "fact:" + before["fact_id"]}
        evidence = [{**row, "kind": "financial_fact", "evidence_id": ref}
                    for row, ref in zip((now, before), inputs.values())]
        proof = prove_calculation({"concept": formula, "formula": formula, "unit": "ratio",
                                   "inputs": inputs, "evidence_ids": list(inputs.values())},
                                  evidence, derive_value=True)
        if not proof.record:
            continue
        comparisons.append({"concept": now["concept"], "period": now["fiscal_period"], "inputs": inputs,
                            "comparison_basis": comparison.source,
                            "year_over_year": proof.record["value"]})
    return comparisons


def focus_context(context_json, stage_id, required=(), *, options=None):
    """Select whole original units by question and keep all cited dependencies."""
    context = read_source_context(context_json)
    if options and options.get("question_packets") and stage_id in {"counter-analysis", "final-synthesis"}:
        from .base_questions import downstream_reading
        return FrozenSourceContext(downstream_reading(context, required))
    if (options and options.get("question_packets") and not required
            and stage_id in {"business-analyst", "financial-analyst"}):
        from .base_questions import first_reading
        return FrozenSourceContext(first_reading(context, stage_id))
    explicit = set(required)
    required_facts = {identity.removeprefix("fact:") for identity in explicit}
    facts = context.get("facts", ())
    financial_years = sorted({row["fiscal_year"] for row in facts
        if type(row.get("fiscal_year")) is int}, reverse=True)
    business_facts = {"revenue", "cost_of_revenue", "operating_income", "gross_profit"}
    selected_years = set(financial_years[:3] if stage_id == "financial-analyst" else financial_years[:2])
    selected_facts = [row for row in facts if row.get("fact_id") in required_facts
                      or (row.get("fiscal_year") in selected_years and (stage_id != "business-analyst"
                          or row.get("concept") in business_facts))]
    if options:
        selected_facts = [row for row in facts if row.get("fact_id") in required_facts
            or stage_id == "financial-analyst"
            or row.get("concept") in business_facts | {"net_income", "operating_cash_flow", "capital_expenditure"}]
    if options and options.get("evidence_to_report"):
        core_history = {"revenue", "cost_of_revenue", "net_income", "operating_cash_flow", "capital_expenditure"}
        core_recent = core_history | {"assets", "liabilities", "equity", "total_equity", "operating_income",
            "parent_net_income", "reported_roe", "inventory", "accounts_receivable", "accounts_payable",
            "cash_and_equivalents", "short_term_debt", "long_term_debt", "goodwill", "share_repurchase",
            "shareholder_dividends_paid", "finance_interest_income", "finance_interest_expense"}
        selected_facts = [row for row in selected_facts if row.get("fact_id") in required_facts
            or (stage_id == "financial-analyst" and not row.get("dimensions") and
                (row.get("concept") in core_history or row.get("concept") in core_recent and
                 row.get("fiscal_year") in selected_years))
            or (stage_id != "financial-analyst" and not row.get("dimensions") and row.get("fiscal_year") in selected_years)]
    selected_fact_ids = {row.get("fact_id") for row in selected_facts}
    questions = TOPICS[stage_id]
    selections = {topic: [] for topic in questions}
    evidence = []
    optional = []
    material_gaps = []
    explicit_topics = Counter()
    for row in context.get("evidence", ()):
        evidence_id = str(row.get("evidence_id", ""))
        topic = TOPIC_PARTITION.get(str(row.get("topic") or str(row.get("title", "")).split(" · ")[-1]),
                                   "other_disclosures")
        if (evidence_id in explicit or (not options and evidence_id.removeprefix("fact:") in selected_fact_ids)
                or (row.get("dimensions") and row.get("fiscal_year") in selected_years
                    and stage_id in {"financial-analyst", "business-analyst"})):
            evidence.append(row)
            if options and options.get("delivery") and topic in selections and usable_disclosure(row):
                selections[topic].append(evidence_id)
                explicit_topics[topic] += 1
            continue
        if row.get("kind") == "material_gap":
            material_gaps.append(row)
            continue
        if not usable_disclosure(row):
            continue
        if topic in selections:
            optional.append((topic, row))
    optional.sort(key=lambda item: (str(item[1].get("filed", item[1].get("filing_date", ""))),
                                    str(item[1].get("source_url", ""))), reverse=True)
    if options:
        if options.get("delivery"):
            optional.sort(key=lambda item: question_source_priority(item[1],
                ({"question": " ".join(QUESTION_TERMS[item[0]])},)), reverse=True)
        else:
            optional.sort(key=lambda item: _source_priority(*item), reverse=True)
        # Give an earlier explanation a chance to accompany a later change
        # when ranking by topic would otherwise select only recent filings.
        long_window = options["intensity"] != "brief"
        early = {}
        if long_window:
            dated = [(topic, row) for topic, row in optional if row.get("filed") or row.get("filing_date")]
            for topic, row in sorted(dated, key=lambda item: str(item[1].get("filed") or item[1].get("filing_date"))):
                early.setdefault(topic, row)
        front = [(topic, row) for topic, row in optional if early.get(topic) is row]
        if not options.get("delivery"):
            optional = front + [(topic, row) for topic, row in optional if early.get(topic) is not row]
    library_counts = Counter(topic for topic, _ in optional) + explicit_topics
    per_topic = {"brief": 2, "standard": 4, "deep": 6}[options["intensity"]] if options else 5
    represented = Counter()
    total_bytes = 0
    for topic, row in optional:
        document = row.get("accession_number") or row.get("source_url") or row.get("title")
        key = (topic, document)
        size = len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode())
        if (represented[key] >= 2 or len(selections[topic]) >= per_topic
                or total_bytes + size > 120_000):
            continue
        evidence.append(row)
        selections[topic].append(row["evidence_id"])
        represented[key] += 1
        total_bytes += size
    if not any(selections.values()):
        fallback = next((row for row in context.get("evidence", ()) if usable_disclosure(row)
                        and len(json.dumps(row, ensure_ascii=False).encode()) <= 40_000), None)
        if fallback is not None and fallback not in evidence:
            evidence.append(fallback)
    scoped = {
        **{key: value for key, value in context.items() if key not in {
            "source_reader_roles", "source_reader_stages", "repair_observations"}},
        "facts": selected_facts,
        "evidence": [*evidence, *material_gaps],
        "local_research_questions": [{"topic": topic, "source_ids": selections[topic],
            "availability": "provided" if selections[topic] else "no_matching_original_in_packet"}
            for topic in questions],
    }
    if stage_id == "business-analyst":
        scoped["metrics"] = [{key: row[key] for key in row
            if key in {*business_facts, "fiscal_year", "fiscal_period", "period_end",
                       "revenue_growth", "gross_margin", "operating_margin", "currency"}}
            for row in scoped.get("metrics", ())]
        scoped.pop("latest_interim_metrics", None)
        scoped.pop("valuation", None)
        scoped.pop("valuation_gaps", None)
        scoped.pop("market_snapshot", None)
    if options:
        scoped["facts"] = [row for row in selected_facts if row.get("fact_id") in required_facts]
        source_index = {item.get("evidence_id"): item for item in context.get("evidence", ())}
        closure = source_evidence_closure(context, {item["evidence_id"] for item in evidence if usable_disclosure(item)})
        included = {item.get("evidence_id") for item in scoped["evidence"]}
        scoped["evidence"].extend(source_index[key] for key in sorted(closure - included)
                                  if key in source_index and source_index[key].get("kind") != "financial_fact")
        contracted_ids = {row.get("fact_id") for row in selected_facts}
        segments = [row for row in scoped["evidence"] if row.get("kind") == "financial_fact"
                    and row.get("dimensions") and row.get("fact_id") not in contracted_ids]
        scoped["admitted_financial_history"] = _fact_series([*selected_facts, *segments], source_index)
        scoped["comparable_periods"] = _comparisons(selected_facts)
        for question in scoped["local_research_questions"]:
            topic = question["topic"]
            question["library_sources"] = library_counts[topic]
            question["available_but_not_selected"] = max(0, library_counts[topic] - len(selections[topic]))
            if not question["source_ids"]:
                question["availability"] = "available_but_not_selected" if library_counts[topic] else "missing_in_library"
        scoped["research_depth"] = options["intensity"]
        if options.get("evidence_to_report"):
            # Send a fact series or an explicit source closure. Do not repeat
            # per-metric proof records, rejected alternatives, and comparators.
            excluded = {"money_metadata", "comparison_versions", "restated_comparisons", "comparison_fact_ids", "comparison_bindings"}
            for field in ("metrics", "interim_metrics", "latest_interim_metrics"):
                if isinstance(scoped.get(field), (tuple, list)):
                    scoped[field] = [{key: value for key, value in row.items() if key not in excluded}
                                     for row in scoped[field] if isinstance(row, dict)]
                elif isinstance(scoped.get(field), dict):
                    scoped[field] = {key: value for key, value in scoped[field].items() if key not in excluded}
        if options.get("delivery") and explicit:
            sent = {row.get("evidence_id") for row in scoped["evidence"]}
            sent.update("fact:" + str(row["fact_id"]) for row in selected_facts if row.get("fact_id"))
            scoped["requested_evidence"] = {"provided_ids": sorted(explicit & sent),
                                            "missing_ids": sorted(explicit - sent)}
    return FrozenSourceContext(scoped)


def source_bound_candidate(value, known):
    """Do not forward orphaned source IDs as research premises."""
    if isinstance(value, list):
        return [child for item in value if (child := source_bound_candidate(item, known)) is not None]
    if not isinstance(value, dict):
        return value
    if any(len(path) == 1 and identity not in known for path, identity in iter_citations(value)):
        return None
    return {key: child for key, item in value.items()
            if (child := source_bound_candidate(item, known)) is not None}


def split_candidate(stage_id, candidate):
    """Project one producer's explicit section and claims into its durable duty."""
    sections = OWNED_SECTIONS[stage_id]
    if candidate.get("_response_error"):
        return {key: deepcopy(value) for key, value in candidate.items() if key.startswith("_")}
    assigned = candidate.get("assigned_role_outputs")
    if isinstance(assigned, dict) and isinstance(assigned.get(stage_id), dict):
        return _promote_owned_section_claims(deepcopy(assigned[stage_id]), sections)
    if stage_id == "final-synthesis":
        return deepcopy(candidate)
    projected = {key: deepcopy(candidate[key]) for key in sections if key in candidate}
    if stage_id == "growth-opportunities" and not isinstance(assigned, dict) and "opportunities" in candidate:
        # A projected duty can be validated again after a checkpoint or retry.
        # Its canonical array belongs to this duty alongside the summary.
        projected["opportunities"] = deepcopy(candidate["opportunities"])
    claims = candidate.get("claims")
    if isinstance(claims, list):
        # Old flat candidate formats have no explicit duty boundaries, so
        # their root claims remain stage-scoped as before. If explicit sibling
        # duties are present, keep only claims clearly tied to this projection.
        if isinstance(assigned, dict) and assigned:
            section_claim_ids = {
                claim_id
                for section in sections
                for claim_id in (projected.get(section, {}).get("claim_ids", ())
                                 if isinstance(projected.get(section), dict) else ())
                if isinstance(claim_id, str)
            }
            projected["claims"] = [deepcopy(claim) for claim in claims
                if isinstance(claim, dict)
                and (claim.get("section_id") in sections
                     or isinstance(claim.get("claim_id"), str) and claim.get("claim_id") in section_claim_ids)]
        else:
            projected["claims"] = deepcopy(claims)
    return _promote_owned_section_claims(projected, sections)


def _promote_owned_section_claims(projected, sections):
    """Move claims carried by an owned target into its same duty, once."""
    claims = projected.get("claims")
    combined = list(claims) if isinstance(claims, list) else []
    had_claims = isinstance(claims, list)
    for section in sections:
        value = projected.get(section)
        if not isinstance(value, dict):
            continue
        section_claims = value.pop("claims", None)
        if isinstance(section_claims, list):
            had_claims = True
            for claim in section_claims:
                combined.extend(_legacy_section_claims(claim, section))
    if not had_claims:
        return projected
    unique = []
    seen = set()
    for claim in combined:
        identity_value = claim
        if isinstance(claim, dict):
            identity_value = {key: value for key, value in claim.items() if key != "claim_id"}
        try:
            identity = json.dumps(identity_value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            identity = None
        if identity is not None and identity in seen:
            continue
        if identity is not None:
            seen.add(identity)
        unique.append(claim)
    projected["claims"] = unique
    return projected


def _legacy_section_claims(value, section):
    """Convert nested quote/inference receipts into the verifier's claim shape."""
    if not isinstance(value, dict):
        return [value]
    if not (isinstance(value.get("quote"), str) or isinstance(value.get("inference"), str)):
        return [value]
    refs = value.get("evidence_ids")
    refs = deepcopy(refs) if isinstance(refs, list) else []
    claims = []
    for kind in ("quote", "inference"):
        text = value.get(kind)
        if not isinstance(text, str) or not text.strip():
            continue
        # The text and source references remain byte-for-byte unchanged; only
        # the old envelope is projected into the current verifier contract.
        identity = json.dumps([section, kind, text, refs], ensure_ascii=False,
                              sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
        claims.append({"claim_id": f"legacy-{digest}", "section_id": section,
                       "kind": kind, "text": text, "evidence_ids": deepcopy(refs)})
    return claims or [value]


def recover_bound_section_claims(stage_id, candidate, trusted):
    """Re-present independently cited claims when a mixed paragraph failed verification.

    The caller runs the normal evidence verifier over the resulting projection.
    A claim link alone cannot confer trust on the discarded paragraph.
    """
    claims = candidate.get("claims")
    if not isinstance(claims, list):
        return None
    replacements = {}
    for section in OWNED_SECTIONS.get(stage_id, ()):
        if trusted.get(section):
            continue
        original = candidate.get(section)
        ids = original.get("claim_ids", []) if isinstance(original, dict) else []
        leaves = []
        for claim in claims:
            if not isinstance(claim, dict) or claim.get("kind") not in {"inference", "risk"}:
                continue
            owner = claim.get("section_id")
            if owner != section and (owner or not isinstance(ids, list) or claim.get("claim_id") not in ids):
                continue
            if (isinstance(claim.get("text"), str) and claim["text"].strip()
                    and isinstance(claim.get("evidence_ids"), list) and claim["evidence_ids"]):
                leaves.append({"summary": claim["text"], "evidence_ids": claim["evidence_ids"]})
        if leaves:
            replacements[section] = leaves
    return {**candidate, **replacements} if replacements else None


def request_packet(spec, frozen_inputs, dependencies, full_context, local_stages, *, options=None):
    from ..research import _synthesis_prior_artifacts
    duties = [spec.stage_id, *(stage for stage, owner in local_stages.items() if owner == spec.stage_id)]
    known = set(frozen_inputs["available"]) | {row["fact_id"]
        for row in read_source_context(full_context).get("facts", ()) if row.get("fact_id")}
    premises = {key: source_bound_candidate(split_candidate(key, value), known) or {}
                for key, value in dependencies.items() if key in OWNED_SECTIONS}
    if spec.stage_id == "final-synthesis":
        prior = _synthesis_prior_artifacts({"analyses": premises,
            "dependency_gaps": dependencies.get("_dependency_gaps")}, {}, {}, {})
    else:
        prior = {"candidate_analyses_for_review": premises,
                 "dependency_gaps": dependencies.get("_dependency_gaps", [])}
    if spec.stage_id == "counter-analysis":
        prior["review_instruction"] = ("Independently challenge the candidate analyses using the original evidence. "
            "Test alternatives, identify falsifiers, and construct separate bear, base and bull scenarios. "
            "Candidate analyses are unverified and do not constitute evidence.")
    elif spec.stage_id == "final-synthesis":
        basis = ("Use the accepted stage conclusions and open disagreements as the starting point. "
                 if options and options.get("delivery") else "Candidate analyses still require independent verification. ")
        prior["review_instruction"] = (basis
            + "State the thesis invalidation conditions explicitly from the independent counter-analysis. "
            "Keep opposing cases and report-specific gaps explicit. Do not invent or override engine valuations.")
    if spec.stage_id != "final-synthesis":
        prior["compact_output_contract"] = {
            "instruction": "Return assigned_role_outputs indexed by duty ID. Each duty has its own section objects and its own source-bound claims. No prose outside JSON.",
            "duties": {stage: {"sections": list(OWNED_SECTIONS[stage]), "obligations": [
                item for item in obligation_production_plan()
                if any(path.split(".")[0] in OWNED_SECTIONS[stage] for path in item["report_paths"])]}
                for stage in duties},
        }
    if options:
        prior["research_depth_contract"] = {
            "intensity": options["intensity"],
            "instructions": (
                "Lead with what changed, why it matters, and what would invalidate it. "
                "Write each material judgment with its citation, reasoning, limitation or counterexample, "
                "and monitoring signal. Distinguish accounting history from available management explanation. "
                "Use fact IDs and supported formula input IDs; do not guess a year-over-year base. "
                "Cite both comparable periods for a quantitative change. Mark an unavailable base and omit its rate. "
                "Use separate fact, calculation and analysis objects; never put an uncited factual assertion in analysis."
            ),
        }
        if options.get("question_packets") and spec.stage_id in {"financial-analyst", "business-analyst"}:
            prior["base_question_packet"] = True
        elif options.get("question_packets"):
            prior["downstream_question"] = spec.stage_id
        if options.get("delivery"):
            prior["research_depth_contract"]["conclusion_nodes"] = (
                "Give each distinct judgment one claim ID, body, purpose, source references and "
                "scope if needed. Link it from the corresponding section with claim_ids. "
                "List monitoring actions separately from historical assertions.")
        if options.get("evidence_to_report") and spec.stage_id in {"financial-analyst", "final-synthesis"}:
            prior["research_depth_contract"]["cash_flow_explanation"] = (
                "When earnings and cash flow diverge, seek the cash-flow reconciliation or management movement "
                "explanation for the same period. Cite the specific line showing the driver. If none is supplied, "
                "identify the specific working-capital or noncash reconciliation lines to check and label the cause unresolved.")
        if options["intensity"] == "deep":
            prior["research_depth_contract"]["follow_up"] = (
                "Identify a disputed question capable of changing the thesis. If more original material can "
                "resolve it, return a material request with question, fields, topic or evidence IDs, "
                "expected_new_evidence and stop_condition. Stop when no new support is available."
            )
        elif options["intensity"] == "brief":
            prior["research_depth_contract"]["delivery"] = (
                "Deliver a concise research brief with company-specific drivers, key figures, principal "
                "counterarguments and evidence gaps. Include explicit invalidation conditions. "
                "For the final writer override the full report template with this brief scope."
            )
    cited = {identity for _, identity in iter_citations(prior)}
    scoped = focus_context(full_context, spec.stage_id, cited, options=options) if cited else frozen_inputs["context_json"]
    schema = ("research-brief-v1" if options and options["intensity"] == "brief"
              and spec.stage_id == "final-synthesis" else None)
    return RoleRequestMaterials(spec.role, scoped, prior, output_schema=schema)
