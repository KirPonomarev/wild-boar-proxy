"""Bounded HTTP helpers for route-level provider validation."""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from threading import Event, Thread
from typing import Any

from wild_boar_proxy.runtime import RuntimeErrorInfo

from . import errors

DEFAULT_PROVIDER_TIMEOUT_SECONDS = 5.0
DEFAULT_PROVIDER_MAX_RESPONSE_BODY_BYTES = 16 * 1024 * 1024
RESPONSE_READ_CHUNK_BYTES = 65536
UNKNOWN_LENGTH_READ_CHUNK_BYTES = 1


@dataclass(frozen=True)
class HttpJsonResponse:
    status_code: int
    payload: Any
    latency_ms: int | None


class _RejectAuthenticatedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _public_connection(address, timeout, source_address=None):
    """Keep the original TLS host and dial only the numeric address checked here."""
    host, port = address
    records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    if source_address or port != 443 or not records:
        raise ValueError("Invalid service destination")
    for family, _, _, _, target in records:
        ip = ipaddress.ip_address(target[0])
        if (family not in (socket.AF_INET, socket.AF_INET6) or target[1] != port
                or not ip.is_global or ip.is_multicast or ip.is_reserved):
            raise ValueError("Service destination must be public")
    deadline = time.monotonic() + timeout
    for family, kind, proto, _, target in records:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(remaining)
            sock.connect(target)
            return sock
        except OSError:
            sock.close()
    raise OSError("Service connection unavailable")


class _TurnHTTPSHandler(urllib.request.HTTPSHandler):
    """Interrupt this turn's TLS socket only. Never replay a possibly sent POST."""

    def __init__(self, cancel: Event, deadline: float, *, public_only=False):
        super().__init__()
        self.public_only = public_only
        self.cancel = cancel
        self.deadline = deadline
        self.done = Event()
        self.watcher: Thread | None = None

    def remaining(self) -> float:
        if self.cancel.is_set():
            raise InterruptedError("Turn stopped")
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("Provider turn timed out")
        return left

    def _watch(self, sock: socket.socket):
        while not self.done.is_set():
            try:
                self.done.wait(min(self.remaining(), 0.1))
            except (InterruptedError, TimeoutError):
                # Break a blocked wait for response headers as well as a body
                # read. The worker that owns the connection still closes it.
                try:
                    socket.socket.shutdown(sock, socket.SHUT_RDWR)
                except OSError:
                    pass
                return

    def https_open(self, req):
        turn = self

        class TurnConnection(http.client.HTTPSConnection):
            def connect(self):
                self.timeout = min(turn.remaining(), 12.0)
                if turn.public_only:
                    self._create_connection = _public_connection
                super().connect()
                try:
                    self.sock.settimeout(turn.remaining())
                    turn.watcher = Thread(target=turn._watch, args=(self.sock,), daemon=True)
                    turn.watcher.start()
                    turn.remaining()
                except Exception:
                    self.close()
                    raise

        return self.do_open(TurnConnection, req, context=self._context)

    def finish(self):
        self.done.set()
        if self.watcher and self.watcher.is_alive():
            self.watcher.join()


def _open_request(request: urllib.request.Request, *, timeout_seconds: float,
                  turn: _TurnHTTPSHandler | None = None):
    parsed = urllib.parse.urlparse(request.full_url)
    if turn is not None:
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or (request.get_method() != "POST" and not (turn.public_only and request.get_method() == "GET"))
                or not request.has_header("Authorization")):
            raise ValueError("Invalid native provider endpoint")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _RejectAuthenticatedRedirect(), turn)
        return opener.open(request, timeout=turn.remaining())
    if request.has_header("Authorization"):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _RejectAuthenticatedRedirect())
        return opener.open(request, timeout=timeout_seconds)
    if parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(request, timeout=timeout_seconds)
    return urllib.request.urlopen(request, timeout=timeout_seconds)


def _set_response_socket_timeout(response: Any, timeout_seconds: float) -> None:
    candidates = [
        response,
        getattr(response, "_sock", None),
        getattr(response, "_fp", None),
        getattr(getattr(response, "_fp", None), "fp", None),
        getattr(getattr(getattr(response, "_fp", None), "fp", None), "raw", None),
        getattr(
            getattr(getattr(getattr(response, "_fp", None), "fp", None), "raw", None),
            "_sock",
            None,
        ),
        getattr(response, "fp", None),
        getattr(getattr(response, "fp", None), "raw", None),
        getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None),
    ]
    for candidate in candidates:
        setter = getattr(candidate, "settimeout", None)
        if callable(setter):
            try:
                setter(max(timeout_seconds, 0.001))
            except OSError:
                return
            return


def _response_content_length(response: Any) -> int | None:
    headers = getattr(response, "headers", None)
    if headers is None:
        info = getattr(response, "info", None)
        if callable(info):
            headers = info()
    value = None
    getter = getattr(headers, "get", None)
    if callable(getter):
        value = getter("Content-Length")
    if value is None:
        return None
    try:
        length = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    if length < 0:
        return None
    return length


