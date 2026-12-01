"""Pure formal-title semantics shared by extraction and financial admission."""
from __future__ import annotations

import re
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .financial_taxonomy import normalize_financial_label


STATEMENT_MAPPING_VERSION = "statement-scope-dates-v8-cumulative-and-restatement"


def statement_mapping_affected(facts=(), evidence=()) -> bool:
    """Select legacy source observations needing local semantic replay.

    This is cache invalidation only, never an admission rule. Retained raw
    table observations catch even titles whose numeric rows were all lost.
    Geometry/original bytes remain reusable and are not removed.
    """
    def get(item, key, default=""):
        return item.get(key, default) if isinstance(item, dict) else getattr(item, key, default)
    for fact in facts:
        label = normalize_financial_label(get(fact, "reported_concept"))
        if "本行股东" in label or "少数股东的净利润" in label:
            return True
        if (get(fact, "concept") in {"reported_roe", "reported_roe_excluding_nonrecurring"}
                and (float(get(fact, "value", 0) or 0) < 0 or not str(get(fact, "source_column") or "").strip())):
            return True
        if (get(fact, "statement") == "balance_sheet"
                and re.fullmatch(r"\s*(?:19|20)\d{2}\s*年\s*", str(get(fact, "source_column") or ""))):
            return True
    for ref in evidence:
        if not str(get(ref, "evidence_id")).startswith("table-structure:"):
            continue
        try:
            table = json.loads(get(ref, "excerpt"))
            for row in table.get("rows", ()):
                text = " ".join(str(cell.get("text", "")) for cell in row.get("cells", ()))
                compact = normalize_financial_label(text)
                if table.get("statement") in {"income_statement", "cash_flow", "comprehensive_income"} and re.search(
                    r"20\d{2}\s*年\s*(?:(?:前|第)[一二三四]季度|\d{1,2}\s*[-－—–至到]\s*\d{1,2}\s*月)", text,
                ):
                    return True
                if re.search(r"[０-９][０-９，．]*[，．][０-９]|（\s*[０-９]", text):
                    return True
                if re.search(r"未经审计|未經審計|未经审核|未經審核|财务比率|財務比率|合并及公司|合併及公司|加权平均净资产收益率|加權平均淨資產收益率", compact):
                    return True
                if "本行股东" in compact or "少数股东的净利润" in compact:
                    return True
                if "本集团" in compact and "本行" in compact:
                    return True
                if re.fullmatch(r"(?:公司|本行)(?:资产负债表|利润表|现金流量表)(?:续)?", compact):
                    return True
        except (ValueError, TypeError, AttributeError):
            continue
    return False


def needs_statement_remap(payload) -> bool:
    return (payload.get("statement_mapping_version") != STATEMENT_MAPPING_VERSION
        and statement_mapping_affected(payload.get("facts", ()), payload.get("evidence", ())))


STATEMENT_TITLE_MARKERS = {
    "comprehensive_income": (
        "合并综合收益表", "合并綜合收益表", "綜合收益表", "综合收益表", "合併綜合全面收益表", "綜合全面收益表",
        "consolidated statement of comprehensive income", "statement of comprehensive income",
    ),
    "equity_changes": (
        "合并所有者权益变动表", "合併所有者權益變動表", "所有者权益变动表", "所有者權益變動表",
        "合併權益變動表", "權益變動表", "consolidated statement of changes in equity", "statement of changes in equity",
    ),
    "balance_sheet": (
        "合并及公司资产负债表", "合併及公司資產負債表", "合并及母公司资产负债表", "合併及母公司資產負債表",
        "合并资产负债表", "合併資產負債表", "资产负债表", "資產負債表",
        "consolidated balance sheet", "consolidated balance sheets", "balance sheet", "balance sheets",
        "consolidated statement of financial position", "statement of financial position",
    ),
    "income_statement": (
        "合并年初到报告期末利润表", "合并年初至报告期末利润表",
        "合併年初到報告期末利潤表", "合併年初至報告期末利潤表",
        "合并及公司利润表", "合併及公司利潤表", "合并及母公司利润表", "合併及母公司利潤表",
        "合并及公司损益表", "合併及公司損益表",
        "合并利润表", "合併利潤表", "合併損益表", "綜合損益表", "損益表", "利润表", "利潤表",
        "consolidated income statement", "consolidated income statements", "income statement", "income statements",
        "statement of profit or loss", "statement of operations", "statements of operations",
        "statement of income", "statements of income",
    ),
    "cash_flow": (
        "合并年初到报告期末现金流量表", "合并年初至报告期末现金流量表",
        "合併年初到報告期末現金流量表", "合併年初至報告期末現金流量表",
        "合并及公司现金流量表", "合併及公司現金流量表", "合并及母公司现金流量表", "合併及母公司現金流量表",
        "合并现金流量表", "合併現金流量表", "现金流量表", "現金流量表",
        "consolidated cash flow statement", "cash flow statement", "statement of cash flow",
        "consolidated statement of cash flows", "consolidated statements of cash flows", "statement of cash flows",
    ),
}


