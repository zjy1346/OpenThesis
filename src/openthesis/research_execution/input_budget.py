"""Local input accounting shared by planning, dispatch and diagnostics.

An estimate is never a provider guarantee. Calibrations use received usage only,
are route-bound, and survive scoped provider copies. No text or credentials are
retained. Optional tokenizers must already be available locally.
"""
from __future__ import annotations

import math
import threading
from typing import Any, Callable

_FINANCIAL_READER_ROLES = frozenset({"financial-analyst", "accounting-risk-analyst"})
_UNKNOWN_ROUTE_REVIEW_BYTES = 768 * 1024


def role_reflow_limit(role, measurement, capacity):
    """A local regrouping threshold, independent of supplier hard capacity."""
    if role not in _FINANCIAL_READER_ROLES:
        return None
    if measurement["decision"] == "estimated_pressure":
        return capacity.max_input_bytes
    if not capacity.context_is_declared and measurement["checked_bytes"] > _UNKNOWN_ROUTE_REVIEW_BYTES:
        return min(capacity.explicit_max_input_bytes or _UNKNOWN_ROUTE_REVIEW_BYTES,
                   _UNKNOWN_ROUTE_REVIEW_BYTES)
    return None


class InputBudgetState:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._route: tuple[str, str, str] | None = None
        self._ratios: list[float] = []
        self._counter: Callable[[str, str], int] | None = None
        self._tokenizer = "unavailable"

    @property
    def bytes_per_token(self) -> float:
        with self._lock:
            # Conservative *planning* fallback, not a claimed universal bound.
            return .9 * min(self._ratios) if self._ratios else 1.0

    def observe(self, *, input_bytes: int, input_tokens: int, provider_id: str,
                model_id: str, endpoint_host: str) -> None:
        if (type(input_bytes) is not int or type(input_tokens) is not int
                or input_bytes < 4096 or input_tokens < 512
                or input_bytes > 16 * 1024 * 1024 or input_tokens > 2_147_483_647
                or not all(isinstance(value, str) and value.strip()
                           for value in (provider_id, model_id, endpoint_host))):
            return
        route = (provider_id, model_id, endpoint_host)
        with self._lock:
            if self._route != route:
                self._route, self._ratios = route, []
                self._counter, self._tokenizer = locally_available_counter(provider_id, model_id)
            ratio = input_bytes / input_tokens
            if ratio not in self._ratios:
                self._ratios = [*self._ratios[-15:], ratio]

    def measure(self, system: str, user: str) -> dict[str, Any]:
        size = len(system.encode("utf-8")) + len(user.encode("utf-8"))
        with self._lock:
            counter, tokenizer, ratio = self._counter, self._tokenizer, self.bytes_per_token
            span = (min(self._ratios), max(self._ratios)) if self._ratios else None
        if counter is not None:
            try:
                count = counter(system, user)
                if type(count) is int and count >= 0:
                    # Local text tokens are counted, but the remote message
                    # envelope is estimated (+16), not a known token count.
                    return {"tokens": count, "method": "matched_tokenizer_with_estimated_envelope",
                            "tokenizer": tokenizer, "input_bytes": size, "exact": False}
            except Exception:
                pass
        return {"tokens": math.ceil(size / ratio) + 256, "method":
                "observed_usage_calibrated_estimate" if span else "utf8_bytes_estimate",
                "estimated_token_range": [math.ceil(size / (1.1 * span[1])),
                                          math.ceil(size / (.9 * span[0])) + 256] if span else None,
                "tokenizer": "unavailable", "input_bytes": size, "exact": False}


def locally_available_counter(provider_id: str, model_id: str):
    """Reuse a matching, already loaded OpenAI tokenizer without any I/O.

    Unknown models/routes remain estimates. Never download tokenizer assets as
    a side effect of research, or apply an OpenAI tokenizer to another vendor.
    Chat envelope overhead is explicitly included; server-added content is not
    observable, so this remains a local tokenizer measurement, not a billing receipt.
    """
    if provider_id != "openai":
        return None, "unavailable"
    try:
        import tiktoken
        name = tiktoken.model.encoding_name_for_model(model_id)
        # get_encoding may download or replace a corrupt cache file. The
        # research loop must do neither; the host can load its tokenizer ahead
        # of time. An installed-but-unloaded tokenizer remains unavailable.
        encoding = tiktoken.registry.ENCODINGS.get(name)
        if encoding is None:
            return None, "unavailable"
        return (lambda system, user: len(encoding.encode(system, disallowed_special=()))
                + len(encoding.encode(user, disallowed_special=())) + 16), f"tiktoken:{name}"
    except (ImportError, KeyError, AttributeError, ValueError, OSError):
        return None, "unavailable"


def input_measurement(provider: Any, system: str, user: str) -> dict[str, Any]:
    measure = getattr(provider, "input_token_measurement", None)
    if callable(measure):
        return measure(system, user)
    count = getattr(provider, "count_input_tokens", None)
    tokenizer = getattr(provider, "tokenizer_name", "unavailable")
    if callable(count) and tokenizer != "unavailable":
        try:
            tokens = count(system, user)
            if type(tokens) is int and tokens >= 0:
                return {"tokens": tokens, "method": "provider_tokenizer", "tokenizer": tokenizer,
                        "exact": True, "input_bytes": len(system.encode()) + len(user.encode())}
        except Exception:
            pass
    return InputBudgetState().measure(system, user)


def assess_request_input(provider, capacity, system, user, *, json_mode=True,
                         explicit_byte_limit=None, output_reserve=None):
    """One assessment for the actual compiled text at planning and dispatch.

    Declared token capacity is independent of byte ceilings. Only an exact
    matching counter or a physical limit can prohibit a local dispatch.
    """
    measured = input_measurement(provider, system, user)
    reserve = capacity.reserved_output_tokens if output_reserve is None else output_reserve
    available = max(0, capacity.max_input_tokens - reserve)
    measure_body = getattr(provider, "measure_text_request_body", None)
    body_bytes = measure_body(system, user, json_mode=json_mode) if callable(measure_body) else None
    limits = [limit for limit in (explicit_byte_limit, capacity.explicit_max_input_bytes) if limit is not None]
    limit = min(limits, default=None)
    size = measured["input_bytes"] if body_bytes is None else body_bytes
    physical_overflow = limit is not None and size > limit
    token_overflow = capacity.context_is_declared and measured["tokens"] > available
    return {**measured, "request_body_bytes": body_bytes, "checked_bytes": size,
            "request_body_limit_bytes": limit, "context_window_tokens":
                capacity.max_input_tokens if capacity.context_is_declared else None,
            "available_input_tokens": available if capacity.context_is_declared else None,
            "output_reserve_tokens": reserve,
            "decision": ("physical_overflow" if physical_overflow else
                         "token_overflow" if token_overflow and measured["exact"] else
                         "estimated_pressure" if token_overflow else "fits")}
