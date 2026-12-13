"""Do not confuse disclosed versions with a proven basis for growth."""
from copy import deepcopy
import json

import pytest

from openthesis.financial_comparatives import capital_expenditure_context, comparison_binding
from openthesis.report_document import _capital_expenditure_note, _comparison_version_nodes
from openthesis.research_execution.base_questions import (
    _scenario_followup_facts, first_reading, question_prompt, followup,
)
from openthesis.research_execution.source_compiler import FrozenSourceContext


def fixture():
    def fact(fid, year, value, accession, page, *, annual=False):
        return dict(fact_id=fid, value=value, concept="capital_expenditure", company_cik="sample",
                    statement="cash_flow", usage_status="canonical_research" if fid in ("now", "annual") else "comparator",
                    currency="CNY", unit="CNY", scope="consolidated", validation_status="VERIFIED",
                    fiscal_period="FY" if annual else "Q3", fiscal_year=year, start_date=f"{year}-01-01",
                    end_date=f"{year}-12-31" if annual else f"{year}-09-30",
                    filed_at=f"{accession}-10-28" if not annual else "2026-03-25",
                    source_url=f"https://example.org/{accession}.pdf", accession_number=accession, source_page=page)
    facts = [fact("now", 2026, 4859594177, "2026", 14), fact("column", 2025, 6439299127, "2026", 14),
             fact("original", 2025, 6465739959, "2025", 11), fact("annual", 2025, 9636323135, "annual", 98, annual=True)]
    evidence = [dict(x, kind="financial_fact", evidence_id="fact:" + x["fact_id"],
                     document_id=x["accession_number"], locator=f'page:{x["source_page"]}') for x in facts]
    metric = {"period_end": "2026-09-30", "period_start": "2026-01-01", "period": "Q3",
              "money_metadata": {"capital_expenditure": {"accession_number": "2026", "period_end": "2026-09-30"}},
              "capital_expenditure": facts[0]["value"], "comparison_versions": {"capital_expenditure": deepcopy(facts[1:3])}}
    citations = {r["evidence_id"]: [("Filing", r["locator"], r["source_url"])] for r in evidence}
    return {"company": {}, "facts": facts, "evidence": evidence, "interim_metrics": [metric]}, citations


def test_both_originals_and_separate_annual_amount_reach_the_real_question():
    context, _ = fixture()
    original = deepcopy(context)
    facts = context["facts"]
    comparison = comparison_binding(facts[0], facts)
    assert comparison.status == "conflict" and not comparison.prior_fact_id and comparison.prior_value is None
    role = "financial-analyst"
    scoped = first_reading(context, role)
    prompt = json.loads(question_prompt(FrozenSourceContext(scoped), role, "zh-CN",
        {"duties": {role: {"sections": ["management_and_capital_allocation"]}}}))
    research = prompt["research_context"]
    rows = {r["value"]: r for r in research["accepted_facts"]}
    assert set(rows) == {r["value"] for r in facts}
    for r in facts:
        physical = rows[r["value"]]
        assert physical["source_page"] == r["source_page"]
        assert research["original_documents"][physical["original_document"]] == r["source_url"]
    assert rows[6439299127]["comparison_basis"] == "same_filing_comparator"
    assert rows[6465739959]["comparison_basis"] == "independent_historical"
    assert rows[9636323135]["comparison_status"] == "separate_period"
    assert "difference is unresolved" in prompt["task_instructions"]
    patch = followup(prompt, ("management_and_capital_allocation",),
                     {"management_and_capital_allocation": {"quantitative_facts"}})
    assert "difference is unresolved" in patch["acceptance"]
    assert {r["value"] for r in _scenario_followup_facts(research)} == {4859594177, 9636323135}
    assert first_reading(context, "business-analyst")["facts"] == []
    assert original == context


@pytest.mark.parametrize("field,value", [
    ("company_cik", "another"), ("scope", "parent"), ("currency", "EUR"), ("unit", "USD"),
    ("source_url", ""), ("source_page", None), ("dimensions", {"segment": "cement"}),
    ("start_date", "2025-07-01"), ("end_date", "2025-06-30"), ("usage_status", "quarantined"),
    ("validation_status", "PENDING"), ("value", float("inf")), ("value", True),
    ("accession_number", "2026"), ("filed_at", "2027-10-28"), ("fact_id", "column"),
])
def test_broken_or_unrelated_original_cannot_support_a_version_note(field, value):
    context, citations = fixture()
    context["facts"][2][field] = value
    context["evidence"][2][field] = value
    assert not capital_expenditure_context(context["facts"][0], context["facts"])
    assert not _capital_expenditure_note(context["evidence"][0], context, citations, "zh-CN")


