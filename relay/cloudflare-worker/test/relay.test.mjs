import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { MAX_FRAME_BYTES, RelayHub } from "../src/relay-do.js";
import { handleFetch, sha256Hex } from "../src/worker.js";

class MockWebSocket {
  constructor() {
    this.readyState = 1; // OPEN
    this.sent = [];
    this.closed = null;
    this.accepted = false;
    this.attachment = null;
    this.peer = null;
  }

  accept() {
    this.accepted = true;
  }

  send(data) {
    if (this.readyState !== 1) {
      throw new Error("Socket not open");
    }
    this.sent.push(data);
  }

  close(code = 1000, reason = "") {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.closed = { code, reason };
  }

  serializeAttachment(data) {
    this.attachment = JSON.parse(JSON.stringify(data));
  }

  deserializeAttachment() {
    return this.attachment ? JSON.parse(JSON.stringify(this.attachment)) : null;
  }
}

function createMockWebSocketPair() {
  return class MockWebSocketPair {
    constructor() {
      const client = new MockWebSocket();
      const server = new MockWebSocket();
      client.peer = server;
      server.peer = client;
      this[0] = client;
      this[1] = server;
    }
  };
}

class MockStorage {
  constructor() {
    this._map = new Map();
  }

  async get(key) {
    return this._map.has(key) ? structuredClone(this._map.get(key)) : undefined;
  }

  async put(key, value) {
    this._map.set(key, structuredClone(value));
  }
}

class MockDurableObjectState {
  constructor() {
    this.storage = new MockStorage();
    this._sockets = [];
  }

  acceptWebSocket(ws, tags = []) {
    ws.accepted = true;
    this._sockets.push({ ws, tags: [...tags] });
  }

  getWebSockets(tag) {
    return this._sockets
      .filter((entry) => entry.ws.readyState !== 3)
      .filter((entry) => (!tag ? true : entry.tags.includes(tag)))
      .map((entry) => entry.ws);
  }
}

class MockUpgradeResponse {
  constructor(status, webSocket, headers) {
    this.status = status;
    this.webSocket = webSocket;
    this.headers = headers;
  }
}

function createTestEnv(overrides = {}) {
  const seenDoNames = [];
  const instances = new Map();
  const WebSocketPairImpl = createMockWebSocketPair();

  const env = {
    RELAY_TOKEN: "super-secret-relay-token",
    MAX_STREAMS_PER_HOST: "16",
    MAX_TOTAL_STREAMS: "128",
    ...overrides,
  };

  const namespace = {
    idFromName(name) {
      seenDoNames.push(name);
      return name;
    },
    get(id) {
      if (!instances.has(id)) {
        const state = new MockDurableObjectState();
        const hub = new RelayHub(state, env, {
          WebSocketPairImpl,
          makeUpgradeResponse: (clientSocket, headers) => new MockUpgradeResponse(101, clientSocket, headers),
        });
        instances.set(id, { hub, state });
      }
      return instances.get(id).hub;
    },
  };

  env.RELAY_HUB = namespace;
  return { env, seenDoNames, instances };
}

function wsRequest(url, headers = {}) {
  return new Request(url, {
    method: "GET",
    headers: {
      Upgrade: "websocket",
      ...headers,
    },
  });
}