@dataclass(frozen=True, slots=True)
class StatementHeading:
    """A formal statement title bound to its original page text."""

    kind: str
    scope: str
    raw_text: str
    normalized_title: str
    page: int
    span: tuple[int, int]


_ORDINAL_PREFIX = re.compile(
    r"^\s*(?:"
    r"\d+(?:\.\d+)+(?:[.)、．])?|\d+[.)、．)]|"
    r"[（(][0-9一二三四五六七八九十百零〇ivxlcdm]+[）)]|"
    r"[ivxlcdm]+[.)、．)]"
    r")\s*",
    re.I,
)


def statement_title_evidence_id(document_id: str, page: int, bbox: tuple[float, float, float, float], text: str) -> str:
    return "statement:" + hashlib.sha256(
        f"{document_id}|{page}|{bbox}|{text}".encode("utf-8")
    ).hexdigest()[:24]


def is_narrative_title_tail(candidate: str, preceding: str) -> bool:
    """Reject a wrapped sentence tail, without excluding numbered headings."""
    line = candidate.strip()
    previous = preceding.strip()
    return bool(
        line and line[0].islower() and line.endswith(".")
        and len(previous) >= 35 and previous[-1:].isalpha()
    )


def classify_statement_title(
    text: str,
    *,
    markers: Mapping[str, Sequence[str]] | None = None,
    consolidated_aliases: Sequence[str] = (),
    parent_aliases: Sequence[str] = (),
) -> tuple[str, str] | None:
    """Recognize a formal title, never a narrative mention of a statement.

    Compatibility aliases are supplied by the extraction adapter; this module
    has no source I/O, adapter, compiler, or compatibility-store dependency.
    """
    headings = find_statement_headings(
        text,
        markers=markers,
        consolidated_aliases=consolidated_aliases,
        parent_aliases=parent_aliases,
    )
    if not headings:
        return None
    heading = max(headings, key=lambda item: item.span[0])
    return heading.kind, heading.scope


