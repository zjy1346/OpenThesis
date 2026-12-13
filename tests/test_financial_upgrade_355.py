from __future__ import annotations

import pytest

from openthesis.financial_taxonomy import (
    cost_row_concept,
    cost_row_reduction_prefix_is_valid,
)
from openthesis.financial_ingestion import (
    PdfCellAST,
    PdfRowAST,
    _period_columns,
    _period_revision_rank,
)


CONCH_2025_CONSOLIDATED_COST_ROW = (
    "二、减：营业成本 五、43 62,589,049,730 71,272,048,885"
)


def test_conch_annual_cost_row_allows_numbered_accounting_reduction_prefix() -> None:
    assert cost_row_concept(CONCH_2025_CONSOLIDATED_COST_ROW) == "cost_of_revenue"
    assert cost_row_reduction_prefix_is_valid(
        "二减", CONCH_2025_CONSOLIDATED_COST_ROW, "cost_of_revenue",
    )


@pytest.mark.parametrize(
    ("prefix", "source_row", "concept"),
    [
        ("二减", CONCH_2025_CONSOLIDATED_COST_ROW, "revenue"),
        ("二加", CONCH_2025_CONSOLIDATED_COST_ROW, "cost_of_revenue"),
        ("二减", "二、减：营业成本率 五、43 62.5%", "cost_of_revenue"),
        ("二减", "二、减：营业总成本 五、43 70,000,000,000", "cost_of_revenue"),
    ],
)
def test_numbered_reduction_prefix_exception_stays_bound_to_exact_cost_family(
    prefix: str, source_row: str, concept: str,
) -> None:
    assert not cost_row_reduction_prefix_is_valid(prefix, source_row, concept)


def test_split_annual_header_keeps_explicit_restated_comparator_column() -> None:
    rows = (
        PdfRowAST((PdfCellAST("2023年", 498.1, 171.9, 532.1, 182.9),), 171.9,
                  (498.1, 171.9, 532.1, 182.9)),
        PdfRowAST((
            PdfCellAST("项目", 87.8, 180.0, 109.0, 190.6),
            PdfCellAST("附注", 307.2, 180.0, 328.4, 190.6),
            PdfCellAST("2024年", 404.5, 179.6, 438.6, 190.6),
        ), 179.6, (87.8, 179.6, 438.6, 190.6)),
        PdfRowAST((PdfCellAST("（经重述）", 479.3, 187.7, 532.1, 198.3),), 187.7,
                  (479.3, 187.7, 532.1, 198.3)),
        PdfRowAST((
            PdfCellAST("一、营业收入", 87.8, 203.4, 151.0, 214.0),
            PdfCellAST("五、42", 301.5, 203.0, 334.3, 214.0),
            PdfCellAST("91,029,615,303", 365.3, 202.6, 438.4, 213.2),
            PdfCellAST("141,157,206,613", 453.1, 202.6, 532.0, 213.2),
        ), 202.6, (87.8, 202.6, 532.0, 214.0)),
    )

    columns = _period_columns(rows, "CNY", source_page=108)

    assert [(item.year, item.header) for item in columns] == [
        (2024, "2024年"),
        (2023, "2023年（经重述）"),
    ]
    assert _period_revision_rank(columns[1].header) == 3


def test_balance_dates_span_item_caption_and_staggered_baselines():
    def row(top, *items):
        cells = tuple(PdfCellAST(text, x, top, x + width, top + 11) for text, x, width in items)
        return PdfRowAST(cells, top, (cells[0].x0, top, cells[-1].x1, top + 11))

    rows = (
        row(174, ("2023年", 498, 35)),
        row(183, ("2024年", 403, 35)),
        row(193, ("项目", 87, 22), ("附注", 306, 22), ("12月31日", 487, 47)),
        row(202, ("12月31日", 392, 47)),
        row(212, ("（经重述）", 481, 53)),
        row(231, ("资产总计", 87, 55), ("100,000", 368, 70), ("99,999", 464, 70)),
    )
    columns = _period_columns(rows, "CNY", source_page=102)
    assert [(item.year, item.header) for item in columns] == [
        (2024, "2024年12月31日"), (2023, "2023年12月31日（经重述）"),
    ]
    assert not _period_columns((rows[0], row(222, ("项目", 87, 22), ("2024年", 403, 35))), "CNY")


@pytest.mark.parametrize("pieces", [("1", "85,389,128,400"), ("1", "9", "8,021,296,818")])
def test_overprinted_padding_does_not_remove_leading_digits_from_equity(pieces):
    from types import SimpleNamespace
    from openthesis.financial_sources.pdf_words import _join_touching_comparator_digits

    def box(text, x):
        return dict(text=text, x0=x, x1=x + len(text) * 6, top=20, bottom=31, fontname="Arial")

    literal = "".join(pieces)
    ink = [box(char, 450 + i * 6) for i, char in enumerate(literal)]
    words = [box("187,940,358,985", 340)] + [box(part, 450 + i * 6) for i, part in enumerate(pieces)]
    page = SimpleNamespace(chars=[box(" ", 450), *ink])
    merged = _join_touching_comparator_digits(page, words)
    assert [item["text"] for item in merged] == ["187,940,358,985", literal]
    assert (merged[1]["x0"], merged[1]["x1"]) == (450, ink[-1]["x1"])
    for unproven in [ink, [box(" ", 450), *ink[1:]]]:
        assert _join_touching_comparator_digits(SimpleNamespace(chars=unproven), words) == words
    for other in [[box("附注", 340), *words[1:]], [words[0], box("1", 441), *words[2:]]]:
        assert _join_touching_comparator_digits(page, other) == other
