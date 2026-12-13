"""Report evidence must survive projection without bypassing committed verification."""
from copy import deepcopy
import json

import pytest

from openthesis.report_document import (
    _bound_report_claim, _model_confidence, _section_financial_facts, _verified_report_cells,
)
from openthesis.research_execution.base_questions import question_prompt, downstream_prompt
from openthesis.research_execution.model_output import ModelOutputContract, OutputField, field_repair_prompt
from openthesis.research_execution.source_compiler import FrozenSourceContext
from test_financial_report_projection_353 import _fact


def _cells():
    claims, rows, evidence = [], [], []
    for i, (concept, value) in enumerate((("assets", 200_000_000), ("liabilities", 50_000_000),
                                         ("capital_expenditure", 12_000_000))):
        cell = _fact("filing-1", concept, value, year=2026, period="Q3", page=i + 1)
        ref = "fact:" + concept
        cell.update(scope="consolidated", kind="financial_fact", unit="CNY", evidence_id=ref)
        evidence.append(cell)
        claim = {**cell, "kind": "fact", "evidence_ids": [ref], "claim_id": f"c{i}"}
        claims.append(claim)
        rows.append({"index": i, "claim_id": claim["claim_id"], "display_eligible": True,
                     "display_state": "verified", "calculation_eligible": True, "state": "numeric_verified",
                     "normalized_claim": deepcopy(claim), "evidence_ids": [ref]})
    return claims, {"claim_verifications": rows}, {"evidence": evidence}


def test_verified_financial_cells_can_restore_sourced_paragraphs_only_in_their_own_scope():
    cells = _verified_report_cells(*_cells())
    balance = {"fact:assets", "fact:liabilities"}
    (body, refs), = _section_financial_facts("balance_sheet", cells, balance, "zh-CN")
    assert set(refs) == balance and "2026-09-30" in body and "25.0%" in body and "2.00 亿元" in body
    assert not _section_financial_facts("management_and_capital_allocation", cells, balance, "zh-CN")
    (body, refs), = _section_financial_facts("management_and_capital_allocation", cells,
                                            {"fact:capital_expenditure"}, "en")
    assert refs == ("fact:capital_expenditure",) and "first nine months of 2026" in body
    assert not _section_financial_facts("existing_growth_engines", cells, set(cells), "en")


@pytest.mark.parametrize("field,value", [
    ("usage_status", "quarantined"), ("usage_status", "comparator"), ("value", 980),
    ("end_date", "2024-09-30"), ("currency", "EUR"), ("unit", "USD"), ("accession_number", "other"),
    ("dimensions", {"segment": "industry"}), ("scope", "parent"), ("company_cik", "other"),
])
def test_mismatched_or_replaced_cells_are_not_admitted(field, value):
    claims, checks, financial = _cells()
    financial["evidence"][1][field] = value
    cells = _verified_report_cells(claims, checks, financial)
    assert not _section_financial_facts("balance_sheet", cells, set(cells), "zh-CN")


def test_source_quote_must_belong_to_the_original_claim_and_artifact():
    claim = {"claim_id": "c1", "text": "Annual disclosure.", "section_ids": ["existing_growth_engines"],
             "evidence_ids": ["document:1"], "confidence": 0.7}
    record = {"claim_id": "c1", "normalized_claim": deepcopy(claim), "display_eligible": True,
              "display_state": "verified", "evidence_ids": ["document:1"]}
    node = {"source_artifact_id": "final", "source_path": "claims[0].text", "claim_ids": ["c1"],
            "body": claim["text"], "evidence_ids": ["document:1"], "validation_state": "verified"}
    def bind(**changes):
        return _bound_report_claim({**node, **changes}, "final", [claim], {0: record})
    assert bind() == claim
    for key, value in (("source_artifact_id", "other"), ("claim_ids", ["c2"]), ("body", "Other text."),
                       ("evidence_ids", ["document:2"]), ("source_path", "claims[1].text"),
                       ("validation_state", "partial")):
        assert bind(**{key: value}) is None
    record["normalized_claim"]["section_ids"] = ["balance_sheet"]
    assert bind() is None


@pytest.mark.parametrize("value", [True, False, -1, 1.01, "0.55", None, {}, float("inf"), float("nan"), 10**500])
def test_never_infer_a_score_from_verification_or_ill_formed_data(value):
    assert _model_confidence({"state": "verified", "confidence": value}) is None
    assert _model_confidence({"state": "verified"}) is None


def test_claim_contract_reaches_base_repair_and_synthesis_requests():
    context = FrozenSourceContext({"company": {"name": "Example"}, "facts": [], "evidence": [{
        "kind": "filing_text", "title": "Annual report · business", "evidence_id": "filing:business",
        "document_id": "annual", "locator": "page:19", "source_url": "https://example.org/ar.pdf",
        "excerpt": "The annual filing describes the business.", "end_date": "2025-12-31"}]})
    role = "business-analyst"
    initial = question_prompt(context, role, "en", {"duties": {role: {"sections": ["business_model"]}}})
    prompt = json.loads(initial)
    assert "confidence" in prompt["task_instructions"]
    examples = prompt["output_example"]["assigned_role_outputs"][role]["claims"]
    assert all(_model_confidence(c) is not None for c in examples)
    repair = json.loads(field_repair_prompt(initial, ModelOutputContract(
        "official-source-question-v1", (OutputField("business_model"),)), ("business_model",)))
    assert "confidence" in repair["output_shape"]["section_patches"]["business_model"]["claims"][0]
    assert "confidence" in " ".join(repair["field_constraints"])
    followup = downstream_prompt(context, "research-synthesizer", "en", {
        "downstream_question": "final-synthesis", "sectional_delivery": {"sections": ["claims"]},
        "verification_gaps": {"claims": ["no_verifiable_claims"]}})
    assert "confidence" in json.loads(followup)["task_instructions"]
    for score in (0, 0.73, 1):
        assert _model_confidence({"confidence": score}) == score