def _is_complete_json_document(raw: bytes) -> bool:
    if not raw:
        return False
    try:
        text = raw.decode("utf-8").lstrip(" \r\n\t")
        _, end = json.JSONDecoder().raw_decode(text)
    except (UnicodeDecodeError, ValueError):
        return False
    return not text[end:].strip()


def _raise_response_body_too_large() -> None:
    raise RuntimeErrorInfo(
        "Provider response body exceeded the configured byte limit.",
        machine_error_code=errors.INVALID_UPSTREAM_RESPONSE,
        operator_action="retry",
    )


def _read_response_body(
    response: Any,
    *,
    started_at: float,
    timeout_seconds: float,
    max_body_bytes: int = DEFAULT_PROVIDER_MAX_RESPONSE_BODY_BYTES,
) -> bytes:
    deadline = started_at + max(timeout_seconds, 0.001)
    body = bytearray()
    content_length = _response_content_length(response)
    # HTTPResponse.read1 returns available bytes without waiting for a full
    # buffer on a keep-alive connection. Simple streams may only have read().
    read_available = getattr(response, "read1", None) if content_length is None else None
    container = None
    if max_body_bytes < 1:
        _raise_response_body_too_large()
    if content_length is not None and content_length > max_body_bytes:
        _raise_response_body_too_large()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Provider response read timed out.")
        _set_response_socket_timeout(response, remaining)
        if content_length is not None:
            unread = content_length - len(body)
            if unread <= 0:
                return bytes(body)
            read_size = min(RESPONSE_READ_CHUNK_BYTES, unread)
            chunk = response.read(read_size)
        elif callable(read_available):
            chunk = read_available(min(RESPONSE_READ_CHUNK_BYTES, max_body_bytes - len(body) + 1))
        else:
            chunk = response.read(UNKNOWN_LENGTH_READ_CHUNK_BYTES)
        if not chunk:
            if content_length is not None and len(body) != content_length:
                raise RuntimeErrorInfo(
                    "Provider response length did not match the declared length.",
                    machine_error_code=errors.INVALID_UPSTREAM_RESPONSE,
                    operator_action="user_action",
                )
            return bytes(body)
        if len(body) + len(chunk) > max_body_bytes:
            _raise_response_body_too_large()
        body.extend(chunk)
        if content_length is None:
            if container is None:
                start = chunk.lstrip()
                if not start:
                    continue
                container = start.startswith((b"{", b"["))
            # Do not repeatedly copy and parse an unfinished JSON string.
            if (not container or chunk.rstrip().endswith((b"}", b"]"))) and _is_complete_json_document(bytes(body)):
                return bytes(body)


def request_json(
    *,
    url: str,
    method: str,
    headers: dict[str, str],
    payload: dict[str, Any] | None = None,
    timeout_seconds: float = DEFAULT_PROVIDER_TIMEOUT_SECONDS,
    max_body_bytes: int = DEFAULT_PROVIDER_MAX_RESPONSE_BODY_BYTES,
    cancel_event: Event | None = None,
    public_only: bool = False,
) -> HttpJsonResponse:
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        headers = dict(headers)
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url=url, method=method, headers=headers, data=data)
    started_at = time.monotonic()
    turn = (_TurnHTTPSHandler(cancel_event or Event(), started_at + timeout_seconds, public_only=public_only)
            if cancel_event is not None or public_only else None)
    try:
        extra = {"turn": turn} if turn is not None else {}
        with _open_request(request, timeout_seconds=timeout_seconds, **extra) as response:
            raw = _read_response_body(
                response,
                started_at=started_at,
                timeout_seconds=timeout_seconds,
                max_body_bytes=max_body_bytes,
            )
            if turn is not None:
                turn.remaining()
            parsed = json.loads(raw.decode("utf-8"))
            return HttpJsonResponse(
                status_code=response.status,
                payload=parsed,
                latency_ms=int((time.monotonic() - started_at) * 1000),
            )
    except urllib.error.HTTPError as exc:
        body = _read_response_body(
            exc,
            started_at=started_at,
            timeout_seconds=timeout_seconds,
            max_body_bytes=max_body_bytes,
        )
        try:
            parsed = json.loads(body.decode("utf-8"))
        except Exception:
            parsed = {"raw_body": body.decode("utf-8", errors="replace")}
        return HttpJsonResponse(
            status_code=exc.code,
            payload=parsed,
            latency_ms=int((time.monotonic() - started_at) * 1000),
        )
    except urllib.error.URLError as exc:
        if turn is not None:
            turn.remaining()
        raise RuntimeErrorInfo(
            f"Provider network request failed: {exc.reason}",
            machine_error_code=errors.PROVIDER_NETWORK_FAILED,
            operator_action="retry",
        ) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise RuntimeErrorInfo(
            "Provider request timed out.",
            machine_error_code=errors.PROVIDER_NETWORK_FAILED,
            operator_action="retry",
        ) from exc
    except (OSError, http.client.HTTPException):
        # A local shutdown can surface as a broken pipe or EOF. Keep the
        # deadline/cancellation reason without treating it as a new request.
        if turn is not None:
            turn.remaining()
        raise
    finally:
        if turn is not None:
            turn.finish()
