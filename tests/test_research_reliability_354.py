"""Historical financial comparisons and ordinary report citations."""
from copy import deepcopy

import pytest

from openthesis.financials import calculate_metrics
from openthesis.report_document import (
    _report_sources, _verified_financial_quality_comparisons,
    assemble_report_document, render_html, render_markdown,
)
from openthesis.report_projection import project_report_value
from test_financial_report_projection_353 import _fact


def _annual_comparison():
    facts, claims, rows = [], [], []
    for year, revenue, profit, cash in ((2025, 120, 16, 24), (2024, 100, 20, 22)):
        for concept, value in (("revenue", revenue), ("net_income", profit), ("operating_cash_flow", cash)):
            index = len(claims)
            source = _fact(str(year), concept, value, year=year, period="FY", page=index + 1)
            ref = "fact:" + source["fact_id"]
            source.update(scope="consolidated", kind="financial_fact", evidence_id=ref, unit="CNY")
            facts.append(source)
            claim = {**source, "kind": "fact", "claim_id": f"c{index}", "section_ids": ["financial_quality"],
                     "evidence_ids": [ref]}
            claims.append(claim)
            rows.append({"index": index, "claim_id": claim["claim_id"], "normalized_claim": deepcopy(claim),
                         "display_eligible": True, "calculation_eligible": True, "display_state": "verified",
                         "state": "numeric_verified", "evidence_ids": [ref]})
    return claims, {"claim_verifications": rows}, {"metrics": calculate_metrics(facts), "evidence": facts}


def test_verified_comparisons_and_cash_conversion_keep_both_original_periods():
    claims, verification, financial = _annual_comparison()
    (text, refs), = _verified_financial_quality_comparisons(claims, verification, financial, "zh-CN")
    assert "2025年度" in text and "营业收入同比增长20.0%" in text and "净利润同比下降20.0%" in text
    assert "110.0%" in text and "150.0%" in text
    assert set(refs) == {item["evidence_id"] for item in financial["evidence"]}


@pytest.mark.parametrize("mutation", ["unverified", "revised", "wrong_claim", "rejected", "inference"])
def test_untrusted_or_replaced_cells_cannot_supply_financial_comparisons(mutation):
    claims, verification, financial = _annual_comparison()
    for index in (0, 1):
        row = verification["claim_verifications"][index]
        if mutation == "unverified":
            row["calculation_eligible"] = False
        elif mutation == "revised":
            financial["evidence"][index]["value"] += 1
        elif mutation == "wrong_claim":
            row["index"] += 1
        elif mutation == "rejected":
            row["display_eligible"] = False
        else:
            claims[index]["kind"] = "inference"
    assert not _verified_financial_quality_comparisons(claims, verification, financial, "zh-CN")


def test_frozen_citations_keep_their_pages_and_merge_only_unambiguous_documents():
    url = "https://example.test/filing.pdf"
    facts = [{"evidence_id": "f", "document_id": "doc", "source_url": url, "source_document": "甲公司年度报告",
              "locator": "page:9"}, {"evidence_id": "g", "source_url": url, "locator": "page:5;character:0-403"}]
    originals = [{"evidence_id": "f", "source_url": url, "locator": "page:4;character:22-40"}]
    sources, _ = _report_sources(facts, originals, "zh-CN")
    assert len(sources) == 1 and sources[0].title == "甲公司年度报告"
    assert dict(sources[0].evidence_locations)["f"] == "page:4;character:22-40"
    artifact = {"artifact_type": "deterministic-financial-summary", "content": {"evidence": facts}}
    document = assemble_report_document("test", [artifact], language="zh-CN")
    for rendered in (render_markdown(document), render_html(document)):
        assert "甲公司年度报告" in rendered and "character:" not in rendered
        assert "第 5 页" in rendered and "#page=5" in rendered and "#page=9" in rendered
    facts.append({**facts[0], "document_id": "different", "evidence_id": "other"})
    # The frozen f replaces its newer record. Supplying both identified
    # documents explicitly leaves the anonymous URL in its own group.
    facts.append({**facts[0], "evidence_id": "same-doc"})
    assert {source.document_id for source in _report_sources(facts, originals, "zh-CN")[0]} == {url, "doc", "different"}


def test_risk_status_and_supplied_confidence_are_independent():
    claims = [{"claim_id": "risk", "kind": "risk", "text": "回款仍有风险。", "claim_channel": "risk",
               "evidence_id": "f", "evidence_ids": ["f"]}]
    row = {"index": 0, "claim_id": "risk", "state": "reference_only", "display_eligible": True,
           "display_state": "pending_verification", "normalized_claim": dict(claims[0])}
    content = {"report": {"claims": claims}, "verification": {"claim_verifications": [row]}}
    report = {"artifact_type": "research-report", "content": content}
    document = assemble_report_document("test", [report], language="zh-CN")
    text = render_markdown(document)
    assert "1 条风险判断" in text and "未提供这些结论的有效置信度" in text
    assert document.claims[0].state == "pending_verification" and document.claims[0].confidence is None
    row["normalized_claim"]["confidence"] = 0.72
    updated = assemble_report_document("test", [report], language="zh-CN")
    assert updated.claims[0].confidence == 0.72 and updated.claims[0].state == "pending_verification"
    assert "未提供这些结论的有效置信度" not in render_markdown(updated)


def test_detached_claims_apply_the_same_schema_but_keep_unknown_field_diagnostics(caplog):
    claim = {"text": "Revenue increased.", "kind": "fact", "evidence_id": "private-ref",
             "claim_channel": "numeric", "state": "verified"}
    projected = project_report_value([claim], section="claims", include_technical=False)
    assert projected == [{"text": "Revenue increased.", "kind": "fact"}]
    assert not caplog.records
    project_report_value([{**claim, "unrecognized_field": 42}], section="claims", include_technical=False)
    assert caplog.records[-1].unknown_paths == ["claims[0].unrecognized_field"]
