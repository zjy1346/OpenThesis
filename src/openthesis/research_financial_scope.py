"""Check specific financial scope assertions against the admitted source inventory."""
from __future__ import annotations

import re


# Match an omitted balance itself. A missing ageing schedule, period comparison
# or product breakdown is a different assertion that this check cannot settle.
_ABSENCE = re.compile(
    r"(?:未(?:提供|披露)|未有披露|沒有提供|没有提供|缺少|缺乏)\s*(?P<zh>[^，,。；;！？\n]{1,96})"
    r"|(?:does not (?:provide|disclose)|did not (?:provide|disclose)|no data on)\s+(?P<en>[^.?!;\n]{1,100})", re.I)
_BALANCES = {
    "存货": "inventory", "存貨": "inventory", "inventory": "inventory", "inventories": "inventory",
    "应收": "accounts_receivable", "應收": "accounts_receivable", "应收账款": "accounts_receivable",
    "應收帳款": "accounts_receivable", "receivables": "accounts_receivable", "accounts receivable": "accounts_receivable",
}
_CAPEX = r"(?:资本(?:性|开)?支(?:出)?|資本(?:性|開)?支(?:出)?|capital (?:spending|expenditures?)|capex)"
_CASH = r"(?:(?:经营|經營)(?:活动|活動)?(?:产生的|產生的)?(?:现金流|現金流)|(?<!自由)(?<!自由現)(?<!投资)(?<!投資)(?<!筹资)(?<!籌資)现金流|operating cash flow)"
_CAUSE = r"(?:来自|來自|源于|源於|归因于|歸因於|导致|導致|造成|拖累|解释|解釋|due to|driven by|caused by|reduced)"
_CAPEX_DRIVER = re.compile(
    rf"{_CASH}[^。；;.!?\n]{{0,30}}{_CAUSE}[^。；;.!?\n]{{0,32}}{_CAPEX}|"
    rf"{_CAPEX}[^。；;.!?\n]{{0,22}}{_CAUSE}[^。；;.!?\n]{{0,12}}{_CASH}", re.I)


def financial_scope_conflict(text, dated_concepts):
    """Reject a contradicted absence or a direct/unspecified operating-flow attribution."""
    for clause in re.split(r"[。；;!?！？]|(?<!\d)\.(?!\d)", text):
        if _CAPEX_DRIVER.search(clause) and not re.search(
                r"自由现金流|自由現金流|投资现金流|投資現金流|投资活动|投資活動|free cash flow|investing cash flow"
                r"|不能|并非|並非|无法|無法|不应|不應|间接|間接|折旧|折舊|cannot|does not|indirect|depreciation", clause, re.I):
            return True
        for match in _ABSENCE.finditer(clause):
            # A qualified claim about another period, basis or segment cannot
            # be contradicted solely by a consolidated balance in the packet.
            if re.search(r"母公司|分部|分业务|分業務|地区|地區|账龄|賬齡|帳齡|周转|週轉|上年同期|"
                         r"parent.only|segment|aging|ageing|turnover|prior.year", clause, re.I):
                continue
            years = set(re.findall(r"(?:19|20)\d{2}", clause))
            if years and re.search(r"季度|半年|期末|quarter|interim|year.end", clause, re.I):
                continue
            items = re.split(r"、|及|和|与|與|或|\band\b|\bor\b|,", match.group("zh") or match.group("en"), flags=re.I)
            for item in items:
                name = re.sub(r"(?:的)?(?:余额|餘額|数据|數據)$|\s+balances?$", "", item.strip(), flags=re.I).strip().casefold()
                concept = _BALANCES.get(name)
                periods = dated_concepts.get(concept, ())
                if periods and (not years or years.issubset(periods)):
                    return True
    return False
