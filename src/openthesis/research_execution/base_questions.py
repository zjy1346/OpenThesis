"""Source-bound first readings and independent, narrower follow-up questions."""
from collections import defaultdict
import math
import re

from ..financial_comparatives import capital_expenditure_context, comparison_binding
from ..research_materials import TOPIC_PARTITION, usable_disclosure
from .compiled_prompt import encode_prompt
from .reference_aliases import encode_references, reference_aliases, supplied_bindings
from .source_compiler import read_source_context


OPERATING = {"revenue", "total_operating_revenue", "cost_of_revenue", "gross_profit",
             "operating_income", "net_income", "parent_net_income", "operating_cash_flow"}
BALANCE = {"assets", "liabilities", "cash_and_equivalents", "accounts_receivable", "inventory",
           "short_term_debt", "long_term_debt", "finance_interest_income", "finance_interest_expense"}
CAPITAL = {"capital_expenditure", "share_repurchase", "shareholder_dividends_paid"}
CAPEX_VERSION_RULE = (
    " Capital expenditure has two disclosed prior-period values. Identify the same-filing comparative "
    "column and the earlier original separately with their own source IDs. Their difference is unresolved. "
    "Do not select either for growth or a free cash flow comparison. Annual figures cover a different period. "
    "This cash flow line alone cannot establish total capital allocation, dividends or buyback terms."
)
CLAIM_CONFIDENCE = (
    "Include confidence in every claim: your own confidence in that particular statement as a JSON number "
    "from 0 to 1, or null if you cannot assess it. Do not copy example scores. "
    "This is separate from verification and scenario probability."
)
QUESTIONS = {
    "business-analyst": "Which products, customers or competitive changes explain this issuer’s operating results? What would challenge that explanation?",
    "financial-analyst": "How did earnings and cash generation change over comparable periods? Which disclosed driver or balance-sheet risk qualifies the conclusion?",
}
SOURCE_FIELDS = ("company_cik", "document_id", "title", "source_url", "locator", "source_page",
                 "fiscal_year", "fiscal_period", "start_date", "end_date", "scope", "dimensions")
_REVERSE_GRID_GROWTHS = (-.05, 0., .05, .10, .15, .20, .30)
_VALUATION_EXPLANATION_FIELDS = frozenset({"implied_expectations", "valuation_and_sensitivity"})


def _reverse_grid_is_reliable(value):
    """Check the host's reverse-DCF grid before asking for its interpretation."""
    if not isinstance(value, dict) or value.get("status") not in {"ok", "extreme_assumption", "no_economic_solution"}:
        return False
    try:
        base = value["base_free_cash_flow"]
        discount = value["discount_rate"]
        terminal = value["terminal_growth"]
        horizon = value["horizon_years"]
        equity = value.get("equity_market_value", value.get("market_cap"))
        rows = value["sensitivity"]
        if (type(base) not in {int, float} or not math.isfinite(base) or base <= 0
                or type(equity) not in {int, float} or not math.isfinite(equity) or equity <= 0
                or type(discount) not in {int, float} or not math.isfinite(discount)
                or type(terminal) not in {int, float} or not math.isfinite(terminal)
                or discount <= terminal or min(discount, terminal) <= -1
                or type(horizon) is not int or not 1 <= horizon <= 100
                or not isinstance(value.get("currency"), str) or not value["currency"].strip()
                or not isinstance(rows, list) or len(rows) != len(_REVERSE_GRID_GROWTHS)):
            return False
        from ..financials import discounted_cash_flow_value
        return all(
            isinstance(row, dict)
            and type(row.get("fcf_growth")) in {int, float}
            and row["fcf_growth"] == growth
            and type(row.get("equity_value")) in {int, float}
            and math.isfinite(row["equity_value"])
            and math.isclose(row["equity_value"], discounted_cash_flow_value(
                base, growth, discount, terminal, horizon), rel_tol=1e-10)
            for row, growth in zip(rows, _REVERSE_GRID_GROWTHS))
    except (TypeError, ValueError, KeyError, OverflowError, ZeroDivisionError):
        return False


