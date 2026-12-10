from concurrent.futures import ThreadPoolExecutor
import json

from openthesis.providers import ProviderError
from openthesis.research_execution.base_questions import question_prompt
from openthesis.research_execution.call_budget import prepare_plan, reserve
from openthesis.research_execution.model_output import (ModelOutputContract, OutputField, field_repair_prompt,
    merge_field_targets, normalize_stage_output, recover_closed_json)
from openthesis.research_execution.source_compiler import FrozenSourceContext
from test_model_request_journal import _store


def test_duplicate_in_one_duty_preserves_only_intact_siblings_with_bound_references():
    from openthesis.research_execution.model import ModelStageRequest
    from openthesis.research_execution.model_output import repairable_fields

    contract = ModelOutputContract("official-source-question-v1", (
        OutputField("financial_quality", ("object",)), OutputField("accounting_risk", ("object",))),
        cutoff_continuation=True, field_owners=(("financial_quality", "finance"), ("accounting_risk", "risk")),
        continue_missing=True)
    request = ModelStageRequest("financial-analyst", "system", "user", output_contract=contract,
                                reference_bindings=(("@E1", "source:1"),))
    narrative = ('{"assigned_role_outputs":{"finance":{"claims":[],"claims":[{}],"financial_quality":{"summary":"bad"}},'
                 '"risk":{"accounting_risk":{"summary":"An independently supported risk.","evidence_ids":["@E1"]}}}}')
    receipt = {"_response_error": "duplicate_json_key", "structured_output_valid": False, "narrative": narrative}
    kept = request.decode_candidate(receipt)
    assert set(kept["assigned_role_outputs"]) == {"risk"}
    assert kept["assigned_role_outputs"]["risk"]["accounting_risk"]["evidence_ids"] == ["source:1"]
    assert repairable_fields(kept, contract) == ("financial_quality",)
    assert receipt["narrative"] == narrative and receipt["structured_output_valid"] is False
    for raw in (narrative.replace('"risk":', '"finance":'), narrative + ' trailing',
                narrative.replace('"bad"', '1e9999')):
        assert request.decode_candidate({**receipt, "narrative": raw})["_response_error"] == "duplicate_json_key"
    refusal = {**receipt, "_response_meta": {"finish_reason": "content_filter"}}
    assert request.decode_candidate(refusal)["_response_error"] == "duplicate_json_key"


def test_financial_scope_distinguishes_missing_balances_from_missing_breakdowns():
    from openthesis.research_financial_scope import financial_scope_conflict

    present = {"inventory": {"2026"}, "accounts_receivable": {"2026"}}
    assert financial_scope_conflict("现有证据未提供存货、应收、费用和单季度拆分。", present)
    assert not financial_scope_conflict("本次材料未提供存货周转率及应收账款账龄。", present)
    assert not financial_scope_conflict("材料未提供2021年的期末存货。", present)
    assert not financial_scope_conflict("本次材料未提供存货、应收。", {})
    assert financial_scope_conflict("本期经营现金流下降可能来自营运资金或资本开支节奏。", present)
    assert financial_scope_conflict("Higher capital spending reduced operating cash flow.", present)
    assert financial_scope_conflict("资本支出导致经营活动现金流下滑。", present)
    assert not financial_scope_conflict("资本开支拖累自由现金流。", present)
    assert not financial_scope_conflict("资本开支不能直接解释经营现金流下滑。", present)


def test_verified_cell_can_accompany_an_original_disclosure_but_cannot_establish_a_business_premise_alone():
    from openthesis.research_assertions import AssertionSession, assertion_session, source_bound_analysis
    cell = {"kind": "financial_fact", "concept": "revenue", "value": 3, "evidence_id": "fact:test",
            "validation_status": "VERIFIED", "usage_status": "canonical_research",
            "source_page": 4, "accession_number": "123", "company_cik": "CN:x", "end_date": "2025-12-31",
            "source_url": "https://example.org/a.pdf"}
    disclosure = {"kind": "filing_text", "evidence_id": "filing:disclosure", "document_id": "123",
                  "raw_text": "Our plant started operation during the year.", "company_cik": "CN:x", "end_date": "2025-12-31"}
    text = "The new plant may require more working capital as production increases."
    for records, expected in [([cell, disclosure], True), ([cell], False),
                              ([{**cell, "source_page": None}, disclosure], False),
                              ([{**cell, "company_cik": "other"}, disclosure], False)]:
        with assertion_session(AssertionSession(local_research=True)) as session:
            refs = [record["evidence_id"] for record in records]
            session.classify({"kind": "inference", "text": text, "evidence_ids": refs}, records)
            assert source_bound_analysis(text, refs) == expected


