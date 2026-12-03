"""Reviewed presentation currencies for quarterlies with a literal scale only."""
from __future__ import annotations

from hashlib import sha256
import json

from ..domain import EvidenceRef


VERSION = "parallel-statement-units-v1"
PREFIX = "unit:parallel:"
# Each translation declares RMB in each of the three consolidated statements.
# Bind it to exact Chinese bytes. The translation never supplies amounts or
# presentation scale, and a replacement or amended document needs fresh proof.
_BYD_Q3 = {
    "1224776127": (
        "f811d53ccf948c7119c90f423b08a6f8dd8a24b738ab063f612ab17d66725593",
        "https://static.cninfo.com.cn/finalpage/2025-10-31/1224776127.PDF", "2025-09-30",
        "https://www1.hkexnews.hk/listedco/listconews/sehk/2025/1030/2025103001667.pdf", (11, 15, 21),
    ),
    "1225641442": (
        "89bbf1be2aaca2104330a41186c6fc2ac24d1dc8d5feb5b5f31e8355840130ec",
        "https://static.cninfo.com.cn/finalpage/2026-10-30/1225641442.PDF", "2026-09-30",
        "https://www.hkexnews.hk/listedco/listconews/sehk/2026/1029/2026102900816.pdf", (9, 13, 17),
    ),
}
_GREE_Q3 = {
    "1224779019": (
        "e88ed4ad7c8fe5371a55302d1d76c12a6a5cf4b6ad3d39fa83fd6dc0a646c480",
        "https://static.cninfo.com.cn/finalpage/2025-10-31/1224779019.PDF", "2025-09-30",
        "https://static.cninfo.com.cn/finalpage/2025-08-29/1224613604.PDF",
        "c4f6b076cdf9cdaa73057d9cba1a6c3a1dd444eda5c62be40371fd92e53d6470", (74, 152),
        (range(4, 7), range(6, 9), range(8, 10)),
    ),
    "1225627217": (
        "e7a252db3b7fa083ccf82461620b7e683328cb08bfc74b9312fc16085c7b5f0a",
        "https://static.cninfo.com.cn/finalpage/2026-10-27/1225627217.PDF", "2026-09-30",
        "https://static.cninfo.com.cn/finalpage/2026-08-27/1225515004.PDF",
        "50da2e03fddbe9dd424d8fe7881f47fb34efa5d38c96aa9449c12e445c3b2dec", (76, 155),
        (range(4, 7), range(6, 8), range(7, 9)),
    ),
}
_STATEMENTS = ("balance_sheet", "income_statement", "cash_flow")


def _source_pages(accession, statement):
    gree = _GREE_Q3.get(accession)
    return gree[-1][_STATEMENTS.index(statement)] if gree else range(7, 11)


def _payload(accession, statement):
    if statement not in _STATEMENTS:
        return None
    gree = _GREE_Q3.get(accession)
    if gree:
        digest, source_url, end, disclosure, disclosure_hash, pages, _ = gree
        return {"schema": "issuer-reporting-currency-v1", "accession": accession,
            "issuer": "CN_A:SZSE:000651.SZ", "original_sha256": digest, "original_url": source_url,
            "period_end": end, "statement": statement, "currency": "CNY",
            "presentation_disclosure_url": disclosure, "presentation_disclosure_sha256": disclosure_hash,
            "presentation_disclosure_pages": list(pages), "basis": "same-fiscal-year CAS consolidated presentation",
            "accounting_law_article_12": "https://jiangsu.chinatax.gov.cn/art/2024/6/28/art_23636_381.html"}
    item = _BYD_Q3.get(accession)
    if item is None:
        return None
    digest, source_url, end, translation, pages = item
    return {"schema": VERSION, "accession": accession, "issuer": "CN_A:SZSE:002594.SZ", "original_sha256": digest,
        "original_url": source_url, "period_end": end, "statement": statement,
        "translation_url": translation, "translation_page": pages[_STATEMENTS.index(statement)],
        "excerpt": "Unit: RMB", "currency": "CNY"}


def _serialized(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def parallel_unit_reference(filing, statement, page, scope):
    payload = _payload(filing.accession_number, statement)
    if (payload is None or filing.company_cik != payload["issuer"] or filing.fiscal_period != "Q3"
            or filing.content_hash != payload["original_sha256"] or filing.period_end != payload["period_end"]
            or filing.source_url != payload["original_url"] or scope != "consolidated"
            or page not in _source_pages(filing.accession_number, statement)):
        return None
    text = _serialized({**payload, "original_page": page})
    title = ("presentation currency from reviewed issuer reporting basis" if filing.accession_number in _GREE_Q3
             else "presentation currency from simultaneous HKEX disclosure")
    return EvidenceRef(PREFIX + sha256(text.encode()).hexdigest(), filing.document_id, filing.source_url,
        title, f"page:{page}", text,
        filing.filed_at, filing.content_hash)


def proves_parallel_currency(ref, fact):
    accession = str(fact.accession_number)
    payload = _payload(accession, fact.statement)
    if (payload is None or fact.company_cik != payload["issuer"] or fact.scope != "consolidated"
            or fact.consolidated_scope != "consolidated" or fact.currency != "CNY"
            or fact.fiscal_period != "Q3" or ref.content_hash != payload["original_sha256"]
            or fact.source_url != payload["original_url"] or ref.source_url != fact.source_url
            or type(fact.source_page) is not int or fact.source_page not in _source_pages(accession, fact.statement)
            or ref.locator != f"page:{fact.source_page}"):
        return False
    accepted_ends = {payload["period_end"]}
    if fact.usage_status == "comparator":
        accepted_ends.add(f"{int(payload['period_end'][:4]) - 1}-09-30")
    text = _serialized({**payload, "original_page": fact.source_page})
    return (fact.end_date in accepted_ends and ref.excerpt == text
            and ref.evidence_id == PREFIX + sha256(text.encode()).hexdigest())
