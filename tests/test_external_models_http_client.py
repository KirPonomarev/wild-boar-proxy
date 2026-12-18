from contextlib import contextmanager
import http.client
import io
import json
import socket
import ssl
import threading
from unittest import mock
import time
import unittest

from wild_boar_proxy.external_models import errors
from wild_boar_proxy.external_models import http_client
from wild_boar_proxy.runtime import RuntimeErrorInfo


class FakeResponse:
    def __init__(self, chunks: list[bytes], *, content_length: int | None = None) -> None:
        self._chunks = list(chunks)
        self.headers = {}
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)
        self.read_calls = 0
        self.timeouts: list[float] = []

    def read(self, size: int = -1) -> bytes:
        self.read_calls += 1
        if not self._chunks:
            return b""
        chunk = self._chunks.pop(0)
        if size >= 0 and len(chunk) > size:
            self._chunks.insert(0, chunk[size:])
            return chunk[:size]
        return chunk

    def settimeout(self, timeout: float) -> None:
        self.timeouts.append(timeout)


class UnknownLengthKeepAliveJsonResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = bytearray(payload)
        self.headers: dict[str, str] = {}
        self.read_sizes: list[int] = []
        self.timeouts: list[float] = []

    def read(self, size: int = -1) -> bytes:
        self.read_sizes.append(size)
        if size != http_client.UNKNOWN_LENGTH_READ_CHUNK_BYTES:
            raise AssertionError("unknown-length response used blocking large read")
        if not self._payload:
            raise AssertionError("reader waited past complete JSON document")
        chunk = bytes(self._payload[:size])
        del self._payload[:size]
        return chunk

    def settimeout(self, timeout: float) -> None:
        self.timeouts.append(timeout)