def test_no_progress_slot_shared_by_concurrent_recoveries_and_reopen(tmp_path):
    store = _store(tmp_path)
    with store.connect() as db:
        prepare_plan(db, "journal-run", ["business-analyst", "financial-analyst", "counter-analysis"])
    def dispatch(stage, purpose, index):
        try:
            with store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                reserve(db, "journal-run", {"source_question_route": "same-route", "request_id": str(index),
                    "attempt_id": str(index), "generation": 1, "stage_id": stage},
                    purpose=purpose, input_estimate=100, output_limit=1000)
            return "sent"
        except ProviderError as exc:
            return exc.code
    stages = ["business-analyst", "financial-analyst"]
    for i, stage in enumerate(stages):
        assert dispatch(stage, "generation", i) == "sent"
    with ThreadPoolExecutor(max_workers=2) as workers:
        result = list(workers.map(dispatch, stages, ["field_repair"] * 2, [2, 3]))
    assert sorted(result) == ["MODEL_BASE_NO_PROGRESS", "sent"]
    assert dispatch("counter-analysis", "generation", 4) == "MODEL_BASE_NO_PROGRESS"
    assert dispatch(stages[0], "field_repair", 5) == "MODEL_BASE_NO_PROGRESS"
    with store.connect() as db:
        db.execute("INSERT INTO model_stage_request_heads VALUES(?,?,?,?)", ("journal-run", stages[0], 1, "input"))
        db.execute("INSERT INTO model_base_progress VALUES(?,?,?,?)", ("journal-run", stages[0], 1, 1))
    assert dispatch("counter-analysis", "generation", 6) == "sent"


def test_closed_duty_sections_survive_truncated_wrapper_without_promoting_ambiguous_or_open_fields():
    fields = ["financial_quality", "balance_sheet", "accounting_risk"]
    contract = ModelOutputContract("official-source-question-v1", tuple(OutputField(f) for f in fields),
        field_owners=tuple((f, "financial-analyst") for f in fields))
    value = {"summary": "Result", "evidence_ids": ["filing:1"]}
    candidate = {"assigned_role_outputs": {"financial-analyst": {"sections": dict.fromkeys(fields, value),
        "balance_sheet": {"summary": "Conflicting value"}}},
        "_output_normalization_issues": [{"code": "MODEL_OUTPUT_CONTAINER_INCOMPLETE",
                                         "path": "$.assigned_role_outputs.financial-analyst.sections.accounting_risk"}]}
    result = normalize_stage_output(candidate, contract)
    assert contract.field_value(result, fields[0]) == value
    assert all(contract.field_value(result, f) is None for f in fields[1:])
    assert "financial_quality" in candidate["assigned_role_outputs"]["financial-analyst"]["sections"]


