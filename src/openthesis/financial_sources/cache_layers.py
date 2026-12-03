"""Source observations and mapped candidates have different dependencies.

Physical extraction belongs to PositionedPageStore. This module owns literal
row observations and source-bound candidate caches; none of them grant trust.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import tempfile


def _bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _digest(value):
    return hashlib.sha256(_bytes(value)).hexdigest()


def _write(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".cache-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(_bytes(value))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@dataclass(frozen=True, slots=True)
class MappingDependencies:
    parser: str
    disclosure: str
    statement_mapping: str
    financial_mapping: str
    roe_mapping: str
    compatibility: str
    normalization: str

    def to_dict(self):
        return {"schema": "financial-candidate-dependencies-342-v1", **asdict(self)}


class ParseCacheRepository:
    """Exact source index, not a library scan or a cross-issuer fact cache."""
    def __init__(self, directory):
        self.directory = Path(directory) if directory is not None else None

    def has_entry(self, key, source_identity):
        return (self.directory is not None and ((self.directory / (key + ".json")).exists()
                or bool(source_identity and (self.directory / "source-index" / (source_identity + ".json")).exists())))

    def load(self, key, source_identity=""):
        if self.directory is None:
            return None
        paths = [self.directory / (key + ".json")]
        if source_identity:
            try:
                pointer = json.loads((self.directory / "source-index" / (source_identity + ".json")).read_text("utf-8"))
                prior = pointer["key"]
                if pointer.get("source_identity") == source_identity and len(prior) == 64 and all(c in "0123456789abcdef" for c in prior):
                    paths.append(self.directory / (prior + ".json"))
            except (OSError, ValueError, KeyError, TypeError):
                pass
        for path in paths:
            try:
                payload = json.loads(path.read_text("utf-8"))
                checksum = payload.pop("cache_content_sha256", None)
                if checksum is not None and checksum != _digest(payload):
                    continue
                if "cache_source_identity" in payload and payload["cache_source_identity"] != source_identity:
                    continue
                return payload
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        return None

    def save(self, key, payload, source_identity=""):
        if self.directory is None:
            return
        value = {**payload, "cache_source_identity": source_identity}
        _write(self.directory / (key + ".json"), {**value, "cache_content_sha256": _digest(value)})
        if source_identity:
            _write(self.directory / "source-index" / (source_identity + ".json"),
                {"source_identity": source_identity, "key": key})


class PageObservationStore:
    """Literal cells, dates and unit lines independent of concept/admission rules."""
    VERSION = "positioned-row-observations-342-v1"

    def __init__(self, directory):
        self.directory = Path(directory) / "page-observations" if directory is not None else None

    def _identity(self, source_hash, page, words):
        return {"source_hash": source_hash, "page": page, "word_digest": _digest(words), "layout_version": self.VERSION}

    def load(self, source_hash, page, words):
        if self.directory is None or not source_hash:
            return None
        identity = self._identity(source_hash, page, words)
        try:
            raw = json.loads((self.directory / (_digest(identity) + ".json")).read_text("utf-8"))
            payload = raw["payload"]
            if raw["sha256"] != _digest(payload) or payload["identity"] != identity:
                return None
            return payload["rows"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def save(self, source_hash, page, words, rows):
        if self.directory is None or not source_hash:
            return
        identity = self._identity(source_hash, page, words)
        payload = {"identity": identity, "rows": rows, "scan_complete": True,
            "empty": not bool(rows), "admission_state": "uninterpreted_observations"}
        _write(self.directory / (_digest(identity) + ".json"), {"payload": payload, "sha256": _digest(payload)})


def source_identity(value):
    return _digest(value)
