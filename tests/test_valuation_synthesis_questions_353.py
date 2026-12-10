import json

from openthesis.financials import discounted_cash_flow_value
from openthesis.research_execution import base_questions


def _reverse_valuation(status="ok"):
    base = 80.0
    discount = 0.10
    terminal = 0.03
    horizon = 5
    return {
        "status": status,
        "equity_market_value": 1000.0,
        "base_free_cash_flow": base,
        "base_fcf_period": "2025 FY",
        "cash_flow_basis": "FCFE proxy = operating cash flow - capital expenditure",
        "currency": "CNY",
        "discount_rate": discount,
        "terminal_growth": terminal,
        "horizon_years": horizon,
        "implied_fcf_growth": 0.08,
        "sensitivity": [{"fcf_growth": growth, "equity_value": discounted_cash_flow_value(
            base, growth, discount, terminal, horizon)} for growth in (-.05, 0., .05, .10, .15, .20, .30)],
    }


def _intrinsic_grid():
    value = _reverse_valuation()
    return {"schema": "fcfe-proxy-sensitivity-v1", "status": "ok", "currency": "CNY",
            "base_free_cash_flow": value["base_free_cash_flow"],
            "cash_flow_basis": value["cash_flow_basis"], "discount_rate": value["discount_rate"],
            "terminal_growth": value["terminal_growth"], "horizon_years": value["horizon_years"],
            "evidence_ids": ["fact:ocf-2025", "fact:capex-2025"], "sensitivity": value["sensitivity"]}


def _context(valuation=None, *, with_originals=True, with_risk=True):
    facts = [
        {"fact_id": "ocf-2025", "concept": "operating_cash_flow", "value": 120,
         "currency": "CNY", "unit": "CNY", "scope": "consolidated", "fiscal_period": "FY",
         "fiscal_year": 2025, "end_date": "2025-12-31"},
        {"fact_id": "capex-2025", "concept": "capital_expenditure", "value": 40,
         "currency": "CNY", "unit": "CNY", "scope": "consolidated", "fiscal_period": "FY",
         "fiscal_year": 2025, "end_date": "2025-12-31"},
        {"fact_id": "revenue-2025", "concept": "revenue", "value": 500,
         "currency": "CNY", "unit": "CNY", "scope": "consolidated", "fiscal_period": "FY",
         "fiscal_year": 2025, "end_date": "2025-12-31"},
    ]
    evidence = []
    if with_originals:
        for row in facts:
            evidence.append({"kind": "financial_fact", "evidence_id": "fact:" + row["fact_id"],
                "document_id": "annual-2025", "title": "Annual report", "source_url": "https://example.org/annual.pdf",
                "locator": "page:12", "source_page": 12, "raw_text": "Audited annual financial statement."})
    if with_risk:
        for topic, text in (("risk_factors", "Cash generation may be affected by customer demand."),
                            ("management_discussion", "Management discusses cash flow drivers."),
                            ("audit", "The audit report describes the reporting basis.")):
            evidence.append({"kind": "filing_text", "topic": topic, "evidence_id": "filing:" + topic,
                "document_id": "annual-2025", "title": "Annual report · " + topic,
                "source_url": "https://example.org/annual.pdf", "locator": "page:19", "source_page": 19,
                "excerpt": text, "raw_text": text})
    return {"company": {"name": "Example Co"}, "facts": facts, "evidence": evidence,
            "valuation": valuation, "valuation_gaps": {"status": "available" if valuation else "missing"},
            "market_snapshot": {"status": "VERIFIED", "as_of": "2026-04-01"}}


def _final_prompt(monkeypatch, context, *, prior=None):
    monkeypatch.setattr(base_questions, "_encode", lambda payload, _context_json: payload)
    prior = prior or {"downstream_question": "final-synthesis", "base_analyses": {}}
    return base_questions.downstream_prompt(json.dumps(context), "research-synthesizer", "en", prior)


def test_shared_synthesis_targets_are_gated_by_verified_host_results_and_named_analysis():
    valid = _reverse_valuation()
    assert base_questions.synthesis_targets({"valuation": valid}, ("executive_summary",)) == (
        "executive_summary", "implied_expectations", "valuation_and_sensitivity")

    invalid_grid = {**valid, "sensitivity": [{**valid["sensitivity"][0], "equity_value": 1.0}, *valid["sensitivity"][1:]]}
    assert base_questions.synthesis_targets({"valuation": invalid_grid}, ()) == ("implied_expectations",)

    without_price = {"status": "missing_market_price", "intrinsic_analysis": _intrinsic_grid()}
    assert base_questions.synthesis_targets({"valuation": without_price}, ()) == ("valuation_and_sensitivity",)

    no_inputs = {"status": "market_snapshot_unavailable"}
    assert base_questions.synthesis_targets({"valuation": no_inputs}, ()) == ()
    assert base_questions.synthesis_targets({"valuation": valid}, (),
        covered={"implied_expectations", "valuation_and_sensitivity"}) == ()


