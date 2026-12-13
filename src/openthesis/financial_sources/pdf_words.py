"""Recover printed column boundaries from original positioned PDF glyphs."""
import re

from .statement_periods import chinese_month_interval


def printed_page_halves(words):
    """Locate a two-page spread from paired folios and a repeated publication footer."""
    if not words:
        return None
    left = min(w["x0"] for w in words)
    right = max(w["x1"] for w in words)
    bottom = max(w["bottom"] for w in words)
    width = right - left
    if width < 1.2 * (bottom - min(w["top"] for w in words)):
        return None
    footer = [w for w in words if w["top"] > bottom - 24]
    left_footer = [w for w in footer if w["x1"] < left + .3 * width]
    right_footer = [w for w in footer if w["x0"] > right - .3 * width]
    labels = {w["text"] for w in left_footer if len(w["text"]) >= 6 and not w["text"].isdigit()}
    if not any(w["text"] in labels for w in right_footer):
        return None
    folios = [(a, b) for a in left_footer for b in right_footer
              if re.fullmatch(r"[0-9]{1,4}", a["text"]) and re.fullmatch(r"[0-9]{1,4}", b["text"])
              and int(b["text"]) == int(a["text"]) + 1 and abs(a["top"] - b["top"]) <= 3]
    if len(folios) != 1:
        return None
    a, b = folios[0]
    middle = (a["x0"] + a["x1"] + b["x0"] + b["x1"]) / 4
    if any(w["x0"] < middle < w["x1"] for w in words):
        return None
    return [w for w in words if w["x1"] <= middle], [w for w in words if w["x0"] >= middle]


def source_glyphs(page, word):
    glyphs = sorted((g for g in getattr(page, "chars", ())
                     if word["x0"] - .01 <= g["x0"] <= g["x1"] <= word["x1"] + .01
                     and word["top"] - .01 <= g["top"] <= g["bottom"] <= word["bottom"] + .01),
                    key=lambda g: g["x0"])
    return glyphs if "".join(g["text"] for g in glyphs) == word["text"] else []


def glyph_word(word, text, glyphs):
    left, right = min(g["x0"] for g in glyphs), max(g["x1"] for g in glyphs)
    top, bottom = min(g["top"] for g in glyphs), max(g["bottom"] for g in glyphs)
    return {**word, "text": text, "x0": left, "x1": right, "top": top,
            "bottom": bottom, "width": right - left, "height": bottom - top,
            "doctop": word.get("doctop", word["top"]) + top - word["top"]}


def _split_period_headers(page, word):
    text = word.get("text", "")
    if text.count("年") != 2 or "月" not in text or word.get("direction", "ltr") != "ltr":
        return None
    # Each side must be a complete printed label. Do not split a date range,
    # narrative, or an inconsistent quarter name and month interval.
    halves = re.split(r"(?<=[月）)])(?=20\d{2}年)", text)
    if len(halves) != 2 or not all(chinese_month_interval(part) for part in halves):
        return None
    glyphs = source_glyphs(page, word)
    offset = 0
    for index, glyph in enumerate(glyphs[:-1], 1):
        offset += len(glyph["text"])
        if offset == len(halves[0]):
            following = glyphs[index]
            # Fullwidth punctuation can overhang the next digit.
            if glyph["x0"] + glyph["x1"] < following["x0"] + following["x1"]:
                return [glyph_word(word, halves[0], glyphs[:index]), glyph_word(word, halves[1], glyphs[index:])]
            break
    return None


def _join_touching_comparator_digits(page, words):
    """Ignore overprinted padding that splits the first thousands group.

    Adjacent table columns and note numbers must remain separate. Require a
    complete left amount, an uninterrupted run of actual numeric glyphs on
    the right, and PDF whitespace painted over those same glyphs.
    """
    result = []
    for word in words:
        if (len(result) >= 2 and re.fullmatch(r"\d{1,2}(?:,\d{3}){2,}(?:\.\d+)?", word["text"])
                and re.fullmatch(r"\d", result[-1]["text"])):
            start = len(result)
            while start and re.fullmatch(r"\d", result[start - 1]["text"]):
                start -= 1
            parts = result[start:] + [word]
            literal = "".join(item["text"] for item in parts)
            if (start and re.fullmatch(r"\d{3}(?:,\d{3}){2,}(?:\.\d+)?", literal)
                    and re.fullmatch(r"\d{1,3}(?:,\d{3}){2,}(?:\.\d+)?", result[start - 1]["text"])
                    and abs(result[start - 1]["top"] - word["top"]) <= .5
                    and parts[0]["x0"] - result[start - 1]["x1"] >= 3
                    and all(abs(a["x1"] - b["x0"]) < .1 and abs(a["top"] - b["top"]) < .1
                            and abs(a["bottom"] - b["bottom"]) < .1 for a, b in zip(parts, parts[1:]))):
                ink = [c for c in getattr(page, "chars", ())
                       if parts[0]["x0"] - .01 <= c["x0"] and c["x1"] <= word["x1"] + .01
                       and abs(c["top"] - word["top"]) < .1]
                digits = sorted((c for c in ink if c["text"].strip()), key=lambda c: c["x0"])
                if (any(c["text"] == " " and c["x0"] < parts[0]["x1"] for c in ink)
                        and "".join(c["text"] for c in digits) == literal
                        and len({c.get("fontname") for c in digits}) == 1
                        and all(-.25 < b["x0"] - a["x1"] < .1 for a, b in zip(digits, digits[1:]))):
                    result[start:] = [glyph_word(word, literal, digits)]
                    continue
        result.append(word)
    return result


def statement_page_words(page):
    from .ruled_amounts import split_ruled_amount_word

    words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
    if printed_page_halves(words):
        # Two fonts on the same printed line can have very different glyph
        # boxes. PDF text matrices retain the common baseline independently.
        words = page.extract_words(keep_blank_chars=False, use_text_flow=False, return_chars=True)
        for word in words:
            glyphs = word.pop("chars", ())
            if glyphs and all(g.get("upright") and g.get("matrix") and not g["matrix"][1]
                              and not g["matrix"][2] for g in glyphs):
                positions = [page.height - g["matrix"][5] for g in glyphs]
                if max(positions) - min(positions) <= .5:
                    word["baseline"] = positions[0]
    result = []
    for word in words:
        pieces = _split_period_headers(page, word) or split_ruled_amount_word(page, word)
        result.extend(pieces or (word,))
    return _join_touching_comparator_digits(page, result)
