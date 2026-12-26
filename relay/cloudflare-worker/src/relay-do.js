/**
 * Blind WebSocket relay Durable Object (hs-relay/1) for homeserver_2026.
 *
 * Uses the Cloudflare Workers WebSocket Hibernation API so idle sockets do not
 * consume active CPU/memory billing. Forwards opaque text/binary frames verbatim
 * without inspecting, modifying, or logging payloads.
 */

export const MAX_FRAME_BYTES = 65536; // 64 KiB
export const DEFAULT_MAX_STREAMS_PER_HOST = 16;
export const DEFAULT_MAX_TOTAL_STREAMS = 128;
export const GLOBAL_QUOTA_DO_NAME = "global:stream-counter";
export const DEFAULT_STREAM_ID = "default";

const STREAM_ID_RE = /^[A-Za-z0-9._-]{1,64}$/;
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

function parsePositiveInt(raw, fallback) {
  const n = Number.parseInt(String(raw ?? ""), 10);
  return Number.isFinite(n) && n > 0 ? n : fallback;
}

function frameByteLength(message) {
  if (typeof message === "string") {
    return TEXT_ENCODER.encode(message).byteLength;
  }
  if (message instanceof ArrayBuffer) {
    return message.byteLength;
  }
  if (ArrayBuffer.isView(message)) {
    return message.byteLength;
  }
  return -1;
}

function safeClose(ws, code, reason) {
  try {
    ws.close(code, reason);
  } catch {
    // Socket may already be closing/closed.
  }
}

function readAttachment(ws) {
  try {
    const data = ws.deserializeAttachment?.();
    if (data && typeof data === "object") {
      return data;
    }
  } catch {
    // Ignore missing/invalid attachment.
  }
  return {};
}

function writeAttachment(ws, data) {
  try {
    ws.serializeAttachment?.(data);
  } catch {
    // Non-fatal in minimal test doubles.
  }
}

export function normalizeStreamId(raw) {
  if (!raw) return DEFAULT_STREAM_ID;
  const s = String(raw).trim();
  if (!s) return DEFAULT_STREAM_ID;
  if (!STREAM_ID_RE.test(s)) return null;
  return s;
}

export class RelayHub {
  constructor(state, env, runtime = {}) {
    this.state = state;
    this.env = env || {};
    this._WebSocketPair = runtime.WebSocketPairImpl || globalThis.WebSocketPair;
    this._makeUpgradeResponse =
      runtime.makeUpgradeResponse ||
      ((clientSocket, headers) => new Response(null, { status: 101, webSocket: clientSocket, headers }));
  }

  _limits(request) {
    const maxPerHost = parsePositiveInt(
      request?.headers.get("X-Relay-Max-Streams-Per-Host") ?? this.env.MAX_STREAMS_PER_HOST,
      DEFAULT_MAX_STREAMS_PER_HOST,
    );
    const maxTotal = parsePositiveInt(
      request?.headers.get("X-Relay-Max-Total-Streams") ?? this.env.MAX_TOTAL_STREAMS,
      DEFAULT_MAX_TOTAL_STREAMS,
    );
    return { maxPerHost, maxTotal };
  }

