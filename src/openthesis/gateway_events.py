"""Versioned CLI framing, independent of any provider's network protocol.

Raw answer deltas stay in this bounded transport buffer, never in progress/UI
events. Reasoning text is not part of this protocol. A terminal is required to
promote a response; partial JSON is not repaired or treated as a candidate.
"""
from __future__ import annotations

import json
import queue
import re
import subprocess
import threading
import time
from typing import Callable

PROTOCOL = "model-events-v1"
MAX_BODY_BYTES = 16 * 1024 * 1024
MAX_FRAME_BYTES = 7 * MAX_BODY_BYTES
MAX_WIRE_BYTES = 8 * MAX_BODY_BYTES
_STATES = frozenset({"connecting", "waiting_response", "connected", "content", "reasoning", "heartbeat"})


class GatewayFrameError(ValueError):
    def __init__(self, code: str, partial_content: str = ""):
        super().__init__(code)
        self.partial_content = partial_content
        self.response_headers: dict = {}


class GatewayDeadline:
    def __init__(self, seconds: float, *, idle: bool, total_deadline: float | None, clock=time.monotonic):
        self.clock = clock
        self.seconds = seconds
        self.idle = idle
        self.total_deadline = total_deadline
        self.expires_at = clock() + seconds
        self.phase = "first_response"
        self.connected = False

    def observe(self, event: dict) -> None:
        if not self.idle:
            return
        state = event["state"]
        if (state == "connected" and not self.connected) or (
            state in {"content", "reasoning"} and event.get("bytes", 0) > 0
        ):
            self.connected = True
            self.phase = "stream_idle"
            self.expires_at = self.clock() + self.seconds

    def remaining(self) -> float:
        now = self.clock()
        if self.total_deadline is not None and now >= self.total_deadline:
            raise GatewayFrameError("MODEL_TOTAL_DEADLINE")
        phase_remaining = self.expires_at - now
        if phase_remaining <= 0:
            code = ("MODEL_STREAM_IDLE_TIMEOUT" if self.phase == "stream_idle"
                    else "MODEL_FIRST_RESPONSE_TIMEOUT") if self.idle else "MODEL_TIMEOUT"
            raise GatewayFrameError(code)
        return min(phase_remaining, self.total_deadline - now) if self.total_deadline is not None else phase_remaining


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")
        result[key] = value
    return result


