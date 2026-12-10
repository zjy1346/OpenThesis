from types import SimpleNamespace

from openthesis.research_execution.synthesis_gaps import recover_verified_gaps


def test_cited_actions_can_close_locally_and_an_incomplete_scenario_still_goes_to_the_writer():
    candidate = {"leading_indicators": {}, "claims": [
        {"kind": "indicator", "section_id": "leading_indicators", "text": "Compare collections against receivables.",
         "evidence_ids": ["filing:cash"]},
        {"kind": "indicator", "section_id": "leading_indicators", "text": "Check an uncited assertion."},
        {"kind": [], "section_id": "leading_indicators"}]}
    def verify(result):
        rows = []
        if not result["leading_indicators"].get("items"):
            rows.append({"obligation_id": "leading_indicators", "state": "missing_analysis", "issues": []})
        if "scenarios" not in result:
            rows.append({"obligation_id": "operating_scenarios", "state": "missing_source_data",
                         "issues": ["bear_base_bull_analysis_missing"]})
        rows.append({"obligation_id": "historical_financial_performance", "state": "missing_source_data",
                     "issues": ["verified_annual_period_missing:2025:2025-12-31"]})
        return SimpleNamespace(record={"verification": {"report_readiness": {"coverage": {
            "gaps": [r["obligation_id"] for r in rows], "obligations": rows}}}})
    calls = []
    def deliver(gaps):
        calls.append(gaps)
        return {"scenarios": {"summary": "Cash collections separate the operating cases, subject to customer demand."}}
    result = recover_verified_gaps(candidate, {"leading_indicators", "scenarios"}, verify, deliver, lambda old, new: old["claims"])
    assert calls == [{"scenarios": ["bear_base_bull_analysis_missing"]}]
    assert result["leading_indicators"]["items"] == [{"summary": "Compare collections against receivables.",
                                                        "evidence_ids": ["filing:cash"]}]
    assert result["_verified_gap_delivery"]["closed"] == ["operating_scenarios"]


def test_only_validated_improvement_can_replace_a_missing_valuation_interpretation():
    existing = {"thesis": {"summary": "Customers qualify equipment individually before adding it to their fleets."}}
    sensitivity = {"summary": "The valuation depends on converting the order book into cash as the new plant ramps up.",
                   "evidence_ids": ["filing:factory"]}
    def assess(result):
        gap = {"obligation_id": "valuation_sensitivity", "state": "generated_unverified",
               "issues": ["substantive_analysis_missing"]}
        unresolved = [] if result.get("valuation_and_sensitivity") == sensitivity else [gap]
        unavailable = {"obligation_id": "current_price_expectations", "state": "missing_analysis",
                       "issues": ["verified_valuation_unavailable"]}
        rows = [*unresolved, unavailable]
        return SimpleNamespace(record={"verification": {"report_readiness": {"coverage": {
            "gaps": [row["obligation_id"] for row in rows], "obligations": rows}}}})

    calls = []
    def deliver(gaps):
        calls.append(gaps)
        return {"valuation_and_sensitivity": sensitivity, "thesis": "Unrequested replacement", "claims": [
            {"claim_id": "s", "section_id": "valuation_and_sensitivity"},
            {"claim_id": "t", "section_id": "thesis"}]}
    fields = ["valuation_and_sensitivity", "implied_expectations"]
    result = recover_verified_gaps(existing, fields, assess, deliver, lambda current, delta: delta["claims"])
    assert calls == [{"valuation_and_sensitivity": ["substantive_analysis_missing"]}]
    assert result["valuation_and_sensitivity"] == sensitivity and result["thesis"] == existing["thesis"]
    assert [claim["claim_id"] for claim in result["claims"]] == ["s"]
    assert result["_verified_gap_delivery"]["closed"] == ["valuation_sensitivity"]
    part = deliver({})
    cutoff = {**part, "_response_meta": {"finish_reason": "length"}, "structured_output_valid": False,
              "_output_normalization_issues": [{"path": "$", "code": "MODEL_OUTPUT_CONTAINER_INCOMPLETE"},
                                                {"path": "$.claims[1]", "code": "MODEL_OUTPUT_CONTAINER_INCOMPLETE"}]}
    recovered = recover_verified_gaps(existing, fields, assess, lambda _: cutoff, lambda current, delta: delta["claims"])
    assert recovered["valuation_and_sensitivity"] == sensitivity and recovered["claims"] == [part["claims"][0]]
    cutoff["_output_normalization_issues"].append({"path": "$.valuation_and_sensitivity", "code": "MODEL_OUTPUT_CONTAINER_INCOMPLETE"})
    assert recover_verified_gaps(existing, fields, assess, lambda _: cutoff, lambda *_: []) == existing
    assert recover_verified_gaps(existing, fields, assess, lambda _: {"valuation_and_sensitivity": "Guess"}, lambda *_: []) == existing
    assert recover_verified_gaps(result, fields, assess, lambda _: 1 / 0, lambda *_: []) == result