def _valuation_support_fact_ids(context):
    valuation = context.get("valuation")
    if not isinstance(valuation, dict):
        return set()
    result = set()
    intrinsic = valuation.get("intrinsic_analysis")
    from ..valuation_claims import _valuation_is_usable, intrinsic_sensitivity_is_usable
    if intrinsic_sensitivity_is_usable(intrinsic):
        result.update(ref.removeprefix("fact:") for ref in intrinsic["evidence_ids"])
    if _valuation_is_usable(valuation) or _reverse_grid_is_reliable(valuation):
        match = re.fullmatch(r"\s*(\d{4})\s+([A-Za-z0-9_-]+)\s*", str(valuation.get("base_fcf_period") or ""))
        if match:
            year, period = int(match.group(1)), match.group(2).upper()
            for row in context.get("facts", ()):
                if (row.get("concept") in {"operating_cash_flow", "capital_expenditure"}
                        and not row.get("dimensions") and row.get("scope") != "parent"
                        and row.get("usage_status") != "comparator"
                        and row.get("fiscal_year") == year
                        and str(row.get("fiscal_period") or "").upper() == period
                        and row.get("fact_id")):
                    result.add(row["fact_id"])
    return result


def synthesis_targets(context, sections=(), covered=()):
    """Shared standard synthesis target expansion for first delivery and recovery."""
    targets = list(dict.fromkeys(sections))
    covered = set(covered)
    valuation = context.get("valuation") if isinstance(context, dict) else None
    from ..valuation_claims import _valuation_is_usable, intrinsic_sensitivity_is_usable
    if _valuation_is_usable(valuation) and "implied_expectations" not in covered:
        targets.append("implied_expectations")
    intrinsic = valuation.get("intrinsic_analysis") if isinstance(valuation, dict) else None
    if ((intrinsic_sensitivity_is_usable(intrinsic) or _reverse_grid_is_reliable(valuation))
            and "valuation_and_sensitivity" not in covered):
        targets.append("valuation_and_sensitivity")
    return tuple(dict.fromkeys(targets))


def _topic(row):
    return TOPIC_PARTITION.get(str(row.get("topic") or row.get("title", "").split(" · ")[-1]), "other_disclosures")


def _capital_sources(current, rows, evidence):
    """Keep a comparison set atomic when the physical evidence is incomplete."""
    context = capital_expenditure_context(current, rows)
    if not context:
        return {}
    fields = ("concept", "company_cik", "currency", "unit", "scope", "value", "start_date", "end_date",
              "fiscal_period", "accession_number", "source_url", "source_page", "validation_status")
    for role, fact in [("current", current), *context.items()]:
        matches = [r for r in evidence if r.get("evidence_id") == "fact:" + fact["fact_id"]]
        if (len(matches) != 1 or matches[0].get("kind") != "financial_fact"
                or any(matches[0].get(k) != fact.get(k) for k in fields)):
            if role == "annual_context":
                context.pop(role)
            else:
                return {}
    return context


