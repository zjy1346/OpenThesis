"""Offline fixed-response differential replay, not a supplier speed/token claim.

The optional baseline imports original Python code from a verified old sidecar
PYZ. It does not execute its launcher, modify the old package, or use a provider.
All stores are new isolated directories; --freeze reads a QA copy only.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
import hashlib
import importlib.abc
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import time


def freeze(source_db, output):
    from openthesis.storage import Storage
    from openthesis.research_execution.requests import ModelRequestJournal
    directory = output.parent / "frozen-source-copy"
    directory.mkdir(exist_ok=False)
    with sqlite3.connect(source_db.as_uri() + "?mode=ro", uri=True) as original:
        with sqlite3.connect(directory / "openthesis.db") as destination:
            original.backup(destination)
    store = Storage(directory)
    with store.connect() as db:
        row = db.execute("SELECT * FROM research_runs LIMIT 1").fetchone()
        run_id, payload = row["run_id"], json.loads(row["payload_json"])
        rows = db.execute("""SELECT j.* FROM model_request_journal j
            WHERE run_id=? AND purpose='generation' AND response_received=1 ORDER BY generation DESC,updated_at DESC""", (run_id,)).fetchall()
    journal = ModelRequestJournal(store, run_id, "offline-reader", timeout_seconds=2, cancel_check=lambda: False)
    replies = {}
    for row in rows:
        if row["stage_id"] not in replies:
            try:
                value = journal._read_candidate(row)
                if value:
                    replies[row["stage_id"]] = dict(value)
            except (ValueError, TypeError):
                continue
    artifacts = store.read_research_working_set(run_id)
    summary = next(row["content"] for row in reversed(artifacts) if row["artifact_type"] == "deterministic-financial-summary")
    value = {"company": payload["company"], "facts": store.get_facts(payload["company"]["cik"]),
        "filing_evidence": [row for row in summary["evidence"] if row.get("kind") == "filing_text"],
        "replies": replies, "data_as_of": payload["data_as_of"]}
    output.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    print(json.dumps({"frozen_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "facts": len(value["facts"]), "disclosures": len(value["filing_evidence"]), "roles": sorted(replies)}))


def baseline_importer(sidecar):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".build-tools"))
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(str(sidecar)).open_embedded_archive("PYZ.pyz")
    resources = sidecar.parent / "_internal"
    class OriginalModules(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def get_resource_reader(self, fullname):
            from importlib.resources.abc import TraversableResources
            class OriginalResources(TraversableResources):
                def files(self):
                    return resources.joinpath(*fullname.split("."))
            return OriginalResources()
        def find_spec(self, fullname, path=None, target=None):
            if fullname.startswith("openthesis") and fullname in archive.toc:
                return importlib.util.spec_from_loader(fullname, self, is_package=archive.toc[fullname][0] == 1)
        def create_module(self, spec):
            return None
        def exec_module(self, module):
            package = archive.toc[module.__name__][0] == 1
            location = resources.joinpath(*module.__name__.split("."))
            module.__file__ = str(location / "__init__.py" if package else location.with_suffix(".py"))
            if package:
                module.__path__ = [str(location)]
            exec(archive.extract(module.__name__), module.__dict__)
    sys.meta_path.insert(0, OriginalModules())


class FrozenReplies:
    context_window_tokens = 1_000_000
    def __init__(self, replies, delay):
        self.replies, self.delay, self.calls = replies, delay, []
    def generate(self, system, prompt, **kwargs):
        data = json.loads(prompt)
        verifier = isinstance(data.get("assertions"), list)
        agent = data.get("agent", "")
        prior = data.get("prior_artifacts", {})
        source_reader = "scope_instructions" in prior
        role = {"growth-opportunity-analyst": "source-industry-analysis" if source_reader else "growth-opportunities",
                "skeptical-analyst": "source-risk-analysis" if source_reader else "counter-analysis",
                "forecast-analyst": "forecast-scenarios", "research-synthesizer": "final-synthesis"}.get(agent, agent)
        self.calls.append({"role": role, "purpose": "semantic_verification" if verifier else "generation",
            "input_bytes": len(system.encode()) + len(prompt.encode()),
            "at": time.perf_counter()})
        time.sleep(self.delay)
        if verifier:
            # This fixture cannot attest fresh semantic judgments. All unresolved
            # results are explicit and equal in both versions; no false PASS.
            return {"structured_output_valid": True, "results": [
                {"assertion_id": item["assertion_id"], "state": "unresolved", "source_spans": []}
                for item in data["assertions"]]}
        if role not in self.replies:
            raise AssertionError("UNEXPECTED_OFFLINE_ROLE:" + str(role))
        return deepcopy(self.replies[role])


def replay(args):
    if args.baseline_sidecar:
        baseline_importer(args.baseline_sidecar)
    from openthesis import __version__
    from openthesis.domain import Company
    from openthesis.providers import ModelConfig
    from openthesis.storage import Storage
    from openthesis.packs import builtin_pack
    from openthesis.research import ResearchWorkflow
    from openthesis.reporting import render_research_run
    from openthesis.report_content import read_trusted_snapshots
    frozen = json.loads(args.input.read_text(encoding="utf-8"))
    company = Company(**frozen["company"])
    root = args.output
    root.mkdir(parents=True, exist_ok=False)
    for round_id in range(args.rounds):
        store = Storage(root / f"round-{round_id + 1}")
        store.save_company(company)
        provider = FrozenReplies(frozen["replies"], args.response_delay)
        workflow = ResearchWorkflow(store, builtin_pack(), provider,
            ModelConfig(configured_model_id="offline.frozen", role="primary"), parallel_agents=True)
        for kind in ("cold", "warm"):
            offset = len(provider.calls)
            started = time.perf_counter()
            if kind == "cold":
                run = workflow.run(company, frozen["facts"], filing_evidence=frozen["filing_evidence"])
            else:
                run = workflow.run(company, frozen["facts"], filing_evidence=frozen["filing_evidence"],
                    existing_run=run, resume_artifacts=store.get_artifacts(run.run_id), resume_target="model-stages")
            generation_seconds = time.perf_counter() - started
            opened = time.perf_counter()
            records = store.read_report_snapshot(run.run_id)["records"]
            markdown = render_research_run(run.run_id, records, "zh-CN")
            first_read = time.perf_counter() - opened
            calls = provider.calls[offset:]
            evidence = next(row["content"]["evidence"] for row in records if row["artifact_type"] == "deterministic-financial-summary")
            nodes = read_trusted_snapshots(records, run_id=run.run_id)
            result = {"round": round_id + 1, "version": __version__, "cache": kind,
                "generation_seconds": generation_seconds, "open_seconds": first_read,
                "submitted_to_readable_report_seconds": generation_seconds + first_read,
                "calls": len(calls), "generation_calls": sum(row["purpose"] == "generation" for row in calls),
                "verification_calls": sum(row["purpose"] == "semantic_verification" for row in calls),
                "input_bytes": sum(row["input_bytes"] for row in calls),
                "facts_sha256": hashlib.sha256(json.dumps(frozen["facts"], sort_keys=True).encode()).hexdigest(),
                "evidence_count": len(evidence), "trusted_nodes": len(nodes),
                "markdown_bytes": len(markdown.encode()), "status": run.status.value,
                "supplier_tokens": None, "cache_hit_rate": None, "network_calls": 0}
            (root / f"{round_id + 1}-{kind}.md").write_text(markdown, encoding="utf-8")
            print(json.dumps(result), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--freeze", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--baseline-sidecar", type=Path)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--response-delay", type=float, default=.05)
    args = parser.parse_args()
    if args.freeze:
        freeze(args.freeze.resolve(), args.output)
    else:
        replay(args)


if __name__ == "__main__":
    main()
