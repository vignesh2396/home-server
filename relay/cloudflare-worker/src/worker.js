/**
 * Cloudflare Worker entrypoint for the homeserver_2026 blind WebSocket relay.
 *
 * Protocol: hs-relay/1
 * Endpoints:
 *   GET /healthz              -> {"ok": true, "protocol": "hs-relay/1"}
 *   GET /ws/host/:hostId      -> WebSocket upgrade routed to DO(sha256(hostId))
 *   GET /ws/client/:hostId    -> WebSocket upgrade routed to DO(sha256(hostId))
 *
 * Auth rules:
 *   - Reads RELAY_TOKEN from `Authorization: Bearer <token>` or
 *     `Sec-WebSocket-Protocol: hs-relay.v1, bearer.<token>` (never echoes secret).
 *   - Rejects auth-like URL query parameters with HTTP 400 (never puts secrets in URLs).
 *   - Fails closed (HTTP 503) when RELAY_TOKEN is unset unless ALLOW_UNAUTH_LOCAL === "1".
 */

import {
  DEFAULT_MAX_STREAMS_PER_HOST,
  DEFAULT_MAX_TOTAL_STREAMS,
  RelayHub,
  normalizeStreamId,
} from "./relay-do.js";

export { RelayHub };

export const PROTOCOL_VERSION = "hs-relay/1";
export const SUBPROTOCOL_NAME = "hs-relay.v1";

const HOST_ID_RE = /^[A-Za-z0-9._-]{1,128}$/;
const WS_ROUTE_RE = /^\/ws\/(host|client)\/([^/]+)$/;
const FORBIDDEN_AUTH_QUERY_PARAMS = new Set([
  "token",
  "relay_token",
  "auth",
  "authorization",
  "bearer",
  "secret",
  "key",
  "access_token",
]);
const SUBPROTOCOL_TOKEN_PREFIXES = ["bearer.", "hs-relay-auth."];
const TEXT_ENCODER = new TextEncoder();

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

export async function sha256Hex(value) {
  const digest = await crypto.subtle.digest("SHA-256", TEXT_ENCODER.encode(String(value)));
  const bytes = new Uint8Array(digest);
  let hex = "";
  for (let i = 0; i < bytes.length; i += 1) {
    hex += bytes[i].toString(16).padStart(2, "0");
  }
  return hex;
}

/**
 * Constant-time string comparison via SHA-256 digest XOR so length and prefix
 * timing do not leak information about RELAY_TOKEN.
 */
export async function constantTimeTokenEqual(candidate, expected) {
  if (typeof candidate !== "string" || typeof expected !== "string") return false;
  if (candidate.length === 0 || expected.length === 0) return false;
  const [aBuf, bBuf] = await Promise.all([
    crypto.subtle.digest("SHA-256", TEXT_ENCODER.encode(candidate)),
    crypto.subtle.digest("SHA-256", TEXT_ENCODER.encode(expected)),
  ]);
  const a = new Uint8Array(aBuf);
  const b = new Uint8Array(bBuf);
  let diff = a.length ^ b.length;
  for (let i = 0; i < a.length; i += 1) {
    diff |= a[i] ^ b[i];
  }
  return diff === 0;
}

function hasForbiddenQueryParam(searchParams) {
  for (const key of searchParams.keys()) {
    if (FORBIDDEN_AUTH_QUERY_PARAMS.has(key.toLowerCase())) {
      return true;
    }
  }
  return false;
}

function extractAuth(request) {
  const authHeader = (request.headers.get("Authorization") || "").trim();
  const protocolHeader = request.headers.get("Sec-WebSocket-Protocol") || "";
  const offered = protocolHeader
    .split(",")
    .map((p) => p.trim())
    .filter(Boolean);
  const protocolReply = offered.includes(SUBPROTOCOL_NAME) ? SUBPROTOCOL_NAME : "";

  if (authHeader.toLowerCase().startsWith("bearer ")) {
    return { token: authHeader.slice(7).trim(), protocolReply };
  }

  for (const proto of offered) {
    const lower = proto.toLowerCase();
    for (const prefix of SUBPROTOCOL_TOKEN_PREFIXES) {
      if (lower.startsWith(prefix)) {
        return { token: proto.slice(prefix.length), protocolReply };
      }
    }
  }
  return { token: "", protocolReply };
}

