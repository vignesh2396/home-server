#!/usr/bin/env python3
"""Opt-in reverse-tunnel WebSocket bridge for homeserver_2026 (hs-relay/1).

Design notes:
- Uses Python standard library ONLY (no external `websockets` package required)
  via a compact RFC 6455 client helper with strict size bounds and TLS
  certificate verification enabled by default. Zero import impact on the rest
  of the repository; Tailscale remains the default primary access path.
- Reads RELAY_TOKEN strictly from an environment variable or token file (never
  from CLI arguments, URL query parameters, or logs).
- Forwards requests ONLY to explicitly allowlisted paths on 127.0.0.1:<port>
  (never arbitrary hosts), with strict path normalization, frame size limits,
  and exponential reconnect backoff (2s -> 60s).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import http.client
import json
import logging
import os
import signal
import socket
import ssl
import struct
import sys
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

PROTOCOL_VERSION = "hs-relay/1"
SUBPROTOCOL_NAME = "hs-relay.v1"
MAX_FRAME_BYTES = 65536  # 64 KiB (matches Cloudflare RelayHub DO limit)
MAX_REQUEST_BODY_BYTES = 32768  # 32 KiB raw decoded request body
MAX_QUERY_LENGTH = 512
MAX_HEADER_VALUE_LENGTH = 1024
MAX_HANDSHAKE_BYTES = 16384
MAX_PATH_LENGTH = 256
BACKOFF_INITIAL_SECONDS = 2.0
BACKOFF_MAX_SECONDS = 60.0
LOOPBACK_HOST = "127.0.0.1"
DEFAULT_LOCAL_PORT = 8765

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_SAFE_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_FORBIDDEN_AUTH_QUERY_PARAMS = frozenset(
    {"token", "relay_token", "auth", "authorization", "bearer", "secret", "key", "access_token"}
)
_FORWARDED_REQUEST_HEADERS = frozenset({"x-dash-token", "authorization", "content-type", "accept"})
_FORWARDED_RESPONSE_HEADERS = frozenset({"content-type", "cache-control"})

# Least-privilege default allowlist for the Phone Remote server on 127.0.0.1:8765.
# Sensitive endpoints (/api/config, /api/logs, /api/events/*, /api/alert/*, /api/push/*)
# are intentionally excluded unless explicitly added by the operator.
DEFAULT_ALLOWED_ROUTES: dict[str, frozenset[str]] = {
    "/api/health": frozenset({"GET"}),
    "/api/status": frozenset({"GET"}),
    "/api/events": frozenset({"GET"}),
    "/api/flights": frozenset({"GET"}),
    "/api/sky": frozenset({"GET"}),
    "/api/metrics": frozenset({"GET"}),
    "/api/metrics/history": frozenset({"GET"}),
    "/api/preview": frozenset({"GET"}),
    "/api/location": frozenset({"GET"}),
    "/manifest.json": frozenset({"GET"}),
    "/sw.js": frozenset({"GET"}),
    "/icon.svg": frozenset({"GET"}),
}

OPTIONAL_SAFE_POST_PATHS: frozenset[str] = frozenset(
    {
        "/api/page",
        "/api/page/step",
        "/api/rotate/set",
        "/api/rotate/toggle",
        "/api/night_sleep",
        "/api/celebration",
        "/api/theme",
        "/api/time_format",
        "/api/photo/skip",
        "/api/flights/toggle",
    }
)

LOGGER = logging.getLogger("homeserver.relay_client")


class RelayProtocolError(RuntimeError):
    """Raised when the relay peer violates RFC 6455 or size bounds."""


class RelayHandshakeError(RelayProtocolError):
    """Raised when the relay server rejects the WebSocket upgrade handshake."""

    def __init__(self, status_code: int, message: str = "") -> None:
        self.status_code = status_code
        super().__init__(message or f"WebSocket upgrade rejected with HTTP {status_code}")


@dataclass(frozen=True)
class RelayConfig:
    """Validated runtime configuration for the opt-in relay bridge."""

    relay_url: str
    host_id: str
    token: str
    local_port: int = DEFAULT_LOCAL_PORT
    stream_id: str = ""
    allow_insecure_local: bool = False
    connect_timeout: float = 10.0
    io_timeout: float = 30.0
    local_timeout: float = 8.0
    ping_interval: float = 25.0
    allowed_routes: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: dict(DEFAULT_ALLOWED_ROUTES)
    )


def redact_secret(text: str, secret: str) -> str:
    """Remove any accidental occurrence of secret from diagnostic text."""
    safe = str(text)
    if secret:
        safe = safe.replace(secret, "***REDACTED***")
    return safe


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _validate_identifier(value: str, label: str, max_len: int) -> str:
    cleaned = str(value or "").strip()
    if not cleaned or len(cleaned) > max_len or any(ch not in _SAFE_ID_CHARS for ch in cleaned):
        raise ValueError(f"Invalid {label}: expected 1..{max_len} chars from [A-Za-z0-9._-]")
    return cleaned


def load_relay_token(
    *,
    env_var: str = "RELAY_TOKEN",
    token_file: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Load RELAY_TOKEN from environment variable or token file; fail closed if absent."""
    env = os.environ if environ is None else environ
    token = env.get(env_var, "")
    if not token and token_file is not None:
        path = Path(token_file)
        if not path.is_file():
            raise ValueError(f"Relay token file not found: {path}")
        raw = path.read_text(encoding="utf-8")
        lines = raw.splitlines()
        if len(lines) > 1:
            raise ValueError("Relay token file must contain a single line")
        token = lines[0].strip() if lines else ""
    if not token:
        raise ValueError(f"Missing relay token: set {env_var} or pass --token-file")
    if _has_control_chars(token) or any(ch.isspace() for ch in token):
        raise ValueError("Relay token must not contain whitespace or control characters")
    return token


