"""Project explicitly identified scenario cases for the ordinary stage verifier."""
from ..research_content_semantics import analysis_text


_CASES = {"bear", "base", "bull"}
_LABELS = {"悲观": "bear", "悲觀": "bear", "谨慎": "bear", "謹慎": "bear",
           "乐观": "bull", "樂觀": "bull", "基准": "base", "基準": "base"}
_LIST_FIELDS = {"scenario_list", "scenario_items", "scenarios"}


def touches_forecast_section(issue):
    if not isinstance(issue, dict) or not isinstance(path := issue.get("path"), str):
        return False
    return any(path == root or path.startswith((root + ".", root + "[")) for root in
               ("$.scenarios", "$.assigned_role_outputs.forecast-scenarios.scenarios"))


def optional_scenario_tail(issues):
    """Only a known, separate optional container may be open after the cases."""
    target = "$.section_patches.scenarios"
    ancestors = {"$", "$.section_patches", target}
    tails = (target + ".sensitivity", target + ".mechanical_reference")
    saw_tail = False
    for issue in issues:
        if not isinstance(issue, dict) or issue.get("code") != "MODEL_OUTPUT_CONTAINER_INCOMPLETE":
            return False
        path = issue.get("path")
        if not isinstance(path, str):
            return False
        if path in ancestors:
            continue
        if not any(path == tail or path.startswith((tail + "[", tail + ".")) for tail in tails):
            return False
        saw_tail = True
    return saw_tail


def _case_name(label):
    if not isinstance(label, str):
        return None
    label = label.strip().casefold()
    if label in _CASES:
        return label
    return _LABELS.get(label.removesuffix("情景").removesuffix("情境"))


def scenario_case_projection(section):
    """A list's order supplies no identity. The receipt keeps all original bytes."""
    carriers = _LIST_FIELDS.intersection(section)
    direct = _CASES.intersection(section)
    if carriers and direct or len(carriers) > 1:
        return None
    if carriers:
        items = section[next(iter(carriers))]
        if not isinstance(items, list) or len(items) != 3:
            return None
        entries = [(None, item) for item in items]
    elif direct == _CASES:
        entries = [(name, section[name]) for name in sorted(direct)]
    else:
        return None
    cases = {}
    for key, item in entries:
        if not isinstance(item, dict):
            return None
        names = {_case_name(item[field]) for field in ("scenario", "name") if field in item}
        if key:
            names.add(key)
        identity = _case_name(item.get("scenario_id"))
        if identity:
            names.add(identity)
        if len(names) != 1:
            return None
        name = next(iter(names))
        if not name or name in cases or not analysis_text(item.get("summary")):
            return None
        support = item.get("supporting_evidence_ids", item.get("evidence_ids"))
        if not isinstance(support, list) or not support or not all(isinstance(ref, str) and ref for ref in support):
            return None
        case = dict(item)
        opposing = case.pop("opposing_or_limiting_evidence_ids", None)
        if opposing is not None:
            if not isinstance(opposing, list) or not all(isinstance(ref, str) and ref for ref in opposing):
                return None
            if "contradicting_evidence_ids" in case and case["contradicting_evidence_ids"] != opposing:
                return None
            case["contradicting_evidence_ids"] = opposing
        if "kind" not in case and "role" not in case:
            case["kind"] = "scenario"
        cases[name] = case
    # Preserve section-wide qualifications and explicit claims. Numerical
    # appendix values never enter the forecast as verified valuation inputs.
    for key in ("summary", "claims", "claim_ids", "unknowns", "limitations", "assumptions", "method_note",
                "probability_note", "scenario_horizon", "evidence_ids", "supporting_evidence_ids",
                "contradicting_evidence_ids"):
        if key in section:
            cases[key] = section[key]
    return cases