describe("homeserver blind relay (hs-relay/1)", () => {
  it("serves GET /healthz with protocol metadata and rejects wrong methods/paths", async () => {
    const { env } = createTestEnv();
    const res = await handleFetch(new Request("https://relay.example/healthz"), env);
    assert.equal(res.status, 200);
    assert.equal(res.headers.get("Cache-Control"), "no-store");
    assert.deepEqual(await res.json(), { ok: true, protocol: "hs-relay/1" });

    const badMethod = await handleFetch(new Request("https://relay.example/healthz", { method: "POST" }), env);
    assert.equal(badMethod.status, 405);

    const notFound = await handleFetch(new Request("https://relay.example/nope"), env);
    assert.equal(notFound.status, 404);

    const noUpgrade = await handleFetch(
      new Request("https://relay.example/ws/client/home1", {
        headers: { Authorization: `Bearer ${env.RELAY_TOKEN}` },
      }),
      env,
    );
    assert.equal(noUpgrade.status, 426);
  });

  it("fails closed when RELAY_TOKEN is unset unless ALLOW_UNAUTH_LOCAL=1", async () => {
    const closed = createTestEnv({ RELAY_TOKEN: "" });
    const res503 = await handleFetch(wsRequest("https://relay.example/ws/host/home1"), closed.env);
    assert.equal(res503.status, 503);

    const local = createTestEnv({ RELAY_TOKEN: "", ALLOW_UNAUTH_LOCAL: "1" });
    const res101 = await handleFetch(wsRequest("https://relay.example/ws/host/home1"), local.env);
    assert.equal(res101.status, 101);
  });

  it("enforces constant-time bearer & subprotocol auth and forbids URL query tokens", async () => {
    const { env } = createTestEnv();

    const missing = await handleFetch(wsRequest("https://relay.example/ws/host/home1"), env);
    assert.equal(missing.status, 401);

    const wrong = await handleFetch(
      wsRequest("https://relay.example/ws/host/home1", { Authorization: "Bearer wrong-token" }),
      env,
    );
    assert.equal(wrong.status, 401);

    for (const param of ["token", "auth", "relay_token", "access_token", "bearer"]) {
      const qRes = await handleFetch(
        wsRequest(`https://relay.example/ws/host/home1?${param}=${env.RELAY_TOKEN}`),
        env,
      );
      assert.equal(qRes.status, 400);
    }

    const okBearer = await handleFetch(
      wsRequest("https://relay.example/ws/host/home1", { Authorization: `Bearer ${env.RELAY_TOKEN}` }),
      env,
    );
    assert.equal(okBearer.status, 101);

    const okSubproto = await handleFetch(
      wsRequest("https://relay.example/ws/client/home1", {
        "Sec-WebSocket-Protocol": `hs-relay.v1, bearer.${env.RELAY_TOKEN}`,
      }),
      env,
    );
    assert.equal(okSubproto.status, 101);
    assert.equal(okSubproto.headers.get("Sec-WebSocket-Protocol"), "hs-relay.v1");
  });

  it("routes each hostId to a Durable Object keyed by its SHA-256 hash", async () => {
    const { env, seenDoNames } = createTestEnv();
    const expectedHash = await sha256Hex("my-home-node");

    const badHost = await handleFetch(
      wsRequest("https://relay.example/ws/host/bad%20host!", { Authorization: `Bearer ${env.RELAY_TOKEN}` }),
      env,
    );
    assert.equal(badHost.status, 400);

    const res = await handleFetch(
      wsRequest("https://relay.example/ws/host/my-home-node", { Authorization: `Bearer ${env.RELAY_TOKEN}` }),
      env,
    );
    assert.equal(res.status, 101);
    assert.ok(seenDoNames.includes(expectedHash));
    assert.ok(!seenDoNames.includes("my-home-node"));
  });

  it("forwards opaque text and binary frames verbatim host <-> client", async () => {
    const { env, instances } = createTestEnv();
    const auth = { Authorization: `Bearer ${env.RELAY_TOKEN}` };

    const hostRes = await handleFetch(wsRequest("https://relay.example/ws/host/node-a", auth), env);
    const clientRes = await handleFetch(wsRequest("https://relay.example/ws/client/node-a", auth), env);
    assert.equal(hostRes.status, 101);
    assert.equal(clientRes.status, 101);

    const hostHash = await sha256Hex("node-a");
    const { hub } = instances.get(hostHash);
    const hostServerWs = hostRes.webSocket.peer;
    const clientServerWs = clientRes.webSocket.peer;

    const opaqueBytes = new Uint8Array([0x00, 0xff, 0x13, 0x37, 0xaa, 0x55]);
    await hub.webSocketMessage(clientServerWs, "opaque-text-frame");
    await hub.webSocketMessage(clientServerWs, opaqueBytes);
    assert.deepEqual(hostServerWs.sent, ["opaque-text-frame", opaqueBytes]);

    await hub.webSocketMessage(hostServerWs, "host-reply-opaque");
    assert.deepEqual(clientServerWs.sent, ["host-reply-opaque"]);
  });

  it("isolates paired streams via ?stream=<id>", async () => {
    const { env, instances } = createTestEnv();
    const auth = { Authorization: `Bearer ${env.RELAY_TOKEN}` };
    const hostRes = await handleFetch(wsRequest("https://relay.example/ws/host/node-s", auth), env);
    const c1 = await handleFetch(wsRequest("https://relay.example/ws/client/node-s?stream=s1", auth), env);
    const c2 = await handleFetch(wsRequest("https://relay.example/ws/client/node-s?stream=s2", auth), env);
    const h1 = await handleFetch(wsRequest("https://relay.example/ws/host/node-s?stream=s1", auth), env);
    const h2 = await handleFetch(wsRequest("https://relay.example/ws/host/node-s?stream=s2", auth), env);
    assert.equal(hostRes.status, 101);

    const { hub } = instances.get(await sha256Hex("node-s"));
    await hub.webSocketMessage(c1.webSocket.peer, "for-s1");
    await hub.webSocketMessage(c2.webSocket.peer, "for-s2");
    assert.deepEqual(h1.webSocket.peer.sent, ["for-s1"]);
    assert.deepEqual(h2.webSocket.peer.sent, ["for-s2"]);

    await hub.webSocketMessage(h1.webSocket.peer, "reply-s1");
    assert.deepEqual(c1.webSocket.peer.sent, ["reply-s1"]);
    assert.deepEqual(c2.webSocket.peer.sent, []);

    // Client on an unmatched stream must NOT fall back to the default host.
    const orphan = await handleFetch(wsRequest("https://relay.example/ws/client/node-s?stream=orphan", auth), env);
    await hub.webSocketMessage(orphan.webSocket.peer, "must-not-hit-default");
    assert.equal(orphan.webSocket.peer.closed?.code, 1013);
    assert.deepEqual(hostRes.webSocket.peer.sent, []);

    // Disconnecting the default host must NOT close unrelated ?stream=<id> clients.
    hostRes.webSocket.peer.close(1000, "default-restart");
    await hub.webSocketClose(hostRes.webSocket.peer);
    assert.equal(c1.webSocket.peer.closed, null);
    assert.equal(c2.webSocket.peer.closed, null);
  });

  it("enforces per-host and global stream caps and frees slots on disconnect", async () => {
    const { env, instances } = createTestEnv({ MAX_STREAMS_PER_HOST: "2", MAX_TOTAL_STREAMS: "3" });
    const auth = { Authorization: `Bearer ${env.RELAY_TOKEN}` };

    const a1 = await handleFetch(wsRequest("https://relay.example/ws/client/host-a", auth), env);
    const a2 = await handleFetch(wsRequest("https://relay.example/ws/client/host-a", auth), env);
    const a3 = await handleFetch(wsRequest("https://relay.example/ws/client/host-a", auth), env);
    assert.equal(a1.status, 101);
    assert.equal(a2.status, 101);
    assert.equal(a3.status, 429);

    const b1 = await handleFetch(wsRequest("https://relay.example/ws/client/host-b", auth), env);
    const b2 = await handleFetch(wsRequest("https://relay.example/ws/client/host-b", auth), env);
    assert.equal(b1.status, 101);
    assert.equal(b2.status, 429); // Global total = 3 reached (a1, a2, b1)

    const { hub: hubA } = instances.get(await sha256Hex("host-a"));
    a1.webSocket.peer.close(1000, "bye");
    await hubA.webSocketClose(a1.webSocket.peer);

    const b2Retry = await handleFetch(wsRequest("https://relay.example/ws/client/host-b", auth), env);
    assert.equal(b2Retry.status, 101);
  });

  it("closes sender with 1009 on oversize frames and allows exact 64 KiB boundary", async () => {
    const { env, instances } = createTestEnv();
    const auth = { Authorization: `Bearer ${env.RELAY_TOKEN}` };
    const hostRes = await handleFetch(wsRequest("https://relay.example/ws/host/node-size", auth), env);
    const clientRes = await handleFetch(wsRequest("https://relay.example/ws/client/node-size", auth), env);
    const { hub } = instances.get(await sha256Hex("node-size"));

    const exact = new Uint8Array(MAX_FRAME_BYTES);
    await hub.webSocketMessage(clientRes.webSocket.peer, exact);
    assert.equal(hostRes.webSocket.peer.sent.length, 1);
    assert.equal(hostRes.webSocket.peer.sent[0].byteLength, MAX_FRAME_BYTES);

    const oversize = "x".repeat(MAX_FRAME_BYTES + 1);
    await hub.webSocketMessage(clientRes.webSocket.peer, oversize);
    assert.equal(clientRes.webSocket.peer.closed?.code, 1009);
    assert.equal(hostRes.webSocket.peer.sent.length, 1);
  });

  it("handles clean disconnect cleanup, offline host, and stale host replacement", async () => {
    const { env, instances } = createTestEnv();
    const auth = { Authorization: `Bearer ${env.RELAY_TOKEN}` };

    const lonelyClient = await handleFetch(wsRequest("https://relay.example/ws/client/node-dc", auth), env);
    const { hub } = instances.get(await sha256Hex("node-dc"));
    await hub.webSocketMessage(lonelyClient.webSocket.peer, "ping");
    assert.equal(lonelyClient.webSocket.peer.closed?.code, 1013);

    const h1 = await handleFetch(wsRequest("https://relay.example/ws/host/node-dc", auth), env);
    const c1 = await handleFetch(wsRequest("https://relay.example/ws/client/node-dc", auth), env);
    const h2 = await handleFetch(wsRequest("https://relay.example/ws/host/node-dc", auth), env);
    assert.equal(h1.webSocket.peer.closed?.code, 4000);

    // Disconnecting a client keeps the host open.
    c1.webSocket.peer.close(1000, "done");
    await hub.webSocketClose(c1.webSocket.peer);
    assert.equal(h2.webSocket.peer.closed, null);

    // Disconnecting the host closes connected clients with 1001.
    const c2 = await handleFetch(wsRequest("https://relay.example/ws/client/node-dc", auth), env);
    h2.webSocket.peer.close(1000, "restart");
    await hub.webSocketClose(h2.webSocket.peer);
    assert.equal(c2.webSocket.peer.closed?.code, 1001);
  });
});
