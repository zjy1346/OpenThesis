"""I/O-free rules for a returned but unusable structured model response.

This is protocol repair, not research acceptance. It never selects a numeric
value, rewrites an ambiguous JSON object, summarizes materials, or overrides a
provider refusal. A repaired object still goes through the stage's validator.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
import json
import re
import math
from typing import Any
from ..growth import has_growth_items


_REPAIRABLE_ERRORS = frozenset({"invalid_json", "invalid_shape", "empty_content"})
_REFUSAL_REASONS = frozenset({"refusal", "content_filter", "safety", "blocked", "recitation"})
OUTPUT_REPAIR_VERSION = "model-output-repair-v1"
FIELD_REPAIR_VERSION = "model-field-repair-v1"


def independent_role_outputs(candidate, contract):
    """Keep complete sibling roles from a multi-role reply with a duplicate JSON key."""
    if (not contract or contract.version != "official-source-question-v1" or not contract.field_owners
            or not isinstance(candidate, dict) or candidate.get("_response_error") != "duplicate_json_key"
            or response_refused(candidate)):
        return candidate
    text = candidate.get("narrative")
    if not isinstance(text, str) or len(text.encode("utf-8")) > 16 * 1024 * 1024:
        return candidate

    ambiguous = object()

    def members(pairs):
        result = dict(pairs)
        return result if len(result) == len(pairs) else ambiguous

    def finite_number(token):
        number = float(token)
        if not math.isfinite(number):
            raise ValueError("non_finite_json_number")
        return number

    def intact(node):
        if isinstance(node, dict):
            return all(intact(child) for child in node.values())
        if isinstance(node, list):
            return all(intact(child) for child in node)
        return node is not ambiguous

    try:
        parsed = json.loads(text, object_pairs_hook=members, parse_constant=finite_number, parse_float=finite_number)
        if not isinstance(parsed, dict) or set(parsed) != {"assigned_role_outputs"}:
            return candidate
        duties = parsed["assigned_role_outputs"]
        owners = {owner for _, owner in contract.field_owners}
        if not isinstance(duties, dict) or not duties.keys() <= owners:
            return candidate
        retained = {key: duty for key, duty in duties.items() if isinstance(duty, dict) and duty and intact(duty)}
    except (ValueError, RecursionError):
        return candidate
    if not retained or len(retained) == len(duties):
        return candidate
    # Quarantine the entire affected duty, including its claims and their
    # bindings. Unaffected duties still pass normal reference and content checks.
    return {"assigned_role_outputs": retained, "structured_output_valid": True,
            "_response_meta": deepcopy(candidate.get("_response_meta", {})),
            "_output_normalization_issues": [{"path": f"$.assigned_role_outputs.{key}",
                "code": "MODEL_OUTPUT_AMBIGUOUS_DUTY"} for key in duties if key not in retained]}


def recover_closed_json(text: str) -> tuple[dict[str, Any] | None, tuple[dict[str, str], ...]]:
    """Recover complete values only; never add quotes, digits or defaults.

    Container prefixes may contain closed children. A numeric token at EOF is
    not closed (123 might have been 123000); an unfinished string contributes
    nothing. Duplicate targets are removed rather than choosing a winner.
    This is candidate preservation, not a trust/completeness decision.
    """
    issues: list[dict[str, str]] = []
    if not isinstance(text, str) or len(text.encode("utf-8")) > 16 * 1024 * 1024:
        return None, ({"path": "$", "code": "MODEL_OUTPUT_RESOURCE_LIMIT"},)

    def number(value):
        parsed = float(value)
        if not math.isfinite(parsed):
            raise ValueError("non_finite_json_number")
        return parsed

    def constant(_value):
        raise ValueError("non_finite_json_number")

    decoder = json.JSONDecoder(parse_float=number, parse_constant=constant)

    def skip(position):
        while position < len(text) and text[position].isspace():
            position += 1
        return position

    def value(position, path, depth):
        position = skip(position)
        if depth > 64 or position >= len(text):
            raise ValueError("MODEL_OUTPUT_UNCLOSED_VALUE")
        if text[position] not in "[{":
            parsed, end = decoder.raw_decode(text, position)
            boundary = skip(end)
            if not isinstance(parsed, str) and (boundary >= len(text) or text[boundary] not in ",]}"):
                raise ValueError("MODEL_OUTPUT_UNCLOSED_VALUE")
            return parsed, end, True
        is_object = text[position] == "{"
        result = {} if is_object else []
        seen = set()
        position = skip(position + 1)
        close = "}" if is_object else "]"
        while position < len(text):
            if text[position] == close:
                return result, position + 1, True
            try:
                key = len(result)
                if is_object:
                    key, end = decoder.raw_decode(text, position)
                    if not isinstance(key, str) or text[skip(end):skip(end) + 1] != ":":
                        raise ValueError("MODEL_OUTPUT_INVALID_KEY")
                    position = skip(end) + 1
                child_path = path + ("." + key if is_object else "[" + str(key) + "]")
                duplicate = is_object and key in seen
                if duplicate:
                    # A second key makes even a closed first value ambiguous,
                    # including when the second value ends mid-string.
                    result.pop(key, None)
                    issues.append({"path": child_path, "code": "MODEL_OUTPUT_DUPLICATE_TARGET"})
                if is_object:
                    seen.add(key)
                child, end, closed = value(position, child_path, depth + 1)
                if is_object:
                    if not duplicate and (closed or isinstance(child, (dict, list)) and child):
                        result[key] = child
                elif closed or isinstance(child, (dict, list)) and child:
                    result.append(child)
                position = skip(end)
                if not closed:
                    break
                if position < len(text) and text[position] == close:
                    return result, position + 1, True
                if position >= len(text) or text[position] != ",":
                    break
                position = skip(position + 1)
            except (ValueError, TypeError, RecursionError):
                break
        issues.append({"path": path, "code": "MODEL_OUTPUT_CONTAINER_INCOMPLETE"})
        return result, position, False

    try:
        result, _end, _closed = value(0, "$", 0)
        return (result if isinstance(result, dict) and result else None), tuple(issues)
    except (ValueError, TypeError, RecursionError):
        return None, ({"path": "$", "code": "MODEL_OUTPUT_NO_CLOSED_NODE"},)


def normalize_stage_output(candidate: Any, contract: "ModelOutputContract | None") -> Any:
    """Lossless name/one-wrapper mapping; ambiguous targets remain candidates."""
    if not isinstance(candidate, dict):
        return candidate
    from ..research_content_semantics import normalize_content_aliases
    candidate = normalize_content_aliases(candidate,
        preserve_fields=frozenset(field.name for field in contract.fields) if contract else frozenset())
    # Some received responses contain a stray punctuation-only JSON key such
    # as ': {' around an otherwise complete domain object. Unwrap only ONE
    # such container, never an unknown named extension or competing siblings.
    # Host transport controls on the outer object cannot be overwritten.
    business = [key for key in candidate if isinstance(key, str) and not key.startswith('_')
                and key not in {'structured_output_valid', 'raw_response'}]
    if len(business) == 1:
        wrapper = business[0]
        inner = candidate[wrapper]
        if (re.fullmatch(r'[\s:{}\[\]"\',;]+', wrapper)
                and isinstance(inner, dict) and any(key in inner for key in
                    {'claims', 'analysis', 'summary', 'financial_quality', 'balance_sheet', 'business_model'})):
            candidate = {**deepcopy(inner), **{key: deepcopy(value) for key, value in candidate.items() if key != wrapper}}
            candidate['_envelope_normalization'] = {'version': 'punctuation-envelope-v1',
                'from': wrapper, 'original_body': deepcopy(inner)}
    if contract is None:
        return candidate
    result = deepcopy(candidate)
    if contract.version == "official-source-question-v1":
        duties = result.get("assigned_role_outputs")
        open_paths = {issue.get("path") for issue in result.get("_output_normalization_issues", ())
                      if isinstance(issue, dict) and issue.get("code") == "MODEL_OUTPUT_CONTAINER_INCOMPLETE"}
        for name, owner in contract.field_owners:
            duty = duties.get(owner) if isinstance(duties, dict) else None
            sections = duty.get("sections") if isinstance(duty, dict) else None
            if not isinstance(sections, dict) or name not in sections:
                continue
            wrapped = sections.pop(name)
            if f"$.assigned_role_outputs.{owner}.sections.{name}" in open_paths:
                continue
            if name in duty and duty[name] != wrapped:
                duty.pop(name)
                result.setdefault("_output_normalization_issues", []).append(
                    {"path": f"$.assigned_role_outputs.{owner}.{name}", "code": "MODEL_OUTPUT_ALIAS_CONFLICT"})
            else:
                duty[name] = wrapped
            if not sections:
                duty.pop("sections")
    normalize = lambda key: re.sub(r"[^a-z0-9]", "", key.casefold())
    targets = {normalize(field.name): field.name for field in contract.fields}
    values: dict[str, list[tuple[str, Any]]] = {}
    for key, item in candidate.items():
        target = targets.get(normalize(key))
        if target:
            values.setdefault(target, []).append((key, item))
        elif key.casefold() in {"data", "result", "report", "output", "analysis"} and isinstance(item, dict):
            for child_key, child in item.items():
                target = targets.get(normalize(child_key))
                if target:
                    values.setdefault(target, []).append((key + "." + child_key, child))
    changes, issues = [], []
    for target, choices in values.items():
        # Original alias bodies stay auditable, but conflicting alternatives
        # must not leak into the extensible-field publication projection.
        for path, _value in choices:
            if "." not in path and path != target:
                result.pop(path, None)
            elif "." in path:
                wrapper, child = path.split(".", 1)
                result[wrapper].pop(child, None)
        first = choices[0][1]
        if any(value != first for _path, value in choices[1:]):
            result.pop(target, None)
            issues.append({"path": target, "code": "MODEL_OUTPUT_ALIAS_CONFLICT"})
            continue
        result[target] = deepcopy(first)
        changes.extend({"from": path, "to": target} for path, _value in choices if path != target)
    if changes or issues:
        result["_output_normalization"] = {"version": "model-output-normalization-v1",
            "changes": changes, "issues": issues,
            "original_alias_candidates": {target: [{"path": path, "value": deepcopy(value)}
                for path, value in choices] for target, choices in values.items()}}
    if is_forecast_target(contract, "scenarios"):
        from .scenario_output import scenario_case_projection, touches_forecast_section
        value = contract.field_value(result, "scenarios")
        diagnostics = result.get("_output_normalization_issues")
        if isinstance(diagnostics, (list, tuple)) and any(touches_forecast_section(item) for item in diagnostics):
            result.pop("scenarios", None)
            assignments = result.get("assigned_role_outputs")
            duty = assignments.get("forecast-scenarios") if isinstance(assignments, dict) else None
            if isinstance(duty, dict):
                duty.pop("scenarios", None)
        elif isinstance(value, dict) and ("scenario_list" in value or "scenario_items" in value):
            projected = scenario_case_projection(value)
            if projected is not None:
                contract.set_field(result, "scenarios", projected)
    return result


def is_forecast_target(contract, name):
    return (name == "scenarios" and contract.cutoff_continuation
            and contract.version in {"official-source-question-v1", "official-role-continuation-v2"}
            and dict(contract.field_owners).get(name) == "forecast-scenarios")


def _has_three_cases(value):
    from ..research_coverage import ResearchCoverageContract
    return ResearchCoverageContract._scenario_cases(value) == {"bear", "base", "bull"}


@dataclass(frozen=True, slots=True)
class OutputField:
    """A known top-level wire field, not a research-completeness assertion."""

    name: str
    types: tuple[str, ...] = ("string", "object", "array")

    def __post_init__(self) -> None:
        if (not isinstance(self.name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", self.name)
                or self.name in {"structured_output_valid", "raw_response", "prompt"}
                or not isinstance(self.types, tuple) or not self.types
                or any(not isinstance(kind, str) for kind in self.types)
                or len(set(self.types)) != len(self.types)
                or any(kind not in {"string", "object", "array"} for kind in self.types)):
            raise ValueError("MODEL_OUTPUT_FIELD_INVALID")

    def accepts(self, value: Any) -> bool:
        return (("string" in self.types and isinstance(value, str) and bool(value.strip()))
                or ("object" in self.types and isinstance(value, dict))
                or ("array" in self.types and isinstance(value, list)))


@dataclass(frozen=True, slots=True)
class ModelOutputContract:
    """Versioned, immutable shape rules owned by the requesting stage.

    Empty containers can be honest missing-information outputs. They remain
    subject to the independent substantive/coverage validator, not filled here.
    Unknown extension fields are retained unchanged.
    """

    version: str
    fields: tuple[OutputField, ...]
    cutoff_continuation: bool = False
    field_owners: tuple[tuple[str, str], ...] = ()
    continue_missing: bool = False

    def __post_init__(self) -> None:
        if (not isinstance(self.version, str) or not self.version.strip()
                or not isinstance(self.fields, tuple) or not self.fields
                or any(not isinstance(field, OutputField) for field in self.fields)
                or len({field.name for field in self.fields}) != len(self.fields)):
            raise ValueError("MODEL_OUTPUT_CONTRACT_INVALID")

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        if not self.cutoff_continuation:
            result.pop("cutoff_continuation")
        if not self.field_owners:
            result.pop("field_owners")
        if not self.continue_missing:
            result.pop("continue_missing")
        return result

    def invalid_fields(self, candidate: Any) -> tuple[str, ...]:
        if not isinstance(candidate, dict):
            return tuple(field.name for field in self.fields)
        return tuple(field.name for field in self.fields if not field.accepts(self.field_value(candidate, field.name)))

    def field_value(self, candidate: dict[str, Any], name: str) -> Any:
        owner = dict(self.field_owners).get(name)
        assignments = candidate.get("assigned_role_outputs")
        duty = assignments.get(owner) if owner and isinstance(assignments, dict) else None
        return duty.get(name) if isinstance(duty, dict) else candidate.get(name)

    def set_field(self, candidate: dict[str, Any], name: str, value: Any) -> None:
        owner = dict(self.field_owners).get(name)
        if not owner:
            candidate[name] = value
            return
        assignments = candidate.get("assigned_role_outputs")
        if not isinstance(assignments, dict):
            assignments = candidate["assigned_role_outputs"] = {}
        duty = assignments.get(owner)
        if not isinstance(duty, dict):
            duty = assignments[owner] = {key: candidate[key] for key, field_owner in self.field_owners
                                          if field_owner == owner and key in candidate}
            if isinstance(candidate.get("claims"), list):
                duty["claims"] = deepcopy(candidate["claims"])
        duty[name] = value


@dataclass(frozen=True, slots=True)
class TargetRepairResult:
    """Detached outcome of applying independently valid frozen targets.

    ``candidate`` is still untrusted model output.  ``progress`` only means
    that one or more local target checks succeeded; the normal stage validator
    remains the authority for business acceptance.
    """

    candidate: dict[str, Any]
    accepted_patches: tuple[str, ...] = ()
    unresolved_targets: tuple[str, ...] = ()
    ignored_extensions: tuple[str, ...] = ()
    issues: tuple[dict[str, str], ...] = ()
    progress: bool = False


def merge_field_targets(original: dict[str, Any], repair: Any,
                        contract: ModelOutputContract,
                        fields: tuple[str, ...], *, allowed_sources: set[str] | None = None) -> TargetRepairResult:
    """Apply valid top-level targets without making healthy siblings atomic."""
    baseline = deepcopy(original) if isinstance(original, dict) else {}
    targets = tuple(fields) if isinstance(fields, tuple) else ()
    issues: list[dict[str, str]] = []
    unresolved: list[str] = []
    accepted: list[str] = []
    ignored: list[str] = []

    if not isinstance(original, dict) or repairable_fields(original, contract) != targets:
        unresolved.extend(targets)
        issues.append({"path": "/", "code": "MODEL_FIELD_REPAIR_TARGET_STALE"})
        return TargetRepairResult(baseline, (), tuple(unresolved), (), tuple(issues), False)

    if (not isinstance(repair, dict) or repair.get("structured_output_valid") is not True
            or response_refused(repair) or repair.get("_response_error") not in (None, "")):
        unresolved.extend(targets)
        issues.append({"path": "/", "code": "MODEL_FIELD_REPAIR_RESPONSE_INVALID"})
        return TargetRepairResult(baseline, (), tuple(unresolved), (), tuple(issues), False)

    control = {"structured_output_valid", "_response_meta", "_response_error",
               "raw_response", "section_patches"}
    ignored.extend(sorted(str(key) for key in repair if key not in control))
    patches = repair.get("section_patches")
    ambiguous_targets: set[str] = set()
    incomplete_array_targets: set[str] = set()
    if isinstance(patches, list):
        # Earlier official-source prompts placed the field rule list directly
        # under section_patches. Some model responses followed that shape and
        # returned [{"name": target, ...}] instead of the keyed object the
        # merge contract expects. Convert only named object entries; duplicate
        # target names stay ambiguous and are never resolved by list order.
        named: dict[str, Any] = {}
        for index, item in enumerate(patches):
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                issues.append({"path": f"section_patches[{index}]", "code": "MODEL_FIELD_REPAIR_TARGET_INVALID"})
                continue
            name = item["name"]
            if name in named:
                ambiguous_targets.add(name)
                issues.append({"path": name, "code": "MODEL_FIELD_REPAIR_TARGET_AMBIGUOUS"})
                continue
            named[name] = {key: value for key, value in item.items() if key != "name"}
            if name not in targets:
                ignored.append(f"section_patches[{index}].{name}")
        child_issues = repair.get("_output_normalization_issues", ())
        if isinstance(child_issues, (list, tuple)):
            for item in child_issues:
                if not isinstance(item, dict):
                    continue
                match = re.match(r"^\$\.section_patches\[(\d+)\](?:\.|$)", str(item.get("path", "")))
                if not match:
                    continue
                index = int(match.group(1))
                name = patches[index].get("name") if index < len(patches) and isinstance(patches[index], dict) else None
                if isinstance(name, str) and name in targets:
                    incomplete_array_targets.add(name)
                elif not isinstance(name, str):
                    # An incomplete entry without a closed name could be a
                    # duplicate of any requested target; fail closed.
                    ambiguous_targets.update(targets)
        patches = named
    if not isinstance(patches, dict):
        unresolved.extend(targets)
        issues.append({"path": "section_patches", "code": "MODEL_FIELD_REPAIR_TARGETS_MISSING"})
        return TargetRepairResult(baseline, (), tuple(unresolved), tuple(ignored), tuple(issues), False)

    ignored.extend(sorted(f"section_patches.{key}" for key in patches if key not in targets))
    field_by_name = {field.name: field for field in contract.fields}
    merged = deepcopy(baseline)
    for name in targets:
        if name not in patches:
            unresolved.append(name)
            issues.append({"path": name, "code": "MODEL_FIELD_REPAIR_TARGET_MISSING"})
            continue
        if name in ambiguous_targets:
            unresolved.append(name)
            continue
        field = field_by_name.get(name)
        child_issues = repair.get("_output_normalization_issues", ())
        path = f"$.section_patches.{name}"
        partial_target = name in incomplete_array_targets or isinstance(child_issues, (list, tuple)) and any(
            str(item.get("path", "")).split("[", 1)[0] == path
            or str(item.get("path", "")).startswith(path + ".")
            for item in child_issues if isinstance(item, dict))
        value = patches[name]
        forecast_repair = is_forecast_target(contract, name)
        if (forecast_repair and isinstance(repair.get("section_patches"), dict)
                and isinstance(value, dict) and allowed_sources is not None
                and (partial_target or "scenario_list" in value or "scenario_items" in value)):
            from .scenario_output import scenario_case_projection, optional_scenario_tail
            if not partial_target or (cutoff_response(repair) and optional_scenario_tail(child_issues)):
                value = scenario_case_projection(value)
                partial_target = value is None
        if (field is None or not field.accepts(value) or forecast_repair and not _has_three_cases(value)
                or contract.cutoff_continuation and (partial_target or not _substantive_field(value))):
            unresolved.append(name)
            issues.append({"path": name, "code": "MODEL_FIELD_REPAIR_TARGET_INVALID"})
            continue
        if allowed_sources is not None:
            from .reference_aliases import iter_citations
            cited = {key for _path, key in iter_citations(patches[name])}
            if not cited or not cited <= allowed_sources:
                unresolved.append(name)
                issues.append({"path": name, "code": "MODEL_FIELD_REPAIR_SOURCE_UNBOUND"})
                continue
        if (contract.version == "official-source-question-v1" and name == "growth_opportunities"
                and not has_growth_items(patches[name])):
            unresolved.append(name)
            issues.append({"path": name, "code": "MODEL_FIELD_REPAIR_TARGET_INVALID"})
            continue
        contract.set_field(merged, name, deepcopy(value))
        if forecast_repair and isinstance(merged.get("_output_normalization_issues"), list):
            from .scenario_output import touches_forecast_section
            merged["_output_normalization_issues"] = [item for item in merged["_output_normalization_issues"]
                                                      if not touches_forecast_section(item)]
        accepted.append(name)
    if contract.cutoff_continuation and accepted:
        remaining = _missing_fields(merged, contract) if contract.continue_missing else contract.invalid_fields(merged)
        merged["structured_output_valid"] = True
        merged.pop("_response_error", None)
        if original.get("structured_output_valid") is False:
            merged.pop("narrative", None)
        merged["_cutoff_repair"] = {"accepted": list(accepted), "remaining": list(remaining)}
        if remaining or not contract.continue_missing:
            merged["_output_incomplete"] = {"code": "MODEL_OUTPUT_BUDGET_EXHAUSTED" if cutoff_response(original)
                else "MODEL_REQUIRED_QUESTIONS_OPEN", "state": "pending", "remaining_fields": list(remaining)}
        else:
            merged.pop("_output_incomplete", None)
    return TargetRepairResult(
        merged, tuple(accepted), tuple(unresolved), tuple(ignored), tuple(issues), bool(accepted)
    )


def repairable_fields(candidate: Any, contract: ModelOutputContract | None) -> tuple[str, ...]:
    if contract is not None and contract.cutoff_continuation:
        if (not isinstance(candidate, dict) or response_refused(candidate)
                or (not contract.continue_missing and candidate.get("_cutoff_repair"))
                or candidate.get("_response_error") not in (None, "", "empty_content", "invalid_json")
                or candidate.get("material_requests")):
            return ()
        normal_short = (contract.continue_missing and candidate.get("structured_output_valid") is True
                        and not candidate.get("_response_error") and not candidate.get("analysis_refs"))
        return _missing_fields(candidate, contract)[:1] if cutoff_response(candidate) or normal_short else ()
    if (contract is None or not isinstance(candidate, dict) or response_refused(candidate)
            or candidate.get("structured_output_valid") is not True
            or candidate.get("_response_error") not in (None, "")):
        return ()
    if isinstance(candidate.get("analysis_refs"), list):
        # Named findings are resolved by the host before the business gate.
        # Missing raw section keys here do not justify a paid regeneration.
        # Invalid IDs remain pending at that gate, never verified by this flag.
        return ()
    if isinstance(candidate.get("material_requests"), list) and candidate["material_requests"]:
        # The host first supplies the concrete missing sources, then validates
        # the completed candidate. Missing raw fields cannot justify asking
        # the same model to invent them without the requested material.
        return ()
    meta = candidate.get("_response_meta")
    if isinstance(meta, dict):
        reason = meta.get("finish_reason")
        if isinstance(reason, str) and reason.strip().casefold() in {"length", "max_tokens", "max_output_tokens"}:
            return ()
    return contract.invalid_fields(candidate)


def _missing_fields(candidate: dict[str, Any], contract: ModelOutputContract) -> tuple[str, ...]:
    missing = []
    for field in contract.fields:
        value = contract.field_value(candidate, field.name)
        if contract.version == "official-source-question-v1" and field.name == "growth_opportunities":
            owner = dict(contract.field_owners).get(field.name)
            assignments = candidate.get("assigned_role_outputs")
            duty = assignments.get(owner, {}) if owner and isinstance(assignments, dict) else candidate
            if not (has_growth_items(value) or has_growth_items(duty)):
                missing.append(field.name)
        elif (not field.accepts(value) or not _substantive_field(value)
              or is_forecast_target(contract, field.name) and not _has_three_cases(value)):
            missing.append(field.name)
    return tuple(missing)


def cutoff_response(candidate: dict[str, Any]) -> bool:
    meta = candidate.get("_response_meta")
    return isinstance(meta, dict) and str(meta.get("finish_reason") or "").strip().casefold() in {
        "length", "max_tokens", "max_output_tokens"}


def _substantive_field(value: Any) -> bool:
    return any(_substantive_field(item) for item in value.values()) if isinstance(value, dict) else (
        any(_substantive_field(item) for item in value) if isinstance(value, list) else isinstance(value, str) and bool(value.strip()))


def growth_output_example():
    return {"summary": "<brief source-bound overview>", "opportunities": [{
        "title": "<opportunity name>", "category": "<category if supported>",
        "mechanism": "<specific source-supported growth mechanism>", "evidence_grade": "U",
        "maturity_stage": "<stage if supported, otherwise empty>", "time_horizon_years": None,
        "probability_range": [], "supporting_evidence_ids": ["<source ID>"],
        "contradicting_evidence_ids": [], "leading_indicators": [], "invalidation_conditions": [],
    }]}


def field_repair_prompt(user_prompt: str, contract: ModelOutputContract,
                        fields: tuple[str, ...]) -> str:
    rules = [asdict(field) for field in contract.fields if field.name in fields]
    from .repair_context import repair_context
    materials = repair_context(user_prompt, fields, contract_version=contract.version)
    scenario_continuation = materials.pop("_repair_route", None) == "compact-counter-analysis-scenario-v2"
    if contract.version == "official-source-question-v1" or scenario_continuation:
        from .base_questions import CLAIM_CONFIDENCE
        groups = materials.get("research_context", {}).get("evidence_partitions", {})
        try:
            from .source_compiler import expand_record_tables
            groups = expand_record_tables(groups)
        except Exception:
            # The material picker below is only illustrative; the original
            # packet and its source bindings remain the acceptance authority.
            pass
        fact_rows = materials.get("research_context", {}).get("accepted_facts", [])
        try:
            from .source_compiler import expand_record_tables
            fact_rows = expand_record_tables(fact_rows)
        except Exception:
            pass
        def source_row(names, *, exclude=()):
            excluded = set(exclude)
            return next((row for name in names for row in groups.get(name, ())
                         if isinstance(row, dict) and isinstance(row.get("evidence_id"), str)
                         and row["evidence_id"] not in excluded
                         and (row.get("excerpt") or row.get("raw_text"))), None)

        disclosure_id = next((row["evidence_id"] for rows in groups.values() if isinstance(rows, list)
                              for row in rows if isinstance(row, dict) and isinstance(row.get("evidence_id"), str)
                              and (row.get("excerpt") or row.get("raw_text"))), "<the source ID for that quote or observation>")
        scenario_support = source_row(("business_disclosures", "mda_disclosures", "quantitative_facts",
                                       "risk_disclosures", "audit_disclosures"))
        scenario_counter = source_row(("risk_disclosures", "audit_disclosures", "mda_disclosures",
                                       "business_disclosures"), exclude=((scenario_support or {}).get("evidence_id"),))
        scenario_fact = next((row for row in fact_rows if isinstance(row, dict)
                              and isinstance(row.get("evidence_id"), str) and row.get("concept")
                              and row.get("value") is not None and row.get("unit") and row.get("end_date")), None)
        target_shapes = {}
        for field in contract.fields:
            if field.name not in fields:
                continue
            value = {
                "claims": [{
                    "claim_id": "<unique claim ID>",
                    "section_id": field.name,
                    "kind": "quote",
                    "text": "<one exact source sentence or precise financial observation>",
                    "evidence_ids": [disclosure_id],
                }],
                "summary": "<one concise judgment with its limitation>",
                "evidence_ids": ["<an exact source ID from this packet>"],
            }
            if field.name == "growth_opportunities":
                value = {**growth_output_example(), "claims": value["claims"]}
            elif field.name == "scenarios":
                support_id = (scenario_support or {}).get("evidence_id") or (scenario_fact or {}).get("evidence_id") or disclosure_id
                counter_id = (scenario_counter or {}).get("evidence_id")
                support_kind = "quote" if scenario_support else "fact" if scenario_fact else "quote"
                support_text = ("<one exact complete sentence from a business or management disclosure>"
                                if scenario_support else "<describe only this observation, in its printed unit>"
                                if scenario_fact else "<one exact source sentence or precise financial observation>")
                support_claim = {"claim_id": "scenario-source", "section_id": "scenarios",
                    "kind": support_kind, "text": support_text, "evidence_ids": [support_id]}
                if not scenario_support and scenario_fact:
                    support_claim.update({key: scenario_fact[key] for key in ("concept", "value", "unit", "end_date")})
                scenario_claims = [support_claim]
                if scenario_counter:
                    scenario_claims.append({"claim_id": "scenario-counter-source", "section_id": "scenarios",
                        "kind": "quote", "text": "<one exact complete sentence of relevant counterevidence>",
                        "evidence_ids": [counter_id]})
                scenario_claims.append({"claim_id": "scenario-inference", "section_id": "scenarios",
                    "kind": "inference", "text": "<one brief conditional judgment tied to these sources>",
                    "evidence_ids": [support_id, *([counter_id] if counter_id else [])]})
                case_evidence = [support_id, *([counter_id] if counter_id else [])]
                bear_evidence = [counter_id] if counter_id else [support_id]
                value = {
                    "claims": scenario_claims,
                    "bear": {"summary": "<one conditional downside driver and its next-period signal>", "evidence_ids": bear_evidence},
                    "base": {"summary": "<one distinct conditional central driver and its next-period signal>", "evidence_ids": case_evidence},
                    "bull": {"summary": "<one distinct conditional upside driver and its next-period signal>", "evidence_ids": case_evidence},
                }
            for claim in value["claims"]:
                claim["confidence"] = None
            target_shapes[field.name] = value
        constraints = [
            "section_patches must be an object keyed by the exact requested field names; do not return an array of named patches.",
            *[f"{field.name} must use one of these JSON value types: {', '.join(field.types)}."
              for field in contract.fields if field.name in fields],
            "Put a verifiable exact source quotation or precise financial observation in each target field's claims array.",
            "Every claim must use the target section_id and only source IDs supplied in this packet; do not invent claims or IDs.",
            "Use the evidence_id from the specific row that supports your text. Document labels such as D1 identify a file "
            "and cannot identify a source passage. Start with the claims array and keep each target to the shown keys.",
        ]
        if "growth_opportunities" in fields:
            constraints.append("For growth_opportunities, return the opportunities array schema shown; do not invent probability "
                "or time horizon. Use evidence_grade U, probability_range [], and time_horizon_years null when those values are unavailable.")
        if fields == ("scenarios",):
            constraints = [
                "Return the shown section_patches object; do not return an array. Put claims first. Quote a complete original sentence, or give "
                "the exact concept, value, unit and end_date of an accepted fact. Cite its own evidence_id. Cite relevant "
                "opposing evidence separately when available.",
                "Give three distinct conditional company-specific drivers and next-period signals. Keep comparison periods, "
                "scope and units paired and cite both rows. State missing inputs as packet gaps; omit redundant unknowns, "
                "shared summaries and unsupported figures, horizons or probabilities.",
            ]
        constraints.append(CLAIM_CONFIDENCE)
        return json.dumps({**materials,
            "output_shape": {"section_patches": target_shapes},
            "field_constraints": constraints},
            ensure_ascii=False, separators=(",", ":"))
    targeted = json.dumps(materials, ensure_ascii=False, separators=(",", ":"))
    return targeted + (
        "\n\n[OpenThesis model-field-repair-v1]\n"
        "The previous response omitted or mistyped only the following top-level fields. "
        "For this repair response return ONLY {\"section_patches\": {...}}, with exactly "
        "these field names and their specified JSON types: "
        + json.dumps(rules, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + ". All original task, source evidence, language and safety requirements still apply. "
        "Do not regenerate other sections, invent unavailable information, add evidence IDs, "
        "or shorten the supplied original materials. A missing fact remains unknown. "
        "This is output-shape correction, not authorization to bypass provider refusal."
    )


def merge_field_repair(original: dict[str, Any], repair: Any,
                       contract: ModelOutputContract, fields: tuple[str, ...]) -> dict[str, Any] | None:
    """Compatibility wrapper: return a candidate only when any target progressed."""
    result = merge_field_targets(original, repair, contract, fields)
    return result.candidate if result.progress else None


def response_refused(candidate: Any) -> bool:
    if not isinstance(candidate, dict):
        return False
    meta = candidate.get("_response_meta")
    if not isinstance(meta, dict):
        return False
    reason = meta.get("finish_reason")
    return (isinstance(reason, str) and reason.casefold() in _REFUSAL_REASONS
            or bool(meta.get("refusal")))


def repairable_output(candidate: Any) -> bool:
    error = candidate.get("_response_error") if isinstance(candidate, dict) else None
    return (isinstance(candidate, dict) and candidate.get("structured_output_valid") is False
            and isinstance(error, str) and error in _REPAIRABLE_ERRORS
            and not response_refused(candidate))


def repaired_output_valid(candidate: Any) -> bool:
    meta = candidate.get("_response_meta", {}) if isinstance(candidate, dict) else {}
    if not isinstance(meta, dict):
        meta = {}
    return (isinstance(candidate, dict) and candidate.get("structured_output_valid") is True
            and candidate.get("_response_error") in (None, "")
            and str(meta.get("finish_reason") or "").casefold() not in {"length", "max_tokens", "max_output_tokens"}
            and not response_refused(candidate))


def output_repair_prompt(user_prompt: str) -> str:
    """Keep the original request intact; do not resend untrusted output as data."""
    return user_prompt + (
        "\n\n[OpenThesis model-output-repair-v1]\n"
        "The previous response could not be used as a complete JSON object. "
        "Return one complete JSON object following ALL original task, schema, "
        "language and evidence requirements above. Do not omit requested fields, "
        "source evidence, material risks or analysis to make the output shorter. "
        "Do not invent missing data, references or facts. Use valid JSON syntax, "
        "unique object keys and finite JSON numbers, without markdown fences or "
        "commentary outside the object. This instruction only corrects the output "
        "protocol; it does not override provider safety or refusal rules."
    )
