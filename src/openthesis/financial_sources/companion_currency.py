"""Bind a quarter's literal scale to an original same-fiscal-year presentation basis."""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import json
import re

from ..domain import EvidenceRef, FinancialNormalizationLineage
from ..financial_unit_declarations import combined_money_unit
from ..text_normalization import canonical_search_text
from .document_units import discover_presentation_currencies


PREFIX = "unit:companion:"
_SOURCE = "presentation-basis:"
_PERIOD_NAMES = {"Q1": "第一季度", "Q3": "第三季度", "H1": "半年度"}
_ENDINGS = {"Q1": "-03-31", "Q3": "-09-30", "H1": "-06-30"}
_STATEMENTS = {"balance_sheet", "income_statement", "cash_flow"}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _title(text, period, name):
    match = re.fullmatch(r"([\u3400-\u9fff·a-z]{2,80}?(?:股份有限公司|有限责任公司|有限公司))"
                         + re.escape(period), canonical_search_text(text))
    if match and canonical_search_text(name) in match[1]:
        return match[1]
    return ""


def _cas_basis(text):
    value = canonical_search_text(text)
    return bool(re.search(
        r"(?:本公司|本集团|本财务报表|财务报表).{0,130}(?:按照|根据|依据|以)"
        r".{0,80}企业会计准则.{0,140}(?:编制|为基础)"
        r"|(?:本集团|本公司)执行(?:财政部颁布的)?企业会计准则"
        r"|(?:本集团|本公司)编制的财务报表符合企业会计准则的要求", value))


def _source_ref(filing, kind, page, excerpt):
    identity = [filing.document_id, filing.content_hash, filing.source_url, kind, page, excerpt]
    return EvidenceRef(_SOURCE + sha256(_json(identity).encode()).hexdigest(), filing.document_id,
                       filing.source_url, kind, f"page:{page}", excerpt, filing.filed_at, filing.content_hash)


def original_basis_refs(company, filing, context):
    """Keep only original excerpts needed by a later, independently parsed report."""
    kind = filing.fiscal_period
    if (company.market != "CN_A" or company.accounting_standard != "CAS" or kind not in _PERIOD_NAMES
            or filing.company_cik not in {company.cik, company.security_id} or filing.revision != "original"
            or not re.fullmatch(r"[a-f0-9]{64}", filing.content_hash)
            or not re.fullmatch(r"20\d{2}" + _ENDINGS[kind], filing.period_end)
            or any(item.currency != "CNY" and item.scope in {"all", "consolidated"}
                   for item in (*context.units.declarations, *context.units.presentation_currencies))):
        return ()
    period = filing.period_end[:4] + "年" + _PERIOD_NAMES[kind] + "报告"
    titles = {}
    for page, text in enumerate(context.page_texts[:3], 1):
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        for index, line in enumerate(lines):
            for excerpt in (line, "\n".join(lines[index:index + 2])):
                issuer = _title(re.sub(r"全文\s*$", "", excerpt), period, company.name)
                if issuer:
                    titles.setdefault(issuer, (page, excerpt))
    if len(titles) != 1:
        return ()
    identity = _source_ref(filing, "issuer-filing-title", *next(iter(titles.values())))
    if kind != "H1":
        return (identity,)
    declaration = context.units.currency_for_scope("consolidated")
    if not declaration or declaration.currency != "CNY":
        return ()
    basis = next(((page, text.strip()) for page, text in enumerate(context.page_texts, 1)
                  if len(text) <= 7000 and _cas_basis(text)), None)
    if basis is None:
        return ()
    return (identity, _source_ref(filing, "cas-preparation-basis", *basis),
            _source_ref(filing, "consolidated-presentation-currency", declaration.page, declaration.excerpt))


def _titles_match(quarter_title, other_title, name, year, quarter):
    quarter = _title(re.sub(r"全文\s*$", "", quarter_title), year + "年" + _PERIOD_NAMES[quarter] + "报告", name)
    return bool(quarter and quarter == _title(re.sub(r"全文\s*$", "", other_title), year + "年半年度报告", name))


def _identity(ref):
    return {"document_id": ref.document_id, "sha256": ref.content_hash, "url": ref.source_url,
            "locator": ref.locator, "excerpt": ref.excerpt}


def _proof(company, filing, quarter_refs, candidates):
    if not quarter_refs or filing.fiscal_period not in {"Q1", "Q3"}:
        return None
    quarter = quarter_refs[0]
    year = filing.period_end[:4]
    same_year = [(item, refs) for item, refs in candidates if item.company_cik == filing.company_cik
                 and item.period_end == year + "-06-30" and item.fiscal_period == "H1"]
    if len(same_year) != 1 or len(same_year[0][1]) != 3:
        return None
    support, (title, basis, currency) = same_year[0]
    if not _titles_match(quarter.excerpt, title.excerpt, company.name, year, filing.fiscal_period):
        return None
    payload = {"schema": "same-fiscal-year-cas-currency-v1", "currency": "CNY", "issuer": filing.company_cik,
               "company_name": company.name, "accession": filing.accession_number, "period_end": filing.period_end,
               "quarter": filing.fiscal_period, "same_fiscal_year_disclosure_period_end": support.period_end,
               "original": _identity(quarter), "other_title": _identity(title),
               "other_cas_basis": _identity(basis), "other_currency": _identity(currency)}
    excerpt = _json(payload)
    return EvidenceRef(PREFIX + sha256(excerpt.encode()).hexdigest(), filing.document_id, filing.source_url,
                       "same-fiscal-year consolidated presentation currency", quarter.locator, excerpt,
                       filing.filed_at, filing.content_hash)


