import json

import pytest

from openthesis.providers import _parse_model_json
from openthesis.research_execution.model import ModelStageRequest
from openthesis.research_execution.model_output import (ModelOutputContract, OutputField, merge_field_targets,
                                                        normalize_stage_output, repairable_fields)


CONTRACT = ModelOutputContract("official-role-continuation-v2", (OutputField("scenarios"),), True,
                               (("scenarios", "forecast-scenarios"),), True)
REQUEST = ModelStageRequest("counter-analysis", "system", "user", output_contract=CONTRACT,
                            reference_bindings=(("@E1", "filing:profit"), ("@E2", "filing:risk")))
ORIGINAL = {"structured_output_valid": True, "assigned_role_outputs": {"counter-analysis": {"claims": []}}}


def cases():
    return [{"name": label, "summary": f"Under {outlook} demand, margins could change.",
             "supporting_evidence_ids": ["@E1"], "opposing_or_limiting_evidence_ids": ["@E2"],
             "unknowns": ["Demand is uncertain."]}
            for label, outlook in (("乐观情景", "stronger"), ("谨慎情景", "weaker"), ("基准情景", "stable"))]


def raw(entries, tail):
    return '{"section_patches":{"scenarios":{"scenario_list":' + json.dumps(entries, ensure_ascii=False) + tail


def merge(body, reason="length", allowed=("filing:profit", "filing:risk")):
    parsed = _parse_model_json(body)
    parsed["_response_meta"] = {"finish_reason": reason}
    return merge_field_targets(ORIGINAL, REQUEST.decode_candidate(parsed), CONTRACT, ("scenarios",),
                               allowed_sources=set(allowed))


def test_unfinished_sensitivity_preserves_all_three_full_cases_and_separate_opposing_refs():
    body = raw(cases(), ',"claims":[],"sensitivity":[{"key":"unfinished')
    partial = merge(body)
    complete = merge(raw(cases(), ',"claims":[]}}}'), "stop")
    assert partial.progress and partial.candidate == complete.candidate
    accepted = partial.candidate["assigned_role_outputs"]["forecast-scenarios"]["scenarios"]
    assert set(accepted) == {"bull", "bear", "base", "claims"}
    assert accepted["bear"]["name"] == "谨慎情景"
    for name in ("bull", "bear", "base"):
        assert accepted[name]["kind"] == "scenario"
        assert accepted[name]["supporting_evidence_ids"] == ["filing:profit"]
        assert accepted[name]["contradicting_evidence_ids"] == ["filing:risk"]
        assert accepted[name]["unknowns"] == ["Demand is uncertain."]
    assert ORIGINAL == {"structured_output_valid": True, "assigned_role_outputs": {"counter-analysis": {"claims": []}}}


@pytest.mark.parametrize("tail", [
    ',"claims":[{"text":"unfinished', ',"unknowns":["unfinished', ',"sensitivity_extra":[{"text":"unfinished',
    ',"scenario_list":"unfinished', ',"bear":{"summary":"unfinished', ',"unrecognized":[{"x":"unfinished',
])
def test_truncated_qualifications_competing_cases_and_unknown_tails_stay_open(tail):
    assert not merge(raw(cases(), tail)).progress


@pytest.mark.parametrize("defect", ["missing", "open_item", "duplicate", "unlabelled", "conflict",
                                    "empty_summary", "unknown_opposing", "empty_support", "competing_list"])
def test_incomplete_or_ambiguous_case_and_source_bindings_remain_open(defect):
    entries = cases()
    tail = ',"sensitivity":[{"x":"unfinished'
    if defect == "missing":
        entries.pop()
    elif defect == "duplicate":
        entries[1]["name"] = entries[0]["name"]
    elif defect == "unlabelled":
        entries[1]["name"] = "Scenario 2"
    elif defect == "conflict":
        entries[1]["scenario_id"] = "bull"
    elif defect == "empty_summary":
        entries[1]["summary"] = "暂无"
    elif defect == "unknown_opposing":
        entries[1]["opposing_or_limiting_evidence_ids"] = ["@E999"]
    elif defect == "empty_support":
        entries[1]["supporting_evidence_ids"] = []
    elif defect == "competing_list":
        tail = ',"scenario_items":[]' + tail
    body = raw(entries, tail)
    if defect == "open_item":
        body = body[:body.index('],"sensitivity"') - 1] + ',"x":"unfinished'
    assert not merge(body).progress


def test_provider_refusal_and_nonsupplied_counterevidence_still_block_recovery():
    body = raw(cases(), ',"sensitivity":[{"x":"unfinished')
    assert not merge(body, "content_filter").progress
    assert not merge(body, "stop").progress
    assert not merge(body, allowed=("filing:profit",)).progress


def test_first_answer_requires_three_cases_and_uses_the_same_names_as_the_repair():
    duty = {"scenarios": {"scenario_list": cases()}}
    first = {"structured_output_valid": True, "assigned_role_outputs": {"forecast-scenarios": duty}}
    normalized = normalize_stage_output(REQUEST.decode_candidate(first), CONTRACT)
    assert set(CONTRACT.field_value(normalized, "scenarios")) == {"bear", "base", "bull"}
    assert repairable_fields(normalized, CONTRACT) == ()
    del CONTRACT.field_value(normalized, "scenarios")["bear"]
    assert repairable_fields(normalized, CONTRACT) == ("scenarios",)
    assert not merge('{"section_patches":{"scenarios":{"summary":"Only one assumption","evidence_ids":["@E1"]}}}',
                     "stop").progress


def test_partial_last_case_of_first_answer_is_replaced_by_a_complete_patch():
    keyed = dict(zip(("bull", "bear", "base"), cases()))
    raw_first = json.dumps({"assigned_role_outputs": {"forecast-scenarios": {"scenarios": keyed}}})[:-4]
    first = _parse_model_json(raw_first + ',"unknowns":["unfinished')
    normalized = normalize_stage_output(REQUEST.decode_candidate(first), CONTRACT)
    assert not CONTRACT.field_value(normalized, "scenarios")
    assert repairable_fields(normalized, CONTRACT) == ("scenarios",)
    good = REQUEST.decode_candidate(_parse_model_json(raw(cases(), "}}}")))
    delta = merge_field_targets(normalized, good, CONTRACT, ("scenarios",), allowed_sources={"filing:profit", "filing:risk"})
    assert delta.progress
    assert repairable_fields(normalize_stage_output(delta.candidate, CONTRACT), CONTRACT) == ()