def validate_relay_url(
    relay_url: str,
    host_id: str,
    *,
    stream_id: str = "",
    allow_insecure_local: bool = False,
) -> tuple[str, str, int, str]:
    """Validate relay URL and return (scheme, host, port, request_target).

    Ensures tokens are never carried in URLs or userinfo.
    """
    raw = str(relay_url or "").strip()
    if not raw or _has_control_chars(raw):
        raise ValueError("Relay URL is required and must not contain control characters")
    parsed = urllib.parse.urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ("wss", "ws"):
        raise ValueError("Relay URL scheme must be wss:// (or ws:// on loopback with allow_insecure_local)")
    if parsed.username or parsed.password:
        raise ValueError("Relay URL must not contain embedded userinfo credentials")
    if parsed.fragment:
        raise ValueError("Relay URL must not contain a fragment")

    hostname = (parsed.hostname or "").strip()
    if not hostname:
        raise ValueError("Relay URL is missing a hostname")
    if scheme == "ws":
        if not (allow_insecure_local and hostname.lower() in _LOOPBACK_HOSTS):
            raise ValueError("Insecure ws:// relay URL is allowed only for loopback with allow_insecure_local=True")

    existing_qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    for key in existing_qs:
        if key.lower() in _FORBIDDEN_AUTH_QUERY_PARAMS:
            raise ValueError("Auth tokens are forbidden in relay URL query parameters")

    port = parsed.port if parsed.port is not None else (443 if scheme == "wss" else 80)
    if not (1 <= port <= 65535):
        raise ValueError("Relay URL port out of range")

    valid_host_id = _validate_identifier(host_id, "host_id", 128)
    base_path = parsed.path.rstrip("/")
    target = f"{base_path}/ws/host/{valid_host_id}"
    if stream_id:
        valid_stream = _validate_identifier(stream_id, "stream_id", 64)
        target = f"{target}?stream={urllib.parse.quote(valid_stream, safe='')}"
    return scheme, hostname, port, target


def compute_backoff_delay(
    attempt: int,
    *,
    base: float = BACKOFF_INITIAL_SECONDS,
    cap: float = BACKOFF_MAX_SECONDS,
    jitter: float = 0.0,
) -> float:
    """Compute bounded exponential reconnect backoff (2s -> 60s by default)."""
    idx = max(0, int(attempt))
    delay = min(float(cap), float(base) * (2.0**idx))
    if jitter > 0.0:
        delay = min(float(cap), delay + float(jitter))
    return delay