def first_reading(context, role):
    from .compact_official import QUESTION_TERMS, question_source_priority
    facts = context.get("facts", ())
    originals = {r["evidence_id"]: r for r in context.get("evidence", ()) if r.get("evidence_id")}
    families = defaultdict(list)
    for row in facts:
        if row.get("fact_id") and row.get("concept") in OPERATING | BALANCE | CAPITAL:
            families[row["concept"]].append(row)
    selected = {}
    for concept, rows in families.items():
        recurring = {"revenue", "total_operating_revenue", "net_income", "operating_cash_flow"}
        if role == "business-analyst" and concept not in {"revenue", "total_operating_revenue", "gross_profit"}:
            continue
        ordered = sorted((row for row in rows if not row.get("dimensions")
                          and row.get("scope") != "parent" and row.get("usage_status") != "comparator"),
                         key=lambda r: (str(r.get("end_date") or ""), str(r.get("filed_at") or "")), reverse=True)
        latest_annual = next((r for r in ordered if r.get("fiscal_period") == "FY"), None)
        for row in [*ordered[:1], *([latest_annual] if latest_annual and concept in recurring else [])]:
            selected[row["fact_id"]] = row
            comparison = comparison_binding(row, rows)
            if concept == "capital_expenditure" and comparison.status == "conflict":
                for basis, version in _capital_sources(row, rows, context.get("evidence", ())).items():
                    selected[version["fact_id"]] = {**version, "comparison_basis": basis,
                        "comparison_status": "separate_period" if basis == "annual_context" else "unresolved_restatement"}
            if comparison.status == "available":
                prior = next((r for r in rows if r["fact_id"] == comparison.prior_fact_id), None)
                if prior:
                    if comparison.reason == "common_control_restatement":
                        proof = row["restatement"]
                        prior = {**prior, "comparison_basis": proof["basis"],
                                 "comparison_source_pages": [proof["table_page"], proof["reason_page"]]}
                    selected[prior["fact_id"]] = prior
        if role == "business-analyst" and concept == "revenue":
            segments = sorted((r for r in rows if r.get("dimensions")), key=lambda r: str(r.get("end_date")), reverse=True)
            for row in segments[:4]:
                selected[row["fact_id"]] = row
    topics = defaultdict(list)
    for row in originals.values():
        if usable_disclosure(row):
            topics[_topic(row)].append(row)
    preferred = (("business_disclosures", "mda_disclosures", "risk_disclosures") if role == "business-analyst"
                 else ("mda_disclosures", "risk_disclosures", "audit_disclosures"))
    evidence = []
    seen = set()
    for topic in preferred if any(topics[t] for t in preferred) else sorted(topics):
        terms = " ".join(QUESTION_TERMS.get(topic, ()))
        ordered = sorted(topics[topic], key=lambda r: question_source_priority(r, ({"question": terms},)), reverse=True)
        for row in ordered:
            key = (row.get("document_id"), row.get("locator"), row.get("excerpt") or row.get("raw_text"))
            if key in seen:
                continue
            seen.add(key)
            evidence.append(row)
            break
    evidence.extend(originals["fact:" + key] for key in selected if "fact:" + key in originals)
    return {"company": context.get("company", {}), "facts": list(selected.values()), "evidence": evidence}


def downstream_reading(context, required):
    required = set(required)
    required.update("fact:" + fact_id for fact_id in _valuation_support_fact_ids(context))
    scoped = first_reading(context, "financial-analyst")
    selected = {r["evidence_id"] for r in scoped["evidence"]}
    missing = required - selected
    scoped["evidence"].extend(row for row in context.get("evidence", ()) if row.get("evidence_id") in missing)
    supplied = {r["fact_id"] for r in scoped["facts"]}
    scoped["facts"].extend(row for row in context.get("facts", ()) if row.get("fact_id") not in supplied and
                           (row.get("fact_id") in required or "fact:" + str(row.get("fact_id")) in required))
    for field in ("valuation", "valuation_gaps", "market_snapshot"):
        if field in context:
            scoped[field] = context[field]
    return scoped


def _physical_sources(context):
    originals = {r["evidence_id"]: r for r in context["evidence"]}
    facts = []
    documents = {}
    def with_document(row):
        url = row.pop("source_url", None)
        if url:
            if url not in documents:
                documents[url] = "D" + str(len(documents) + 1)
            row["original_document"] = documents[url]
        return row
    for row in context["facts"]:
        identity = "fact:" + row["fact_id"]
        source = originals.get(identity, {})
        fields = ("source_url", "document_id", "source_page", "locator", "start_date", "end_date", "fiscal_period", "fiscal_year",
                  "scope", "dimensions", "fact_id", "concept", "value", "unit", "currency", "usage_status", "revision",
                  "comparison_basis", "comparison_source_pages", "comparison_status")
        merged = {**source, **row}
        facts.append(with_document({**{k: merged[k] for k in fields if merged.get(k) not in (None, "", {})},
                                    "evidence_id": identity}))
    disclosures = defaultdict(list)
    for row in originals.values():
        if usable_disclosure(row):
            disclosures[_topic(row)].append(with_document({**{k: row[k] for k in SOURCE_FIELDS if row.get(k)},
                "evidence_id": row["evidence_id"], "excerpt": row.get("excerpt") or row["raw_text"]}))
    return {"company": context["company"], "accepted_facts": facts,
            "original_documents": {key: url for url, key in documents.items()}, "evidence_partitions": dict(disclosures)}