def test_physical_question_repair_preserves_period_scope_and_counterevidence():
    def excerpt(topic):
        return {"kind": "filing_text", "title": "Report · " + topic, "evidence_id": "filing:" + topic,
                "document_id": "annual", "locator": "page:19", "source_url": "https://example.org/ar.pdf",
                "excerpt": "The annual filing describes " + topic, "end_date": "2025-12-31"}
    context = FrozenSourceContext({"company": {"name": "Example"},
        "facts": [{"fact_id": k, "concept": "revenue", "value": n, "currency": "EUR", "unit": "EUR",
                   "scope": "consolidated", "fiscal_period": "FY", "fiscal_year": y, "end_date": f"{y}-12-31", "source_page": 12}
                  for k, n, y in [("now", 30, 2025), ("then", 25, 2024)]],
        "evidence": [excerpt(t) for t in ("business", "risk_factors", "management_discussion", "audit")]})
    role = "financial-analyst"
    prompt = question_prompt(context, role, "en", {"duties": {role: {"sections": ["financial_quality"]}}})
    first = json.loads(prompt)
    claim = first["output_example"]["assigned_role_outputs"][role]["claims"][0]
    observed = first["research_context"]["accepted_facts"][0]
    assert (claim["kind"], claim["value"], claim["end_date"], claim["evidence_ids"]) == (
        "fact", 30, "2025-12-31", [observed["evidence_id"]])
    contract = ModelOutputContract("official-source-question-v1", (OutputField("financial_quality"),))
    repair = field_repair_prompt(prompt, contract, ("financial_quality",))
    assert len(repair.encode()) < len(prompt.encode())
    repair_packet = json.loads(repair)
    packet = repair_packet["research_context"]
    assert repair_packet["output_shape"]["section_patches"]["financial_quality"]["claims"][0]["kind"] == "quote"
    assert all(isinstance(item, str) for item in repair_packet["field_constraints"])
    assert [r["fiscal_year"] for r in packet["accepted_facts"]] == [2025, 2024]
    assert all(r["currency"] == "EUR" and r["source_page"] == 12 for r in packet["accepted_facts"])
    risk = packet["evidence_partitions"]["risk_disclosures"][0]
    assert risk["locator"] == "page:19" and packet["original_documents"][risk["original_document"]].endswith("ar.pdf")

    scenario_contract = ModelOutputContract("official-source-question-v1", (OutputField("scenarios"),))
    scenario_packet = json.loads(field_repair_prompt(prompt, scenario_contract, ("scenarios",)))
    scenario_shape = scenario_packet["output_shape"]["section_patches"]
    assert list(scenario_shape) == ["scenarios"]
    assert {key for key in scenario_shape["scenarios"] if key != "claims"} == {"bear", "base", "bull"}
    assert scenario_shape["scenarios"]["claims"][0]["section_id"] == "scenarios"
    assert any("do not return an array" in item for item in scenario_packet["field_constraints"])
    assert any("omit redundant unknowns" in item for item in scenario_packet["field_constraints"])

    growth_contract = ModelOutputContract("official-source-question-v1", (OutputField("growth_opportunities"),))
    growth_packet = json.loads(field_repair_prompt(prompt, growth_contract, ("growth_opportunities",)))
    growth_shape = growth_packet["output_shape"]["section_patches"]["growth_opportunities"]
    first_business = json.loads(question_prompt(context, "business-analyst", "en", {"duties": {
        "business-analyst": {"sections": ["business_model"]}, "growth-opportunities": {"sections": ["growth_opportunities"]}}}))
    first_growth = first_business["output_example"]["assigned_role_outputs"]["growth-opportunities"]["growth_opportunities"]
    assert first_growth["opportunities"] == growth_shape["opportunities"]
    assert "opportunities" in growth_shape and "items" not in growth_shape
    opportunity = growth_shape["opportunities"][0]
    assert opportunity["time_horizon_years"] is None and opportunity["probability_range"] == []
    assert opportunity["evidence_grade"] == "U"
    assert growth_shape["claims"][0]["section_id"] == "growth_opportunities"
    assert any("do not invent probability or time horizon" in item for item in growth_packet["field_constraints"])


def test_standard_first_reading_forecast_applies_to_dispatch_and_respects_observed_ceiling():
    from types import SimpleNamespace
    from openthesis.providers import ModelConfig, RustModelGatewayProvider
    from openthesis.research import ResearchWorkflow

    route = RustModelGatewayProvider(ModelConfig(configured_model_id="reasoning-route"))
    workflow = object.__new__(ResearchWorkflow)
    workflow.provider = route
    journal = SimpleNamespace(compact_official=True, research_options={"question_packets": True, "thinking": "auto"},
                              capture_scope=lambda: None)
    workflow._model_context = SimpleNamespace(journal=journal)
    assert workflow._stage_planning_output_budget("business-analyst", "business-analyst") == 20_480
    assert workflow._stage_planning_output_budget("research-skeptic", "counter-analysis") == 20_480
    assert workflow._stage_planning_output_budget("research-synthesizer", "final-synthesis") == 20_480
    journal.capture_scope = lambda: ("business-analyst", 1)
    assert workflow._stage_output_budget("business-analyst") == 20_480
    journal.research_options["thinking"] = "off"
    assert workflow._stage_output_budget("business-analyst") == 10_240
    journal.research_options["thinking"] = "auto"
    route.observe_output_termination(finish_reason="length", applied_budget=6000, hard_limit=9000)
    assert workflow._stage_output_budget("business-analyst") == 9000
    assert workflow._stage_planning_output_budget("research-synthesizer", "final-synthesis") == 9000


