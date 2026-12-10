import json

from openthesis.research_execution.model_output import ModelOutputContract, OutputField, field_repair_prompt


def _scenario_packet():
    facts = []
    for concept in ("revenue", "net_income", "operating_cash_flow", "capital_expenditure"):
        for year in range(2021, 2026):
            facts.append({
                "fact_id": f"{concept}-{year}-fy", "evidence_id": f"fact:{concept}-{year}-fy",
                "concept": concept, "value": year * 10, "unit": "CNY", "currency": "CNY",
                "scope": "consolidated", "statement": "income_statement", "dimensions": {},
                "fiscal_period": "FY", "fiscal_year": year, "start_date": f"{year}-01-01",
                "end_date": f"{year}-12-31", "source_page": year, "original_document": "D1",
                "usage_status": "canonical_research", "accession_number": f"fy-{year}",
            })
        for year in (2025, 2026):
            facts.append({
                "fact_id": f"{concept}-{year}-9m", "evidence_id": f"fact:{concept}-{year}-9m",
                "concept": concept, "value": year * 10, "unit": "CNY", "currency": "CNY",
                "scope": "consolidated", "statement": "income_statement", "dimensions": {},
                "fiscal_period": "9M", "fiscal_year": year, "start_date": f"{year}-01-01",
                "end_date": f"{year}-09-30", "source_page": year, "original_document": "D1",
                "usage_status": "comparator" if year == 2025 else "canonical_research",
                "accession_number": f"9m-{year}",
            })

    def disclosure(identity, text, page):
        return {"kind": "filing_text", "evidence_id": identity, "document_id": "annual",
                "original_document": "D1", "title": "Annual report", "locator": f"page:{page}",
                "source_page": page, "source_url": "https://example.org/report.pdf",
                "excerpt": text, "raw_text": text}

    disclosures = {
        "business_disclosures": [disclosure("filing:business", "The company expanded production for wind-power products.", 20)],
        "mda_disclosures": [disclosure("filing:mda", "Capacity utilization affects the pace of deliveries.", 21)],
        "risk_disclosures": [disclosure("filing:risk", "Demand remains exposed to customer project timing.", 22)],
        "audit_disclosures": [disclosure("filing:audit", "Certain estimates are sensitive to future demand.", 23)],
    }
    prompt = {
        "packet_schema": "source-question-v1", "output_language": "en", "agent": "forecast-analyst",
        "question": "Build separate conditional operating cases from the sourced company evidence.",
        "task_instructions": ("Return a complete multi-section research analysis with historical findings, "
                              "risk discussion, long-range scenarios, methodology, and monitoring actions. " * 12),
        "compact_output_contract": {"duties": {"forecast-analyst": {"sections": ["scenarios"]}}},
        "research_context": {"company": {"name": "Example Materials"}, "accepted_facts": facts,
            "evidence_partitions": disclosures, "original_documents": {"D1": "https://example.org/report.pdf"}},
    }
    return json.dumps(prompt, ensure_ascii=False, separators=(",", ":"))


def test_scenario_repair_keeps_period_matched_facts_and_bound_counterevidence():
    original = _scenario_packet()
    contract = ModelOutputContract("official-source-question-v1", (OutputField("scenarios"),))

    repaired = field_repair_prompt(original, contract, ("scenarios",))
    packet = json.loads(repaired)
    research = packet["research_context"]
    selected_facts = research["accepted_facts"]

    assert len(repaired.encode("utf-8")) < len(original.encode("utf-8"))
    assert len(selected_facts) == 16
    assert {row["fiscal_period"] for row in selected_facts} == {"FY", "9M"}
    for concept in ("revenue", "net_income", "operating_cash_flow", "capital_expenditure"):
        rows = [row for row in selected_facts if row["concept"] == concept]
        assert {(row["fiscal_year"], row["fiscal_period"]) for row in rows} == {
            (2024, "FY"), (2025, "FY"), (2025, "9M"), (2026, "9M")}
        assert all(row["unit"] == "CNY" and row["scope"] == "consolidated" for row in rows)
    assert set(research["evidence_partitions"]) == {
        "business_disclosures", "mda_disclosures", "risk_disclosures", "audit_disclosures"}
    assert research["evidence_partitions"]["risk_disclosures"][0]["excerpt"].startswith("Demand remains exposed")
    assert research["evidence_partitions"]["audit_disclosures"][0]["evidence_id"] == "filing:audit"

    shape = packet["output_shape"]["section_patches"]["scenarios"]
    assert set(shape) == {"bear", "base", "bull", "claims"}
    assert next(iter(shape)) == "claims"
    assert all(set(shape[case]) == {"summary", "evidence_ids"} for case in ("bear", "base", "bull"))
    assert shape["bear"]["evidence_ids"] == ["filing:risk"]
    assert shape["base"]["evidence_ids"] == ["filing:business", "filing:risk"]
    assert shape["bull"]["evidence_ids"] == ["filing:business", "filing:risk"]
    claims = shape["claims"]
    assert [(claim["kind"], claim["evidence_ids"]) for claim in claims] == [
        ("quote", ["filing:business"]), ("quote", ["filing:risk"]),
        ("inference", ["filing:business", "filing:risk"])]
    assert all(claim["section_id"] == "scenarios" for claim in claims)
    assert all(identity in {"filing:business", "filing:mda", "filing:risk", "filing:audit"}
               for case in ("bear", "base", "bull") for identity in shape[case]["evidence_ids"])
    constraints = packet["field_constraints"]
    assert any("comparison periods, scope and units paired" in item for item in constraints)
    assert any("next-period signal" in item for item in constraints)
    assert any("omit redundant unknowns" in item for item in constraints)
    assert not any("growth_opportunities" in item for item in constraints)


