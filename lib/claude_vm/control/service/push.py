"""A push for one subscription as one request: its message encrypted as RFC 8291 has it (RFC 8188's aes128gcm, one
record) and signed for its push service by RFC 8292's VAPID, sent by sent over HTTPS to a known push service's host
alone; and the signing key made, root's, as the service's credential (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import base64
import json
import os
import re
import struct
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from claude_vm.control import names

if TYPE_CHECKING:
    import ssl

RECORD: Final = 4096
MOST: Final = 3993
POINT: Final = 65
AUTH: Final = 16
SALT: Final = 16
TAG: Final = 16
LIFETIME: Final = 12 * 3600
TTL: Final = 12 * 3600
URGENCY: Final = "high"
CODING: Final = "aes128gcm"
LAST: Final = b"\x02"
INFO: Final = b"WebPush: info\x00"
CEK: Final = b"Content-Encoding: aes128gcm\x00"
NONCE: Final = b"Content-Encoding: nonce\x00"
HEAD: Final = {"typ": "JWT", "alg": "ES256"}
BASE64URL: Final = re.compile(r"(?:[A-Za-z0-9_-]{4})*(?:[A-Za-z0-9_-]{2,3})?")
X962: Final = (serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
HOSTS: Final = frozenset({"fcm.googleapis.com"})
DOMAINS: Final = (".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
ENDPOINT: Final = re.compile(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){1,8}[a-z]{2,63}/[!-~]{1,2000}")
NOT_HTTPS: Final = "an endpoint that is not https"
PORTED: Final = "an endpoint on a port of its own"
USERED: Final = "an endpoint naming a user"
UNKNOWN: Final = "an endpoint of no push service this controller sends to"
UNFORMED: Final = "no endpoint's form"
REDIRECT: Final = "a redirect, never followed"
AGENT: Final = "agent-warehouse"
CONNECT: Final = 5.0
READ: Final = 10.0
DEADLINE: Final = 20.0
ANSWER_MOST: Final = 64 * 1024
CREDS: Final = ("systemd-creds",)
KEY_FILE: Final = 0o600


class Unfit(ValueError):
    """A subscription's key, a message or a signing key that no push can be made with."""


class Unsent(Unfit):
    """An endpoint no push is sent to, or an answer that would send it on, said in a few words of this module's."""


@dataclass(frozen=True)
class Subscription:
    """Where a push goes, as a browser's push manager made it: the push service's endpoint, the browser's P-256 key
    (an uncompressed point of POINT octets) and its authentication secret of AUTH octets."""

    endpoint: str
    key: bytes
    auth: bytes


@dataclass(frozen=True)
class Request:
    """One POST to a push service: its URL, its headers and its encrypted body."""

    url: str
    headers: Mapping[str, str]
    body: bytes


Send = Callable[[Request], Awaitable[int]]


def b64u(data: bytes) -> str:
    """data as base64url with no padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64u(text: str) -> bytes:
    """The octets text holds as base64url with no padding; Unfit where it is not that."""
    if not BASE64URL.fullmatch(text):
        raise Unfit("not base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def point(key: bytes) -> ec.EllipticCurvePublicKey:
    """The P-256 public key key is the uncompressed point of; Unfit otherwise."""
    if len(key) != POINT:
        raise Unfit("not an uncompressed P-256 point")
    try:
        return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
    except ValueError:
        raise Unfit("not a point of P-256") from None


def _derived(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def coded(plain: bytes, ikm: bytes, salt: bytes, keyid: bytes = b"") -> bytes:
    """plain in RFC 8188's aes128gcm content coding as one record of RECORD octets, keyed by ikm and salt, padded by the
    last record's delimiter alone; Unfit where it would take more than one record."""
    if len(plain) + len(LAST) + TAG > RECORD:
        raise Unfit("a message longer than one record")
    sealed = AESGCM(_derived(salt, ikm, CEK, 16)).encrypt(_derived(salt, ikm, NONCE, 12), plain + LAST, None)
    return salt + struct.pack("!IB", RECORD, len(keyid)) + keyid + sealed


def encrypted(
    plain: bytes,
    subscription: Subscription,
    sender: ec.EllipticCurvePrivateKey | None = None,
    salt: bytes | None = None,
) -> bytes:
    """plain encrypted for subscription as RFC 8291 has it, by sender's key and salt, each new where not given;
    Unfit where plain is longer than MOST, which every push service takes (RFC 8291 section 4)."""
    if len(plain) > MOST:
        raise Unfit("a message longer than a push service takes")
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    salt = os.urandom(SALT) if salt is None else salt
    own = sender.public_key().public_bytes(*X962)
    shared = sender.exchange(ec.ECDH(), point(subscription.key))
    return coded(plain, _derived(subscription.auth, shared, INFO + subscription.key + own, 32), salt, own)


def public(key: ec.EllipticCurvePrivateKey) -> str:
    """key's public half as a page's applicationServerKey and VAPID's k: its uncompressed point, base64url."""
    return b64u(key.public_key().public_bytes(*X962))


