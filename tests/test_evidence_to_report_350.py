import json
import sqlite3
import threading
from dataclasses import replace

from openthesis.demo import DEMO_COMPANY
from openthesis.domain import FilingDocument, ResearchRun, RunStatus
from openthesis.financial_sources.companion_currency import bind_companion_currencies, original_basis_refs
from openthesis.financial_sources.document_units import discover_document_units
from openthesis.financial_sources.pdf_document_units import PdfDocumentContext
from openthesis.financial_statutory_currency import bound_money_unit
from openthesis.research_execution.compact_official import focus_context
from openthesis.research_execution.source_compiler import FrozenSourceContext
from openthesis.service import AppService
from openthesis.sidecar import JsonLineServer

from test_financial_compiler import _facts, _subject
from test_research_tasks_330 import terminal


def rpc(service, method, params):
    return JsonLineServer(service)._handle_line(json.dumps({"jsonrpc": "2.0", "id": 7, "method": method, "params": params}))


def test_stale_recovery_and_ineligible_review_do_not_enqueue(tmp_path):
    service = AppService(tmp_path)
    run = ResearchRun("report-350", DEMO_COMPANY, "research", "official.long-term-fundamentals",
                      "1", "none", "", "2026-12-02", status=RunStatus.PARTIAL)
    service.storage.save_company(run.company)
    service.storage.save_run(run)
    try:
        stale = rpc(service, "research.retry_stage", {"run_id": run.run_id, "target": "synthesis",
                                                     "plan_hash": "stale"})["result"]
        assert stale["recovery_action_rejected"]["code"] == "MODEL_RECOVERY_PLAN_STALE"
        assert stale["recovery_action_rejected"]["plan"] == stale["recovery_plan"]
        review = rpc(service, "research.review_saved", {"run_id": run.run_id})
        assert review["error"] == {"code": -32602, "message": "RESEARCH_REVIEW_UNAVAILABLE"}
        options = rpc(service, "research.start", {"mode": "demo", "research_options": {"research_depth": "deep"}})
        assert options["error"] == {"code": -32602, "message": "RESEARCH_OPTIONS_UNKNOWN_FIELD",
                                     "data": {"field": "research_options.research_depth"}}
        with service.storage.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM research_jobs").fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM model_request_journal").fetchone()[0] == 0
    finally:
        service.shutdown_research_tasks()


def test_queue_survives_busy_empty_poll(tmp_path, monkeypatch):
    service = AppService(tmp_path)
    injected = threading.Event()
    original = service.storage.list_research_jobs
    executed = []

    def list_jobs(**options):
        if threading.current_thread().name == "openthesis-research-queue" and not injected.is_set():
            injected.set()
            error = sqlite3.OperationalError("busy")
            error.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise error
        return original(**options)

    def execute(job, _request):
        executed.append(job.job_id)
        service._update_job(job, state="completed", stage="completed", percent=100)

    monkeypatch.setattr(service.storage, "list_research_jobs", list_jobs)
    monkeypatch.setattr(service, "_run_research", execute)
    try:
        service._task_dispatcher.wake()
        assert injected.wait(2)
        job = service.start_research({"mode": "demo"})
        assert terminal(service, job)["state"] == "completed"
        assert executed == [job["job_id"]]
    finally:
        service.shutdown_research_tasks()


def test_local_revalidation_preserves_completed_report_when_sources_are_unavailable(tmp_path, monkeypatch):
    service = AppService(tmp_path)
    run = ResearchRun("saved-350", DEMO_COMPANY, "research", "official.long-term-fundamentals",
                      "1", "none", "", "2026-12-02", status=RunStatus.COMPLETED)
    service.storage.save_company(run.company)
    service.storage.save_run(run)
    original_run = service.storage.get_run(run.run_id)

    def unexpected_resume(*args, **kwargs):
        raise AssertionError("revalidation must preserve the report until its inputs are available")

    monkeypatch.setattr(service._research_orchestrator, "resume", unexpected_resume)
    try:
        service.continue_research_queue()
        status = terminal(service, service.revalidate_saved_research(run.run_id))
        assert status["state"] == "waiting_input"
        assert status["error_code"] == "RESEARCH_REVALIDATION_SOURCES_UNAVAILABLE"
        assert service.storage.get_run(run.run_id) == original_run
    finally:
        service.shutdown_research_tasks()


