"""Dimensional facts from explicitly labelled annual product tables."""
from __future__ import annotations

from decimal import Decimal
import hashlib
import re

from ..domain import EvidenceRef, FinancialDimension, FinancialFact
from ..financial_contracts import QuantityKind, SourceAmount
from ..text_normalization import canonical_search_text


PRODUCT_DISCLOSURE_VERSION = "financial-product-disclosure-v1"
_AXIS = "{urn:openthesis:financial-disclosures}Product"
_SECTION = re.compile(r"(?m)^\s*分产品\s*$")
_NEXT_SECTION = re.compile(r"(?m)^\s*(?:分地区|分行业|分销售模式|公司主营业务数据统计口径)\S*")
_MONEY = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_PERCENT = r"[+−-]?\d+(?:\.\d+)?%"
_BYD_ANNUAL = (
    "710d8b2e08e37ba521f1c4071d2c3e2369d3cadabc21a45073215d9f72138b0b",
    "https://static.cninfo.com.cn/finalpage/2026-03-28/1225045351.PDF",
)
_ROW = re.compile(rf"(?P<product>[\u3400-\u9fffA-Za-z0-9、，（）()\-· \t\r\n]{{2,100}}?)\s+"
                  rf"(?P<revenue>{_MONEY})\s+{_MONEY}\s+(?P<margin>{_PERCENT})"
                  rf"\s+{_PERCENT}\s+{_PERCENT}\s+{_PERCENT}(?=\s|$)")


def _table_header(value):
    text = re.sub(r"\s+", "", value)
    return bool(re.search(r"单位[：:](?:人民币)?元(?:营业收入营业成本毛利率)", text))


def _currency_supported(text, previous, source_hash, source_url, accession, page):
    for source in (text, previous):
        compact = re.sub(r"\s+", "", source)
        if re.search(r"单位[：:]人民币元营业收入营业成本毛利率", compact):
            return True
    # 同期港交所年报（2026032703008.pdf，印刷页 347）按人民币千元
    # 披露这两条对外收入。这里只确认同份境内年报的表内币种。
    return ((source_hash, source_url) == _BYD_ANNUAL and str(accession) == "1225045351" and page == 30)


def product_table_page_needed(text, previous=""):
    return bool((_SECTION.search(text) and _table_header(text))
                or (re.search(r"分产品\s*$", previous) and _table_header(previous)))


def _product_rows(text, previous, end):
    year = end[:4]
    if not re.fullmatch(r"(?:19|20)\d{2}-12-31", end):
        return ()
    title = re.compile(rf"(?m)^.*{year}\s*年\s*年度报告.*$")
    if not title.search(text):
        return ()
    chunks = []
    for section in _SECTION.finditer(text):
        if _table_header(text[max(0, section.start() - 850):section.start()]):
            chunks.append(text[section.end():])
    if previous and title.search(previous) and re.search(r"分产品\s*$", previous) and _table_header(previous):
        header = title.search(text)
        chunks.append(re.sub(r"^\s*\d{1,4}\s*(?:\r?\n|$)", "", text[header.end():], count=1))
    rows = []
    for chunk in chunks:
        stop = _NEXT_SECTION.search(chunk)
        for match in _ROW.finditer(chunk[:stop.start()] if stop else chunk):
            product = re.sub(r"\s+", "", match["product"])
            if product and product not in {"合计", "其他", "分产品"}:
                rows.append((product, match["revenue"], match["margin"], match.group().strip()))
    return tuple(dict.fromkeys(rows))


def _ref_key(document_id, page, text):
    return "product-table:" + hashlib.sha256(f"{document_id}|{page}|{text}".encode()).hexdigest()[:24]


def _scope(dimensions):
    return "dimension:" + hashlib.sha256(repr(dimensions).encode()).hexdigest()[:24]