def normalize_and_check_path(
    raw_path: str,
    method: str,
    allowed_routes: Mapping[str, frozenset[str]] = DEFAULT_ALLOWED_ROUTES,
) -> tuple[bool, str, str]:
    """Validate and normalize a loopback request path and method against an explicit allowlist.

    Returns (ok, normalized_target_with_query, error_code).
    """
    if not isinstance(raw_path, str) or not raw_path or len(raw_path) > MAX_PATH_LENGTH:
        return False, "", "invalid_path"
    if _has_control_chars(raw_path) or "\\" in raw_path or "#" in raw_path or " " in raw_path:
        return False, "", "invalid_path"
    if not raw_path.startswith("/") or raw_path.startswith("//"):
        return False, "", "invalid_path"

    parsed = urllib.parse.urlsplit(raw_path)
    if parsed.scheme or parsed.netloc:
        return False, "", "invalid_path"

    path_part = parsed.path
    query_part = parsed.query
    if len(query_part) > MAX_QUERY_LENGTH:
        return False, "", "query_too_long"

    lower_path = path_part.lower()
    if any(token in lower_path for token in ("%2f", "%5c", "%00", "%2e")):
        return False, "", "invalid_path"

    decoded = urllib.parse.unquote(path_part)
    if _has_control_chars(decoded) or "\\" in decoded or "//" in decoded:
        return False, "", "invalid_path"
    segments = decoded.split("/")
    if any(seg in (".", "..") for seg in segments):
        return False, "", "invalid_path"

    norm_method = str(method or "").upper()
    allowed_methods = allowed_routes.get(decoded)
    if not allowed_methods:
        return False, "", "path_not_allowed"
    if norm_method not in allowed_methods:
        return False, "", "method_not_allowed"

    # Never accept auth query params leaked into the loopback query string when
    # header auth is preferred? Keep query forwarding strictly intact for safe
    # endpoints (e.g. /api/metrics/history?hours=1) while blocking control chars.
    if _has_control_chars(query_part):
        return False, "", "invalid_query"

    target = decoded if not query_part else f"{decoded}?{query_part}"
    return True, target, ""


def _sanitize_request_headers(raw_headers: Any) -> dict[str, str]:
    if not isinstance(raw_headers, Mapping):
        return {}
    clean: dict[str, str] = {}
    for k, v in raw_headers.items():
        if not isinstance(k, str) or not isinstance(v, str):
            continue
        lk = k.lower().strip()
        if lk not in _FORWARDED_REQUEST_HEADERS:
            continue
        if len(v) > MAX_HEADER_VALUE_LENGTH or _has_control_chars(v):
            continue
        clean[k.strip()] = v.strip()
    return clean


def _encode_json_frame(payload: Mapping[str, Any]) -> bytes:
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_FRAME_BYTES:
        raise ValueError("response_too_large")
    return raw


def _error_response(req_id: str, status: int, error: str) -> bytes:
    payload: dict[str, Any] = {"status": status, "headers": {"Content-Type": "application/json"}, "error": error}
    if req_id:
        payload["id"] = req_id
    return _encode_json_frame(payload)