function resolveLimit(raw, fallback) {
  const n = Number.parseInt(String(raw ?? ""), 10);
  return Number.isFinite(n) && n > 0 ? String(n) : String(fallback);
}

export async function handleFetch(request, env = {}) {
  const url = new URL(request.url);

  if (url.pathname === "/healthz") {
    if (request.method !== "GET") {
      return jsonResponse({ error: "method_not_allowed" }, 405);
    }
    return jsonResponse({ ok: true, protocol: PROTOCOL_VERSION }, 200);
  }

  const match = WS_ROUTE_RE.exec(url.pathname);
  if (!match) {
    return jsonResponse({ error: "not_found" }, 404);
  }
  if (request.method !== "GET") {
    return jsonResponse({ error: "method_not_allowed" }, 405);
  }
  if (hasForbiddenQueryParam(url.searchParams)) {
    return jsonResponse({ error: "token_in_query_forbidden" }, 400);
  }
  if ((request.headers.get("Upgrade") || "").toLowerCase() !== "websocket") {
    return jsonResponse({ error: "upgrade_required" }, 426);
  }

  const role = match[1];
  let hostId;
  try {
    hostId = decodeURIComponent(match[2]);
  } catch {
    return jsonResponse({ error: "invalid_host_id" }, 400);
  }
  if (!HOST_ID_RE.test(hostId)) {
    return jsonResponse({ error: "invalid_host_id" }, 400);
  }

  const streamId = normalizeStreamId(url.searchParams.get("stream"));
  if (!streamId) {
    return jsonResponse({ error: "invalid_stream_id" }, 400);
  }

  const { token, protocolReply } = extractAuth(request);
  const expectedToken = typeof env.RELAY_TOKEN === "string" ? env.RELAY_TOKEN : "";
  const allowUnauthLocal = String(env.ALLOW_UNAUTH_LOCAL || "") === "1";

  if (expectedToken.length === 0) {
    if (!allowUnauthLocal) {
      return jsonResponse({ error: "relay_token_unconfigured" }, 503);
    }
  } else {
    const ok = await constantTimeTokenEqual(token, expectedToken);
    if (!ok) {
      return jsonResponse({ error: "unauthorized" }, 401);
    }
  }

  if (!env.RELAY_HUB) {
    return jsonResponse({ error: "relay_hub_unbound" }, 503);
  }

  const hostHash = await sha256Hex(hostId);
  const doId = env.RELAY_HUB.idFromName(hostHash);
  const stub = env.RELAY_HUB.get(doId);

  // Strip Authorization and secret subprotocols before forwarding to the DO.
  const doHeaders = new Headers({
    Upgrade: "websocket",
    "X-Relay-Role": role,
    "X-Relay-Host-Hash": hostHash,
    "X-Relay-Stream-Id": streamId,
    "X-Relay-Max-Streams-Per-Host": resolveLimit(env.MAX_STREAMS_PER_HOST, DEFAULT_MAX_STREAMS_PER_HOST),
    "X-Relay-Max-Total-Streams": resolveLimit(env.MAX_TOTAL_STREAMS, DEFAULT_MAX_TOTAL_STREAMS),
  });
  if (protocolReply) {
    doHeaders.set("X-Relay-Protocol-Reply", protocolReply);
  }

  const doUrl = `https://relay.internal/ws/${role}/${hostHash}`;
  return stub.fetch(new Request(doUrl, { method: "GET", headers: doHeaders }));
}

export default {
  fetch: handleFetch,
};