def test_formal_companion_currency_accepts_literal_scale_and_rejects_bad_context():
    company = replace(_subject(), name="新型材料", market="CN_A", accounting_standard="CAS")
    quarter = FilingDocument("cninfo:q1", company.security_id, "q1", "QUARTERLY_REPORT", "Q1", "2026-03-31",
                             "2026-04-12", "一季报", "https://example.com/q1.pdf", content_hash="a" * 64)
    half = replace(quarter, document_id="cninfo:h1", accession_number="h1", form_type="SEMI_ANNUAL_REPORT",
                   fiscal_period="H1", period_end="2026-06-30", source_url="https://example.com/h1.pdf", content_hash="b" * 64)

    def originals(filing, pages):
        return original_basis_refs(company, filing, PdfDocumentContext(
            units=discover_document_units(pages), page_texts=pages))

    quarter_refs = originals(quarter, ("新型材料股份有限公司 2026 年第一季度报告",))
    half_pages = ("新型材料股份有限公司 2026 年半年度报告全文",
                  "本公司财务报表按照财政部企业会计准则编制。\n本财务报表以人民币列示。")
    half_refs = originals(half, half_pages)
    assert len(quarter_refs) == 1 and len(half_refs) == 3
    fact = replace(_facts(quarter, net_income=1)[0].fact, company_cik=company.security_id, market="CN_A", currency="CNY",
                   accession_number="q1", source_url=quarter.source_url, fiscal_period="Q1", end_date="2026-03-31",
                   statement="income_statement", scope="consolidated", consolidated_scope="consolidated")
    from openthesis.domain import EvidenceRef, FinancialNormalizationLineage
    unit = EvidenceRef("unit:row", quarter.document_id, quarter.source_url, "unit", "page:2", "单位：元",
                       quarter.filed_at, quarter.content_hash)
    fact = replace(fact, normalization_lineage=FinancialNormalizationLineage("1", "1", "1", "money", "CNY", (unit.evidence_id,)))
    parsed = {quarter.document_id: ([fact], [unit, *quarter_refs], None), half.document_id: ([], list(half_refs), None)}
    result = bind_companion_currencies(company, (quarter, half), parsed)
    facts, refs, _ = result[quarter.document_id]
    indexed = {ref.evidence_id: ref for ref in refs}
    proof = tuple(indexed[key] for key in facts[0].normalization_lineage.unit_evidence_ids)
    assert bound_money_unit(facts[0], proof, indexed).proves("CNY", "1")
    assert not bound_money_unit(replace(facts[0], consolidated_scope="parent"), proof, indexed).proves("CNY", "1")
    assert not bound_money_unit(facts[0], (replace(unit, excerpt="单位：美元"), proof[-1]), indexed).proves("CNY", "1")
    assert not originals(half, (half_pages[0], half_pages[1] + "本财务报表以美元列示。"))
    assert not originals(replace(half, revision="corrected"), half_pages)


def test_source_packet_preserves_explicit_original_and_removes_duplicate_metric_proof():
    reference = "filing:cash-flow"
    record = {"evidence_id": reference, "kind": "filing_text", "document_id": "interim",
              "topic": "management_discussion", "source_url": "https://example.com/interim.pdf", "locator": "page:10",
              "excerpt": "Operating cash flow moved as customer balances increased over the period."}
    context = FrozenSourceContext({"evidence": [record], "metrics": [{"year": 2026, "revenue": 25,
        "money_metadata": {"revenue": {"evidence_ids": ["fact:revenue"]}}}]})
    options = {"intensity": "standard", "evidence_to_report": True, "delivery": True}
    packet = focus_context(context, "financial-analyst", required=(reference,), options=options).snapshot
    assert packet["evidence"] == [record]
    assert packet["requested_evidence"]["provided_ids"] == [reference]
    assert packet["metrics"] == [{"year": 2026, "revenue": 25}]
