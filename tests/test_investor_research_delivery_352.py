import json
from types import SimpleNamespace

import pytest

from openthesis.financial_sources.companion_currency import original_basis_refs
from openthesis.financial_sources.document_units import DocumentPresentationCurrency, DocumentUnitResolution
from openthesis.financial_taxonomy import cost_row_concept, cost_row_source_is_non_amount
from openthesis.report_document import assemble_report_document, render_html, render_markdown
from openthesis.research_execution.model import ModelStageRequest
from openthesis.research_execution.model_output import ModelOutputContract, OutputField

from test_model_request_journal import _journal, _store
from test_text_field_recovery import _execute_field_repair
from test_text_output_recovery import OfflineWire


@pytest.mark.parametrize("reason", ["stop", "length"])
def test_standard_continuation_repairs_two_open_questions_and_does_not_resend(tmp_path, reason):
    store = _store(tmp_path)
    journal = _journal(store)
    journal.research_options = {"thinking": "auto", "targeted_cutoff": True, "continue_missing_questions": True}
    names = ("financial_quality", "balance_sheet", "accounting_risk")
    fields = tuple(OutputField(name) for name in names)
    request = ModelStageRequest("analysis", "Use supplied evidence", json.dumps({"research_context": {
        "evidence_partitions": {"quantitative_facts": [{"evidence_id": "fact:annual"}]}}}),
        output_contract=ModelOutputContract("official-role-continuation-v2", fields,
                                            cutoff_continuation=True, continue_missing=True))
    existing = {"summary": "Retained result", "evidence_ids": ["fact:annual"]}
    patched = {"summary": "Additional source-bound analysis", "evidence_ids": ["fact:annual"]}
    provider = OfflineWire([{"structured_output_valid": True, "_response_meta": {"finish_reason": reason},
        names[0]: existing}, *({"structured_output_valid": True, "section_patches": {field: patched}}
                               for field in names[1:])])
    for active in (journal, _journal(store)):
        active.research_options = journal.research_options
        result = _execute_field_repair(store, provider, request=request, journal=active)
        assert len(provider.wires) == 3
        assert [result[field] for field in names] == [existing, patched, patched]
        assert "_output_incomplete" not in result and "_field_repair" not in result
    assert [json.loads(wire["user_prompt"].split("\n\n[OpenThesis")[0])["target_fields"]
            for wire in provider.wires[1:]] == [[name] for name in names[1:]]


def test_missing_evidence_leaves_question_open_without_a_repair_call(tmp_path):
    store = _store(tmp_path)
    journal = _journal(store)
    journal.research_options = {"thinking": "auto", "targeted_cutoff": True, "continue_missing_questions": True}
    request = ModelStageRequest("analysis", "Use supplied evidence", '{"research_context":{}}',
        output_contract=ModelOutputContract("official-role-continuation-v2", (OutputField("balance_sheet"),),
                                            cutoff_continuation=True, continue_missing=True))
    provider = OfflineWire([{"structured_output_valid": True, "_response_meta": {"finish_reason": "stop"}}])
    result = _execute_field_repair(store, provider, request=request, journal=journal)
    assert len(provider.wires) == 1
    assert result["_field_repair"]["code"] == "MODEL_FIELD_REPAIR_MATERIAL_MISSING"


def test_unknown_continuation_is_held_across_reopen(tmp_path):
    store = _store(tmp_path)
    request = ModelStageRequest("analysis", "Use supplied evidence", json.dumps({"research_context": {
        "evidence_partitions": {"quantitative_facts": [{"evidence_id": "fact:annual"}]}}}),
        output_contract=ModelOutputContract("official-role-continuation-v2",
            (OutputField("balance_sheet"), OutputField("accounting_risk")),
            cutoff_continuation=True, continue_missing=True))
    provider = OfflineWire([{"structured_output_valid": True, "_response_meta": {"finish_reason": "stop"}},
                            TimeoutError("response status unknown")])
    for _ in range(2):
        journal = _journal(store)
        journal.research_options = {"thinking": "auto", "targeted_cutoff": True, "continue_missing_questions": True}
        result = _execute_field_repair(store, provider, request=request, journal=journal)
        assert result["_field_repair"] == {"state": "pending", "code": "MODEL_SUBMISSION_UNKNOWN", "targets": ["balance_sheet"]}
        assert len(provider.wires) == 2


@pytest.mark.parametrize("basis_text", ["本财务报表按照企业会计准则编制。", "本集团执行财政部颁布的企业会计准则及相关规定。",
                                        "本公司编制的财务报表符合企业会计准则的要求。"])
def test_cover_pair_and_only_applicable_currency_retain_original_page(basis_text):
    company = SimpleNamespace(name="测试股份", cik="issuer", security_id="issuer", market="CN_A", accounting_standard="CAS")
    filing = SimpleNamespace(fiscal_period="H1", period_end="2026-06-30", revision="original", company_cik="issuer",
        document_id="filing", source_url="https://example.org/source.pdf", filed_at="2026-08-01", content_hash="a" * 64)
    caption = DocumentPresentationCurrency(2, "本集团财务报表以人民币作为列报货币", "CNY", "consolidated")
    parent = DocumentPresentationCurrency(3, "母公司财务报表以美元列报", "USD", "parent")
    cover = "测试股份有限公司\n2026 年半年度报告\n其他内容"
    context = SimpleNamespace(units=DocumentUnitResolution(presentation_currencies=(caption, parent)),
        page_texts=(cover, basis_text))
    title, basis, currency = original_basis_refs(company, filing, context)
    assert (title.locator, title.excerpt) == ("page:1", "测试股份有限公司\n2026 年半年度报告")
    assert (basis.locator, currency.locator) == ("page:2", "page:2")
    conflict = DocumentPresentationCurrency(3, "另列合并报表以美元列报", "USD", "consolidated")
    context.units = DocumentUnitResolution(presentation_currencies=(caption, conflict))
    assert original_basis_refs(company, filing, context) == ()
    context.units = DocumentUnitResolution(presentation_currencies=(caption,))
    context.page_texts = (cover, "本公司编制的财务报表不符合企业会计准则的要求。")
    assert original_basis_refs(company, filing, context) == ()


def test_cost_note_qualifies_original_cost_without_becoming_an_amount():
    assert cost_row_concept("减：营业成本 (五)45 50,067,436,550.36 51,953,857,912.21") == "cost_of_revenue"
    assert cost_row_concept("减：营业总成本（五）45") == "total_operating_cost"
    assert cost_row_concept("营业成本率 (五)45 54%") is None
    assert cost_row_source_is_non_amount("营业成本 (五)45 54%")


@pytest.mark.parametrize("language", ["zh-CN", "zh-TW", "en"])
def test_multi_page_original_links_in_both_exports(language):
    url = "https://example.org/source.pdf"
    artifacts = [{"artifact_type": "deterministic-financial-summary", "content": {"evidence": [
        {"evidence_id": "disclosure:one", "source_title": "Company Filing", "source_url": url,
         "locator": "合并利润表 page: 84; page: 85; 第 122、124 页"},
    ]}}]
    document = assemble_report_document("test", artifacts, language=language, company_name="Fixture")
    for render in (render_markdown, render_html):
        output = render(document)
        assert all(f"{url}#page={page}" in output for page in (84, 85, 122, 124))
