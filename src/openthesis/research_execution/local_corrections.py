"""Populate typed report findings using the host's admitted facts."""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
import re

from ..i18n import EN, ZH_HANT, normalize_language
from ..research_calculations import FORMULAS, prove_calculation


_LABELS = {
    "revenue": ("Revenue", "营业收入", "營業收入"),
    "net_income": ("Net income", "净利润", "淨利潤"),
    "operating_cash_flow": ("Operating cash flow", "经营活动现金流", "經營活動現金流"),
    "revenue_growth": ("Revenue growth", "营业收入同比", "營業收入同比"),
    "net_income_growth": ("Net income growth", "净利润同比", "淨利潤同比"),
    "operating_cash_flow_growth": ("Operating cash flow growth", "经营活动现金流同比", "經營活動現金流同比"),
}


def _amount(row):
    return f'{row.get("currency") or row.get("unit")} {Decimal(str(row["value"])):,.8f}'.rstrip("0").rstrip(".")


def verified_financial_method(verification, sources, language):
    """Describe one check actually performed on a displayed claim and its original page."""
    locale = normalize_language(language)
    for check in verification.get("claim_verifications", ()):
        if check.get("state") != "numeric_verified" or not check.get("display_eligible"):
            continue
        refs = check.get("evidence_ids")
        if not isinstance(refs, list) or len(refs) != 1:
            continue
        row = sources.get(refs[0], {})
        concept = row.get("concept")
        claim = check.get("normalized_claim") or {}
        if (concept not in ("revenue", "net_income", "operating_cash_flow") or row.get("kind") != "financial_fact"
                or not row.get("source_page") or not row.get("source_url") or not row.get("end_date")
                or not row.get("unit") or row.get("value") is None or claim.get("concept") != concept
                or claim.get("kind") not in ("fact", "observed_fact")):
            continue
        english, simplified, traditional = _LABELS[concept]
        if locale == EN:
            text = f"This analysis verified the {english.lower()} observation against the amount, unit and period on the cited financial statement page."
        elif locale == ZH_HANT:
            text = f"核對綜合稿引用的{traditional}，逐項比對所引財務報表原頁的金額、計量單位及報告期。"
        else:
            text = f"核对综合稿引用的{simplified}，逐项比对所引财务报表原页的金额、计量单位及报告期。"
        return {"summary": text, "evidence_ids": list(refs)}
    return None