def test_complete_coverage_still_requires_a_verified_historical_claim():
    original = {"financial_quality": {"summary": "Cash conversion fell."}, "claims": []}
    rows = [{"obligation_id": "earnings_quality", "state": "fulfilled", "issues": []}]
    fact = {"kind": "fact", "section_id": "financial_quality", "concept": "revenue", "value": 74,
            "evidence_ids": ["fact:sales"], "text": "Annual revenue was 74."}
    def verify(result):
        passed = result["claims"] == [fact]
        return SimpleNamespace(record={"verification": {"claim_integrity_passed": passed,
            "verified_claim_count": int(passed), "report_readiness": {"coverage": {"obligations": rows, "gaps": []}}}})

    def deliver(gaps):
        assert gaps == {"claims": ["no_verifiable_claims"]}
        return {"claims": [fact, {**fact, "section_id": "thesis"}], "financial_quality": "replacement"}

    merge = lambda old, delta: old["claims"] + delta["claims"]
    result = recover_verified_gaps(original, {"financial_quality"}, verify, deliver, merge)
    assert result["financial_quality"] == original["financial_quality"] and result["claims"] == [fact]
    assert result["_verified_gap_delivery"]["closed"] == ["no_verifiable_claims"]
    assert recover_verified_gaps(original, set(), verify, lambda _: {"claims": [{**fact, "value": 75}]}, merge) == original


def test_local_fact_correction_preserves_dimension_identity_across_database_roundtrip():
    from openthesis.research_execution.local_corrections import local_corrections
    import json

    source = {"kind": "financial_fact", "evidence_id": "fact:segment", "concept": "revenue",
              "value": 80, "unit": "CNY", "end_date": "2026-09-30",
              "dimensions": ({"axis": "product", "member": "milk"},)}
    claim = {"kind": "fact", "concept": "revenue", "value": 80, "unit": "CNY",
             "text": "Revenue was CNY 80.", "evidence_ids": ["fact:segment"]}
    live, changes = local_corrections({"claims": [claim]}, {"fact:segment": source}, "en")
    stored, stored_changes = local_corrections({"claims": [claim]}, {"fact:segment": json.loads(json.dumps(source))}, "en")
    assert live == stored and changes == stored_changes
    assert live["claims"][0]["dimensions"] == [{"axis": "product", "member": "milk"}]


def test_quote_label_can_only_be_removed_from_a_complete_source_sentence():
    from openthesis.research_execution.local_corrections import local_corrections
    sources = {"filing:annual": {"kind": "filing_text", "evidence_id": "filing:annual", "raw_text":
        "The board met. Sales did not increase."}}
    def claim(text):
        return {"kind": "source_quote", "text": text, "evidence_ids": ["filing:annual"]}
    original = {"claims": [claim("Source quote: The board met."), claim("Source quote: Sales did increase."),
                            claim("Source quote: increase.")]}
    result, edits = local_corrections(original, sources, "en")
    assert len(edits) == 1
    assert result["claims"] == [claim("The board met."), *original["claims"][1:]]
def test_methodology_uses_only_a_displayable_verified_fact_with_its_original_page():
    from openthesis.research_execution.local_corrections import verified_financial_method

    ref = "fact:revenue"
    source = {"concept": "revenue", "kind": "financial_fact", "value": 10, "unit": "CNY",
              "end_date": "2025-12-31", "source_page": 12, "source_url": "https://example.org/annual.pdf"}
    check = {"state": "numeric_verified", "display_eligible": True, "evidence_ids": [ref],
             "normalized_claim": {"kind": "observed_fact", "concept": "revenue"}}

    def method(check, source):
        return verified_financial_method({"claim_verifications": [check]}, {ref: source}, "en")

    assert method(check, source)["evidence_ids"] == [ref]
    assert "revenue" in method(check, source)["summary"]
    assert method({**check, "state": "reference_only"}, source) is None
    assert method({**check, "display_eligible": False}, source) is None
    assert method(check, {**source, "source_page": None}) is None
    assert method({**check, "evidence_ids": [ref, "fact:other"]}, source) is None


