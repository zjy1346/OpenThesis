"""Only a single, host-selected missing section can use protocol compensation."""
import json

import pytest

from openthesis.research import _single_section_repair
from test_synthesis_capacity_preflight import _scenario
from test_text_format_recovery import OfflineWire


@pytest.mark.parametrize("targets", [("financial_quality",), ("financial_quality", "balance_sheet")])
def test_section_recovery_is_bounded_replayable_and_keeps_previous_findings(tmp_path, targets):
    bad = {"structured_output_valid": False, "_response_error": "invalid_json", "narrative": "invalid"}
    repair = {"financial_quality": {"summary": "The change warrants a closer look at working capital."},
              "structured_output_valid": True}
    provider = OfflineWire([bad, repair])
    storage, run, workflow, context, _ = _scenario(tmp_path, provider)
    prior = {"downstream_question": "final-synthesis", "research_depth_contract": {"intensity": "standard"}}
    original = {"executive_summary": "A prior conclusion already received."}

    def replay():
        journal = workflow._new_request_journal(run)
        generation = journal.prepare(workflow.stage_registry, "frozen-356")["final-synthesis"]
        with workflow._bind_request_journal(journal), journal.bind("final-synthesis", generation):
            return workflow._recover_synthesis_output_sections(
                context.compact_json(), prior, original, run=run, targets=targets)

    first = replay()
    assert first["executive_summary"] == original["executive_summary"]
    assert provider.wires
    payload = json.loads(provider.wires[0]["user_prompt"])
    assert payload["target_fields"] == payload["sectional_delivery"]["sections"] == list(targets)
    if len(targets) == 1:
        assert len(provider.wires) == 2
        assert provider.wires[1]["user_prompt"].startswith(provider.wires[0]["user_prompt"])
        assert first["financial_quality"] == repair["financial_quality"]
        assert first["_sectional_delivery"]["complete"] is True
    else:
        assert len(provider.wires) == 1
        assert first["_sectional_delivery"]["complete"] is False
        assert "financial_quality" not in first
    count = len(provider.wires)
    assert replay() == first
    assert len(provider.wires) == count
    with storage.connect() as db:
        assert db.execute("select count(*) from model_request_journal where purpose='section_delivery'").fetchone()[0] == 1
        usage = [json.loads(row[0])["calls"] for row in db.execute("select usage_json from recovery_actions")]
        assert sum(usage) == count - 1


def test_host_order_must_match_the_transmitted_section():
    delivery = {"schema": "research-section-delivery-v3", "sections": ["financial_quality"]}
    prior = {"downstream_question": "final-synthesis", "sectional_delivery": delivery}
    wire = {"sectional_delivery": delivery, "target_fields": delivery["sections"]}
    assert _single_section_repair(prior, json.dumps(wire))
    changed = dict(delivery, sections=["business_model"])
    assert not _single_section_repair(prior, json.dumps({"sectional_delivery": changed, "target_fields": changed["sections"]}))
    assert not _single_section_repair(prior, json.dumps({**wire, "target_fields": ["balance_sheet"]}))
    assert not _single_section_repair(prior, "invalid")
    assert not _single_section_repair({**prior, "downstream_question": "counter-analysis"}, json.dumps(wire))
