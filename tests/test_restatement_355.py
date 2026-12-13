"""Only an exact current/old/restated triple can reconcile a cumulative Q3 conflict."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from openthesis.financial_comparatives import comparison_binding
from openthesis.financial_sources.restatement import bind_restatements, restatement_refs
from openthesis.financials import calculate_interim_metrics
from openthesis.report_document import _comparison_version_nodes
from openthesis.research_execution.base_questions import _physical_sources, first_reading
from test_financial_comparative_versions import fact, lineage
from test_financial_pipeline import _filing, _subject

TITLE = "示例股份有限公司 2026 年第三季度报告\n"
SUMMARY = TITLE + """单位：元 币种：人民币
项目 本报告期 上年同期 本报告期比上年同期增减变动幅度(%)
年初至报告期末 上年同期 年初至报告期末比上年同期增减变动幅度(%)
调整前 调整后 调整后 调整前 调整后 调整后
营业收入 20 19 20 0.00 90 95 100 -10.00
归属于上市公司股
东的净利润 5 6 7 -28.57 20 18 25 -20.00
经营活动产生的现
金流量净额
不适用 不适用 不适用 不适用 9 8 10 -10.00"""
REASON = (TITLE + "追溯调整或重述的原因说明：\n本公司因收购子公司，属于同一控制下企业合并事项，"
          "按照中国会计准则有关规定对过往年度财务报表进行重述。")
COMPANY = replace(_subject(), name="示例", accounting_standard="CAS")
FILING = replace(_filing(), fiscal_period="Q3", period_end="2026-09-30", accession_number="q3-26",
                 source_url="https://example.invalid/26.pdf", content_hash="a" * 64)
ORIGINAL = replace(FILING, document_id="prior", period_end="2025-09-30", accession_number="q3-25",
                   source_url="https://example.invalid/25.pdf", content_hash="c" * 64)


def _refs(summary=SUMMARY, reason=REASON):
    return restatement_refs(COMPANY, FILING, SimpleNamespace(page_texts=("cover", summary, reason)))


def _rows(refs=None, concept="revenue", values=(90, 95, 100)):
    rows = []
    for index, amount in enumerate(values):
        year = 2026 if not index else 2025
        row = fact(concept, amount, year, comparator=index == 2, lineage=lineage(str(amount), "1"))
        rows.append(dict(row, company_cik=COMPANY.cik, scope="consolidated", consolidated_scope="consolidated",
            statement="cash_flow" if concept == "operating_cash_flow" else "income_statement",
            fiscal_period="Q3", market="CN_A", validation_status="VERIFIED", provenance_status="verified",
            start_date=f"{year}-01-01", end_date=f"{year}-09-30",
            source_url=FILING.source_url if index != 1 else "https://example.invalid/25.pdf",
            accession_number=FILING.accession_number if index != 1 else "q3-25",
            usage_status="comparator" if index else "canonical_research"))
    bind_restatements(rows, [FILING, ORIGINAL], _refs() if refs is None else refs)
    return rows


@pytest.mark.parametrize("concept,values", [("revenue", (90, 95, 100)),
    ("parent_net_income", (20, 18, 25)), ("operating_cash_flow", (9, 8, 10))])
def test_confirmed_adjustment_reaches_reader_and_rendered_versions(concept, values):
    rows = _rows(concept=concept, values=values)
    binding = comparison_binding(rows[0], rows)
    assert binding.reason == "common_control_restatement"
    assert binding.status == "available" and binding.prior_fact_id == rows[2]["fact_id"]
    physical = _physical_sources(first_reading({"company": {}, "facts": rows}, "financial-analyst"))
    prior = next(item for item in physical["accepted_facts"] if item["value"] == values[2])
    assert prior["comparison_source_pages"] == [2, 3] and "重述" in prior["comparison_basis"]
    assert len(physical["accepted_facts"]) == 2
    metric = calculate_interim_metrics(rows)[0]
    assert metric[concept + "_growth"] == pytest.approx(values[0] / values[2] - 1)
    assert concept not in metric["comparison_versions"]
    for language in ("zh-CN", "zh-TW", "en"):
        text = "\n".join(node.text for node in _comparison_version_nodes([metric], language, "CNY"))
        assert "25.pdf#page=1" in text and "26.pdf#page=2" in text and "26.pdf#page=3" in text
        assert f"{values[1]:,.2f}" in text and f"{values[2]:,.2f}" in text


@pytest.mark.parametrize("refs", [(), _refs()[:1], _refs(SUMMARY, TITLE + "发生同一控制下企业合并"),
    _refs(SUMMARY.replace("单位：元", "单位：万元")), _refs(SUMMARY.replace("-10.00", "-8.00")),
    _refs(SUMMARY.replace("调整前 调整后", "调整后 调整前")),
    (_refs()[0], replace(_refs()[1], content_hash="b" * 64))])
def test_insufficient_or_changed_proof_does_not_license_a_comparison(refs):
    rows = _rows(refs=refs)
    assert comparison_binding(rows[0], rows).status == "conflict"
    assert calculate_interim_metrics(rows)[0]["revenue_growth"] is None


@pytest.mark.parametrize("index,changes", [(0, {"value": 89}), (1, {"value": 96}), (2, {"value": 99}),
    (1, {"source_page": None}), (2, {"normalization_lineage": None}), (1, {"validation_status": "INCOMPLETE"}),
    (0, {"start_date": "2026-07-01"}), (1, {"source_url": FILING.source_url}),
    (1, {"accession_number": "unrelated"})])
def test_changed_or_unproven_original_never_overrides_conflict(index, changes):
    rows = _rows()
    rows[index].update(changes)
    assert comparison_binding(rows[0], rows).status != "available"


def test_unexplained_third_value_and_group_net_profit_are_not_reconciled():
    rows = _rows()
    rows.append(dict(rows[1], fact_id="third", value=85, normalization_lineage=lineage("85", "1")))
    assert comparison_binding(rows[0], rows).status == "conflict"
    rows = _rows(concept="net_income", values=(20, 18, 25))
    assert comparison_binding(rows[0], rows).status == "conflict"