class GatewayEventReader:
    def __init__(self, context: dict, activity: Callable[[dict], None] | None = None):
        self.context = dict(context)
        self.activity = activity
        self.buffer = bytearray()
        self.total = 0
        self.seq = 0
        self.terminal: dict | None = None
        self._pieces: list[str] = []
        self._body_bytes = 0
        self._legacy: dict | None = None
        self.response_headers: dict = {}

    @property
    def partial_content(self) -> str:
        return "".join(self._pieces)

    def push(self, chunk: bytes) -> None:
        self.total += len(chunk)
        if self.total > MAX_WIRE_BYTES:
            raise GatewayFrameError("MODEL_GATEWAY_EVENT_LIMIT")
        self.buffer.extend(chunk)
        while True:
            newline = self.buffer.find(b"\n")
            if newline < 0:
                if len(self.buffer) > MAX_FRAME_BYTES:
                    raise GatewayFrameError("MODEL_GATEWAY_EVENT_LIMIT")
                return
            line = bytes(self.buffer[:newline])
            del self.buffer[:newline + 1]
            self._line(line)

    def _line(self, line: bytes) -> None:
        if not line.strip():
            return
        if len(line) > MAX_FRAME_BYTES or self.terminal is not None or self._legacy is not None:
            raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")
        try:
            value = json.loads(line.decode("utf-8"), object_pairs_hook=_object,
                               parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID") from exc
        if not isinstance(value, dict):
            raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")
        if "protocol" not in value:
            if self.seq or not isinstance(value.get("ok"), bool):
                raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")
            self._legacy = value
            return
        seq = value.get("seq")
        if (value.get("protocol") != PROTOCOL or value.get("context") != self.context
                or type(seq) is not int or seq != self.seq + 1):
            raise GatewayFrameError("MODEL_GATEWAY_EVENT_IDENTITY")
        self.seq = seq
        kind, data = value.get("kind"), value.get("data")
        if not isinstance(data, dict):
            raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")
        if kind == "activity":
            state, count = data.get("state"), data.get("bytes", 0)
            if state not in _STATES or type(count) is not int or not 0 <= count <= MAX_BODY_BYTES:
                raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")
            if self.activity:
                try:
                    self.activity({"state": state, "bytes": count, "seq": seq})
                except Exception:
                    # UI bookkeeping cannot interrupt an already paid wire.
                    pass
        elif kind == "response_headers":
            status, request_id = data.get("http_status"), data.get("provider_request_id")
            if (self.response_headers or type(status) is not int or not 100 <= status <= 599
                    or request_id is not None and (not isinstance(request_id, str)
                    or re.fullmatch(r"[A-Za-z0-9_.:-]{1,256}", request_id) is None)):
                raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")
            self.response_headers = {"http_status": status, "provider_request_id": request_id}
            if self.activity:
                try:
                    self.activity({"state": "connected", "seq": seq, **self.response_headers})
                except Exception:
                    pass
        elif kind == "content":
            text = data.get("text")
            if not isinstance(text, str):
                raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")
            self._append(text)
        elif kind == "terminal":
            if not isinstance(data.get("response"), dict):
                raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")
            partial = data.get("partial_content")
            if partial is not None:
                if not isinstance(partial, str):
                    raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")
                # Terminal carries the authoritative partial after a decoder
                # error. It replaces, not duplicates, earlier content deltas.
                self._pieces, self._body_bytes = [], 0
                self._append(partial)
            self.terminal = data["response"]
        else:
            raise GatewayFrameError("MODEL_GATEWAY_EVENT_INVALID")

    def _append(self, text: str) -> None:
        self._body_bytes += len(text.encode("utf-8"))
        if self._body_bytes > MAX_BODY_BYTES:
            raise GatewayFrameError("MODEL_GATEWAY_EVENT_LIMIT")
        self._pieces.append(text)

    def finish(self) -> dict:
        if self.buffer.strip():
            self._line(bytes(self.buffer))
            self.buffer.clear()
        response = self.terminal if self.terminal is not None else self._legacy
        if response is None:
            raise GatewayFrameError("MODEL_STREAM_INTERRUPTED")
        return response


def receive_gateway_process(args: list[str], encoded: bytes, timeout: float, creationflags: int,
                            context: dict, activity=None, cancel_check=None, *,
                            track_idle=False, total_deadline=None):
    """Incremental bounded read with independently supervised stdin and stdout.

    Neither a pipe write nor a blocked read can hide cancellation.
    Substantive events extend only the idle window.
    """
    deadline = GatewayDeadline(timeout, idle=track_idle, total_deadline=total_deadline)

    def observe(event):
        deadline.observe(event)
        if activity:
            activity(event)

    reader = GatewayEventReader(context, observe)
    process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, creationflags=creationflags)
    chunks: queue.Queue = queue.Queue(maxsize=16)
    stopped = threading.Event()

    def put(value):
        while not stopped.is_set():
            try:
                chunks.put(value, timeout=0.1)
                return
            except queue.Full:
                pass

    def write_input():
        try:
            process.stdin.write(encoded)
            process.stdin.close()
        except (OSError, ValueError):
            put(GatewayFrameError("MODEL_GATEWAY_PROTOCOL_ERROR"))

    def read_output():
        try:
            while not stopped.is_set():
                chunk = process.stdout.read1(8192)
                if not chunk:
                    break
                put(chunk)
        except (OSError, ValueError):
            put(GatewayFrameError("MODEL_STREAM_INTERRUPTED"))
        finally:
            put(None)

    writers = threading.Thread(target=write_input, daemon=True, name="gateway-input")
    workers = threading.Thread(target=read_output, daemon=True, name="gateway-events")
    writers.start()
    workers.start()
    try:
        eof = False
        terminal_wait = None
        while not eof or process.poll() is None:
            if reader.terminal is not None:
                # A framed terminal is already received. Give the child a
                # bounded drain window so cancellation cannot discard it.
                terminal_wait = terminal_wait or time.monotonic() + 2
                remaining = terminal_wait - time.monotonic()
                if remaining <= 0:
                    break
            else:
                if cancel_check and cancel_check():
                    raise GatewayFrameError("MODEL_CANCELLED")
                remaining = deadline.remaining()
            try:
                item = chunks.get(timeout=min(0.1, remaining))
            except queue.Empty:
                continue
            if isinstance(item, Exception):
                raise item
            if item is None:
                eof = True
            else:
                reader.push(item)
        response = reader.finish()
        completed = subprocess.CompletedProcess(args, int(process.returncode or 0),
            json.dumps(response, ensure_ascii=False).encode("utf-8"), b"")
        completed.partial_content = reader.partial_content
        completed.response_headers = reader.response_headers
        return completed
    except GatewayFrameError as exc:
        exc.partial_content = reader.partial_content
        exc.response_headers = reader.response_headers
        raise
    finally:
        stopped.set()
        if process.poll() is None:
            process.kill()
        process.wait()
        workers.join(timeout=1)
        writers.join(timeout=1)
        if not workers.is_alive():
            process.stdout.close()
