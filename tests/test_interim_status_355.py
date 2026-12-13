"""Do not attribute missing comparator statements to a verified current period."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from openthesis.financial_contracts import CandidateBatch, FactCandidate, FactGroupValidation, FinancialDataset
from openthesis.financial_pipeline import document_processing_outcome
from test_financial_pipeline import _filing, _fact


def _outcome(*, target="VERIFIED", scope="consolidated", extra=(), same_period=False):
    filing = replace(_filing(), form_type="QUARTERLY_REPORT", period_end="2026-09-30",
                     fiscal_period="Q3", content_hash="a" * 64)
    candidates = []

    def group(period, end, statements, issues, role, status, scope):
        facts = tuple(replace(_fact(filing), fact_id=f"{end}:{statement}:{role}", end_date=end,
                              statement=statement, fiscal_period=period) for statement in statements)
        candidates.extend(FactCandidate(fact) for fact in facts)
        return FactGroupValidation((filing.accession_number, end, period, scope, "CNY"), status,
                                   issues, frozenset(), facts, (), role)

    now = group("Q3", filing.period_end, ["income_statement", "cash_flow", "balance_sheet"],
                () if target == "VERIFIED" else ("balance_sheet_core_missing",),
                "target", target, "consolidated")
    year_end = group("FY", "2025-12-31", ["balance_sheet"],
                     ("income_statement_core_missing", "cash_flow_core_missing", "core_coverage_insufficient",
                      "required_profile_missing:net_income,operating_cash_flow,revenue"),
                     "comparator", "INCOMPLETE", "consolidated")
    prior = group("Q3", filing.period_end if same_period else "2025-09-30", ["income_statement", "cash_flow"],
                  ("balance_sheet_core_missing", "core_coverage_insufficient",
                   "required_profile_missing:assets,equity,liabilities", *extra),
                  "comparator", "INCOMPLETE", scope)
    collection = SimpleNamespace(batches_by_document={filing.document_id: (CandidateBatch(filing, tuple(candidates)),)},
                                 source_failures=())
    dataset = FinancialDataset((filing,), tuple(item.fact for item in candidates), (), (), (),
                               (now, year_end, prior), {}, (), False)
    result = document_processing_outcome(filing, dataset, collection)
    assert prior.status == "INCOMPLETE" and "balance_sheet_core_missing" in prior.issues
    return result


def test_verified_interim_and_two_different_comparison_periods():
    result = _outcome()
    assert result["status"] == "validated"
    assert result["issue_codes"] == []
    assert result["roles"] == ["comparator", "target"]
    assert result["admitted_count"] == result["candidate_count"] == 6


@pytest.mark.parametrize("changes,code", [
    ({"target": "INCOMPLETE"}, "balance_sheet_core_missing"),
    ({"scope": "parent"}, "balance_sheet_core_missing"),
    ({"same_period": True}, "balance_sheet_core_missing"),
    ({"extra": ("unit_conflict",)}, "unit_conflict"),
    ({"extra": ("cash_flow_core_missing",)}, "cash_flow_core_missing"),
    ({"extra": ("required_profile_missing:revenue",)}, "required_profile_missing:revenue"),
])
def test_real_comparator_conflicts_and_target_gaps_are_visible(changes, code):
    result = _outcome(**changes)
    assert result["status"] == "partial"
    assert code in result["issue_codes"]


@pytest.mark.parametrize("period,scope,stale,expected", [
    ("FY", "consolidated", True, True), ("Q3", "consolidated", True, True),
    ("H1", "consolidated", True, False), ("FY", "parent", True, False),
    ("FY", "consolidated", False, False),
])
def test_old_missing_cost_or_q3_summary_revisited_without_disposable_cache(period, scope, stale, expected):
    from openthesis.application.financials import OfficialFinancialPreparer, _FINANCIAL_MAPPING_GENERATION_MARKER
    from test_financial_pipeline import _subject
    filing = replace(_filing(), fiscal_period=period)
    snapshot = {"generations": {filing.accession_number: "old" if stale else _FINANCIAL_MAPPING_GENERATION_MARKER},
                "facts": [dict(accession_number=filing.accession_number, end_date=filing.period_end,
                               concept="revenue", scope=scope)]}
    preparer = SimpleNamespace(storage=SimpleNamespace(
        get_financial_research_snapshot=lambda *args, **kw: snapshot, get_facts_audit=lambda key: ()))
    result = OfficialFinancialPreparer._pending_persisted_cost_mappings(preparer, _subject(), [filing])
    assert result == ({filing.accession_number} if expected else set())
