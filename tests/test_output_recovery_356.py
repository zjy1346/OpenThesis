"""The protocol retry boundary is explicit and cannot bypass journal safety."""
import pytest

from openthesis.providers import ProviderError
from openthesis.research_execution.model import ModelStageRequest
from test_model_request_journal import _journal, _store
from test_text_output_recovery import (
    _bad, _execute, _logical_candidate, _prepare, _request_row, OfflineWire,
)


_SYSTEM = "Bounded protocol task"
_USER = "Return one source-backed item."


def test_protocol_repair_is_default_off_even_for_a_single_stage_name(tmp_path):
    store = _store(tmp_path)
    request = ModelStageRequest("analysis", _SYSTEM, _USER)
    provider = OfflineWire([_bad("invalid_json"), {"structured_output_valid": True}])

    result = _execute(store, provider, request=request)

    assert result["_output_repair"] == {
        "state": "pending", "code": "MODEL_OUTPUT_NO_SAFE_CONTINUATION",
    }
    assert len(provider.wires) == 1
    assert _logical_candidate(_journal(store)._read_candidate(_request_row(store))) == _bad("invalid_json")
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM recovery_actions").fetchone()[0] == 0


def test_protocol_scope_does_not_change_physical_request_identity():
    ordinary = ModelStageRequest("analysis", _SYSTEM, _USER)
    opted_in = ModelStageRequest("analysis", _SYSTEM, _USER,
                                 protocol_repair_scope="single-item")

    assert ordinary.input_digest == opted_in.input_digest


def test_protocol_scope_rejects_non_generation_and_contract_requests():
    with pytest.raises(ValueError, match="MODEL_PROTOCOL_REPAIR_SCOPE_INVALID"):
        ModelStageRequest("custom", _SYSTEM, _USER, purpose="section_delivery",
                          protocol_repair_scope="single-item")


def test_protocol_scope_requires_exact_single_section_delivery_shape():
    from openthesis.research_execution.model import is_single_section_delivery

    prompt = '{"output_schema":"research-report-section-v1","sectional_delivery":' \
        '{"schema":"research-section-delivery-v3","sections":["thesis"]},' \
        '"target_fields":["thesis"]}'
    assert is_single_section_delivery(prompt, ["thesis"])
    assert not is_single_section_delivery(prompt, ["executive_summary"])
    multi_target = prompt.replace('["thesis"]}', '["thesis","scenarios"]}')
    assert not is_single_section_delivery(multi_target)
    ModelStageRequest("synthesis", _SYSTEM, prompt, purpose="section_delivery",
                      protocol_repair_scope="single-item")
    with pytest.raises(ValueError, match="MODEL_PROTOCOL_REPAIR_SCOPE_INVALID"):
        ModelStageRequest("synthesis", _SYSTEM, multi_target, purpose="section_delivery",
                          protocol_repair_scope="single-item")


def test_scoped_repair_keeps_reference_bindings_on_reopen(tmp_path):
    store = _store(tmp_path)
    request = ModelStageRequest("analysis", _SYSTEM, "Use @E1 and return one sourced claim.",
        reference_bindings=(("@E1", "fact:source"),), protocol_repair_scope="single-item")
    repaired = {"structured_output_valid": True,
                "claims": [{"text": "Source-backed item", "evidence_ids": ["@E1"]}]}
    provider = OfflineWire([_bad("invalid_json"), repaired])

    first = _execute(store, provider, request=request)
    reopened = _execute(store, provider, request=request)

    assert first["claims"][0]["evidence_ids"] == ["fact:source"]
    assert reopened["claims"][0]["evidence_ids"] == ["fact:source"]
    assert len(provider.wires) == 2


def test_bad_cutoff_repair_is_not_followed_by_another_protocol_retry(tmp_path):
    store = _store(tmp_path)
    first = _bad("invalid_json", _response_meta={
        "finish_reason": "length", "output_tokens": 5120, "output_budget_tokens": 5120,
        "output_budget_semantics": "visible_output_tokens_only",
    })
    second = _bad("invalid_json")
    provider = OfflineWire([first, second, {"structured_output_valid": True}])
    request = ModelStageRequest("analysis", _SYSTEM, _USER, max_output_tokens=5120)

    result = _execute(store, provider, request=request)

    assert result["_output_repair"]["state"] == "pending"
    assert len(provider.wires) == 2


def test_journal_rejects_direct_unscoped_output_repair_before_wire(tmp_path):
    store = _store(tmp_path)
    request = ModelStageRequest("analysis", _SYSTEM, _USER)
    provider = OfflineWire([_bad("invalid_json")])
    journal, _request, generation = _prepare(store, request=request)
    with journal.bind("analysis", generation):
        journal.execute(request, lambda: provider.generate_once(_SYSTEM, _USER), ("analysis", generation))

    with pytest.raises(ProviderError) as caught:
        journal.recover_output(request, lambda: provider.generate_once(_SYSTEM, _USER),
                               ("analysis", generation))

    assert caught.value.code == "MODEL_OUTPUT_NO_SAFE_CONTINUATION"
    assert len(provider.wires) == 1
