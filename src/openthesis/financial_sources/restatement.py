"""Bind a Q3 cumulative comparison to an issuer's explicit restatement table.

The summary is never an alternative source of financial facts. It can only
reconcile amounts already independently admitted from formal statements.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from hashlib import sha256
import json
import re

from ..domain import EvidenceRef

_PREFIX = "q3-restatement:"
_HEADER = ("单位：元币种：人民币项目本报告期上年同期本报告期比上年同期增减变动幅度(%)"
           "年初至报告期末上年同期年初至报告期末比上年同期增减变动幅度(%)"
           "调整前调整后调整后调整前调整后调整后")
_ROWS = {"营业收入": "revenue", "归属于上市公司股东的净利润": "parent_net_income",
         "经营活动产生的现金流量净额": "operating_cash_flow"}
_REASON = re.compile(r"追溯调整或重述的原因说明：本公司因[^。]{1,250}属于同一控制下企业合并事项，"
                     r"按照中国会计准则有关规定对过往年度财务报表进行重述。")
_NUMBER = re.compile(r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")


def _compact(text):
    return "".join(text.split())


def _ref(filing, role, page, excerpt):
    identity = [filing.document_id, filing.content_hash, filing.source_url, role, page, excerpt]
    digest = sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    return EvidenceRef(_PREFIX + digest, filing.document_id, filing.source_url, role,
                       f"page:{page}", excerpt, filing.filed_at, filing.content_hash)


def _summary_rows(text):
    if _compact(text).count(_HEADER) != 1:
        return {}
    result = {}
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if not any(_compact(line).startswith(label[:4]) for label in _ROWS):
            continue
        # A caption may wrap, but all eight values must be on one physical line.
        for offset in range(3):
            if index + offset >= len(lines):
                break
            cells = lines[index + offset].split()
            if len(cells) < 8:
                continue
            label = _compact("".join(lines[index:index + offset]) + "".join(cells[:-8]))
            concept = _ROWS.get(label)
            if not concept:
                break
            if concept in result or _HEADER not in _compact("".join(lines[:index])):
                return {}
            if not all(_NUMBER.fullmatch(v) or v == "不适用" for v in cells[-8:-4]):
                break
            if not all(_NUMBER.fullmatch(v) and len(v) <= 24 for v in cells[-4:]):
                break
            now, before, after, printed = [Decimal(v.replace(",", "")) for v in cells[-4:]]
            with localcontext() as context:
                context.prec = 64
                if before != after and after > 0 and (100 * (now - after) / after).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP) == printed:
                    result[concept] = (now, before, after)
            break
    return result


def restatement_refs(company, filing, context):
    if (company.market != "CN_A" or company.accounting_standard != "CAS" or not company.name
            or filing.company_cik not in {company.cik, company.security_id}
            or filing.fiscal_period != "Q3" or filing.revision != "original"
            or not re.fullmatch(r"20\d\d-09-30", filing.period_end)
            or not re.fullmatch("[a-f0-9]{64}", filing.content_hash)):
        return ()
    title = filing.period_end[:4] + "年第三季度报告"
    pages = context.page_texts[:5]
    for page, (table, reason) in enumerate(zip(pages, pages[1:]), 1):
        if not table or not reason or len(table) > 6000 or len(reason) > 6000:
            continue
        issuer = _compact(table.splitlines()[0])
        if (issuer.endswith(title) and _compact(company.name) in issuer
                and _compact(reason.splitlines()[0]) == issuer
                and _REASON.search(_compact(reason)) and _summary_rows(table)):
            return (_ref(filing, "Q3 comparison table", page, table),
                    _ref(filing, "Q3 restatement reason", page + 1, reason))
    return ()


def bind_restatements(rows, filings, evidence):
    """Enrich the research projection only. Historical source cells stay immutable."""
    refs = {}
    for ref in evidence:
        if isinstance(ref, EvidenceRef) and ref.evidence_id.startswith(_PREFIX):
            refs.setdefault(ref.document_id, []).append(ref)
    for filing in filings:
        pair = refs.get(filing.document_id, ())
        if (len(pair) != 2 or filing.fiscal_period != "Q3" or filing.revision != "original"
                or not re.fullmatch(r"20\d\d-09-30", filing.period_end)
                or not re.fullmatch("[a-f0-9]{64}", filing.content_hash)):
            continue
        previous = [item for item in filings if item.company_cik == filing.company_cik
                    and item.fiscal_period == "Q3" and item.revision == "original"
                    and item.period_end == f"{int(filing.period_end[:4]) - 1}-09-30"
                    and item.content_hash != filing.content_hash
                    and re.fullmatch("[a-f0-9]{64}", item.content_hash or "")]
        if len(previous) != 1:
            continue
        table, reason = sorted(pair, key=lambda ref: ref.locator)
        if not re.fullmatch("page:[1-4]", table.locator):
            continue
        page = int(table.locator[-1])
        if (table != _ref(filing, "Q3 comparison table", page, table.excerpt)
                or reason != _ref(filing, "Q3 restatement reason", page + 1, reason.excerpt)
                or not _REASON.search(_compact(reason.excerpt))):
            continue
        amounts = _summary_rows(table.excerpt)
        for row in rows:
            concept = row["concept"]
            if (concept in amounts and row["accession_number"] == filing.accession_number
                    and row["source_url"] == filing.source_url and row["company_cik"] == filing.company_cik
                    and row["end_date"] == filing.period_end and row["fiscal_period"] == "Q3"
                    and row["start_date"] == filing.period_end[:4] + "-01-01"):
                row["restatement"] = dict(
                    basis="同一控制下企业合并重述口径", table_page=page, reason_page=page + 1,
                    source_hash=filing.content_hash, document_id=filing.document_id,
                    original_accession=previous[0].accession_number, original_url=previous[0].source_url,
                    evidence_ids=[table.evidence_id, reason.evidence_id],
                    concept=concept, end_date=filing.period_end, source_url=filing.source_url,
                    amounts=[str(v) for v in amounts[concept]])


def reconciles(current, chosen, candidates, printed_amount):
    proof = current.get("restatement")
    if not isinstance(proof, dict) or not all(isinstance(row, dict) for row in candidates):
        return False
    try:
        now, before, after = map(Decimal, proof["amounts"])
        if (not proof["document_id"] or not re.fullmatch("[a-f0-9]{64}", proof["source_hash"])
                or not all(re.fullmatch(_PREFIX + "[a-f0-9]{64}", ref) for ref in proof["evidence_ids"])
                or len(proof["evidence_ids"]) != 2 or before == after
                or proof["concept"] != current["concept"] or proof["end_date"] != current["end_date"]
                or proof["source_url"] != current["source_url"] or chosen["source_url"] != current["source_url"]
                or current["fiscal_period"] != "Q3" or current["start_date"] != current["end_date"][:4] + "-01-01"
                or chosen["accession_number"] != current["accession_number"]):
            return False
        original = False
        for row in (current, *candidates):
            same = row["accession_number"] == current["accession_number"]
            expected = now if row is current else after if same else before
            amount = printed_amount(row)
            if (row["market"] != "CN_A" or row["currency"] != "CNY" or row.get("dimensions")
                    or row["scope"] != "consolidated" or row["consolidated_scope"] != "consolidated"
                    or row["validation_status"] != "VERIFIED" or row["provenance_status"] != "verified"
                    or not row["fact_id"] or not amount or expected != amount[0]
                    or Decimal(str(row["value"])) != expected
                    or same != (row["source_url"] == current["source_url"])
                    or not same and (row["accession_number"] != proof["original_accession"]
                                     or row["source_url"] != proof["original_url"])):
                return False
            original |= not same
        return original
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return False