def _valuation_explanation_materials(context, sources):
    required_ids = _valuation_support_fact_ids(context)
    wanted = {"fact:" + fact_id for fact_id in required_ids}
    located = {row["evidence_id"] for row in sources["accepted_facts"]
               if (row.get("original_document") or row.get("document_id")) and (row.get("locator") or row.get("source_page"))}
    partitions = sources["evidence_partitions"]
    risk = {name: list(partitions.get(name, ())) for name in
            ("risk_disclosures", "mda_disclosures", "audit_disclosures")}
    risk_ids = [row["evidence_id"] for rows in risk.values() for row in rows]
    missing_materials = []
    if not required_ids:
        missing_materials.append("host_valuation_financial_source_ids")
    missing_materials.extend(sorted(wanted - located))
    if not risk_ids:
        missing_materials.append("risk_disclosures")
    return {"financial_basis": {"evidence_ids": sorted(wanted)},
            "qualifying_disclosures": {"evidence_ids": risk_ids},
            "missing_originals_or_disclosures": missing_materials,
            "instructions": "Resolve the listed IDs in research_context. Its accepted_facts and evidence_partitions contain the original pages and disclosure excerpts. If a required original or risk disclosure is absent, identify that source gap. Packet absence does not prove issuer non-disclosure."}


def question_prompt(context_json, role, language, contract):
    sources = _physical_sources(read_source_context(context_json))
    section = contract["duties"][role]["sections"][0]
    premise = {"claim_id": "c1", "section_id": section, "kind": "source_quote", "confidence": 0.91,
               "text": "<one complete sentence copied exactly from the cited page>",
               "evidence_ids": ["<that page's source ID>"]}
    if role == "financial-analyst":
        rows = (row for row in sources["accepted_facts"] if row.get("concept") == "revenue" and not row.get("dimensions")
                and row.get("value") is not None and row.get("unit") and row.get("end_date")
                and row.get("source_page") and row.get("usage_status") != "comparator")
        row = max(rows, key=lambda item: item["end_date"], default=None)
        if row is not None:
            premise.update(kind="fact", text="<describe only this observation, in its printed unit>",
                           evidence_ids=[row["evidence_id"]], **{k: row[k] for k in ("concept", "value", "unit", "end_date")})
    payload = {"packet_schema": "source-question-v1", "output_language": language,
        "research_context": sources,
        "agent": role, "question": QUESTIONS[role],
        "compact_output_contract": {"duties": {key: {"sections": value["sections"]}
                                    for key, value in contract["duties"].items()}},
        "task_instructions": "First answer the question in two or three sentences. Put the first complete judgment inside the first duty "
            "immediately; use the shape shown below. Keep source text, interpretation and monitoring separate. In claims include "
            "one short exact quotation from the cited disclosure and one inference, each with its own evidence_ids. "
            "Use the source IDs only in typed fields. Quote the disclosure verbatim without a preamble. Use one factual premise per "
            "sentence. Put a qualitative inference in a separate sentence with the disclosure ID that supports the premise. "
            "Do not calculate ratios or list financial statements; the host renders comparable "
            "figures. Include a concrete limitation. Complete every supported named duty in its own object. Use a single "
            "claims array per duty for all its sections, with a unique ID for each claim. In each duty's "
            "claims include one complete sentence quoted from that duty's cited page, or a single observed fact with "
            "concept, value, unit, end_date and its one financial evidence ID. Put comparison-period amounts in a "
            "separate fact claim per original row. Keep the comparison itself in the inference. "
            "For each section, state one source-supported observation before the limitation. Put them in separate "
            "sentences. Cite only claims that belong to that section. Return only JSON.",
        "output_example": {"assigned_role_outputs": {role: {"claims": [premise,
            {"claim_id": "c2", "section_id": section, "kind": "inference", "confidence": 0.64,
             "text": "<one short source-bound judgment>", "evidence_ids": ["<source ID>"]}],
             section: {"summary": "<same judgment>", "claim_ids": ["c1", "c2"],
                                                      "evidence_ids": ["<source ID>"]}}}},
    }
    for duty, definition in contract["duties"].items():
        if "growth_opportunities" in definition["sections"]:
            from .model_output import growth_output_example
            owner_example = payload["output_example"]["assigned_role_outputs"].setdefault(duty, {})
            owner_example["growth_opportunities"] = growth_output_example()
            payload["task_instructions"] += (" Give each growth opportunity its own title, mechanism and evidence IDs. "
                "Use the unknown grade when the evidence does not support a probability or horizon.")
    return _encode(payload, context_json)