  async _handleGlobalQuota(request) {
    if (request.method !== "POST") {
      return jsonResponse({ error: "method_not_allowed" }, 405);
    }
    let payload;
    try {
      payload = await request.json();
    } catch {
      return jsonResponse({ error: "invalid_json" }, 400);
    }
    const hostHash = String(payload?.hostHash || "");
    const count = Number.parseInt(String(payload?.count ?? ""), 10);
    const maxTotal = parsePositiveInt(payload?.maxTotal, DEFAULT_MAX_TOTAL_STREAMS);
    const checkOnly = Boolean(payload?.reserve);
    if (!hostHash || !Number.isFinite(count) || count < 0) {
      return jsonResponse({ error: "invalid_quota_request" }, 400);
    }

    const stored = (await this.state.storage.get("hostCounts")) || {};
    const counts = typeof stored === "object" && stored !== null ? { ...stored } : {};
    let otherTotal = 0;
    for (const [k, v] of Object.entries(counts)) {
      if (k !== hostHash && Number.isFinite(v) && v > 0) {
        otherTotal += v;
      }
    }
    const nextTotal = otherTotal + count;
    if (checkOnly && nextTotal > maxTotal) {
      return jsonResponse({ ok: false, total: otherTotal, maxTotal }, 429);
    }
    if (count === 0) {
      delete counts[hostHash];
    } else {
      counts[hostHash] = count;
    }
    await this.state.storage.put("hostCounts", counts);
    return jsonResponse({ ok: true, total: nextTotal, maxTotal }, 200);
  }

  _activeSockets(tag, excludeWs = null) {
    const sockets = this.state.getWebSockets(tag) || [];
    return sockets.filter((s) => s !== excludeWs && s.readyState !== 2 && s.readyState !== 3);
  }