def test_downstream_counter_review_compiles_and_limits_its_physical_scenario_patch():
    from openthesis.research_execution.base_questions import downstream_prompt
    from openthesis.research_execution.reference_aliases import _expand_request_paths, decode_references
    from openthesis.research_execution.repair_context import scenario_source_ids

    fixture = json.loads(_scenario_packet())["research_context"]
    facts = fixture["accepted_facts"]
    evidence = [{"kind": "financial_fact", "evidence_id": row["evidence_id"], "document_id": "annual",
                 "source_url": "https://example.org/report.pdf", "source_page": row["source_page"],
                 "locator": "page:" + str(row["source_page"]), "raw_text": "Consolidated statement row."}
                for row in facts]
    for group, topic in (("business_disclosures", "business"), ("risk_disclosures", "risk_factors"),
                         ("mda_disclosures", "management_discussion"), ("audit_disclosures", "audit")):
        evidence.extend({**row, "topic": topic} for row in fixture["evidence_partitions"][group])
    duties = {"counter-analysis": {"sections": ["counterarguments", "invalidation_conditions"]},
              "source-risk-analysis": {"sections": ["source_risk_review"]},
              "forecast-scenarios": {"sections": ["scenarios"]}}
    old_fact = "fact:revenue-2021-fy"
    absent = "filing:missing-original"
    prior = {"downstream_question": "counter-analysis", "compact_output_contract": {"duties": duties},
             "candidate_analyses_for_review": {"financial_quality": {
                 "summary": "Review an earlier observation", "evidence_ids": [old_fact, absent]}}}
    original = downstream_prompt(json.dumps({"company": fixture["company"], "facts": facts, "evidence": evidence}),
                                 "skeptical-analyst", "en", prior)
    owners = tuple((field, owner) for owner, duty in duties.items() for field in duty["sections"])
    contract = ModelOutputContract("official-role-continuation-v2", tuple(OutputField(f) for f, _ in owners),
                                   True, owners, True)
    wire = field_repair_prompt(original, contract, ("scenarios",))
    packet = decode_references(_expand_request_paths(json.loads(wire)), dict(original.verified_source_bindings))
    assert len(wire.encode()) < len(original.encode())
    assert packet["target_fields"] == ["scenarios"] and set(packet["assigned_duties"]) == {"forecast-scenarios"}
    shape = packet["output_shape"]["section_patches"]["scenarios"]
    assert set(shape) == {"bear", "base", "bull", "claims"}
    assert shape["bear"]["evidence_ids"] == ["filing:risk"]
    assert old_fact in packet["prior_artifacts"]["candidate_analyses_for_review"]["financial_quality"]["evidence_ids"]
    ids = scenario_source_ids(packet["research_context"])
    assert {old_fact, "fact:operating_cash_flow-2026-9m", "fact:capital_expenditure-2025-9m", "filing:risk"} <= ids
    assert absent in packet["unavailable_originals"] and absent not in ids and "fact:revenue-2022-fy" not in ids
    assert "output_shape" not in field_repair_prompt(original, contract, ("counterarguments",))
