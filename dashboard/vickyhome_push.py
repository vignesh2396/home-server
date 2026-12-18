#!/usr/bin/env python3
"""vickyhome_push - self-contained Web Push (RFC 8291 + VAPID RFC 8292).

Implements push message encryption and VAPID authentication with the
`cryptography` package only (no pywebpush dependency). Used by the dashboard
to notify the installed Phone Remote PWA - which requires the page to be
served over HTTPS.

Public API:
    push_available()                      -> bool
    get_vapid_public_key(keys_path)        -> base64url str (creates keys on demand)
    load_subscriptions(path) / save_subscriptions(path, subs)
    add_subscription(path, sub_json)       -> (ok, message, count)
    send_push(subscription, title, body, url, vapid_private_key) -> (ok, status, err)
"""

import base64
import datetime
import json
import os
import struct
import urllib.request

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils as asym_utils
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    CRYPTO_AVAILABLE = True
except Exception:  # pragma: no cover - depends on the host packages
    CRYPTO_AVAILABLE = False

PUSH_RECORD_SIZE = 4096
PUSH_TTL = 300


def push_available():
    return CRYPTO_AVAILABLE


def b64url(data):
    return base64.urlsafe_b64encode(bytes(data)).rstrip(b"=").decode("ascii")


def b64url_decode(text):
    s = str(text or "").strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _origin_of(endpoint):
    """https://fcm.googleapis.com/send/... -> https://fcm.googleapis.com"""
    parts = urllib.request.urlparse(endpoint)
    return f"{parts.scheme}://{parts.netloc}"


def _public_bytes(public_key):
    return public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


def load_or_create_vapid_keys(keys_path):
    """Return (private_key, public_key_b64url). Creates and stores the key on first use."""
    if not CRYPTO_AVAILABLE:
        return None, ""
    if os.path.exists(keys_path):
        try:
            with open(keys_path, "rb") as f:
                priv = serialization.load_pem_private_key(f.read(), password=None)
            return priv, b64url(_public_bytes(priv.public_key()))
        except Exception:
            pass
    priv = ec.generate_private_key(ec.SECP256R1())
    os.makedirs(os.path.dirname(keys_path), exist_ok=True)
    pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    tmp = f"{keys_path}.tmp.{os.getpid()}"
    with open(tmp, "wb") as f:
        f.write(pem)
    os.chmod(tmp, 0o600)
    os.replace(tmp, keys_path)
    return priv, b64url(_public_bytes(priv.public_key()))


def load_subscriptions(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return [s for s in data if isinstance(s, dict) and s.get("endpoint")] if isinstance(data, list) else []
    except Exception:
        return []


def save_subscriptions(path, subs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(list(subs)[-20:], f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def normalize_subscription(sub_json):
    """Validate a browser PushSubscription JSON object. Returns a dict or None."""
    if not isinstance(sub_json, dict):
        return None
    endpoint = str(sub_json.get("endpoint") or "").strip()
    keys = sub_json.get("keys") or {}
    p256dh = str(keys.get("p256dh") or "").strip()
    auth = str(keys.get("auth") or "").strip()
    if not endpoint.startswith("https://") or not p256dh or not auth:
        return None
    try:
        if len(b64url_decode(p256dh)) != 65 or len(b64url_decode(auth)) < 16:
            return None
    except Exception:
        return None
    return {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}, "ts": datetime.datetime.now().isoformat(timespec="seconds")}


def add_subscription(path, sub_json):
    sub = normalize_subscription(sub_json)
    if sub is None:
        return False, "Invalid push subscription", len(load_subscriptions(path))
    subs = [s for s in load_subscriptions(path) if s.get("endpoint") != sub["endpoint"]]
    subs.append(sub)
    save_subscriptions(path, subs)
    return True, "Push subscription saved", len(subs)


def _hkdf(secret, salt, info, length):
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


def encrypt_push_payload(payload, p256dh_b64, auth_b64):
    """RFC 8291 aes128gcm encryption. Returns the full request body."""
    if not CRYPTO_AVAILABLE:
        raise RuntimeError("cryptography is not available")
    ua_public = b64url_decode(p256dh_b64)
    auth_secret = b64url_decode(auth_b64)

    as_priv = ec.generate_private_key(ec.SECP256R1())
    as_public = _public_bytes(as_priv.public_key())
    ua_pub_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    shared = as_priv.exchange(ec.ECDH(), ua_pub_key)

    salt = os.urandom(16)
    # IKM = HKDF(auth_secret, ecdh_secret, "WebPush: info" || 0x00 || ua_public || as_public)
    key_info = b"WebPush: info\x00" + ua_public + as_public
    ikm = _hkdf(shared, auth_secret, key_info, 32)
    cek = _hkdf(ikm, salt, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(ikm, salt, b"Content-Encoding: nonce\x00", 12)

    ciphertext = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    header = salt + struct.pack(">I", PUSH_RECORD_SIZE) + bytes([len(as_public)]) + as_public
    return header + ciphertext


def build_vapid_authorization(endpoint, vapid_priv, subject="mailto:admin@vickyhome.local"):
    """RFC 8292 Authorization header value: vapid t=<jwt>, k=<public key>."""
    if not CRYPTO_AVAILABLE or vapid_priv is None:
        return ""
    header = b64url(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
    claims = b64url(json.dumps({
        "aud": _origin_of(endpoint),
        "exp": int(datetime.datetime.now(datetime.timezone.utc).timestamp()) + 12 * 3600,
        "sub": subject,
    }).encode())
    signing_input = f"{header}.{claims}".encode()
    der_sig = vapid_priv.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = asym_utils.decode_dss_signature(der_sig)
    jwt = f"{header}.{claims}.{b64url(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f"vapid t={jwt}, k={b64url(_public_bytes(vapid_priv.public_key()))}"


def send_push(subscription, title, body, url="/", vapid_priv=None, timeout=10):
    """POST an encrypted notification to the subscription endpoint.

    Returns (ok, http_status, error). The caller should drop the subscription on
    404/410 (expired).
    """
    if not CRYPTO_AVAILABLE:
        return False, 0, "cryptography not installed"
    endpoint = subscription.get("endpoint", "")
    keys = subscription.get("keys") or {}
    payload = json.dumps({"title": title, "body": body, "url": url}).encode("utf-8")
    try:
        encrypted = encrypt_push_payload(payload, keys.get("p256dh", ""), keys.get("auth", ""))
    except Exception as e:
        return False, 0, f"encrypt failed ({e})"
    headers = {
        "TTL": str(PUSH_TTL),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "Urgency": "high",
    }
    auth = build_vapid_authorization(endpoint, vapid_priv)
    if auth:
        headers["Authorization"] = auth
    req = urllib.request.Request(endpoint, data=encrypted, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return True, resp.status, None
    except urllib.error.HTTPError as e:
        return False, e.code, f"HTTP {e.code}"
    except Exception as e:
        return False, 0, str(e)