def local_corrections(candidate, sources, language):
    """Only a typed claim with unambiguous source identity can be corrected."""
    locale = normalize_language(language)
    locale_index = 0 if locale == EN else 2 if locale == ZH_HANT else 1
    corrections = []

    def transform(claim, path):
        if not isinstance(claim, dict):
            return deepcopy(claim)
        references = claim.get("evidence_ids")
        if (not isinstance(references, list) or not references
                or any(not isinstance(ref, str) or ref not in sources for ref in references)):
            return deepcopy(claim)
        text = claim.get("text")
        if claim.get("kind") == "source_quote" and isinstance(text, str):
            # A label in the response is not part of the issuer's quotation.
            # Preserve the entire remaining sentence for the ordinary verifier.
            quoted = re.sub(r"^(?:来源原句|來源原句|原文引述|Source quote)\s*[:：]\s*", "", text, flags=re.I)
            if quoted != text and quoted.strip():
                from ..research_assertions import _quote_span
                if any(sources[ref].get("kind") in {"filing_text", "disclosure_text"}
                       and _quote_span(quoted, sources[ref]) is not None for ref in references):
                    corrections.append({"path": path, "fields": ["text"], "evidence_ids": references,
                                        "replacement": quoted})
                    return {**deepcopy(claim), "text": quoted}
        bound = [{**sources[ref], "evidence_id": ref} for ref in dict.fromkeys(references)
                 if sources[ref].get("kind") == "financial_fact"]
        fields = {"concept", "company_cik", "scope", "fiscal_year", "fiscal_period", "end_date", "start_date",
                  "dimensions", "entity", "market", "filed_at", "accession_number", "source_document"}
        kind = claim.get("kind")
        patch = {}
        display = None
        concept = claim.get("concept")
        label = _LABELS.get(concept, ()) if isinstance(concept, str) else ()
        if kind == "fact" and len(bound) == 1:
            original = bound[0]
            if any(claim.get(key) not in (None, "") and claim[key] != original.get(key) for key in fields):
                return deepcopy(claim)
            if original.get("usage_status") in {"rejected", "quarantined", "unverified"}:
                return deepcopy(claim)
            patch = {key: original[key] for key in fields | {"value", "unit", "currency", "unit_scale", "unit_provenance"}
                     if original.get(key) not in (None, "")}
            if original.get("concept") in _LABELS:
                display = f'{original.get("end_date", "")} {_LABELS[original["concept"]][locale_index]} {_amount(original)}'
        elif kind == "calculation" and isinstance(claim.get("formula"), str) and claim["formula"] in FORMULAS:
            formula = FORMULAS[claim["formula"]]
            unit = "ratio" if formula.unit == "ratio" else next(
                (row.get("currency") or row.get("unit") for row in bound), None)
            proof = prove_calculation({**claim, "unit": unit, "currency": unit, "unit_scale": 1},
                                      bound, derive_value=True)
            if not proof.record:
                return deepcopy(claim)
            patch = {key: proof.record[key] for key in fields | {"value", "unit", "currency", "unit_scale"}
                     if proof.record.get(key) not in (None, "")}
            if formula.operation == "growth" and label:
                indexed = {record["evidence_id"]: record for record in bound}
                current, prior = (indexed[claim["inputs"][role]] for role in ("current", "previous"))
                rate = f'{Decimal(patch["value"]):.1%}'
                fiscal_label = (f'FY{prior["fiscal_year"]}' if prior["fiscal_period"] == "FY"
                                else f'{prior["fiscal_year"]} {prior["fiscal_period"]}')
                display = (f'{current["end_date"]} {label[locale_index]} {rate} '
                           f'({_amount(current)}, {_amount(prior)} [{fiscal_label}], {prior["end_date"]})')
        if not patch:
            return deepcopy(claim)
        # Domain facts carry a tuple of dimension records in memory. Use the
        # same JSON array the persisted copy supplies to the section verifier.
        if isinstance(patch.get("dimensions"), tuple):
            patch["dimensions"] = list(patch["dimensions"])
        changed = {key for key, value in patch.items() if claim.get(key) != value}
        # A pure identity fill can retain correct original prose. An altered
        # value or unit requires fresh host-owned prose or ordinary quarantine.
        replacement = changed & {"value", "unit", "currency", "unit_scale"}
        if replacement and display is None and any(claim.get(key) not in (None, "") for key in replacement):
            return deepcopy(claim)
        # A patch is assembled from sets of eligible field names. Its
        # insertion order reaches the next stage's exact wire digest, so a
        # new process must append the same fields in the same order.
        result = {**deepcopy(claim), **{key: patch[key] for key in sorted(patch)}}
        if display and (replacement or not claim.get("text") or kind == "calculation"):
            result["text"] = display
            result.pop("conclusion", None)
            result.pop("argument", None)
            if claim.get("text") != display:
                changed.add("text")
        if changed:
            corrections.append({"path": path, "fields": sorted(changed), "evidence_ids": [row["evidence_id"] for row in bound],
                                "replacement": result.get("text", "") if display else ""})
        return result

    def walk(value, path=""):
        if isinstance(value, dict):
            return {key: [transform(item, f"{path}.claims[{index}]") for index, item in enumerate(child)]
                    if key == "claims" and isinstance(child, list) else walk(child, f"{path}.{key}")
                    for key, child in value.items()}
        if isinstance(value, list):
            return [walk(item, f"{path}[{index}]") for index, item in enumerate(value)]
        return deepcopy(value)

    return walk(candidate), corrections
