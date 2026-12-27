"""The only code that calls a push service, to send the 8 AM note to an iPhone (docs/architecture.md, Overnight, then
the 8 AM note; build plan, Spike log 19).

A note is a Web Push message (RFC 8030): its text is encrypted for the phone with the two keys the phone gave when it
signed up (RFC 8291, `aes128gcm`), so Apple carries it without reading it, and the request is signed with the push
signing key (VAPID, RFC 8292): a token naming the push service, lasting 12 hours, with a contact address at
example.com, as Apple asks. Only Apple's push service is called, at the address the phone gave, and only over https.

The signing key is read from a file only root can open, by the 8:00 sender alone (`services/note.py`). Nothing here
logs or raises the phone's address, its keys, the key or the note: an error names the push service's host and status.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import struct
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HOSTS = frozenset({"web.push.apple.com"})
CONTACT = "mailto:fleur@example.com"
TOKEN_HOURS = 12  # Apple: at most a day
RECORD = 4096  # one record holds the whole note
NOTE_BYTES_MAX = 3000  # well inside Apple's 4 KB
TTL = 4 * 3600  # seconds Apple keeps a note for a phone that is off: a morning's note means nothing by noon
SECONDS = 20
PAGE = re.compile(r"\/[a-z]{0,20}(\?from=note)?(#c_[0-9a-f]{20})?")  # as PAGE in owner_files/sw.js


class PushError(Exception):
    """A note couldn't be sent. The words are ours: a host and a status, never an address or a key."""


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def encrypt(
    plain: bytes,
    p256dh: bytes,
    auth: bytes,
    salt: bytes | None = None,
    server_key: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """RFC 8291: the note as one aes128gcm record, for the phone whose public key is `p256dh` and secret `auth`. A new
    salt and a new server key each time; the two are given only by the RFC's own test."""
    if len(p256dh) != 65 or len(auth) != 16:
        raise PushError("a phone's keys are 65 and 16 bytes")
    if len(plain) > NOTE_BYTES_MAX:
        raise PushError("the note is too long")
    salt = os.urandom(16) if salt is None else salt
    server_key = ec.generate_private_key(ec.SECP256R1()) if server_key is None else server_key
    phone = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    ours = server_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    shared = server_key.exchange(ec.ECDH(), phone)
    ikm = _hkdf(auth, shared, b"WebPush: info\x00" + p256dh + ours, 32)
    key = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    sealed = AESGCM(key).encrypt(nonce, plain + b"\x02", None)  # \x02: the last record, no padding
    return salt + struct.pack("!IB", RECORD, len(ours)) + ours + sealed


def token(key: ec.EllipticCurvePrivateKey, audience: str, now: float) -> str:
    """RFC 8292: a JWT signed with ES256, naming the push service and our contact, lasting TOKEN_HOURS."""
    head = b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = {"aud": audience, "exp": int(now) + TOKEN_HOURS * 3600, "sub": CONTACT}
    body = b64(json.dumps(claims, separators=(",", ":")).encode())
    r, s = decode_dss_signature(key.sign(f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256())))
    return f"{head}.{body}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def public_key(key: ec.EllipticCurvePrivateKey) -> str:
    return b64(
        key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
    )


def load_key(path) -> ec.EllipticCurvePrivateKey:
    try:
        with open(path, "rb") as file:
            key = serialization.load_pem_private_key(file.read(), password=None)
    except (OSError, ValueError):
        raise PushError("the push signing key couldn't be read") from None
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        raise PushError("the push signing key isn't a P-256 key")
    return key


def check_endpoint(endpoint: str) -> str:
    """The push service's host, when the address is Apple's over https with nothing odd in it."""
    parts = urlsplit(endpoint) if isinstance(endpoint, str) and len(endpoint) <= 1024 else None
    if (
        parts is None
        or parts.scheme != "https"
        or parts.hostname not in HOSTS
        or parts.port is not None
        or parts.username is not None
        or parts.password is not None
        or parts.netloc != parts.hostname
    ):
        raise PushError("not a push service we send to")
    return parts.hostname


# A request to the push service: url, body and headers, to the status
Post = Callable[[str, bytes, dict[str, str]], int]


def post(url: str, body: bytes, headers: dict[str, str]) -> int:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=SECONDS) as answer:
            return answer.status
    except urllib.error.HTTPError as answer:
        return answer.code
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0  # no answer


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@dataclass(frozen=True)
class Pusher:
    """Sends one note to one phone. `send` gives the push service's status: 201 is sent, 404 and 410 mean the phone
    is gone, 0 means no answer."""

    key: ec.EllipticCurvePrivateKey
    post_to: Post = post
    clock: Callable[[], float] = time.time

    def send(self, endpoint: str, p256dh: str, auth: str, title: str, text: str, url: str = "/") -> int:
        """`url` is the page of her site a tap opens: a path only, which the phone's helper checks again."""
        host = check_endpoint(endpoint)
        if not PAGE.fullmatch(url):
            raise PushError("a tap opens only a page of her own site")
        try:
            phone, secret = unb64(p256dh), unb64(auth)
        except ValueError:
            raise PushError("a phone's keys aren't base64") from None
        note = json.dumps({"title": title[:60], "body": text[:300], "url": url}, ensure_ascii=False).encode()
        body = encrypt(note, phone, secret)
        headers = {
            "Authorization": f"vapid t={token(self.key, f'https://{host}', self.clock())}, k={public_key(self.key)}",
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(TTL),
            "Urgency": "normal",
        }
        return self.post_to(endpoint, body, headers)