def token(audience: str, contact: str, expires: int, key: ec.EllipticCurvePrivateKey) -> str:
    """RFC 8292's JWT, ES256 by key, of audience, expires (a Unix time) and contact."""
    head = b64u(json.dumps(HEAD, separators=(",", ":")).encode())
    claims = json.dumps({"aud": audience, "exp": expires, "sub": contact}, separators=(",", ":"))
    signed = f"{head}.{b64u(claims.encode())}"
    r, s = decode_dss_signature(key.sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
    return f"{signed}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def request(
    subscription: Subscription,
    message: Mapping[str, object],
    key: ec.EllipticCurvePrivateKey,
    contact: str,
    now: int,
    topic: str,
    sender: ec.EllipticCurvePrivateKey | None = None,
    salt: bytes | None = None,
) -> Request:
    """The one request that pushes message, as JSON, to subscription: encrypted, signed by key for its endpoint's
    origin until LIFETIME after now with contact, kept TTL seconds, an undelivered one of topic's replaced."""
    found = urllib.parse.urlsplit(subscription.endpoint)
    body = encrypted(json.dumps(message, separators=(",", ":")).encode(), subscription, sender, salt)
    vapid = token(f"{found.scheme}://{found.netloc}", contact, now + LIFETIME, key)
    headers = {
        "authorization": f"vapid t={vapid}, k={public(key)}",
        "content-encoding": CODING,
        "content-type": "application/octet-stream",
        "ttl": str(TTL),
        "urgency": URGENCY,
        "topic": topic,
    }
    return Request(subscription.endpoint, headers, body)


def loaded(pem: bytes) -> ec.EllipticCurvePrivateKey:
    """The signing key pem holds; Unfit where it holds no private key of P-256's."""
    try:
        key = serialization.load_pem_private_key(pem, None)
    except (ValueError, TypeError):
        raise Unfit("no private key in PEM") from None
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise Unfit("no private key of P-256")
    return key


def held(endpoint: str) -> tuple[str, str]:
    """endpoint's origin and the rest of it, where it is an https URL on port 443 with no user of a push service's host,
    one of HOSTS or under one of DOMAINS; Unsent saying which it is not otherwise."""
    try:
        found = urllib.parse.urlsplit(endpoint)
    except ValueError:
        raise Unsent(UNFORMED) from None
    host = found.netloc
    if found.scheme != "https":
        raise Unsent(NOT_HTTPS)
    if "@" in host:
        raise Unsent(USERED)
    if ":" in host:
        raise Unsent(PORTED)
    if host not in HOSTS and not any(host.endswith(domain) and len(host) > len(domain) for domain in DOMAINS):
        raise Unsent(UNKNOWN)
    if found.fragment or not ENDPOINT.fullmatch(endpoint):
        raise Unsent(UNFORMED)
    return f"https://{host}", endpoint.removeprefix(f"https://{host}")


async def sent(asked: Request, context: ssl.SSLContext | None = None, deadline: float = DEADLINE) -> int:
    """asked as one POST to its endpoint as held holds it, over HTTPS verified by context (the vendors' where None),
    no redirect followed, within deadline seconds: the answer's status alone. Unsent where the endpoint is held back or
    the answer is a redirect; the transport's error where none came."""
    import asyncio
    import io

    from claude_vm.vendors import trust
    from claude_vm.vendors.transport import Transport

    origin, path = held(asked.url)
    transport = Transport(origin, trust.context() if context is None else context, AGENT, CONNECT, READ, ANSWER_MOST)
    headers = {**asked.headers, "content-length": str(len(asked.body))}
    try:
        answer = await asyncio.to_thread(
            transport.request, "POST", path, headers=headers, stream=io.BytesIO(asked.body), deadline=deadline
        )
    finally:
        transport.close()
    if 300 <= answer.status < 400:
        raise Unsent(REDIRECT)
    return answer.status


def made(
    credential: str = names.PUSH_CREDENTIAL,
    folder: str = names.CREDSTORE,
    name: str = names.PUSH_CREDENTIAL_NAME,
    creds: tuple[str, ...] = CREDS,
) -> bool:
    """The signing key made where credential, name in folder, is not: a new P-256 key sealed by systemd-creds to this
    machine's host key under name, written in a folder of its own in folder and renamed onto credential; whether it was
    made. OSError or CalledProcessError where a step fails, nothing left in folder."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path

    if Path(credential).exists():
        return False
    Path(folder).mkdir(mode=0o700, parents=True, exist_ok=True)
    pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    making = tempfile.mkdtemp(dir=folder)
    try:
        sealed = Path(making) / name
        subprocess.run(
            [*creds, "encrypt", f"--name={name}", "--with-key=host", "-", str(sealed)],
            input=pem,
            capture_output=True,
            check=True,
            timeout=60,
        )
        sealed.chmod(KEY_FILE)
        sealed.replace(credential)
    finally:
        shutil.rmtree(making, ignore_errors=True)
    return True


if __name__ == "__main__":
    made()
