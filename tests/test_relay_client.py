#!/usr/bin/env python3
"""Unit tests for the opt-in homeserver_2026 blind WebSocket relay client."""

from __future__ import annotations

import base64
import hashlib
import http.server
import importlib.util
import json
import socket
import struct
import tempfile
import threading
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLIENT_PATH = REPO_ROOT / "relay" / "home_server_relay_client.py"


def _load_relay_client():
    spec = importlib.util.spec_from_file_location("home_server_relay_client", str(CLIENT_PATH))
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


RELAY = _load_relay_client()


class _FakePhoneRemoteHandler(http.server.BaseHTTPRequestHandler):
    seen_requests: list[tuple[str, str, dict[str, str]]] = []
    oversize_response: bool = False

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        headers = {k.lower(): v for k, v in self.headers.items()}
        self.seen_requests.append(("GET", self.path, headers))
        if self.path == "/api/big":
            body = b"A" * 60000
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/status"):
            body = json.dumps({"ok": True, "token_seen": headers.get("x-dash-token", "")}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        headers = {k.lower(): v for k, v in self.headers.items()}
        self.seen_requests.append(("POST", self.path, headers))
        body = json.dumps({"echo": json.loads(raw.decode("utf-8")) if raw else {}}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _ws_recv_masked_frame(conn: socket.socket) -> tuple[int, bytes]:
    def recv_exact(n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                raise EOFError
            buf.extend(chunk)
        return bytes(buf)

    b1, b2 = recv_exact(2)
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    assert masked, "Client frames must be masked"
    length = b2 & 0x7F
    if length == 126:
        (length,) = struct.unpack("!H", recv_exact(2))
    elif length == 127:
        (length,) = struct.unpack("!Q", recv_exact(8))
    mask_key = recv_exact(4)
    data = recv_exact(length)
    unmasked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(data))
    return opcode, unmasked


def _ws_send_server_frame(conn: socket.socket, opcode: int, payload: bytes) -> None:
    hdr = bytearray([0x80 | opcode])
    n = len(payload)
    if n < 126:
        hdr.append(n)
    elif n < 65536:
        hdr.append(126)
        hdr.extend(struct.pack("!H", n))
    else:
        hdr.append(127)
        hdr.extend(struct.pack("!Q", n))
    conn.sendall(bytes(hdr) + payload)


class TestRelayClient(unittest.TestCase):
    def test_load_relay_token(self):
        self.assertEqual(
            RELAY.load_relay_token(environ={"RELAY_TOKEN": "tok-abc-123"}),
            "tok-abc-123",
        )
        with tempfile.TemporaryDirectory() as td:
            tf = Path(td) / "tok"
            tf.write_text("file-tok-999\n", encoding="utf-8")
            self.assertEqual(RELAY.load_relay_token(token_file=tf, environ={}), "file-tok-999")
            tf.write_text("line1\nline2\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                RELAY.load_relay_token(token_file=tf, environ={})
        with self.assertRaises(ValueError):
            RELAY.load_relay_token(environ={})
        with self.assertRaises(ValueError):
            RELAY.load_relay_token(environ={"RELAY_TOKEN": "bad token with spaces"})

    def test_validate_relay_url_and_no_query_tokens(self):
        scheme, host, port, target = RELAY.validate_relay_url(
            "wss://relay.example.workers.dev",
            "home-01",
            stream_id="s1",
        )
        self.assertEqual((scheme, host, port, target), ("wss", "relay.example.workers.dev", 443, "/ws/host/home-01?stream=s1"))

        with self.assertRaises(ValueError):
            RELAY.validate_relay_url("ws://relay.example.workers.dev", "home-01")
        with self.assertRaises(ValueError):
            RELAY.validate_relay_url("ws://relay.example.workers.dev", "home-01", allow_insecure_local=True)
        with self.assertRaises(ValueError):
            RELAY.validate_relay_url("ws://127.0.0.1:8787", "home-01")
        self.assertEqual(
            RELAY.validate_relay_url("ws://127.0.0.1:8787", "home-01", allow_insecure_local=True)[3],
            "/ws/host/home-01",
        )
        with self.assertRaises(ValueError):
            RELAY.validate_relay_url("wss://relay.example.workers.dev?token=secret", "home-01")
        with self.assertRaises(ValueError):
            RELAY.validate_relay_url("wss://user:pass@relay.example.workers.dev", "home-01")
        with self.assertRaises(ValueError):
            RELAY.validate_relay_url("wss://relay.example.workers.dev", "../evil")

    def test_allowlist_and_path_traversal_rejection(self):
        ok, target, err = RELAY.normalize_and_check_path("/api/status", "GET")
        self.assertEqual((ok, target, err), (True, "/api/status", ""))

        ok, target, err = RELAY.normalize_and_check_path("/api/metrics/history?hours=2", "GET")
        self.assertEqual((ok, target, err), (True, "/api/metrics/history?hours=2", ""))

        for bad_path in (
            "/api/config",
            "/api/logs",
            "/api/events/add",
            "//evil.example/api/status",
            "/api/../api/config",
            "/api/%2e%2e/config",
            "/api/status%2fextra",
            "/api/status\\x",
            "/api/status\r\nX-Inject: 1",
            "http://evil.example/api/status",
        ):
            ok, _, _ = RELAY.normalize_and_check_path(bad_path, "GET")
            self.assertFalse(ok, f"Path should be rejected: {bad_path!r}")

        ok, _, err = RELAY.normalize_and_check_path("/api/status", "POST")
        self.assertEqual((ok, err), (False, "method_not_allowed"))

    def test_backoff_and_secret_redaction(self):
        delays = [RELAY.compute_backoff_delay(i) for i in range(8)]
        self.assertEqual(delays, [2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0, 60.0])
        self.assertEqual(RELAY.compute_backoff_delay(-3), 2.0)
        self.assertEqual(
            RELAY.redact_secret("failed with secret_XYZ_123 in header", "secret_XYZ_123"),
            "failed with ***REDACTED*** in header",
        )

    def test_loopback_forwarding_and_header_separation(self):
        _FakePhoneRemoteHandler.seen_requests = []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakePhoneRemoteHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            # Allowed GET forwards X-Dash-Token and never leaks relay token
            raw = RELAY.forward_loopback_request(
                json.dumps(
                    {
                        "id": "r1",
                        "method": "GET",
                        "path": "/api/status",
                        "headers": {"X-Dash-Token": "DASH_TOK", "X-Relay-Leak": "NOPE"},
                    }
                ),
                local_port=port,
            )
            resp = json.loads(raw.decode("utf-8"))
            self.assertEqual(resp["id"], "r1")
            self.assertEqual(resp["status"], 200)
            body = json.loads(base64.b64decode(resp["body_b64"]).decode("utf-8"))
            self.assertEqual(body, {"ok": True, "token_seen": "DASH_TOK"})
            _, _, sent_headers = _FakePhoneRemoteHandler.seen_requests[-1]
            self.assertNotIn("x-relay-leak", sent_headers)

            # Disallowed /api/config must not hit loopback server
            before = len(_FakePhoneRemoteHandler.seen_requests)
            denied = json.loads(
                RELAY.forward_loopback_request(
                    json.dumps({"id": "r2", "method": "GET", "path": "/api/config"}),
                    local_port=port,
                ).decode("utf-8")
            )
            self.assertEqual(denied["status"], 403)
            self.assertEqual(len(_FakePhoneRemoteHandler.seen_requests), before)

            # Malformed JSON -> 400
            bad = json.loads(RELAY.forward_loopback_request(b"{not json", local_port=port).decode("utf-8"))
            self.assertEqual(bad["status"], 400)

            # Oversize inbound frame -> 413
            too_big = json.loads(RELAY.forward_loopback_request(b"x" * (RELAY.MAX_FRAME_BYTES + 1), local_port=port).decode("utf-8"))
            self.assertEqual(too_big["status"], 413)

            # Oversize loopback response -> 502 response_too_large
            routes = dict(RELAY.DEFAULT_ALLOWED_ROUTES)
            routes["/api/big"] = frozenset({"GET"})
            big_resp = json.loads(
                RELAY.forward_loopback_request(
                    json.dumps({"id": "r3", "method": "GET", "path": "/api/big"}),
                    local_port=port,
                    allowed_routes=routes,
                ).decode("utf-8")
            )
            self.assertEqual(big_resp["status"], 502)
            self.assertEqual(big_resp["error"], "response_too_large")
        finally:
            server.shutdown()
            server.server_close()

    def test_minimal_ws_handshake_ping_pong_and_bridge_roundtrip(self):
        _FakePhoneRemoteHandler.seen_requests = []
        dash_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakePhoneRemoteHandler)
        dash_port = dash_server.server_address[1]
        dash_thread = threading.Thread(target=dash_server.serve_forever, daemon=True)
        dash_thread.start()

        relay_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        relay_sock.bind(("127.0.0.1", 0))
        relay_sock.listen(1)
        relay_port = relay_sock.getsockname()[1]

        captured: dict[str, str | bytes] = {}
        relay_token = "TOP_SECRET_RELAY_TOKEN_42"

        def fake_relay():
            conn, _ = relay_sock.accept()
            with conn:
                conn.settimeout(5.0)
                req = b""
                while b"\r\n\r\n" not in req:
                    req += conn.recv(4096)
                req_text = req.decode("iso-8859-1")
                lines = req_text.split("\r\n")
                captured["request_line"] = lines[0]
                hdrs = {}
                for line in lines[1:]:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        hdrs[k.strip().lower()] = v.strip()
                captured["auth_header"] = hdrs.get("authorization", "")
                accept = base64.b64encode(
                    hashlib.sha1((hdrs["sec-websocket-key"] + RELAY._WS_GUID).encode("ascii")).digest()
                ).decode("ascii")
                conn.sendall(
                    (
                        "HTTP/1.1 101 Switching Protocols\r\n"
                        "Upgrade: websocket\r\n"
                        "Connection: Upgrade\r\n"
                        f"Sec-WebSocket-Accept: {accept}\r\n"
                        "Sec-WebSocket-Protocol: hs-relay.v1\r\n\r\n"
                    ).encode("ascii")
                )
                # Send ping immediately followed by request frame to test leftover buffering + pong
                _ws_send_server_frame(conn, 0x9, b"hb")
                op, pong = _ws_recv_masked_frame(conn)
                captured["pong"] = f"{op}:{pong.decode('ascii')}"

                req_frame = json.dumps({"id": "ws1", "method": "GET", "path": "/api/status"}).encode("utf-8")
                _ws_send_server_frame(conn, 0x1, req_frame)
                op2, reply = _ws_recv_masked_frame(conn)
                captured["reply_op"] = str(op2)
                captured["reply_json"] = reply.decode("utf-8")
                _ws_send_server_frame(conn, 0x8, struct.pack("!H", 1000))

        relay_thread = threading.Thread(target=fake_relay, daemon=True)
        relay_thread.start()
        try:
            cfg = RELAY.RelayConfig(
                relay_url=f"ws://127.0.0.1:{relay_port}",
                host_id="node-test",
                token=relay_token,
                local_port=dash_port,
                allow_insecure_local=True,
                io_timeout=5.0,
            )
            RELAY.run_bridge_once(cfg)
            relay_thread.join(timeout=5.0)

            self.assertEqual(captured["request_line"], "GET /ws/host/node-test HTTP/1.1")
            self.assertNotIn(relay_token, captured["request_line"])
            self.assertEqual(captured["auth_header"], f"Bearer {relay_token}")
            self.assertEqual(captured["pong"], "10:hb")
            self.assertEqual(captured["reply_op"], "1")
            reply_obj = json.loads(captured["reply_json"])
            self.assertEqual(reply_obj["id"], "ws1")
            self.assertEqual(reply_obj["status"], 200)
            # RELAY_TOKEN must never be forwarded to loopback Phone Remote
            _, _, dash_headers = _FakePhoneRemoteHandler.seen_requests[-1]
            self.assertNotIn("authorization", dash_headers)
        finally:
            relay_sock.close()
            dash_server.shutdown()
            dash_server.server_close()


if __name__ == "__main__":
    unittest.main()
