# Blind WebSocket Relay Deployment Guide (`hs-relay/1`)

This directory contains an **opt-in**, zero-dependency Cloudflare Workers + Durable Objects blind WebSocket relay and a standalone Python loopback client for `homeserver_2026`.

> **Tailscale remains the default primary access path.** Enabling this relay is completely optional and does **not** modify `install.sh`, `dashboard/`, `telegram-bot/`, `systemd/`, or the 1 GB lean-server footprint.

## Architecture

```text
Remote client (wss://)
    │  Authorization: Bearer <RELAY_TOKEN>
    │  (or Sec-WebSocket-Protocol: hs-relay.v1, bearer.<RELAY_TOKEN>)
    ▼
Cloudflare Worker  (relay/cloudflare-worker/src/worker.js)
    │  Routes /ws/host/:hostId and /ws/client/:hostId
    │  to DO idFromName(sha256(hostId))
    ▼
Durable Object: RelayHub  (SQLite-backed, WebSocket Hibernation API)
    │  Enforces stream caps + 64 KiB frame limit
    │  Forwards opaque frames verbatim (zero inspection, zero payload logs)
    ▲
Outbound wss:// reverse tunnel
    │
relay/home_server_relay_client.py  (Python stdlib only)
    │  Strict allowlist + size bounds + 2s → 60s exponential backoff
    ▼
127.0.0.1:8765  (Phone Remote API / PWA)
```

## Security Posture

- **Keep Phone Remote token auth enabled!** `RELAY_TOKEN` authenticates the tunnel *to the relay*; it does **not** replace `phone_control.token` in `dashboard_config.json`. Enabling `"require_header_token": true` in `dashboard_config.json` is strongly recommended so dashboard tokens are never sent in URL queries.
- **Never put `RELAY_TOKEN` in URL query strings or CLI arguments.** The Worker actively rejects auth-like query parameters (`?token=`, `?auth=`, `?relay_token=`, etc.) with HTTP `400`.
- **Fail-closed by default.** If `RELAY_TOKEN` is unset on the Worker, all `/ws/*` upgrades return HTTP `503` unless `ALLOW_UNAUTH_LOCAL="1"` is explicitly set for local development.
- **Default loopback allowlist is read-only least-privilege.** `/api/config`, `/api/logs`, `/api/events/*`, `/api/alert/*`, and `/api/push/*` are excluded from `home_server_relay_client.py` by default.
- **Multi-client isolation.** When multiple clients access the same `hostId` concurrently, use a dedicated `?stream=<id>` pairing ID per client/host pair (or end-to-end encrypt opaque payloads above the relay).

## Prerequisites

- Node.js `>= 20` (for local tests and `wrangler` CLI)
- A Cloudflare account (Workers Free Plan supports SQLite-backed Durable Objects and WebSocket Hibernation)

## 1. Run Local Unit Tests First

From the repository root:

```powershell
# Worker + Durable Object tests (zero npm dependencies)
node --test relay/cloudflare-worker/test/relay.test.mjs

# Python relay client tests (zero pip dependencies)
python -m unittest tests.test_relay_client -v
```

## 2. Manual Cloudflare Deployment

All cloud steps are manual and intentionally excluded from automation.

```bash
cd relay/cloudflare-worker
cp wrangler.toml.example wrangler.toml

# Sign in to your Cloudflare account
npx wrangler login

# Generate a strong random token (store safely on your home server; do not commit)
# Example: openssl rand -hex 32
npx wrangler secret put RELAY_TOKEN

# Deploy the Worker and SQLite-backed RelayHub Durable Object
npx wrangler deploy
```

Note the deployed URL printed by Wrangler, e.g. `https://homeserver-blind-relay.<subdomain>.workers.dev` (corresponding WebSocket base URL: `wss://homeserver-blind-relay.<subdomain>.workers.dev`).

> Do **not** commit `wrangler.toml` or any file containing `RELAY_TOKEN`.

## 3. Smoke Tests

Replace `<WORKER_HOST>` with your deployed hostname:

```bash
# 1. Health check -> {"ok":true,"protocol":"hs-relay/1"}
curl -sS https://<WORKER_HOST>/healthz

# 2. Unauthenticated WebSocket upgrade must fail closed (401 when RELAY_TOKEN is set, 503 if unset)
curl -i -sS \
  -H "Connection: Upgrade" \
  -H "Upgrade: websocket" \
  -H "Sec-WebSocket-Version: 13" \
  -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
  https://<WORKER_HOST>/ws/client/smoke-test

# 3. Token in URL query string must be rejected with 400
curl -i -sS \
  -H "Connection: Upgrade" \
  -H "Upgrade: websocket" \
  -H "Sec-WebSocket-Version: 13" \
  -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
  "https://<WORKER_HOST>/ws/client/smoke-test?token=should-fail"
```

## 4. Run the Opt-In Python Relay Client

Store the token in a `0600` file (or export `RELAY_TOKEN` in the process environment):

```bash
chmod 600 ~/.config/vickyhome-relay.token

python3 relay/home_server_relay_client.py \
  --relay-url wss://<WORKER_HOST> \
  --host-id my-home-server \
  --token-file ~/.config/vickyhome-relay.token \
  --local-port 8765
```

To allow safe display-control POST routes (opt-in), pass e.g. `--allow-post /api/page,/api/rotate/set`.

## 5. Rollback & Rotation

- **Rotate `RELAY_TOKEN`:** run `npx wrangler secret put RELAY_TOKEN`, update `~/.config/vickyhome-relay.token`, and restart the Python client.
- **Rollback Worker deployment:**
  ```bash
  cd relay/cloudflare-worker
  npx wrangler deployments list
  npx wrangler rollback
  ```
- **Disable completely:** stop `home_server_relay_client.py` (Tailscale and local Phone Remote continue unaffected) and optionally run `npx wrangler delete`.

## Cloudflare Free Tier Notes

- **SQLite-backed Durable Objects** (`new_sqlite_classes = ["RelayHub"]` in `wrangler.toml.example`) are required for the Free Plan.
- **WebSocket Hibernation API** (`state.acceptWebSocket`, `webSocketMessage`, `webSocketClose`) allows idle tunnel sockets to hibernate instead of billing active duration.
- **Frame & stream caps:** default `MAX_STREAMS_PER_HOST = 16`, `MAX_TOTAL_STREAMS = 128`, and `64 KiB` max frame size protect free-tier CPU/memory quotas. Oversized frames close the sender with WebSocket code `1009`.
- **Daily limits:** Cloudflare Free Plan quotas apply to Worker requests, Durable Object requests, and WebSocket message volume. Check your Cloudflare dashboard if you raise stream limits or serve frequent `/api/preview` polling.
