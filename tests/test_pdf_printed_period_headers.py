from types import SimpleNamespace

from openthesis.financial_ingestion import _period_columns, _positioned_pdf_rows
from openthesis.financial_sources.pdf_words import statement_page_words


def joined_page(left, right, *, missing_glyph=False):
    label = left + right
    glyphs = [{"text": ch, "x0": i * 5, "x1": i * 5 + 5, "top": 10, "bottom": 20}
              for i, ch in enumerate(label)]
    word = {"text": label, "x0": 0, "x1": len(label) * 5, "top": 10, "bottom": 20}
    page = SimpleNamespace(chars=glyphs[:-1] if missing_glyph else glyphs, extract_words=lambda **_: [word])
    return page, word


def test_adjacent_printed_month_intervals_keep_each_original_period_and_glyph_bounds():
    left, right = "2026年前三季度（1-9月）", "2025年前三季度（1-9月）"
    page, _ = joined_page(left, right)
    words = statement_page_words(page)
    assert [(word["text"], word["x0"], word["x1"]) for word in words] == [
        (left, 0, len(left) * 5), (right, len(left) * 5, len(left + right) * 5)]
    columns = _period_columns(_positioned_pdf_rows(words))
    assert [(col.period_start, col.period_end, col.header) for col in columns] == [
        ("2026-01-01", "2026-09-30", left), ("2025-01-01", "2025-09-30", right)]


def test_unresolved_glyphs_or_inconsistent_quarter_stay_intact():
    left, right = "2026年前三季度（1-9月）", "2025年前三季度（1-9月）"
    for prefix, missing in [(left, True), ("2026年第三季度（1-9月）", False), ("期间" + left, False)]:
        page, original = joined_page(prefix, right, missing_glyph=missing)
        assert statement_page_words(page) == [original]