@pytest.mark.parametrize("language,warning", [("zh-CN", "暂不计算同比"), ("zh-Hant", "暫不計算同比"),
                                                ("en", "Neither amount establishes")])
def test_corresponding_source_pages_and_no_unproved_rate(language, warning):
    context, citations = fixture()
    text, refs = _capital_expenditure_note(context["evidence"][0], context, citations, language)
    assert warning in text and "%" not in text
    assert all(s in text for s in ("6,439,299,127", "6,465,739,959", "9,636,323,135"))
    assert refs == ("fact:column", "fact:original", "fact:annual")
    overview = "\n".join(x.text for x in _comparison_version_nodes(context["interim_metrics"], language, "CNY"))
    assert "2026.pdf#page=14" in overview and "2025.pdf#page=11" in overview
    if language == "en":
        assert "Comparative column:** CNY 6,439,299,127.00" in overview
        assert "Original report:** CNY 6,465,739,959.00" in overview


@pytest.mark.parametrize("change", ["missing", "duplicate", "changed"])
def test_first_reading_never_supplies_one_side_of_a_broken_pair(change):
    context, _ = fixture()
    evidence = context["evidence"]
    if change == "missing":
        evidence.pop(2)
    elif change == "duplicate":
        evidence.append(deepcopy(evidence[2]))
    else:
        evidence[2]["value"] += 1
    assert [r["fact_id"] for r in first_reading(context, "financial-analyst")["facts"]] == ["now"]


def test_local_corrections_append_fact_and_calculation_fields_in_stable_wire_order():
    from openthesis.research_execution.local_corrections import local_corrections
    from test_research_depth_348 import _revenue

    sources = {row["evidence_id"]: row for row in (_revenue(2025, 100), _revenue(2026, 122.4))}
    claim = {"kind": "fact", "concept": "revenue", "evidence_ids": ["fact:2026"], "text": "Revenue."}
    calc = {"kind": "calculation", "concept": "revenue_growth", "formula": "revenue_growth",
            "text": "Growth.", "evidence_ids": list(sources),
            "inputs": {"current": "fact:2026", "previous": "fact:2025"}}
    original = {"claims": [claim, calc]}
    result, edits = local_corrections(original, sources, "en")
    assert len(edits) == 2
    for before, after in zip(original["claims"], result["claims"], strict=True):
        added = set(after) - set(before)
        assert len(added) >= 2
        assert list(after) == [*before, *sorted(added)]
    reversed_sources = {k: dict(reversed(list(v.items()))) for k, v in sources.items()}
    equivalent, _ = local_corrections(original, reversed_sources, "en")
    assert json.dumps(result) == json.dumps(equivalent)


def test_missing_annual_link_does_not_remove_valid_versions_or_fabricate_a_number():
    context, citations = fixture()
    del citations["fact:annual"]
    text, refs = _capital_expenditure_note(context["evidence"][0], context, citations, "zh-CN")
    assert "9,636,323,135" not in text and refs == ("fact:column", "fact:original")
    citations["fact:column"] = [("Changed", "page:19", "https://example.org/2026.pdf")]
    assert not _capital_expenditure_note(context["evidence"][0], context, citations, "zh-CN")


@pytest.mark.parametrize("change", ["missing", "duplicate", "third", "replaced", "wrong_period", "agreed"])
def test_incomplete_snapshot_cannot_silently_create_a_reconciliation(change):
    context, citations = fixture()
    source = context["evidence"]
    metric = context["interim_metrics"][0]
    if change == "missing":
        source.pop(1)
    elif change == "duplicate":
        source.append(deepcopy(source[2]))
    elif change == "third":
        source.append(dict(source[2], evidence_id="fact:third", fact_id="third", value=101))
    elif change == "replaced":
        metric["comparison_versions"]["capital_expenditure"][0]["value"] += 1
    elif change == "wrong_period":
        metric["period_start"] = "2026-07-01"
    else:
        source[2]["value"] = source[1]["value"]
    assert not _capital_expenditure_note(source[0], context, citations, "zh-CN")