def downstream_prompt(context_json, agent, language, prior):
    from .analysis_references import has_three_scenarios, reference_registry, section_dependencies
    from .reference_aliases import iter_citations
    from ..research_materials import intern_request_values
    context = read_source_context(context_json)
    sources = _physical_sources(context)
    final = prior["downstream_question"] == "final-synthesis"
    delivery = prior.get("sectional_delivery") if final else None
    if delivery and delivery.get("sections") == ["claims"] and prior.get("verification_gaps", {}).get("claims") == ["no_verifiable_claims"]:
        latest = sorted(sources["accepted_facts"], key=lambda row: str(row.get("end_date", "")), reverse=True)
        facts = [row for row in latest if row.get("concept") in {"revenue", "net_income", "operating_cash_flow"}
                 and row.get("value") is not None and row.get("source_page")][:8]
        documents = {row.get("original_document") for row in facts}
        return _encode({"agent": agent, "output_language": language, "target_fields": ["claims"],
            "sectional_delivery": delivery, "verification_gaps": prior["verification_gaps"],
            "research_context": {"company": sources["company"], "accepted_facts": facts,
                "evidence_partitions": {}, "original_documents": {key: url for key, url in
                    sources["original_documents"].items() if key in documents}},
            "task_instructions": "Supply one historical observation from an accepted financial row that supports financial_quality. "
                "Return only a root claims array. Give claim_id, section_id financial_quality, kind fact, text, concept, value, "
                "unit, end_date and that row's evidence_id in evidence_ids. Preserve the printed scope, currency, period and "
                "scale. Write only the observed amount in this claim, with no attribution or inferred trend. If no suitable "
                "row is available return an empty claims array."}, context_json)
    premise_keys = ("base_analyses", "growth_opportunities", "counter_analysis", "forecast", "upstream_gaps",
                    "received_synthesis_findings") if final else ("candidate_analyses_for_review", "dependency_gaps")
    premises = {key: prior[key] for key in premise_keys if prior.get(key)}
    if delivery:
        premises = section_dependencies(premises, delivery["sections"])
    payload = {"agent": agent, "output_language": language, "research_context": sources,
               "prior_artifacts": premises, "open_dependencies": prior.get("upstream_gaps" if final else "dependency_gaps", []),
               "host_valuation": context.get("valuation"), "valuation_gaps": context.get("valuation_gaps", [])}
    # A premise whose underlying original is absent must remain visibly disputed.
    physical = {r["evidence_id"] for r in sources["accepted_facts"]} | {
        r["evidence_id"] for group in sources["evidence_partitions"].values() for r in group}
    missing = sorted({ref for _, ref in iter_citations(premises) if ref not in physical})
    if missing:
        payload["unavailable_originals"] = missing
    if final:
        payload["analysis_registry"] = reference_registry(premises)
        from ..research_coverage import OBLIGATIONS
        covered = {section for entry in payload["analysis_registry"].values() for section in entry["sections"]}
        if "scenarios" in covered and not has_three_scenarios(premises, payload["analysis_registry"]):
            covered.discard("scenarios")
        sections = ["executive_summary", "thesis", "invalidation_conditions",
                    "leading_indicators", "unresolved_questions", "evidence_and_methodology"]
        for obligation in OBLIGATIONS:
            if obligation.source_kind in {"valuation", "sensitivity", "financial_history"}:
                continue
            if obligation.paths and obligation.paths[0] not in covered and obligation.paths[0] not in sections:
                sections.append(obligation.paths[0])
        sections = list(synthesis_targets(context, sections, covered))
        if delivery:
            sections = delivery["sections"]
            payload["sectional_delivery"] = {"sections": sections, "schema": delivery.get("schema")}
            verification_gaps = prior.get("verification_gaps")
            if isinstance(verification_gaps, dict) and verification_gaps:
                payload["verification_gaps"] = verification_gaps
            # A follow-up writes only these missing sections. The named premise
            # bodies and their originals already travel in the physical request.
            payload.pop("analysis_registry")
        payload["target_fields"] = sections
        if set(sections) & _VALUATION_EXPLANATION_FIELDS:
            payload["valuation_explanation_materials"] = _valuation_explanation_materials(context, sources)
        if delivery:
            payload["task_instructions"] = (
                "Answer only target_fields, directly at the JSON root, with one concise judgment and its limitation "
                "per field. Cite the relevant original document page or locator through its evidence_ids. Keep each "
                "field's supporting claims separate with claim_id, section_id, kind, text, confidence and evidence_ids. "
                "Use verification_gaps when supplied. Do not repeat financial statement figures or previously "
                "delivered sections. Return JSON immediately.")
            if set(sections) & _VALUATION_EXPLANATION_FIELDS:
                payload["task_instructions"] += (" Explain the direction and operating implications of the host's "
                    "assumptions in words. The host supplies all numbers. State the actual limitation if inputs are absent.")
        else:
            payload["task_instructions"] = ("Write only the named report fields and their claims. Existing accepted sections are "
                "assembled by the host. Lead with the investor judgment, the strongest contrary case, a test that would invalidate "
                "the thesis and a measurable next-period signal. Identify each inference, cite its supporting original in evidence_ids, "
                "and explain its limitation. Return section objects directly at the JSON root. Each has summary and evidence_ids. "
                "In root claims give claim_id, section_id, kind, text, confidence and evidence_ids. Cite a short verbatim source quote separately "
                "from the inference. Use bear, base and bull objects under scenarios when requested. Explain which disclosures "
                "you actually used in evidence_and_methodology. Write open questions as questions. Write monitoring signals "
                "as future checks on specific operating metrics. Separate each from historical facts. The host renders historical "
                "figures and valuation: avoid repeating numbers, computed growth rates and ratios in judgment paragraphs. "
                "The final synthesis always has responsibility for explaining how an available host valuation state relates qualitatively "
                "to the sourced business evidence. When implied_expectations or valuation_and_sensitivity is named, use the supplied "
                "physical financial originals and risk disclosures for source-bound interpretation; the host alone owns every number. "
                "If price, calculation, source originals or risk disclosures are missing or restricted, preserve the host's stated limitation "
                "and identify only the actual packet gap; do not infer market expectations, an issuer omission, or an unsupported valuation. "
                "Cite the company disclosure separately from any financial cells. Keep each judgment independently readable. "
                "Do not infer a premise from an unavailable original.")
            payload["factual_claim_format"] = ("Ground at least one key judgment in an individual observed financial row. "
                "In root claims return its concept, exact value, unit, end_date and that row's evidence_id alongside "
                "claim_id, section_id, confidence, kind=fact and a short description of that observation. Keep the interpretation "
                "separate. For a source_quote use the complete original sentence in text, without a label, and the ID "
                "of its own page. For a claim spanning several pages cite the page for each factual premise.")
        if "scenarios" in sections:
            payload["scenario_format"] = {
                "keys": ["bear", "base", "bull"],
                "each_case": "A separate object with summary and evidence_ids. State a conditional company-specific "
                             "operating driver and what to observe next. Use qualitative assumptions when the source "
                             "does not establish a numerical forecast. A shared summary does not fill the three cases."}
        if "leading_indicators" in sections or "unresolved_questions" in sections:
            payload["follow_up_format"] = ("Within each requested field use items, each with its own summary and "
                "evidence_ids. Write each signal as one action to track a specific operating metric and each open "
                "question as a single direct question. Keep historical assertions and lists of figures in their own sections.")
    else:
        payload["compact_output_contract"] = {"duties": {key: {"sections": duty["sections"]}
            for key, duty in prior["compact_output_contract"]["duties"].items()}}
        payload["task_instructions"] = ("Challenge a specific accepted premise. Give its strongest counterexample, a concrete "
            "falsifier and a monitoring signal. State bear, base and bull assumptions separately. "
            "In the forecast duty return a scenarios object keyed by bear, base and bull. In each case give a short "
            "qualitative operating assumption, its observable consequence and its original evidence_ids. "
            "Put numerical forecasts outside those sentences and omit them unless the inputs support them. "
            "Return assigned_role_outputs keyed by duty ID. Put each requested section directly inside its duty with summary, "
            "evidence_ids and a short judgment. In each duty use a claims array of {claim_id,section_id,kind,text,confidence,evidence_ids}. "
            "For source-risk-analysis, choose one limitation affecting an actual conclusion. In that duty's claims array "
            "give a source_quote containing one complete sentence copied from a supplied risk or audit disclosure and "
            "its disclosure evidence_id. Separately explain in source_risk_review what that passage limits, cite the "
            "same disclosure, and identify the next check. If no such passage exists, identify the gap. "
            "Use a financial fact only for its reported number. "
            "Use one concrete opposing mechanism per judgment and one original disclosure that bears on it. Keep numerical "
            "estimates separate from qualitative counterarguments. In the forecast duty precede the cases with a claims "
            "array containing one observed operating premise. Quote a complete original sentence exactly, or give the "
            "concept, value, unit and end_date from a single accepted financial row. Give three short conditional cases "
            "and their own citations; keep the scenarios distinct from the historical premise. Only original evidence "
            "can support factual claims; gaps remain explicit.")
    payload["source_scope_instructions"] = (
        "Separate a missing comparison or detailed breakdown from an undisclosed line item. Read the period and "
        "scope of each supplied original. A year-end inventory balance does not establish a prior-quarter balance. "
        "A year-to-date change does not establish a standalone quarter. If a breakdown is unavailable in this "
        "packet, name that precise breakdown and period. When several drivers are discussed, distinguish reported "
        "line amounts from their unknown individual contributions to the change. Check both financial statements "
        "and narrative notes before describing any amount as unavailable. Separate operating, "
        "investing and free cash flow. Purchases of fixed assets are investing cash flows. Only attribute a change "
        "in operating cash flow to a concrete operating driver supported by the cash-flow statement or reconciliation."
    )
    payload["prior_artifacts"] = intern_request_values(premises, path=("prior_artifacts",))
    return _encode(payload, context_json)