def find_statement_headings(
    text: str,
    *,
    page: int = 1,
    markers: Mapping[str, Sequence[str]] | None = None,
    consolidated_aliases: Sequence[str] = (),
    parent_aliases: Sequence[str] = (),
) -> tuple[StatementHeading, ...]:
    """Discover numbered or wrapped formal statement headings in page text.

    ``span`` uses Python string offsets into the exact input, and ``raw_text``
    is the corresponding source slice. The ordinal is removed only from
    ``normalized_title``; source evidence is never rewritten.
    """
    markers_by_statement = markers if markers is not None else STATEMENT_TITLE_MARKERS
    physical_lines: list[tuple[int, int, str]] = []
    offset = 0
    for raw_line in text.splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        physical_lines.append((offset, offset + len(line), line))
        offset += len(raw_line)
    if text and not physical_lines:
        physical_lines.append((0, len(text), text))

    scope_aliases = (
        "合并", "合併", "consolidated", "母公司", "parent", "company only", "company-only", "separate",
        *consolidated_aliases, *parent_aliases,
    )

    def clean_title(candidate: str) -> str:
        collapsed = re.sub(r"\s+", " ", candidate).strip()
        return _ORDINAL_PREFIX.sub("", collapsed, count=1).strip()

    def classify(candidate: str) -> tuple[str, str, str] | None:
        clean = clean_title(candidate)
        folded = clean.casefold()
        if len(clean) > 160 or "不是" in clean or "说明" in clean:
            return None
        for statement, title_markers in markers_by_statement.items():
            for marker in title_markers:
                marker_folded = marker.casefold()
                marker_at = folded.find(marker_folded)
                if marker_at < 0:
                    continue
                prefix = folded[:marker_at].strip()
                # These are formal report qualifiers, not narrative text.
                # Strip only an anchored sequence; arbitrary words before a
                # statement title remain ineligible (including TOC entries).
                prefix = re.sub(
                    r"^(?:(?:(?:截至\s*)?20\d{2}\s*年\s*(?:度|半年度|中期|第?[一二三四1234]季度|\d{1,2}\s*月\s*\d{1,2}\s*日(?:止年度|止\d+个月期间)?)?|"
                    r"未经审计|未經審計|未经审核|未經審核|简明|簡明|中期|期中|"
                    r"unaudited\b|condensed\b|interim\b)[\s()（）]*)+", "", prefix,
                ).strip()
                if prefix and not re.fullmatch(
                    r"(?:20\d{2}\s+annual\s+report)?", prefix,
                ) and prefix not in {
                    "母公司", "公司", "本行", "parent", "parent company", "company only", "company-only", "separate",
                    *(alias.casefold().strip() for alias in parent_aliases),
                }:
                    continue
                suffix = folded[marker_at + len(marker_folded):].strip()
                has_scope_suffix = (
                    any(normalize_financial_label(alias) == normalize_financial_label(suffix) for alias in scope_aliases)
                    or re.fullmatch(
                        r"of\s+(?:the\s+)?(?:company\s+as\s+(?:the\s+)?parent|parent\s+company)[.：:。]*", suffix,
                    ) is not None
                )
                if suffix and not (
                    re.fullmatch(r"(?:[\s:：,，.。()（）\[\]{}\-–—]|续|續|continued|continuation|cont[.'’_-]*d)*", suffix)
                    or re.match(r"(?:单位|编制单位|unit|for\s+the\s+year|as\s+of|year\s+ended)", suffix)
                    or has_scope_suffix
                ):
                    continue
                scope = "consolidated" if any(
                    alias.casefold() in folded for alias in ("合并", "合併", "consolidated", *consolidated_aliases)
                ) else "parent"
                return statement, scope, clean
        return None

    headings: dict[tuple[int, int, str, str], StatementHeading] = {}
    preceding = ""
    for index, (start, end, first_line) in enumerate(physical_lines):
        previous_line = preceding
        if first_line.strip():
            preceding = first_line
        if is_narrative_title_tail(first_line, previous_line):
            continue
        candidates = [(end, first_line.strip())]
        if index + 1 < len(physical_lines):
            next_start, next_end, next_line = physical_lines[index + 1]
            line_break = "\r\n" if text[end:end + 2] == "\r\n" else text[end:end + 1]
            if line_break in {"\n", "\r\n", "\r"} and next_start == end + len(line_break):
                first_clean = first_line.strip()
                next_clean = next_line.strip()
                if first_clean and next_clean and len(first_clean) <= 75 and len(next_clean) <= 75:
                    # Only extend a title when the first physical line is not
                    # already a complete formal heading.
                    if classify(first_clean) is None:
                        candidates.append((next_end, f"{first_clean} {next_clean}"))
        for candidate_end, semantic_candidate in candidates:
            identified = classify(semantic_candidate)
            if identified is None:
                continue
            kind, scope, normalized = identified
            span = (start, candidate_end)
            heading = StatementHeading(kind, scope, text[start:candidate_end], normalized, page, span)
            headings[(span[0], span[1], kind, scope)] = heading
    return tuple(sorted(headings.values(), key=lambda item: (item.span[0], item.span[1])))
