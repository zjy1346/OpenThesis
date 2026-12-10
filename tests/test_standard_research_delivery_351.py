import json

import pytest

from openthesis.report_document import assemble_report_document, render_html, render_markdown
from openthesis.research_execution.model import ModelStageRequest
from openthesis.research_execution.model_output import ModelOutputContract, OutputField
from openthesis.research_execution.compact_official import split_candidate
from openthesis.resilience.contracts import candidate_json

from test_model_request_journal import _journal, _store
from test_text_field_recovery import _execute_field_repair
from test_text_output_recovery import OfflineWire


def test_durable_receipt_allows_a_numeric_route_limit_without_accepting_secret_values():
    receipt = {"schema": "openthesis.model-response.v1", "response_received": True,
               "metadata": {"output_budget_hard_limit_tokens": 20_480}}
    assert json.loads(candidate_json(receipt)) == receipt
    for malformed in (True, -1, "opaque-value"):
        with pytest.raises(ValueError, match="RECOVERY_CANDIDATE_SECRET_FIELD"):
            candidate_json({**receipt, "metadata": {"output_budget_hard_limit_tokens": malformed}})
    with pytest.raises(ValueError, match="RECOVERY_CANDIDATE_SECRET_FIELD"):
        candidate_json({"output_budget_hard_limit_tokens": 20_480})


@pytest.mark.parametrize("first,second,closed,admitted", [
    ("", "closed", False, True),
    ("closed", "closed", True, True),
    ("closed", "wrong-source", True, False),
    ("closed", "open-patch", True, False),
])
def test_cutoff_sends_only_next_named_target_and_reuses_wire_after_restart(tmp_path, first, second, closed, admitted):
    store = _store(tmp_path)
    journal = _journal(store)
    journal.research_options = {"thinking": "auto", "targeted_cutoff": True}
    fields = (OutputField("financial_quality"), OutputField("balance_sheet"))
    prompt = json.dumps({"output_language": "en", "role_fixture_instructions": "full prompt only " * 150,
        "research_context": {"evidence_partitions": {"quantitative_facts": [{"evidence_id": "fact:annual"}],
                                                     "business_disclosures": [{"evidence_id": "filing:other"}]}}})
    request = ModelStageRequest("analysis", "Use only supplied evidence", prompt,
        output_contract=ModelOutputContract("official-role-cutoff-v1", fields, cutoff_continuation=True))
    original = {"structured_output_valid": closed, "_response_meta": {"finish_reason": "length"}}
    if first:
        original["financial_quality"] = {"summary": "Original earnings evidence", "evidence_ids": ["fact:annual"]}
    else:
        original["_response_error"] = "empty_content"
    target = "balance_sheet" if closed else "financial_quality"
    repair = {"structured_output_valid": True, "_response_meta": {"finish_reason": "length"},
        "section_patches": {target: {"summary": "Consolidated statement finding",
                                    "evidence_ids": ["filing:other" if second == "wrong-source" else "fact:annual"]}}}
    if second == "open-patch":
        repair["_output_normalization_issues"] = [{"path": f"$.section_patches.{target}",
                                                   "code": "MODEL_OUTPUT_CONTAINER_INCOMPLETE"}]
    provider = OfflineWire([original, repair])
    result = _execute_field_repair(store, provider, request=request, journal=journal)
    assert len(provider.wires) == 2
    targeted = json.loads(provider.wires[1]["user_prompt"].split("\n\n[OpenThesis")[0])
    assert targeted["target_fields"] == [target]
    assert "filing:other" not in provider.wires[1]["user_prompt"]
    assert len(provider.wires[1]["user_prompt"]) < len(prompt)
    assert (target in result) is admitted
    if closed:
        assert result["financial_quality"] == original["financial_quality"]
    reopened = _journal(store)
    reopened.research_options = journal.research_options
    recovered = _execute_field_repair(store, provider, request=request, journal=reopened)
    assert len(provider.wires) == 2
    assert recovered.get(target) == result.get(target)


@pytest.mark.parametrize("language,progress", [("zh-CN", "研究进行中"), ("zh-TW", "研究進行中"),
                                               ("en", "Research is in progress")])
def test_active_empty_research_and_technical_identity(language, progress):
    run_id = "internal-work-in-progress-run"
    ordinary = assemble_report_document(run_id, [], language=language, company_name="Fixture", run_status="running")
    technical = assemble_report_document(run_id, [], language=language, company_name="Fixture", run_status="running",
                                         include_technical=True)
    for render in (render_markdown, render_html):
        output = render(ordinary)
        assert run_id not in output
        assert output.count(progress) == 1
        assert run_id in render(technical)


def test_normal_short_response_does_not_open_a_cutoff_recovery(tmp_path):
    store = _store(tmp_path)
    journal = _journal(store)
    journal.research_options = {"thinking": "auto", "targeted_cutoff": True}
    contract = ModelOutputContract("official-role-cutoff-v1",
        (OutputField("business_model"), OutputField("competitive_position")), cutoff_continuation=True)
    request = ModelStageRequest("analysis", "Use supplied disclosures", '{"research_context":{}}', output_contract=contract)
    candidate = {"structured_output_valid": True, "business_model": {"summary": "Current business evidence"},
                 "_response_meta": {"finish_reason": "stop"}}
    provider = OfflineWire([candidate])
    result = _execute_field_repair(store, provider, request=request, journal=journal)
    assert result == candidate
    assert len(provider.wires) == 1


def test_compact_business_cutoff_keeps_closed_duty_and_repairs_next_duty(tmp_path):
    store = _store(tmp_path)
    journal = _journal(store)
    journal.research_options = {"thinking": "auto", "targeted_cutoff": True}
    owners = (("business_model", "business-analyst"), ("industry_changes_and_value_allocation", "source-industry-analysis"))
    duties = {owner: {"sections": [field]} for field, owner in owners}
    prompt = json.dumps({"compact_output_contract": {"duties": duties}, "research_context": {
        "evidence_partitions": {"business_disclosures": [{"evidence_id": "filing:published"}]}}})
    contract = ModelOutputContract("official-role-cutoff-v1", tuple(OutputField(field) for field, _ in owners),
                                   cutoff_continuation=True, field_owners=owners)
    request = ModelStageRequest("analysis", "Use the assigned duties", prompt, output_contract=contract)
    first = {"structured_output_valid": True, "_response_meta": {"finish_reason": "length"},
        "assigned_role_outputs": {"business-analyst": {"business_model": {
            "summary": "Existing closed business finding", "evidence_ids": ["filing:published"]}}}}
    body = {"summary": "Industry development", "evidence_ids": ["filing:published"]}
    second = {"structured_output_valid": True, "section_patches": {owners[1][0]: body}}
    provider = OfflineWire([first, second])
    result = _execute_field_repair(store, provider, request=request, journal=journal)
    assert len(provider.wires) == 2
    assert split_candidate("business-analyst", result) == split_candidate("business-analyst", first)
    assert split_candidate("source-industry-analysis", result) == {owners[1][0]: body}
    targeted = json.loads(provider.wires[1]["user_prompt"].split("\n\n[OpenThesis")[0])
    assert targeted["target_fields"] == [owners[1][0]]
    assert list(targeted["assigned_duties"]) == [owners[1][1]]
