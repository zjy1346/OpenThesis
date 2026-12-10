from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from openthesis.domain import Company, FilingDocument
from openthesis.financial_ingestion import (
    FinancialIngestionEngine,
    PdfCellAST,
    PdfRowAST,
    _manifest_for,
    _merge_visual_rows,
    _period_columns,
    _row_label_source_text,
    _select_period_cell,
)
from openthesis.financial_taxonomy import profit_row_concept


def _row(top: float, *cells: tuple[str, float, float]) -> PdfRowAST:
    positioned = tuple(
        PdfCellAST(text, left, top, right, top + 6)
        for text, left, right in cells
    )
    return PdfRowAST(
        positioned,
        top,
        (
            min(cell.x0 for cell in positioned),
            top,
            max(cell.x1 for cell in positioned),
            top + 6,
        ),
    )


def test_wrapped_parent_and_minority_profit_rows_keep_their_own_values():
    rows = (
        _row(551.22, ("（二）按所有权归属分类", 95.5, 220)),
        _row(565.38, ("1.归属于母公司股东的净利", 116.5, 247)),
        _row(
            572.10,
            ("12,527,201,094.15", 328.3, 418),
            ("13,033,066,612.84", 447.8, 538),
        ),
        _row(579.06, ("润（净亏损以\"-\"号填列）", 95.5, 248)),
        _row(593.10, ("2.少数股东损益（净亏损以", 116.5, 247)),
        _row(
            599.82,
            ("1,512,734,881.28", 333.6, 418),
            ("1,758,247,134.18", 453.1, 538),
        ),
        _row(606.66, ("\"-\"号填列）", 95.5, 170)),
        _row(620.82, ("六、其他综合收益的税后净额", 95.5, 235)),
    )
    columns = _period_columns((
        _row(500, ("2025", 328.3, 418), ("2024", 447.8, 538)),
    ))

    parent = _merge_visual_rows(rows, 1)
    minority = _merge_visual_rows(rows, 4)
    parent_label = _row_label_source_text(parent)
    minority_label = _row_label_source_text(minority)

    assert "归属于母公司股东的净利润" in re.sub(r"\s+", "", parent_label)
    assert "少数股东损益" in re.sub(r"\s+", "", minority_label)
    assert profit_row_concept(parent_label) == "parent_net_income"
    assert profit_row_concept(minority_label) == "minority_interest_profit"
    assert _select_period_cell(parent, 250, columns, 2025).text == "12,527,201,094.15"
    assert _select_period_cell(parent, 250, columns, 2024).text == "13,033,066,612.84"
    assert _select_period_cell(minority, 250, columns, 2025).text == "1,512,734,881.28"
    assert _select_period_cell(minority, 250, columns, 2024).text == "1,758,247,134.18"
    assert "1,512,734,881.28" not in parent.text
    assert "12,527,201,094.15" not in minority.text


@pytest.mark.parametrize(
    (
        "environment_variable",
        "accession",
        "period_end",
        "filed_at",
        "title",
        "expected_parent",
        "expected_group",
        "expected_minority",
    ),
    (
        (
            "OPENTHESIS_WANHUA_2025_ANNUAL_PDF",
            "1225130793",
            "2025-12-31",
            "2026-04-16",
            "万华化学2025年年度报告",
            12_527_201_094.15,
            14_039_935_975.43,
            1_512_734_881.28,
        ),
        (
            "OPENTHESIS_WANHUA_2024_ANNUAL_PDF",
            "1223097325",
            "2024-12-31",
            "2025-04-16",
            "万华化学2024年年度报告",
            13_033_066_612.84,
            14_791_313_747.02,
            1_758_247_134.18,
        ),
    ),
)
def test_official_wanhua_annual_filing_replays_parent_profit_candidates(
    tmp_path,
    environment_variable,
    accession,
    period_end,
    filed_at,
    title,
    expected_parent,
    expected_group,
    expected_minority,
):
    path_value = os.environ.get(environment_variable)
    if not path_value:
        pytest.skip(f"set {environment_variable} to run the official filing replay")
    path = Path(path_value)
    year = int(period_end[:4])
    company = Company(
        "CN_A:SSE:600309.SH",
        "600309.SH",
        "万华化学",
        "SSE",
        "CN:WUHUA",
        "CN_A",
        "CN_A:SSE:600309.SH",
        "CNY",
        "CNY",
        "CAS",
    )
    filing = FilingDocument(
        f"cninfo:{accession}",
        company.cik,
        accession,
        "ANNUAL_REPORT",
        "FY",
        period_end,
        filed_at,
        title,
        f"https://static.cninfo.com.cn/finalpage/{filed_at[:4]}-04-17/{accession}.PDF",
        str(path),
    )

    facts, _evidence = FinancialIngestionEngine(
        cache_dir=tmp_path / "cache",
        checkpoint_dir=tmp_path / "cache",
    ).extract_pdf_candidates(
        str(path),
        company,
        filing,
        _manifest_for(filing),
        candidate_pages=frozenset({83, 84}),
    )

    profit = {
        (fact.concept, fact.fiscal_year): fact.value
        for fact in facts
        if fact.concept in {"net_income", "parent_net_income", "minority_interest_profit"}
        and fact.fiscal_year == year
    }
    assert profit["net_income", year] == pytest.approx(expected_group)
    assert profit["parent_net_income", year] == pytest.approx(expected_parent)
    assert profit["minority_interest_profit", year] == pytest.approx(expected_minority)
