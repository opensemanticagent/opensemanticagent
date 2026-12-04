"""OSA signatures (§15.1): JWS compact serialization with a detached payload, over the JCS form of the signed object.

Signing and verifying need the optional `cryptography` package (`pip install open-semantic-agent[signatures]`).
Canonicalisation (`jcs`) and record hashes do not.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
from decimal import Decimal
from dataclasses import dataclass, field


class SignatureError(Exception):
    """The signature is malformed or does not verify."""


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def b64u_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _number(x) -> str:
    if isinstance(x, bool):
        raise TypeError("bool is not a number")
    if isinstance(x, int):
        return str(x)
    if not math.isfinite(x):
        raise ValueError("JCS has no form for NaN or infinity")
    if x == 0:
        return "0"
    # ECMAScript Number::toString over the shortest round-trip digits (which repr gives): value = 0.d1d2…dk × 10^n
    sign = "-" if x < 0 else ""
    t = Decimal(repr(abs(x))).normalize().as_tuple()
    digits = "".join(map(str, t.digits))
    k = len(digits)
    n = t.exponent + k
    if k <= n <= 21:
        s = digits + "0" * (n - k)
    elif 0 < n <= 21:
        s = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        s = "0." + "0" * -n + digits
    else:
        e = n - 1
        s = digits[0] + ("." + digits[1:] if k > 1 else "") + "e" + ("+" if e > 0 else "-") + str(abs(e))
    return sign + s


def jcs(o) -> str:
    """JSON Canonicalization Scheme (RFC 8785): sorted keys (by UTF-16 code units), no whitespace, ECMAScript numbers."""
    if o is None or isinstance(o, bool):
        return json.dumps(o)
    if isinstance(o, (int, float)):
        return _number(o)
    if isinstance(o, str):
        return json.dumps(o, ensure_ascii=False)
    if isinstance(o, (list, tuple)):
        return "[" + ",".join(jcs(v) for v in o) + "]"
    if isinstance(o, dict):
        items = sorted(o.items(), key=lambda kv: kv[0].encode("utf-16-be"))
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + jcs(v) for k, v in items) + "}"
    raise TypeError(f"cannot canonicalise {type(o).__name__}")


def record_hash(record: dict) -> str:
    """§15.3: `sha256:` + hex SHA-256 of the record's JCS form, signature included. A tombstone's hash is its record_hash."""
    if record.get("tombstone"):
        return record["record_hash"]
    return "sha256:" + hashlib.sha256(jcs(record).encode()).hexdigest()


def _payload(obj: dict, exclude) -> bytes:
    return jcs({k: v for k, v in obj.items() if k not in exclude}).encode()


def _crypto():
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec, ed25519, utils
    except ImportError as e:  # pragma: no cover - depends on the environment
        raise RuntimeError("signatures need the cryptography package: pip install open-semantic-agent[signatures]") from e
    return hashes, serialization, ec, ed25519, utils


@dataclass
class Signer:
    """A private key and its kid. `alg` is EdDSA (Ed25519) or ES256 (P-256)."""
    private_key: object
    kid: str
    alg: str = "EdDSA"

    @classmethod
    def ed25519(cls, kid: str, seed: bytes | None = None) -> Signer:
        _, _, _, ed25519, _ = _crypto()
        key = ed25519.Ed25519PrivateKey.from_private_bytes(seed) if seed else ed25519.Ed25519PrivateKey.generate()
        return cls(key, kid, "EdDSA")

    @classmethod
    def es256(cls, kid: str) -> Signer:
        _, _, ec, _, _ = _crypto()
        return cls(ec.generate_private_key(ec.SECP256R1()), kid, "ES256")

    def public_jwk(self) -> dict:
        _, serialization, _, _, _ = _crypto()
        pub = self.private_key.public_key()
        if self.alg == "EdDSA":
            raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
            return {"kty": "OKP", "crv": "Ed25519", "x": b64u(raw)}
        n = pub.public_numbers()
        return {"kty": "EC", "crv": "P-256", "x": b64u(n.x.to_bytes(32, "big")), "y": b64u(n.y.to_bytes(32, "big"))}

    def sign(self, obj: dict, exclude=("signature",)) -> str:
        hashes, _, ec, _, utils = _crypto()
        header = b64u(jcs({"alg": self.alg, "kid": self.kid}).encode())
        signing_input = f"{header}.{b64u(_payload(obj, exclude))}".encode()
        if self.alg == "EdDSA":
            sig = self.private_key.sign(signing_input)
        else:
            r, s = utils.decode_dss_signature(self.private_key.sign(signing_input, ec.ECDSA(hashes.SHA256())))
            sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return f"{header}..{b64u(sig)}"


def header(jws: str) -> dict:
    """The protected header of a detached JWS. Raises SignatureError if it is not `<header>..<signature>`."""
    parts = jws.split(".") if isinstance(jws, str) else []
    if len(parts) != 3 or parts[1] != "" or not parts[0] or not parts[2]:
        raise SignatureError("not a detached JWS")
    try:
        h = json.loads(b64u_decode(parts[0]))
    except ValueError as e:
        raise SignatureError("unreadable header") from e
    if not isinstance(h, dict) or h.get("alg") not in ("EdDSA", "ES256") or not isinstance(h.get("kid"), str):
        raise SignatureError("header needs alg EdDSA or ES256 and a kid")
    return h


def verify(jws: str, obj: dict, public_jwk: dict, exclude=("signature",)) -> bool:
    """True when `jws` is a valid signature over `obj` (without the excluded fields) by `public_jwk`."""
    hashes, _, ec, ed25519, utils = _crypto()
    from cryptography.exceptions import InvalidSignature
    h = header(jws)
    head, _, sig_b64 = jws.split(".")
    signing_input = f"{head}.{b64u(_payload(obj, exclude))}".encode()
    sig = b64u_decode(sig_b64)
    try:
        if h["alg"] == "EdDSA" and public_jwk.get("crv") == "Ed25519":
            ed25519.Ed25519PublicKey.from_public_bytes(b64u_decode(public_jwk["x"])).verify(sig, signing_input)
            return True
        if h["alg"] == "ES256" and public_jwk.get("crv") == "P-256" and len(sig) == 64:
            nums = ec.EllipticCurvePublicNumbers(int.from_bytes(b64u_decode(public_jwk["x"]), "big"),
                                                 int.from_bytes(b64u_decode(public_jwk["y"]), "big"), ec.SECP256R1())
            der = utils.encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
            nums.public_key().verify(der, signing_input, ec.ECDSA(hashes.SHA256()))
            return True
    except (InvalidSignature, ValueError):
        return False
    return False


def _before(a: str | None, b: str) -> bool:
    """RFC 3339 'Z' timestamps compare as strings when they share a format; normalise fractional seconds first."""
    from datetime import datetime
    return a is not None and datetime.fromisoformat(a.replace("Z", "+00:00")) <= datetime.fromisoformat(b.replace("Z", "+00:00"))


@dataclass
class KeyStore:
    """The §7 KeyStore: keys registered per subject URI, with validity periods."""
    entries: list = field(default_factory=list)

    def register(self, subject: str, kid: str, public_jwk: dict, method: str = "registered",
                 not_before: str | None = None, not_after: str | None = None) -> bool:
        if any(e["kid"] == kid for e in self.entries):
            raise ValueError(f"kid {kid!r} is already registered")
        self.entries.append({"subject": subject, "kid": kid, "public_jwk": public_jwk, "method": method,
                             "not_before": not_before, "not_after": not_after, "revoked_at": None})
        return True

    def revoke(self, kid: str, at_time: str) -> None:
        for e in self.entries:
            if e["kid"] == kid:
                e["revoked_at"] = at_time

    def keys(self, subject: str, at_time: str) -> list[dict]:
        """Keys registered for `subject` and valid at `at_time` (§15.1 Validity)."""
        return [e for e in self.entries if e["subject"] == subject
                and (e["not_before"] is None or _before(e["not_before"], at_time))
                and not (e["not_after"] and _before(e["not_after"], at_time))
                and not (e["revoked_at"] and _before(e["revoked_at"], at_time))]

    def check(self, jws: str, obj: dict, subject: str, at_time: str, exclude=("signature",)) -> str:
        """§15.2: `verified`, `unknown_key` or `failed`. A malformed JWS is `failed`."""
        try:
            kid = header(jws)["kid"]
        except SignatureError:
            return "failed"
        key = next((k for k in self.keys(subject, at_time) if k["kid"] == kid), None)
        if key is None:
            return "unknown_key"
        return "verified" if verify(jws, obj, key["public_jwk"], exclude) else "failed"