def test_final_prompt_requests_source_bound_valuation_analysis_with_physical_sources(monkeypatch):
    context = _context(_reverse_valuation())
    prompt = _final_prompt(monkeypatch, context)

    assert {"implied_expectations", "valuation_and_sensitivity"}.issubset(prompt["target_fields"])
    materials = prompt["valuation_explanation_materials"]
    ids = materials["financial_basis"]["evidence_ids"]
    assert ids == ["fact:capex-2025", "fact:ocf-2025"]
    originals = [row for row in prompt["research_context"]["accepted_facts"] if row["evidence_id"] in ids]
    assert sorted(row["evidence_id"] for row in originals) == ids
    assert all(row["source_page"] == 12 and row["original_document"] for row in originals)
    assert materials["qualifying_disclosures"]["evidence_ids"] == ["filing:risk_factors", "filing:management_discussion", "filing:audit"]
    assert materials["missing_originals_or_disclosures"] == []
    assert "source-bound interpretation" in prompt["task_instructions"]
    assert "host alone owns every number" in prompt["task_instructions"]


def test_missing_price_or_physical_originals_remain_explicit(monkeypatch):
    no_price = _final_prompt(monkeypatch, _context({"status": "missing_market_price"}, with_risk=False))
    assert not ({"implied_expectations", "valuation_and_sensitivity"} & set(no_price["target_fields"]))
    assert no_price["host_valuation"]["status"] == "missing_market_price"
    assert "do not infer market expectations" in no_price["task_instructions"]

    missing_sources = _final_prompt(monkeypatch, _context(_reverse_valuation(), with_originals=False, with_risk=False))
    assert {"implied_expectations", "valuation_and_sensitivity"}.issubset(missing_sources["target_fields"])
    assert missing_sources["valuation_explanation_materials"]["missing_originals_or_disclosures"] == [
        "fact:capex-2025", "fact:ocf-2025", "risk_disclosures"]
    assert "Packet absence does not prove issuer non-disclosure" in \
        missing_sources["valuation_explanation_materials"]["instructions"]


def test_valuation_section_followup_retains_cash_flow_facts_and_risk_originals(monkeypatch):
    context = _context(_reverse_valuation())
    original = _final_prompt(monkeypatch, context)
    repaired = base_questions.followup(original, ("valuation_and_sensitivity",),
        {"valuation_and_sensitivity": {"quantitative_facts"}})

    facts = repaired["research_context"]["accepted_facts"]
    assert {row["fact_id"] for row in facts if row["concept"] in {"operating_cash_flow", "capital_expenditure"}} == {
        "ocf-2025", "capex-2025"}
    assert "risk_disclosures" in repaired["research_context"]["evidence_partitions"]
    assert "audit_disclosures" in repaired["research_context"]["evidence_partitions"]


def test_targeted_final_delivery_preserves_local_verification_gaps(monkeypatch):
    prior = {"downstream_question": "final-synthesis", "base_analyses": {},
        "sectional_delivery": {"sections": ["valuation_and_sensitivity"], "schema": "research-report-v1"},
        "verification_gaps": {"valuation_and_sensitivity": ["missing_source_bound_analysis"]}}
    prompt = _final_prompt(monkeypatch, _context(_reverse_valuation()), prior=prior)

    assert prompt["verification_gaps"] == prior["verification_gaps"]
    assert prompt["target_fields"] == ["valuation_and_sensitivity"]
    assert "relevant original document page or locator" in prompt["task_instructions"]
    assert "Do not repeat financial statement figures" in prompt["task_instructions"]


def test_one_scenario_summary_cannot_hide_the_three_operating_cases(monkeypatch):
    context = _context(_reverse_valuation())
    prior = {"downstream_question": "final-synthesis", "forecast": {"scenarios": {
        "summary": "Cash conversion determines whether the order backlog is valuable.", "evidence_ids": ["filing:risk_factors"]}}}
    prompt = _final_prompt(monkeypatch, context, prior=prior)
    assert "scenarios" in prompt["target_fields"] and prompt["scenario_format"]["keys"] == ["bear", "base", "bull"]
    prior["forecast"]["scenarios"] = {case: {"summary": summary, "evidence_ids": ["filing:risk_factors"]}
                                   for case, summary in (("bear", "A delayed customer acceptance extends inventory holding."),
                                                         ("base", "On-time installation releases inventory as planned."),
                                                         ("bull", "Reorders help the company collect its receivables earlier."))}
    assert "scenarios" not in _final_prompt(monkeypatch, context, prior=prior)["target_fields"]


def test_missing_verified_claim_reads_only_original_financial_rows(monkeypatch):
    prior = {"downstream_question": "final-synthesis", "verification_gaps": {"claims": ["no_verifiable_claims"]},
             "sectional_delivery": {"sections": ["claims"]}, "base_analyses": {"unrelated": "noise"}}
    request = _final_prompt(monkeypatch, _context(_reverse_valuation()), prior=prior)
    assert request["target_fields"] == ["claims"] and "prior_artifacts" not in request
    sources = request["research_context"]
    assert sources["evidence_partitions"] == {} and sources["accepted_facts"]
    assert all(row["value"] is not None and row["source_page"] and row["original_document"] in sources["original_documents"]
               for row in sources["accepted_facts"])
