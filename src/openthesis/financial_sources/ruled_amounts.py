"""Split joined statement amounts only at a printed rule and glyph boundary."""

from __future__ import annotations

import re

from .pdf_words import glyph_word, source_glyphs


_NUMERIC = r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?"
_AMOUNT = re.compile(rf"(?:[+-]?{_NUMERIC}|\({_NUMERIC}\))\Z")
_SOURCE_TYPOGRAPHY = str.maketrans(
    "０１２３４５６７８９，．（）＋－−", "0123456789,.()+--"
)


def _is_complete_amount(text: str) -> bool:
    return bool(_AMOUNT.fullmatch(text.translate(_SOURCE_TYPOGRAPHY).strip()))


def split_ruled_amount_word(page, word):
    """Return two exact glyph words when a vertical table rule proves the cut.

    No character-width estimate is used. A candidate boundary must lie in the
    physical gap between adjacent source glyphs, and both resulting strings
    must independently be complete numeric amounts. A missing, partial, or
    ambiguous rule leaves the original word untouched for normal parsing.
    """
    text = word.get("text", "")
    canonical = text.translate(_SOURCE_TYPOGRAPHY).strip()
    if (
        not canonical
        or len(canonical) > 96
        or any(char.isspace() for char in text)
        or not re.fullmatch(r"[0-9,.()+-]+", canonical)
        or canonical.count(".") < 2
        or _is_complete_amount(text)
        or word.get("direction", "ltr") != "ltr"
    ):
        return None

    top, bottom = float(word["top"]), float(word["bottom"])
    left, right = float(word["x0"]), float(word["x1"])
    rules: list[float] = []
    edges = getattr(page, "vertical_edges", None)
    if edges is None:
        edges = getattr(page, "lines", ())
    for line in edges:
        x0, x1 = float(line.get("x0", 0.0)), float(line.get("x1", 0.0))
        line_top, line_bottom = float(line.get("top", 0.0)), float(line.get("bottom", 0.0))
        if (
            abs(x1 - x0) <= 0.05
            and left < (x0 + x1) / 2 < right
            and line_top <= top + 0.01
            and line_bottom >= bottom - 0.01
        ):
            rules.append((x0 + x1) / 2)

    if not rules:
        return None

    # Only tokens that cross a full-height printed rule need a page-wide glyph
    # lookup; ordinary words and single amounts exit above.
    glyphs = source_glyphs(page, word)
    if len(glyphs) < 2:
        return None

    candidates: dict[int, float] = {}
    for index, (first, second) in enumerate(zip(glyphs, glyphs[1:]), start=1):
        first_text = "".join(glyph["text"] for glyph in glyphs[:index])
        second_text = "".join(glyph["text"] for glyph in glyphs[index:])
        if not (_is_complete_amount(first_text) and _is_complete_amount(second_text)):
            continue
        gap_left, gap_right = float(first["x1"]), float(second["x0"])
        if gap_left >= gap_right:
            continue
        matching_rules = [rule for rule in rules if gap_left < rule < gap_right]
        if len(matching_rules) == 1:
            candidates[index] = matching_rules[0]

    if len(candidates) != 1:
        return None

    index = next(iter(candidates))
    return (
        glyph_word(word, "".join(g["text"] for g in glyphs[:index]), glyphs[:index]),
        glyph_word(word, "".join(g["text"] for g in glyphs[index:]), glyphs[index:]),
    )
