from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
import pdfplumber

from openthesis.domain import Company, FilingDocument
from openthesis.financial_ingestion import (
    FinancialIngestionEngine,
)
from openthesis.financial_sources.ruled_amounts import split_ruled_amount_word


def _joined_amount_word():
    text = "123.45789.01"
    chars = [
        {"text": char, "x0": index, "x1": index + 0.8, "top": 10, "bottom": 20}
        for index, char in enumerate(text)
    ]
    word = {
        "text": text, "x0": 0, "x1": len(text) - 0.2,
        "top": 10, "bottom": 20, "doctop": 100, "direction": "ltr",
    }
    return word, chars


def _vertical_rule(x: float) -> dict[str, float]:
    return {"x0": x, "x1": x, "top": 9, "bottom": 21}


def test_joined_period_amounts_require_one_actual_rule_between_exact_glyphs() -> None:
    word, chars = _joined_amount_word()
    page = SimpleNamespace(chars=chars, vertical_edges=[_vertical_rule(5.9)])
    split = split_ruled_amount_word(page, word)

    assert split is not None
    assert [part["text"] for part in split] == ["123.45", "789.01"]
    assert split[0]["x1"] < 5.9 < split[1]["x0"]

    assert split_ruled_amount_word(
        SimpleNamespace(chars=chars, vertical_edges=[]), word
    ) is None
    assert split_ruled_amount_word(
        SimpleNamespace(chars=chars, vertical_edges=[_vertical_rule(5.9), _vertical_rule(7.9)]),
        word,
    ) is None

    # Single values and incomplete/non-numeric strings do not trigger a glyph scan.
    single = {**word, "text": "1,234.56"}
    incomplete = {**word, "text": "123.45—789.01"}
    assert split_ruled_amount_word(page, single) is None
    assert split_ruled_amount_word(page, incomplete) is None


def _assert_amount(actual: float, expected: str) -> None:
    assert Decimal(str(actual)) == Decimal(expected)


@pytest.mark.skipif(
    not os.environ.get("OPENTHESIS_YUTONG_2025_ANNUAL_PDF"),
    reason="set OPENTHESIS_YUTONG_2025_ANNUAL_PDF to replay the official annual report",
)
def test_formal_ingestion_recovers_yutong_revenue_and_keeps_scope(tmp_path: Path) -> None:
    pdf_path = Path(os.environ["OPENTHESIS_YUTONG_2025_ANNUAL_PDF"])
    company = Company(
        "CN_A:SSE:600066.SH",
        "600066.SH",
        "宇通客车",
        "SSE",
        "CNINFO:gssh0600066",
        "CN_A",
        "CN_A:SSE:600066.SH",
        "CNY",
        "CNY",
        "CAS",
    )
    filing = FilingDocument(
        "cninfo:1225050742",
        company.cik,
        "1225050742",
        "ANNUAL_REPORT",
        "FY",
        "2025-12-31",
        "2026-03-30T16:00:00+00:00",
        "宇通客车2025年年度报告",
        "https://static.cninfo.com.cn/finalpage/2026-03-31/1225050742.PDF",
        str(pdf_path),
    )
    with pdfplumber.open(str(pdf_path)) as source_pdf:
        source_page = source_pdf.pages[52]
        joined = next(
            word for word in source_page.extract_words(keep_blank_chars=False, use_text_flow=False)
            if word["text"] == "41,426,173,982.3437,217,586,604.07"
        )
        ruled_split = split_ruled_amount_word(source_page, joined)
        assert ruled_split is not None
        assert [word["text"] for word in ruled_split] == [
            "41,426,173,982.34", "37,217,586,604.07",
        ]
        assert ruled_split[0]["x1"] < 445.70 < ruled_split[1]["x0"]

    engine = FinancialIngestionEngine(
        cache_dir=tmp_path / "cache",
        checkpoint_dir=tmp_path / "checkpoints",
    )
    dataset = engine.ingest(company, [filing])

    revenues = [fact for fact in dataset.accepted_facts if fact.concept == "revenue"]
    current_revenue = [fact for fact in revenues if fact.fiscal_year == 2025]
    prior_revenue = [fact for fact in revenues if fact.fiscal_year == 2024]
    assert len(current_revenue) == 1
    _assert_amount(current_revenue[0].value, "41426173982.34")
    assert current_revenue[0].scope == "consolidated"
    assert current_revenue[0].source_page == 53
    assert "其中：营业收入" in current_revenue[0].raw_text
    assert all(fact.scope == "consolidated" for fact in revenues)

    page53_candidates, _ = engine.extract_pdf_candidates(
        str(pdf_path), company, filing, candidate_pages=frozenset({53})
    )
    page53_revenue = [
        fact for fact in page53_candidates
        if fact.concept == "revenue" and fact.scope == "consolidated"
    ]
    current_page53 = [fact for fact in page53_revenue if fact.fiscal_year == 2025]
    prior_revenue = [fact for fact in page53_revenue if fact.fiscal_year == 2024]
    assert len(current_page53) == 1
    _assert_amount(current_page53[0].value, "41426173982.34")
    assert len(prior_revenue) == 1
    _assert_amount(prior_revenue[0].value, "37217586604.07")
    assert prior_revenue[0].source_page == 53

    page54_candidates, _ = engine.extract_pdf_candidates(
        str(pdf_path), company, filing, candidate_pages=frozenset({54})
    )
    parent_revenue = [fact for fact in page54_candidates if fact.concept == "revenue"]
    assert {fact.scope for fact in parent_revenue} == {"parent"}
    assert {Decimal(str(fact.value)) for fact in parent_revenue} == {
        Decimal("37975627050.53"),
        Decimal("33189369519.16"),
    }

    operating_profit = [
        fact for fact in page53_candidates
        if fact.concept == "operating_income" and fact.scope == "consolidated"
        and fact.fiscal_year in {2024, 2025}
    ]
    assert {(fact.fiscal_year, fact.source_page) for fact in operating_profit} == {
        (2025, 53), (2024, 53),
    }
    operating_profit_by_year = {fact.fiscal_year: fact.value for fact in operating_profit}
    _assert_amount(operating_profit_by_year[2025], "6478302794.06")
    _assert_amount(operating_profit_by_year[2024], "4671563086.76")

    profit_values = {
        fact.concept: fact.value for fact in dataset.accepted_facts
        if fact.fiscal_year == 2025 and fact.scope == "consolidated"
        and fact.concept in {"net_income", "parent_net_income", "minority_interest_profit"}
    }
    _assert_amount(profit_values["net_income"], "5625176303.69")
    _assert_amount(profit_values["parent_net_income"], "5554481970.90")
    _assert_amount(profit_values["minority_interest_profit"], "70694332.79")
    _assert_amount(
        profit_values["parent_net_income"] + profit_values["minority_interest_profit"],
        "5625176303.69",
    )