class HttpClientTests(unittest.TestCase):
    @contextmanager
    def _pair(self):
        client, server = socket.socketpair()
        with client, server:
            server.settimeout(3)
            yield client, server

    def test_unknown_length_large_reply_uses_bounded_available_reads(self) -> None:
        body = b"\n  " + json.dumps({"text": "пример " * 12000}, ensure_ascii=False).encode()

        class KeepAlive(io.BytesIO):
            headers = {}
            reads = 0

            def read1(self, size):
                if self.tell() == len(body) or size > http_client.RESPONSE_READ_CHUNK_BYTES:
                    raise AssertionError("Reader waited for another document or exceeded the read limit")
                self.reads += 1
                return super().read1(min(size, 4093))

            def read(self, size):
                raise AssertionError("A full read could block on a persistent connection")

        response = KeepAlive(body)
        actual = http_client._read_response_body(response, started_at=time.monotonic(), timeout_seconds=2)
        self.assertEqual(actual, body)
        self.assertLess(response.reads, 50)
        with self.assertRaises(RuntimeErrorInfo):
            http_client._read_response_body(KeepAlive(body), started_at=time.monotonic(),
                                            timeout_seconds=2, max_body_bytes=len(body) - 1)

    def test_native_response_stop_interrupts_headers_and_body_without_replay(self) -> None:
        for prefix in (b"", b"HTTP/1.1 200 OK\r\nContent-Length: 2048\r\n\r\n{\"partial\":"):
            with self.subTest(headers=bool(prefix)), self._pair() as sockets:
                client, server = sockets
                cancel = threading.Event()
                observed = []

                def connect(conn):
                    self.assertTrue(conn._context.check_hostname)
                    self.assertEqual(conn._context.verify_mode, ssl.CERT_REQUIRED)
                    observed.append(conn.host)
                    conn.sock = client

                def stop():
                    if server.recv(4096):
                        if prefix:
                            server.sendall(prefix)
                        time.sleep(0.05)
                        cancel.set()

                worker = threading.Thread(target=stop, daemon=True)
                worker.start()
                with mock.patch.object(http.client.HTTPSConnection, "connect", connect):
                    before = time.monotonic()
                    with self.assertRaises((RuntimeErrorInfo, OSError, http.client.HTTPException)):
                        self._call(cancel)
                    self.assertLess(time.monotonic() - before, 2.5)
                worker.join(timeout=1)
                self.assertEqual(observed, ["unit.invalid"])
                self.assertTrue(cancel.is_set())
                self.assertFalse(worker.is_alive())

    def _call(self, cancel):
        return http_client.request_json(url="https://unit.invalid/chat/completions", method="POST",
                                        headers={"Authorization": "test"}, payload={"data": 1},
                                        timeout_seconds=4, cancel_event=cancel)

    def test_cancel_before_connect_and_redirects_never_issue_a_second_request(self) -> None:
        cancel = threading.Event()
        cancel.set()
        with mock.patch.object(http.client.HTTPSConnection, "connect") as connect:
            with self.assertRaises(InterruptedError):
                self._call(cancel)
            connect.assert_not_called()
        cancel.clear()
        with self._pair() as (client, server):
            observed = []

            def connect(conn):
                observed.append(conn.host)
                conn.sock = client

            server.sendall(b"HTTP/1.1 302 Found\r\nLocation: https://other.invalid/\r\nContent-Length: 2\r\n\r\n{}")
            with mock.patch.object(http.client.HTTPSConnection, "connect", connect):
                response = self._call(cancel)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(observed, ["unit.invalid"])

    def test_read_response_body_returns_complete_bytes(self) -> None:
        response = FakeResponse([b'{"ok":', b"true}", b""])

        body = http_client._read_response_body(
            response,
            started_at=time.monotonic(),
            timeout_seconds=1.0,
        )

        self.assertEqual(body, b'{"ok":true}')
        self.assertTrue(response.timeouts)

    def test_read_response_body_returns_complete_unknown_length_json(self) -> None:
        response = UnknownLengthKeepAliveJsonResponse(b'{"status":"ok"}')

        body = http_client._read_response_body(
            response,
            started_at=time.monotonic(),
            timeout_seconds=1.0,
        )

        self.assertEqual(body, b'{"status":"ok"}')
        self.assertTrue(response.timeouts)
        self.assertEqual(
            set(response.read_sizes),
            {http_client.UNKNOWN_LENGTH_READ_CHUNK_BYTES},
        )

    def test_read_response_body_enforces_total_deadline_between_chunks(self) -> None:
        response = FakeResponse([b"x", b"x"])

        with mock.patch(
            "wild_boar_proxy.external_models.http_client.time.monotonic",
            side_effect=[0.0, 0.02],
        ):
            with self.assertRaises(TimeoutError):
                http_client._read_response_body(
                    response,
                    started_at=0.0,
                    timeout_seconds=0.01,
                )

    def test_read_response_body_rejects_declared_body_above_cap_before_read(self) -> None:
        response = FakeResponse([b"{}"], content_length=9)

        with self.assertRaises(RuntimeErrorInfo) as raised:
            http_client._read_response_body(
                response,
                started_at=time.monotonic(),
                timeout_seconds=1.0,
                max_body_bytes=8,
            )

        self.assertEqual(raised.exception.machine_error_code, errors.INVALID_UPSTREAM_RESPONSE)
        self.assertEqual(response.read_calls, 0)

    def test_partial_body_is_not_a_proven_reply_even_if_its_prefix_parses(self) -> None:
        response = FakeResponse([b'{"answer":"incomplete data"}'], content_length=50)
        with self.assertRaises(RuntimeErrorInfo) as raised:
            http_client._read_response_body(response, started_at=time.monotonic(), timeout_seconds=1)
        self.assertEqual(raised.exception.machine_error_code, errors.INVALID_UPSTREAM_RESPONSE)
        self.assertNotIn("incomplete data", str(raised.exception))

    def test_read_response_body_rejects_unknown_length_body_above_cap(self) -> None:
        response = FakeResponse([b'{"payload":"', b"abcdef", b'"}'])

        with self.assertRaises(RuntimeErrorInfo) as raised:
            http_client._read_response_body(
                response,
                started_at=time.monotonic(),
                timeout_seconds=1.0,
                max_body_bytes=16,
            )

        self.assertEqual(raised.exception.machine_error_code, errors.INVALID_UPSTREAM_RESPONSE)


if __name__ == "__main__":
    unittest.main()