def forward_loopback_request(
    raw_frame: bytes | str,
    *,
    local_port: int = DEFAULT_LOCAL_PORT,
    allowed_routes: Mapping[str, frozenset[str]] = DEFAULT_ALLOWED_ROUTES,
    local_timeout: float = 8.0,
) -> bytes:
    """Validate an opaque JSON request envelope and forward it strictly to 127.0.0.1."""
    if isinstance(raw_frame, str):
        frame_bytes = raw_frame.encode("utf-8")
    elif isinstance(raw_frame, (bytes, bytearray)):
        frame_bytes = bytes(raw_frame)
    else:
        return _error_response("", 400, "invalid_frame_type")

    if len(frame_bytes) > MAX_FRAME_BYTES:
        return _error_response("", 413, "frame_too_large")

    try:
        envelope = json.loads(frame_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _error_response("", 400, "invalid_json")

    if not isinstance(envelope, dict):
        return _error_response("", 400, "invalid_envelope")

    req_id = envelope.get("id", "")
    req_id = req_id if isinstance(req_id, str) and len(req_id) <= 64 and not _has_control_chars(req_id) else ""
    method = str(envelope.get("method", "GET")).upper()
    raw_path = envelope.get("path", "")

    ok, target, err = normalize_and_check_path(raw_path, method, allowed_routes)
    if not ok:
        status = 405 if err == "method_not_allowed" else (403 if err == "path_not_allowed" else 400)
        return _error_response(req_id, status, err)

    body_bytes: bytes | None = None
    body_b64 = envelope.get("body_b64")
    if body_b64 is not None and body_b64 != "":
        if not isinstance(body_b64, str):
            return _error_response(req_id, 400, "invalid_body")
        try:
            body_bytes = base64.b64decode(body_b64, validate=True)
        except Exception:
            return _error_response(req_id, 400, "invalid_body_base64")
        if len(body_bytes) > MAX_REQUEST_BODY_BYTES:
            return _error_response(req_id, 413, "request_body_too_large")

    headers = _sanitize_request_headers(envelope.get("headers"))
    if body_bytes is not None:
        headers["Content-Length"] = str(len(body_bytes))

    conn: http.client.HTTPConnection | None = None
    try:
        conn = http.client.HTTPConnection(LOOPBACK_HOST, int(local_port), timeout=local_timeout)
        conn.request(method, target, body=body_bytes, headers=headers)
        resp = conn.getresponse()
        # Base64 expands 3 bytes -> 4 bytes; cap raw read below MAX_FRAME_BYTES to avoid blowups.
        max_raw_read = (MAX_FRAME_BYTES * 3) // 4
        resp_body = resp.read(max_raw_read + 1)
        if len(resp_body) > max_raw_read:
            return _error_response(req_id, 502, "response_too_large")
        resp_headers: dict[str, str] = {}
        for k, v in resp.getheaders():
            if k.lower() in _FORWARDED_RESPONSE_HEADERS and len(v) <= MAX_HEADER_VALUE_LENGTH:
                resp_headers[k] = v
        out: dict[str, Any] = {
            "status": resp.status,
            "headers": resp_headers,
            "body_b64": base64.b64encode(resp_body).decode("ascii"),
        }
        if req_id:
            out["id"] = req_id
        try:
            return _encode_json_frame(out)
        except ValueError:
            return _error_response(req_id, 502, "response_too_large")
    except (OSError, http.client.HTTPException):
        return _error_response(req_id, 502, "loopback_unavailable")
    finally:
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass


class MinimalWebSocketClient:
    """Compact stdlib RFC 6455 client supporting ws:// (loopback) and wss://."""

    def __init__(self, sock: socket.socket, leftover: bytes = b"", max_frame_bytes: int = MAX_FRAME_BYTES) -> None:
        self._sock = sock
        self._buf = bytearray(leftover)
        self._max_frame_bytes = max_frame_bytes
        self._send_lock = threading.Lock()
        self.closed = False

    @classmethod
    def connect(
        cls,
        relay_url: str,
        host_id: str,
        token: str,
        *,
        stream_id: str = "",
        allow_insecure_local: bool = False,
        connect_timeout: float = 10.0,
        io_timeout: float = 30.0,
        max_frame_bytes: int = MAX_FRAME_BYTES,
    ) -> "MinimalWebSocketClient":
        scheme, hostname, port, target = validate_relay_url(
            relay_url,
            host_id,
            stream_id=stream_id,
            allow_insecure_local=allow_insecure_local,
        )
        raw_sock = socket.create_connection((hostname, port), timeout=connect_timeout)
        sock: socket.socket = raw_sock
        try:
            if scheme == "wss":
                ctx = ssl.create_default_context()
                sock = ctx.wrap_socket(raw_sock, server_hostname=hostname)
            sock.settimeout(io_timeout)

            ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
            host_header = f"[{hostname}]" if ":" in hostname else hostname
            default_port = 443 if scheme == "wss" else 80
            if port != default_port:
                host_header = f"{host_header}:{port}"

            # Send RELAY_TOKEN ONLY via Authorization header (never URL query).
            req_lines = [
                f"GET {target} HTTP/1.1",
                f"Host: {host_header}",
                "Upgrade: websocket",
                "Connection: Upgrade",
                f"Sec-WebSocket-Key: {ws_key}",
                "Sec-WebSocket-Version: 13",
                f"Sec-WebSocket-Protocol: {SUBPROTOCOL_NAME}",
                f"Authorization: Bearer {token}",
                "",
                "",
            ]
            sock.sendall("\r\n".join(req_lines).encode("ascii"))

            header_buf = bytearray()
            while b"\r\n\r\n" not in header_buf:
                chunk = sock.recv(4096)
                if not chunk:
                    raise RelayHandshakeError(0, "Connection closed during WebSocket handshake")
                header_buf.extend(chunk)
                if len(header_buf) > MAX_HANDSHAKE_BYTES:
                    raise RelayHandshakeError(0, "WebSocket handshake response too large")

            sep_idx = header_buf.index(b"\r\n\r\n")
            header_bytes = bytes(header_buf[:sep_idx])
            leftover = bytes(header_buf[sep_idx + 4 :])
            header_lines = header_bytes.decode("iso-8859-1").split("\r\n")
            status_parts = header_lines[0].split(" ", 2)
            status_code = int(status_parts[1]) if len(status_parts) >= 2 and status_parts[1].isdigit() else 0
            if status_code != 101:
                raise RelayHandshakeError(status_code)

            resp_headers: dict[str, str] = {}
            for line in header_lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    resp_headers[k.strip().lower()] = v.strip()

            expected_accept = base64.b64encode(
                hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()
            ).decode("ascii")
            got_accept = resp_headers.get("sec-websocket-accept", "")
            if not hmac.compare_digest(got_accept, expected_accept):
                raise RelayProtocolError("Invalid Sec-WebSocket-Accept header")

            return cls(sock, leftover=leftover, max_frame_bytes=max_frame_bytes)
        except Exception:
            try:
                sock.close()
            except OSError:
                pass
            raise

    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self._sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise EOFError("WebSocket connection closed")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if len(payload) > self._max_frame_bytes:
            raise RelayProtocolError("Outbound frame exceeds max_frame_bytes")
        mask_key = os.urandom(4)
        length = len(payload)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        with self._send_lock:
            self._sock.sendall(bytes(header) + masked)

    def send_text(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    def send_bytes(self, data: bytes) -> None:
        self._send_frame(0x2, bytes(data))

    def send_ping(self, payload: bytes = b"") -> None:
        self._send_frame(0x9, payload[:125])

    def close(self, code: int = 1000) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self._send_frame(0x8, struct.pack("!H", code))
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass

    def _read_single_frame(self) -> tuple[bool, int, bytes]:
        b1, b2 = self._recv_exact(2)
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        if masked:
            raise RelayProtocolError("Server frame must not be masked")
        length = b2 & 0x7F
        if length == 126:
            (length,) = struct.unpack("!H", self._recv_exact(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", self._recv_exact(8))
        if length > self._max_frame_bytes:
            raise RelayProtocolError("Inbound frame exceeds max_frame_bytes")
        payload = self._recv_exact(length) if length else b""
        return fin, opcode, payload

    def recv_message(self) -> tuple[int, bytes] | None:
        """Read one complete text (1) or binary (2) message, or None on close."""
        fragments: list[bytes] = []
        message_opcode = 0
        total_bytes = 0

        while True:
            try:
                fin, opcode, payload = self._read_single_frame()
            except EOFError:
                self.closed = True
                return None

            if opcode == 0x8:  # Close
                self.close(1000)
                return None
            if opcode == 0x9:  # Ping
                self._send_frame(0xA, payload[:125])
                continue
            if opcode == 0xA:  # Pong
                continue
            if opcode in (0x1, 0x2):
                if message_opcode != 0:
                    raise RelayProtocolError("Unexpected new data frame inside fragmented message")
                message_opcode = opcode
                fragments = [payload]
                total_bytes = len(payload)
            elif opcode == 0x0:
                if message_opcode == 0:
                    raise RelayProtocolError("Unexpected continuation frame")
                total_bytes += len(payload)
                if total_bytes > self._max_frame_bytes:
                    raise RelayProtocolError("Fragmented message exceeds max_frame_bytes")
                fragments.append(payload)
            else:
                raise RelayProtocolError(f"Unsupported WebSocket opcode: {opcode}")

            if fin:
                return message_opcode, b"".join(fragments)


def run_bridge_once(
    config: RelayConfig,
    *,
    stop_event: threading.Event | None = None,
    connector: Callable[..., MinimalWebSocketClient] = MinimalWebSocketClient.connect,
) -> None:
    """Establish one relay session and serve loopback requests until disconnected."""
    ws = connector(
        config.relay_url,
        config.host_id,
        config.token,
        stream_id=config.stream_id,
        allow_insecure_local=config.allow_insecure_local,
        connect_timeout=config.connect_timeout,
        io_timeout=config.io_timeout,
    )
    try:
        while stop_event is None or not stop_event.is_set():
            try:
                msg = ws.recv_message()
            except socket.timeout:
                ws.send_ping()
                continue
            if msg is None:
                return
            opcode, payload = msg
            resp_bytes = forward_loopback_request(
                payload,
                local_port=config.local_port,
                allowed_routes=config.allowed_routes,
                local_timeout=config.local_timeout,
            )
            if opcode == 0x1:
                ws.send_text(resp_bytes.decode("utf-8"))
            else:
                ws.send_bytes(resp_bytes)
    finally:
        ws.close(1000)


def run_bridge_forever(
    config: RelayConfig,
    *,
    stop_event: threading.Event | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    connector: Callable[..., MinimalWebSocketClient] = MinimalWebSocketClient.connect,
) -> None:
    """Run the opt-in relay bridge with exponential reconnect backoff (2s -> 60s)."""
    event = stop_event or threading.Event()
    attempt = 0
    while not event.is_set():
        started = time.monotonic()
        try:
            run_bridge_once(config, stop_event=event, connector=connector)
            # Clean session after staying up resets backoff; immediate drops back off.
            if time.monotonic() - started >= 5.0:
                attempt = 0
        except Exception as exc:
            LOGGER.warning("Relay session ended: %s", redact_secret(str(exc), config.token))
        if event.is_set():
            break
        delay = compute_backoff_delay(attempt)
        attempt += 1
        LOGGER.info("Reconnecting to relay in %.1fs", delay)
        sleep_fn(delay)


def _build_allowed_routes(allow_post_csv: str) -> dict[str, frozenset[str]]:
    routes = dict(DEFAULT_ALLOWED_ROUTES)
    if not allow_post_csv.strip():
        return routes
    for raw in allow_post_csv.split(","):
        path = raw.strip()
        if not path:
            continue
        if path not in OPTIONAL_SAFE_POST_PATHS:
            raise ValueError(f"Refusing to allowlist non-standard POST path: {path}")
        routes[path] = routes.get(path, frozenset()) | frozenset({"POST"})
    return routes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Opt-in homeserver_2026 blind WebSocket relay client")
    parser.add_argument("--relay-url", default=os.environ.get("RELAY_URL", ""), help="Relay base URL (wss://...)")
    parser.add_argument("--host-id", default=os.environ.get("RELAY_HOST_ID", ""), help="Logical host identifier")
    parser.add_argument("--stream", default="", help="Optional stream pairing ID")
    parser.add_argument("--token-file", default=None, help="File holding RELAY_TOKEN (fallback: RELAY_TOKEN env)")
    parser.add_argument("--local-port", type=int, default=DEFAULT_LOCAL_PORT, help="Loopback Phone Remote port")
    parser.add_argument("--allow-post", default="", help="Comma-separated safe POST paths to opt into")
    parser.add_argument(
        "--allow-insecure-local",
        action="store_true",
        help="Allow ws:// ONLY when relay URL points to localhost/127.0.0.1/::1",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    token = load_relay_token(token_file=args.token_file)
    validate_relay_url(
        args.relay_url,
        args.host_id,
        stream_id=args.stream,
        allow_insecure_local=args.allow_insecure_local,
    )
    allowed_routes = _build_allowed_routes(args.allow_post)
    config = RelayConfig(
        relay_url=args.relay_url,
        host_id=args.host_id,
        token=token,
        local_port=args.local_port,
        stream_id=args.stream,
        allow_insecure_local=args.allow_insecure_local,
        allowed_routes=allowed_routes,
    )

    stop_event = threading.Event()

    def _on_signal(_signum: int, _frame: Any) -> None:
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _on_signal)
        except (ValueError, OSError):
            pass

    LOGGER.info("Starting homeserver relay client (%s) targeting 127.0.0.1:%d", PROTOCOL_VERSION, config.local_port)
    run_bridge_forever(config, stop_event=stop_event)
    return 0


if __name__ == "__main__":
    sys.exit(main())