def _encode(payload, context_json):
    payload = {**payload, "task_instructions": payload["task_instructions"] + " " + CLAIM_CONFIDENCE}
    if any(row.get("comparison_status") == "unresolved_restatement"
           for row in payload["research_context"]["accepted_facts"]):
        payload["task_instructions"] += CAPEX_VERSION_RULE
    aliases = reference_aliases(context_json)
    encoded = encode_references(payload, aliases)
    if payload.get("sectional_delivery"):
        from .source_compiler import compact_record_table
        source = encoded["research_context"]
        source["accepted_facts"] = compact_record_table(source["accepted_facts"])
        source["evidence_partitions"] = {key: compact_record_table(rows)
                                         for key, rows in source["evidence_partitions"].items()}
        encoded["record_table_contract"] = ("Each [group,index] in order selects a row. Merge its shared fields "
            "with columns zipped to data[index]. Values, units, dates and page references remain bound to that row.")
    return encode_prompt(encoded, verified_source_bindings=supplied_bindings(encoded, aliases))


def _scenario_followup_facts(context):
    """Keep the latest operating observations with only verified peer periods."""
    scenario_concepts = OPERATING | {"capital_expenditure"}
    rows = [row for row in context.get("accepted_facts", ())
            if isinstance(row, dict) and row.get("concept") in scenario_concepts and row.get("fact_id")
            and row.get("value") is not None and row.get("end_date")
            and row.get("scope") != "parent" and row.get("usage_status") != "comparator"]
    groups = defaultdict(list)

    def dimensions_key(row):
        dimensions = row.get("dimensions") or {}
        if isinstance(dimensions, dict):
            dimensions = tuple(sorted((str(key), str(value)) for key, value in dimensions.items()))
        return row.get("concept"), repr(dimensions)

    for row in rows:
        groups[dimensions_key(row)].append(row)

    selected = set()
    all_rows = context.get("accepted_facts", ())
    for group in groups.values():
        ordered = sorted(group, key=lambda row: (str(row.get("end_date") or ""),
                                                   str(row.get("filed_at") or ""),
                                                   str(row.get("fact_id") or "")), reverse=True)
        candidates = [ordered[0]]
        annual = next((row for row in ordered
                       if str(row.get("fiscal_period") or "").upper() in {"FY", "CY", "ANNUAL"}), None)
        if annual is not None and annual.get("fact_id") != ordered[0].get("fact_id"):
            candidates.append(annual)
        group_records = [row for row in all_rows if isinstance(row, dict)
                         and dimensions_key(row) == dimensions_key(ordered[0])]
        for current in candidates:
            selected.add(current["fact_id"])
            comparison = comparison_binding(current, group_records)
            if comparison.status == "available" and comparison.prior_fact_id:
                selected.add(comparison.prior_fact_id)

    # Preserve the frozen source order so request bytes and aliases are stable.
    return [row for row in all_rows if isinstance(row, dict) and row.get("fact_id") in selected]