def proves_companion_currency(ref, fact):
    """Replay the exact original captions, quarter identity, and scope."""
    try:
        payload = json.loads(ref.excerpt)
        quarter, period = payload["quarter"], payload["period_end"]
        year = period[:4]
        original, title, cas, currency = (payload[key] for key in
                                          ("original", "other_title", "other_cas_basis", "other_currency"))
        identity = tuple(title[field] for field in ("document_id", "sha256", "url"))
        if (payload["schema"] != "same-fiscal-year-cas-currency-v1" or payload["currency"] != "CNY"
                or ref.evidence_id != PREFIX + sha256(_json(payload).encode()).hexdigest()
                or fact.market != "CN_A" or fact.currency != "CNY" or fact.scope != "consolidated"
                or fact.consolidated_scope != "consolidated" or fact.statement not in _STATEMENTS
                or fact.company_cik != payload["issuer"] or fact.accession_number != payload["accession"]
                or quarter not in {"Q1", "Q3"} or period != year + _ENDINGS[quarter]
                or payload["same_fiscal_year_disclosure_period_end"] != year + "-06-30"
                or ref.content_hash != original["sha256"] or ref.source_url != original["url"]
                or ref.source_url != fact.source_url or ref.document_id != original["document_id"]
                or identity[0] == ref.document_id or identity[1] == ref.content_hash or identity[2] == ref.source_url
                or any(tuple(item[field] for field in ("document_id", "sha256", "url")) != identity for item in (cas, currency))
                or any(not (re.fullmatch(r"[a-f0-9]{64}", item["sha256"]) and re.fullmatch(r"page:[1-9]\d*", item["locator"]))
                       for item in (original, title, cas, currency))
                or not _titles_match(original["excerpt"], title["excerpt"], payload["company_name"], year, quarter)
                or not _cas_basis(cas["excerpt"])):
            return False
        allowed_periods = {(quarter, period)}
        if fact.usage_status == "comparator":
            prior = str(int(year) - 1)
            allowed_periods.add((quarter, prior + _ENDINGS[quarter]))
            if fact.statement == "balance_sheet":
                allowed_periods.update((kind, prior + "-12-31") for kind in ("FY", quarter))
        declarations = discover_presentation_currencies((currency["excerpt"],))
        return ((fact.fiscal_period, fact.end_date) in allowed_periods
                and {item.currency for item in declarations if item.scope in {"all", "consolidated"}} == {"CNY"})
    except (KeyError, ValueError, TypeError):
        return False


def bind_companion_currencies(company, filings, parsed):
    """Extend unambiguous literal money candidates before the ordinary validator."""
    if company.market != "CN_A" or company.accounting_standard != "CAS":
        return parsed
    originals = [(filing, tuple(sorted((ref for ref in parsed.get(filing.document_id, ((), (), None))[1]
                        if ref.evidence_id.startswith(_SOURCE)), key=lambda ref: {
                            "issuer-filing-title": 0, "cas-preparation-basis": 1,
                            "consolidated-presentation-currency": 2}[ref.title]))) for filing in filings]
    for filing, source_refs in originals:
        proof = _proof(company, filing, source_refs, originals)
        if proof is None:
            continue
        facts, refs, failure = parsed[filing.document_id]
        by_id = {ref.evidence_id: ref for ref in refs}
        updated = []
        for fact in facts:
            lineage = FinancialNormalizationLineage.from_value(fact.normalization_lineage)
            if (lineage is not None and not lineage.inputs and lineage.quantity_kind == "money"
                    and all(key in by_id for key in lineage.unit_evidence_ids)
                    and not any(key.startswith("unit:parallel:") for key in lineage.unit_evidence_ids)
                    and proves_companion_currency(proof, fact)):
                unit = combined_money_unit(by_id[key].excerpt for key in lineage.unit_evidence_ids)
                if not unit.currencies and unit.scale_explicit and unit.scales == frozenset({"1"}):
                    fact = replace(fact, unit_provenance="companion_presentation_basis", normalization_lineage=replace(
                        lineage, unit_evidence_ids=(*lineage.unit_evidence_ids, proof.evidence_id)))
            updated.append(fact)
        if updated != facts:
            parsed[filing.document_id] = (updated, [*refs, proof], failure)
    return parsed