def test_named_array_field_patch_receipt_is_normalized_only_for_the_exact_target():
    contract = ModelOutputContract("official-source-question-v1", (OutputField("growth_opportunities"),),
        cutoff_continuation=True, field_owners=(("growth_opportunities", "business-analyst"),),
        continue_missing=True)
    original = {"structured_output_valid": True,
        "assigned_role_outputs": {"business-analyst": {}}}
    claim = {"claim_id": "c1", "section_id": "growth_opportunities", "kind": "quote",
        "text": "The company disclosed a specific plan.", "evidence_ids": ["filing:allowed"]}
    received = {"structured_output_valid": True, "section_patches": [{"name": "growth_opportunities",
        "summary": "A source-bound opportunity with an explicit limitation.",
        "opportunities": [{"title": "New customers", "mechanism": "The disclosed plan expands delivery coverage.",
                           "supporting_evidence_ids": ["filing:allowed"]}],
        "evidence_ids": ["filing:allowed"], "claims": [claim]}]}

    merged = merge_field_targets(original, received, contract, ("growth_opportunities",),
        allowed_sources={"filing:allowed"})
    assert merged.progress
    assert merged.accepted_patches == ("growth_opportunities",)
    assert merged.candidate["assigned_role_outputs"]["business-analyst"]["growth_opportunities"]["claims"] == [claim]
    from openthesis.research_execution.model_output import repairable_fields
    short = {"summary": "A summary only.", "evidence_ids": ["filing:allowed"]}
    incomplete = {"structured_output_valid": True, "assigned_role_outputs": {"business-analyst": {"growth_opportunities": short}}}
    assert repairable_fields(incomplete, contract) == ("growth_opportunities",)
    assert not merge_field_targets(original, {"structured_output_valid": True, "section_patches": {"growth_opportunities": short}},
        contract, ("growth_opportunities",), allowed_sources={"filing:allowed"}).progress

    duplicate = {**received, "section_patches": [*received["section_patches"], received["section_patches"][0]]}
    rejected = merge_field_targets(original, duplicate, contract, ("growth_opportunities",),
        allowed_sources={"filing:allowed"})
    assert not rejected.progress and rejected.unresolved_targets == ("growth_opportunities",)
    unbound = merge_field_targets(original,
        {"structured_output_valid": True, "section_patches": {"growth_opportunities": {
            "summary": "A claim with an unbound source.", "evidence_ids": ["filing:outside"]}}},
        contract, ("growth_opportunities",), allowed_sources={"filing:allowed"})
    assert not unbound.progress
    assert unbound.issues[-1]["code"] == "MODEL_FIELD_REPAIR_SOURCE_UNBOUND"


def test_projecting_a_saved_growth_duty_preserves_its_canonical_opportunities():
    from openthesis.research_execution.compact_official import split_candidate
    from openthesis.growth import normalize_growth_output

    opportunity = {"title": "Distribution", "mechanism": "Sales through a new distributor.", "evidence_grade": "U",
                   "supporting_evidence_ids": ["filing:distribution"]}
    duty = {"growth_opportunities": {"summary": "Review distribution."}, "opportunities": [opportunity]}
    first = split_candidate("growth-opportunities", {"assigned_role_outputs": {"growth-opportunities": duty}})
    second = split_candidate("growth-opportunities", first)
    assert second == first
    assert normalize_growth_output(second, {"filing:distribution"}).output["opportunities"][0]["title"] == "Distribution"
    assert "opportunities" not in split_candidate("business-analyst", first)


def test_named_array_partial_target_is_rejected_by_its_index_issue():
    contract = ModelOutputContract("official-source-question-v1", (OutputField("growth_opportunities"),),
        cutoff_continuation=True, continue_missing=True)
    original = {"structured_output_valid": True, "_response_meta": {"finish_reason": "length"}}
    body = ('{"section_patches":[{"name":"growth_opportunities","summary":"complete target",'
        '"evidence_ids":["filing:1"],"claims":[{"claim_id":"c1","section_id":"growth_opportunities",'
        '"kind":"quote","text":"Exact source sentence.","evidence_ids":["filing:1"]}],"extension":"unfinished')
    recovered, issues = recover_closed_json(body)
    assert recovered["section_patches"][0]["name"] == "growth_opportunities"
    assert any(issue["path"].startswith("$.section_patches[0]") for issue in issues)
    received = {"structured_output_valid": True, "section_patches": recovered["section_patches"],
        "_output_normalization_issues": list(issues)}

    result = merge_field_targets(original, received, contract, ("growth_opportunities",),
        allowed_sources={"filing:1"})
    assert not result.progress
    assert result.issues[-1]["code"] == "MODEL_FIELD_REPAIR_TARGET_INVALID"