def followup(original, fields, partitions):
    """Rebuild from the physical first packet. Period pairs travel together by concept."""
    context = original["research_context"]
    wanted = set().union(*(partitions.get(name, ()) for name in fields))
    valuation_fields = set(fields) & _VALUATION_EXPLANATION_FIELDS
    if valuation_fields:
        wanted.update({"quantitative_facts", "risk_disclosures", "mda_disclosures", "audit_disclosures"})
    groups = context.get("evidence_partitions", {})
    sources = {key: rows for key, rows in groups.items()
               if key in wanted | {"risk_disclosures", "audit_disclosures"}}
    concepts = OPERATING
    if "balance_sheet" in fields:
        concepts = BALANCE
    elif "management_and_capital_allocation" in fields:
        concepts = CAPITAL | {"operating_cash_flow", "net_income"}
    elif "accounting_risk" in fields:
        concepts = OPERATING | BALANCE
    if valuation_fields:
        host_valuation = original.get("host_valuation") or {}
        support_ids = {ref.removeprefix("fact:") for ref in
                       (host_valuation.get("intrinsic_analysis") or {}).get("evidence_ids", ())
                       if isinstance(ref, str)}
        period_match = re.fullmatch(r"\s*(\d{4})\s+([A-Za-z0-9_-]+)\s*",
                                    str(host_valuation.get("base_fcf_period") or ""))
        for row in context.get("accepted_facts", ()):
            if row.get("fact_id") in support_ids:
                support_ids.add(row["fact_id"])
            if (period_match and row.get("concept") in {"operating_cash_flow", "capital_expenditure"}
                    and row.get("fiscal_year") == int(period_match.group(1))
                    and str(row.get("fiscal_period") or "").upper() == period_match.group(2).upper()
                    and not row.get("dimensions") and row.get("scope") != "parent"
                    and row.get("usage_status") != "comparator"):
                support_ids.add(row.get("fact_id"))
        concepts = OPERATING | CAPITAL | BALANCE
    facts = (_scenario_followup_facts(context) if fields == ("scenarios",) else
             [r for r in context.get("accepted_facts", ()) if r.get("concept") in concepts])
    if valuation_fields:
        facts = [r for r in context.get("accepted_facts", ()) if r.get("concept") in concepts
                 and (r.get("concept") not in {"operating_cash_flow", "capital_expenditure"}
                      or r.get("fact_id") in support_ids)]
    if not ((facts and "quantitative_facts" in wanted) or any(groups.get(key) for key in wanted - {"quantitative_facts"})):
        from ..providers import ProviderError
        raise ProviderError("No original available for this field", code="MODEL_FIELD_REPAIR_MATERIAL_MISSING", not_sent=True)
    documents = {r.get("original_document") for rows in [facts, *sources.values()] for r in rows}
    acceptance = ("Return only {section_patches:{scenarios:{bear,base,bull,claims}}}. Write one short, "
        "distinct conditional operating case per key, with its own evidence_ids and an observable next-period signal. "
        "In claims, quote exact supplied business or management sentences and include relevant contrary risk, audit, or "
        "management evidence when present; cite each passage's own ID. Compare only the same metric, scope, and printed "
        "period, citing both bound fact IDs. Do not calculate or invent probabilities, horizons, or forecasts. Name a specific "
        "source gap when material is absent; packet absence does not establish issuer non-disclosure." if fields == ("scenarios",) else
        "Return only {section_patches:{target:{summary, evidence_ids, claims}}}. "
        "Write one concise judgment and one concrete limitation. Cite the supplied original in evidence_ids. "
        "In claims separate a short exact disclosure quotation from your own inference; give each its evidence_ids. "
        "Use only comparable periods. No new calculations.")
    if any(row.get("comparison_status") == "unresolved_restatement" for row in facts):
        acceptance += CAPEX_VERSION_RULE
    return {"output_language": original["output_language"], "target_fields": list(fields),
            "research_context": {"company": context["company"], "accepted_facts": facts, "evidence_partitions": sources,
                                 "original_documents": {k: v for k, v in context.get("original_documents", {}).items() if k in documents}},
            "acceptance": acceptance + " " + CLAIM_CONFIDENCE}