  async _syncGlobalCount(hostHash, count, maxTotal, reserve) {
    const ns = this.env?.RELAY_HUB;
    if (!ns || !hostHash) {
      return { ok: count <= maxTotal };
    }
    const quotaId = ns.idFromName(GLOBAL_QUOTA_DO_NAME);
    const quotaStub = ns.get(quotaId);
    const resp = await quotaStub.fetch(
      new Request("https://relay.internal/__internal/quota/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ hostHash, count, maxTotal, reserve }),
      }),
    );
    if (!resp.ok) {
      return { ok: false, status: resp.status };
    }
    return { ok: true };
  }

  _findHostForStream(streamId) {
    const hosts = this._activeSockets("host");
    for (const h of hosts) {
      if (readAttachment(h).streamId === streamId) return h;
    }
    return null;
  }

  _findClientsForStream(streamId, lastClientId = "") {
    const clients = this._activeSockets("client").filter((c) => readAttachment(c).streamId === streamId);
    if (clients.length <= 1) {
      return clients;
    }
    if (lastClientId) {
      const match = clients.find((c) => readAttachment(c).connId === lastClientId);
      if (match) return [match];
    }
    return [];
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (url.pathname === "/__internal/quota/sync") {
      return this._handleGlobalQuota(request);
    }

    if (request.method !== "GET") {
      return jsonResponse({ error: "method_not_allowed" }, 405);
    }
    if ((request.headers.get("Upgrade") || "").toLowerCase() !== "websocket") {
      return jsonResponse({ error: "upgrade_required" }, 426);
    }

    const role = (request.headers.get("X-Relay-Role") || "").toLowerCase();
    const hostHash = request.headers.get("X-Relay-Host-Hash") || "";
    const streamId = normalizeStreamId(
      request.headers.get("X-Relay-Stream-Id") ?? url.searchParams.get("stream"),
    );
    if (role !== "host" && role !== "client") {
      return jsonResponse({ error: "invalid_role" }, 400);
    }
    if (!streamId) {
      return jsonResponse({ error: "invalid_stream_id" }, 400);
    }

    const { maxPerHost, maxTotal } = this._limits(request);
    const activeClients = this._activeSockets("client");
    const activeHosts = this._activeSockets("host");
    const currentClientCount = activeClients.length;

    if (role === "client") {
      if (currentClientCount >= maxPerHost) {
        return jsonResponse({ error: "per_host_stream_limit" }, 429);
      }
      const nextCount = currentClientCount + 1;
      if (nextCount > maxTotal) {
        return jsonResponse({ error: "global_stream_limit" }, 429);
      }
      const quota = await this._syncGlobalCount(hostHash, nextCount, maxTotal, true);
      if (!quota.ok) {
        return jsonResponse({ error: "global_stream_limit" }, 429);
      }
    } else if (role === "host") {
      // Replace any stale host socket sharing the same streamId so a reconnecting
      // server recovers cleanly after a silent network drop.
      for (const existing of activeHosts) {
        if (readAttachment(existing).streamId === streamId) {
          safeClose(existing, 4000, "replaced_by_new_host");
        }
      }
    }

    if (typeof this._WebSocketPair !== "function") {
      return jsonResponse({ error: "websocket_unavailable" }, 500);
    }

    const pair = new this._WebSocketPair();
    const clientSocket = pair[0];
    const serverSocket = pair[1];
    const connId = crypto.randomUUID();

    this.state.acceptWebSocket(serverSocket, [role, `stream:${streamId}`]);
    writeAttachment(serverSocket, {
      role,
      connId,
      hostHash,
      streamId,
      lastClientId: "",
    });

    const respHeaders = new Headers();
    const protoReply = request.headers.get("X-Relay-Protocol-Reply") || "";
    if (protoReply) {
      respHeaders.set("Sec-WebSocket-Protocol", protoReply);
    }
    return this._makeUpgradeResponse(clientSocket, respHeaders);
  }

  async webSocketMessage(ws, message) {
    const size = frameByteLength(message);
    if (size < 0) {
      safeClose(ws, 1003, "unsupported_data");
      return;
    }
    if (size > MAX_FRAME_BYTES) {
      safeClose(ws, 1009, "frame_too_large");
      return;
    }

    const meta = readAttachment(ws);
    if (meta.role === "client") {
      const host = this._findHostForStream(meta.streamId || DEFAULT_STREAM_ID);
      if (!host) {
        safeClose(ws, 1013, "host_offline");
        return;
      }
      const hostMeta = readAttachment(host);
      if (hostMeta.streamId === DEFAULT_STREAM_ID && meta.connId) {
        hostMeta.lastClientId = meta.connId;
        writeAttachment(host, hostMeta);
      }
      host.send(message);
      return;
    }

    if (meta.role === "host") {
      const targets = this._findClientsForStream(meta.streamId || DEFAULT_STREAM_ID, meta.lastClientId);
      for (const client of targets) {
        client.send(message);
      }
    }
  }

  async _handleDisconnect(ws) {
    const meta = readAttachment(ws);
    if (meta.role === "client") {
      const remaining = this._activeSockets("client", ws).length;
      const maxTotal = parsePositiveInt(this.env.MAX_TOTAL_STREAMS, DEFAULT_MAX_TOTAL_STREAMS);
      await this._syncGlobalCount(meta.hostHash, remaining, maxTotal, false);
      if (meta.streamId && meta.streamId !== DEFAULT_STREAM_ID) {
        for (const host of this._activeSockets("host", ws)) {
          if (readAttachment(host).streamId === meta.streamId) {
            safeClose(host, 1001, "client_disconnected");
          }
        }
      }
    } else if (meta.role === "host") {
      const hostStream = meta.streamId || DEFAULT_STREAM_ID;
      for (const client of this._activeSockets("client", ws)) {
        const cm = readAttachment(client);
        if ((cm.streamId || DEFAULT_STREAM_ID) === hostStream) {
          safeClose(client, 1001, "host_disconnected");
        }
      }
      const remaining = this._activeSockets("client", ws).filter((client) => {
        const cm = readAttachment(client);
        return (cm.streamId || DEFAULT_STREAM_ID) !== hostStream;
      }).length;
      const maxTotal = parsePositiveInt(this.env.MAX_TOTAL_STREAMS, DEFAULT_MAX_TOTAL_STREAMS);
      await this._syncGlobalCount(meta.hostHash, remaining, maxTotal, false);
    }
  }

  async webSocketClose(ws) {
    await this._handleDisconnect(ws);
  }

  async webSocketError(ws) {
    safeClose(ws, 1011, "socket_error");
    await this._handleDisconnect(ws);
  }
}