def test_truncated_scenario_envelope_keeps_closed_cases_but_cannot_be_accepted():
    contract = ModelOutputContract("official-source-question-v1", (OutputField("scenarios"),),
        cutoff_continuation=True, field_owners=(("scenarios", "forecast-scenarios"),), continue_missing=True)
    original = {"structured_output_valid": True, "_response_meta": {"finish_reason": "length"},
        "assigned_role_outputs": {"forecast-scenarios": {}}}
    cases = [{"name": name, "directional_implications": f"{name} case", "supporting_evidence": ["filing:1"],
        "opposing_evidence": ["filing:2"]} for name in ("base", "bear", "bull")]
    body = json.dumps({"section_patches": {"scenarios": {"scenario_items": cases,
        "unknowns": [{"item": "a final sentence"}]}}}, ensure_ascii=False)[:-8]
    recovered, issues = recover_closed_json(body)
    assert len(recovered["section_patches"]["scenarios"]["scenario_items"]) == 3
    assert any(issue["path"] == "$.section_patches.scenarios" for issue in issues)
    received = {"structured_output_valid": True, "section_patches": recovered["section_patches"],
        "_output_normalization_issues": list(issues)}

    result = merge_field_targets(original, received, contract, ("scenarios",),
        allowed_sources={"filing:1", "filing:2"})
    assert not result.progress and result.unresolved_targets == ("scenarios",)
    assert result.issues[-1]["code"] == "MODEL_FIELD_REPAIR_TARGET_INVALID"


def test_split_candidate_promotes_owned_target_claims_without_sibling_claims_and_keeps_flat_legacy():
    from openthesis.research_execution.compact_official import split_candidate

    scenario_claim = {"claim_id": "scenario-quote", "section_id": "scenarios", "kind": "quote",
        "text": "The issuer states its operating plan is uncertain.", "evidence_ids": ["filing:1"]}
    counter_claim = {"claim_id": "counter-claim", "section_id": "counterarguments", "kind": "inference",
        "text": "A separate counterargument.", "evidence_ids": ["filing:2"]}
    assigned = {"assigned_role_outputs": {
        "forecast-scenarios": {"claims": [scenario_claim], "scenarios": {
            "bear": {"summary": "Downside case", "evidence_ids": ["filing:1"]},
            "claims": [scenario_claim]}},
        "counter-analysis": {"claims": [counter_claim], "counterarguments": {"items": []}},
    }}
    duty = split_candidate("forecast-scenarios", assigned)
    assert duty["claims"] == [scenario_claim]
    assert "claims" not in duty["scenarios"]
    assert counter_claim not in duty["claims"]

    flat = split_candidate("forecast-scenarios", {"scenarios": {"summary": "legacy"},
        "claims": [{"kind": "assumption", "text": "legacy root claim"}]})
    assert flat["claims"] == [{"kind": "assumption", "text": "legacy root claim"}]


def test_split_candidate_maps_legacy_growth_claims_losslessly_and_deduplicates():
    from openthesis.research_execution.compact_official import split_candidate

    legacy = {"quote": "公司披露设立相关子公司。", "inference": "该安排可能打开新的服务收入来源。",
        "evidence_ids": ["filing:18", "filing:28"]}
    candidate = {"growth_opportunities": {"items": [{"summary": "酒旅融合：公司披露设立相关子公司。"}],
        "claims": [legacy, legacy]},
        "scenarios": {"claims": [{"quote": "must not cross duties", "evidence_ids": ["filing:99"]}]}}
    projected = split_candidate("growth-opportunities", candidate)
    assert "claims" not in projected["growth_opportunities"]
    assert len(projected["claims"]) == 2
    by_kind = {claim["kind"]: claim for claim in projected["claims"]}
    assert by_kind["quote"]["text"] == legacy["quote"]
    assert by_kind["inference"]["text"] == legacy["inference"]
    assert by_kind["quote"]["section_id"] == "growth_opportunities"
    assert by_kind["quote"]["evidence_ids"] == legacy["evidence_ids"]
    assert all("must not cross" not in claim.get("text", "") for claim in projected["claims"])

