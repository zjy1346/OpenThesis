import os
from pathlib import Path

import pytest

from openthesis.domain import Company, FilingDocument
from openthesis.financial_ingestion import FinancialIngestionEngine, _positioned_pdf_rows
from openthesis.financial_sources.pdf_words import printed_page_halves


def test_two_printed_pages_keep_independent_rows_and_original_boxes():
    def word(text, x, top, baseline):
        return dict(text=text, x0=x, x1=x+30, top=top, bottom=top+8, baseline=baseline)

    left = [word("资产", 45, 104, 107), word("500", 430, 98, 107)]
    right = [word("投资支出", 630, 103, 107), word("300", 1050, 98, 107),
             word("其他", 630, 121, 125), word("700", 1050, 116, 125)]
    footers = [word("104", 45, 810, 818), word("105", 1100, 810, 818),
               word("公司年度报告名称", 85, 810, 818), word("公司年度报告名称", 995, 810, 818)]
    halves = printed_page_halves(left + right + footers)
    assert halves is not None
    rows = _positioned_pdf_rows(halves[1])
    assert [r.text for r in rows[:2]] == ["投资支出 300", "其他 700"]
    assert rows[0].bbox == (630, 98, 1080, 111)
    assert printed_page_halves(left + right + footers[:2]) is None


def test_hailan_2021_facts_match_printed_consolidated_rows(tmp_path):
    source = os.environ.get("OPENTHESIS_HAILAN_2021_ANNUAL_PDF")
    if not source:
        pytest.skip("set OPENTHESIS_HAILAN_2021_ANNUAL_PDF to replay the annual filing")
    company = Company("CN_A:SSE:600398.SH", "600398.SH", "海澜之家", "SSE", "CN:600398",
                      "CN_A", "CN_A:SSE:600398.SH", "CNY", "CNY", "CAS")
    filing = FilingDocument("cninfo:1213168062", company.cik, "1213168062", "ANNUAL_REPORT", "FY",
                            "2021-12-31", "2022-04-28", "海澜之家集团股份有限公司2021年年度报告",
                            "https://static.cninfo.com.cn/finalpage/2022-04-28/1213168062.PDF", str(Path(source)))
    dataset = FinancialIngestionEngine(cache_dir=tmp_path, checkpoint_dir=tmp_path).ingest(company, [filing])
    rows = {(f.concept, f.source_page): f for f in dataset.accepted_facts
            if f.end_date == "2021-12-31" and f.consolidated_scope == "consolidated"}
    for key, value in {("equity", 55): 14986745716.79, ("revenue", 57): 20188035567.08,
                       ("capital_expenditure", 60): 510672209.73,
                       ("operating_cash_flow", 60): 4361248948.46}.items():
        assert rows[key].value == value
        assert f"{value:,.2f}" in rows[key].raw_text
