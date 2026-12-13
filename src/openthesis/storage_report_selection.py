"""Small commit-time role/source index; never a substitute for source proofs."""
import json

from .resilience.payloads import load_payload, SCHEMA as CHUNK_SCHEMA

POLICY = "report-input-selection-343-v3"
SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS report_artifact_roles (artifact_id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,metadata_json TEXT NOT NULL,
        FOREIGN KEY(artifact_id) REFERENCES artifacts(artifact_id) ON DELETE CASCADE)""",
    "CREATE INDEX IF NOT EXISTS idx_report_roles_run ON report_artifact_roles(run_id)",
    """CREATE TABLE IF NOT EXISTS report_revision_input_bindings (revision_id TEXT PRIMARY KEY,
        policy_version TEXT NOT NULL,binding_json TEXT NOT NULL,
        FOREIGN KEY(revision_id) REFERENCES report_revisions(revision_id) ON DELETE CASCADE)""",
)
CURRENT_TYPES = frozenset({"deterministic-financial-summary", "deterministic-valuation", "verified-research-dossier",
    "growth-opportunities", "counter-analysis", "forecast-scenarios", "thesis-snapshot", "agent-analysis",
    "stage-checkpoint", "stage-content-flow", "stage-outcome"})
INDEX_TYPES = CURRENT_TYPES | {"trusted-content-snapshot", "trusted-content-invalidation", "research-report"}


def bucket(row):
    kind = row["artifact_type"]
    return kind, row["agent_id"] if kind == "agent-analysis" else row["title"] if kind in {
        "stage-checkpoint", "stage-content-flow", "stage-outcome"} else ""


def index_artifact(db, artifact):
    if artifact.artifact_type in INDEX_TYPES:
        body = artifact.content
        result = body.get("result")
        result = result if isinstance(result, dict) else {}
        nodes = body.get("nodes")
        nodes = nodes if isinstance(nodes, (list, tuple)) else ()
        meta = [body.get("source_artifact_id"), body.get("base_report_artifact_id"),
                result.get("input_digest"), body.get("publication_input_digest"), body.get("target"),
                [[node.get("display_section_id", node.get("section_id")), node.get("source_path"), node.get("context_sha256")]
                 for node in nodes if isinstance(node, dict)]]
        db.execute("INSERT OR REPLACE INTO report_artifact_roles VALUES(?,?,?)",
                   (artifact.artifact_id, artifact.run_id, json.dumps(meta, ensure_ascii=False, separators=(",", ":"))))


def metadata(db, run_id, *, persist=False):
    # Derive legacy locators inside SQLite. A task-status read can share its
    # snapshot with a queue writer, but cannot safely promote it to a writer
    # even for an INSERT ... SELECT which would insert zero rows.
    # Locator data confers no trust: selected bodies still pass load_payload.
    complete = """CASE WHEN json_valid(a.payload_json) THEN CASE
        WHEN json_extract(a.payload_json,'$.schema')=? THEN (
            SELECT group_concat(content,'') FROM (SELECT content FROM candidate_payload_chunks
            WHERE payload_digest=json_extract(a.payload_json,'$.payload_digest') ORDER BY ordinal))
        ELSE a.payload_json END ELSE '{}' END"""
    missing = db.execute("""SELECT artifact_id,run_id,
        CASE WHEN json_valid(body) THEN json_insert(json_extract(body,'$.source_artifact_id','$.base_report_artifact_id',
        '$.result.input_digest','$.publication_input_digest','$.target'),'$[#]',json((SELECT json_group_array(json_array(
        coalesce(json_extract(CASE WHEN type='object' THEN value ELSE '{}' END,'$.display_section_id'),
        json_extract(CASE WHEN type='object' THEN value ELSE '{}' END,'$.section_id')),
        json_extract(CASE WHEN type='object' THEN value ELSE '{}' END,'$.source_path'),
        json_extract(CASE WHEN type='object' THEN value ELSE '{}' END,'$.context_sha256'))) FROM json_each(body,'$.nodes'))))
        ELSE '[null,null,null,null,null,[]]' END
        FROM (SELECT a.artifact_id,a.run_id,""" + complete + """ AS body FROM artifacts a
        LEFT JOIN report_artifact_roles r ON r.artifact_id=a.artifact_id WHERE a.run_id=?
        AND (r.artifact_id IS NULL OR NOT json_valid(r.metadata_json)
        OR CASE WHEN json_valid(r.metadata_json) THEN json_array_length(r.metadata_json)<6 ELSE 1 END)
        AND a.artifact_type IN (""" + ",".join("?" for _ in INDEX_TYPES) + "))",
        (CHUNK_SCHEMA, run_id, *sorted(INDEX_TYPES))).fetchall()
    if missing and persist:
        db.executemany("INSERT OR REPLACE INTO report_artifact_roles VALUES(?,?,?)", missing)
    derived = {row[0]: row[2] for row in missing}
    rows = db.execute("""SELECT a.rowid AS _row,a.artifact_id,a.run_id,a.artifact_type,
        a.agent_id,a.title,a.created_at,r.metadata_json FROM artifacts a LEFT JOIN report_artifact_roles r
        ON r.artifact_id=a.artifact_id WHERE a.run_id=? ORDER BY a.rowid""", (run_id,))
    return [dict(row, metadata_json=derived.get(row["artifact_id"], row["metadata_json"]))
            for row in rows if row["metadata_json"] is not None or row["artifact_id"] in derived]


def choose(rows, report_id):
    by_id = {row["artifact_id"]: row for row in rows}
    meta = {row["artifact_id"]: json.loads(row["metadata_json"]) for row in rows}
    heads = {bucket(row): row["artifact_id"] for row in rows if row["artifact_type"] in CURRENT_TYPES}
    display = set(heads.values()) | ({report_id} if report_id else set())
    pending = [report_id] if report_id else []
    while pending:
        base = meta.get(pending.pop(), [None, None])[1]
        if isinstance(base, str) and base in by_id and base not in display:
            display.add(base)
            pending.append(base)
    sources, proofs = set(), set()
    snapshots = [row for row in rows if row["artifact_type"] == "trusted-content-snapshot"]
    for identity in tuple(display):
        source = by_id.get(identity)
        if not source or source["artifact_type"] not in {"research-report", "stage-checkpoint"}:
            continue
        target = "report" if source["artifact_type"] == "research-report" else "stage:" + source["title"]
        index = 3 if target == "report" else 2
        source_input = meta[identity][index]
        eligible = [row for row in snapshots if meta[row["artifact_id"]][0] == identity or
            (isinstance(source_input, str) and source_input and meta[row["artifact_id"]][4] == target
             and isinstance(meta[row["artifact_id"]][0], str) and meta[row["artifact_id"]][0] in by_id
             and meta[meta[row["artifact_id"]][0]][index] == source_input)]
        positions = set()
        atomic_sections = set()
        for chosen in reversed(eligible):
            raw_positions = meta[chosen["artifact_id"]][5]
            raw_positions = raw_positions if isinstance(raw_positions, list) else []
            candidate_positions = {tuple(position) for position in raw_positions
                if isinstance(position, list) and len(position) == 3
                and all(isinstance(part, str) or part is None for part in position) and position[0] not in atomic_sections}
            if candidate_positions - positions:
                proofs.add(chosen["artifact_id"])
                sources.add(meta[chosen["artifact_id"]][0])
                positions.update(candidate_positions)
            if any(isinstance(position, list) and position and position[0] == "scenarios" for position in raw_positions):
                atomic_sections.add("scenarios")
    # Snapshot origins were checked when committed, not new display roles.
    return {"display_ids": sorted(display), "source_ids": sorted(sources - display), "proof_ids": sorted(proofs),
            "invalidation_ids": [row["artifact_id"] for row in rows if row["artifact_type"] == "trusted-content-invalidation"]}


def freeze_selection(db, revision_id, run_id, payload, *, report_artifact_id=None):
    bound = db.execute("SELECT policy_version,artifact_ids_json FROM report_revision_artifact_selections WHERE revision_id=?",
                       (revision_id,)).fetchone()
    if bound and bound["policy_version"] == POLICY:
        return json.loads(bound["artifact_ids_json"])
    rows = metadata(db, run_id, persist=True)
    revision = db.execute("SELECT created_at FROM report_revisions WHERE revision_id=?", (revision_id,)).fetchone()
    if revision:
        rows = [row for row in rows if row["created_at"] <= revision["created_at"]]
    if report_artifact_id is None:
        for row in reversed(rows):
            if row["artifact_type"] != "research-report":
                continue
            try:
                raw = db.execute("SELECT payload_json FROM artifacts WHERE artifact_id=?", (row["artifact_id"],)).fetchone()
                if load_payload(db, raw[0]) == payload:
                    report_artifact_id = row["artifact_id"]
                    break
            except (ValueError, TypeError):
                continue
    binding = choose(rows, report_artifact_id)
    needed = {key for values in binding.values() for key in values}
    ids = [row["artifact_id"] for row in rows if row["artifact_id"] in needed]
    db.execute("INSERT OR REPLACE INTO report_revision_input_bindings VALUES(?,?,?)",
               (revision_id, POLICY, json.dumps(binding, separators=(",", ":"))))
    db.execute("INSERT OR REPLACE INTO report_revision_artifact_selections VALUES(?,?,?)",
               (revision_id, POLICY, json.dumps(ids, separators=(",", ":"))))
    return ids