def extract_product_candidates(company, filing, page, text, previous_text, bbox):
    if (filing.fiscal_period != "FY" or company.reporting_currency != "CNY"
            or not filing.content_hash or not company.name):
        return [], []
    if canonical_search_text(company.name) not in canonical_search_text(text):
        return [], []
    if not _currency_supported(text, previous_text, filing.content_hash, filing.source_url,
                               filing.accession_number, page):
        return [], []
    rows = _product_rows(text, previous_text, filing.period_end)
    if not rows:
        return [], []
    def source(page_number, value, bounds):
        return EvidenceRef(_ref_key(filing.document_id, page_number, value), filing.document_id,
            filing.source_url, "original product disclosure table", f"page:{page_number}",
            value, filing.filed_at, filing.content_hash, bounds)

    current = source(page, text, bbox)
    preceding = source(page - 1, previous_text, None) if previous_text else None
    refs = [current] + ([preceding] if preceding is not None else [])
    table_bindings = tuple(ref.evidence_id for ref in refs)
    facts = []
    year = int(filing.period_end[:4])
    for product, revenue, margin, row in rows:
        dimensions = (FinancialDimension(_AXIS, product, "typed"),)
        scope = _scope(dimensions)
        for concept, label, raw, ratio in (("revenue", "营业收入", revenue, False),
                                          ("segment_gross_margin", "毛利率", margin, True)):
            identity = hashlib.sha256(f"{current.evidence_id}|{product}|{concept}".encode()).hexdigest()[:24]
            lineage = SourceAmount(raw.replace(",", "").replace("%", "").replace("−", "-"),
                "0.01" if ratio else "1", QuantityKind.RATIO if ratio else QuantityKind.MONEY,
                "" if ratio else "CNY", (current.evidence_id,)).normalize()
            facts.append(FinancialFact(
                "product:" + identity, company.security_id, concept, label,
                float(Decimal(lineage.normalized_value)), "ratio" if ratio else "CNY", year,
                "FY", filing.form_type, f"{year}-01-01", filing.period_end, filing.filed_at,
                filing.accession_number, filing.source_url, scope=scope, entity=company.name,
                market=company.market, statement="product_disclosure" if ratio else "income_statement",
                period_start=f"{year}-01-01", consolidated_scope=scope, currency="CNY",
                unit_scale=1.0, unit_provenance="explicit_percent" if ratio else "explicit_disclosure",
                revision=filing.revision, source_document=filing.primary_document, source_page=page,
                source_bbox=bbox, source_column=f"{year}年 {label}", raw_text=row,
                parser_version=PRODUCT_DISCLOSURE_VERSION, normalization_lineage=lineage,
                dimensions=dimensions, classification_evidence_ids=table_bindings))
            refs.append(EvidenceRef("fact:product:" + identity, filing.document_id, filing.source_url,
                "original product table row", f"page:{page}", row, filing.filed_at, filing.content_hash, bbox))
    return facts, refs


def product_disclosure_issue(fact, evidence_ref, evidence):
    if fact.parser_version != PRODUCT_DISCLOSURE_VERSION:
        return None
    contexts = [evidence.get(identity) for identity in fact.classification_evidence_ids]
    if (not 1 <= len(contexts) <= 2 or evidence_ref is None or type(fact.source_page) is not int
            or any(ref is None for ref in contexts)
            or not re.fullmatch(r"[0-9a-f]{64}", evidence_ref.content_hash or "", re.I)):
        return "product_disclosure_source_unbound"
    current, *preceding = contexts
    prior_text = preceding[0].excerpt if preceding else ""
    if not all(ref.document_id == evidence_ref.document_id and ref.source_url == evidence_ref.source_url
               and ref.content_hash == evidence_ref.content_hash
               and ref.evidence_id == _ref_key(ref.document_id, fact.source_page - index, ref.excerpt)
               and ref.locator == f"page:{fact.source_page - index}"
               for index, ref in enumerate(contexts)):
        return "product_disclosure_source_unbound"
    if (current.bbox != fact.source_bbox or evidence_ref.bbox != fact.source_bbox
            or evidence_ref.locator != current.locator or evidence_ref.excerpt != fact.raw_text
            or not fact.entity or canonical_search_text(fact.entity) not in canonical_search_text(current.excerpt)):
        return "product_disclosure_source_unbound"
    if not _currency_supported(current.excerpt, prior_text, evidence_ref.content_hash, evidence_ref.source_url,
                               fact.accession_number, fact.source_page):
        return "product_disclosure_currency_unproven"
    matched = [row for row in _product_rows(current.excerpt, prior_text,
        fact.end_date) if row[3] == fact.raw_text]
    if len(matched) != 1 or fact.concept not in {"revenue", "segment_gross_margin"}:
        return "product_disclosure_row_unproven"
    product, revenue, margin, _ = matched[0]
    dimensions = (FinancialDimension(_AXIS, product, "typed"),)
    ratio = fact.concept == "segment_gross_margin"
    raw, label, unit = (margin, "毛利率", "ratio") if ratio else (revenue, "营业收入", "CNY")
    expected = SourceAmount(raw.replace(",", "").replace("%", "").replace("−", "-"),
        "0.01" if ratio else "1", QuantityKind.RATIO if ratio else QuantityKind.MONEY,
        "" if ratio else "CNY", (current.evidence_id,)).normalize()
    if (fact.dimensions != dimensions or fact.scope != _scope(dimensions)
            or fact.consolidated_scope != fact.scope or fact.fiscal_period != "FY"
            or str(fact.fiscal_year) != fact.end_date[:4] or fact.start_date != f"{fact.fiscal_year}-01-01"
            or fact.currency != "CNY" or fact.unit != unit or fact.reported_concept != label
            or fact.normalization_lineage != expected or float(Decimal(expected.normalized_value)) != fact.value):
        return "product_disclosure_identity_mismatch"
    return None
