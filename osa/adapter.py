"""Conformance adapter for the reference bus (osa.bus): answers the runner's requests on stdin/stdout.

    python -m osa.adapter        # one JSON request per line in, one JSON response per line out

An adapter for another implementation answers the same requests (conformance/PROTOCOL.md). Each `handle` request
names a fixture case and gives its inputs; the adapter sets the bus up as the case describes, runs it, and reports
what it observed, using the keys of the case's `expect`.
"""
from __future__ import annotations

import json
import sys

from jsonschema import Draft202012Validator

from . import __version__, spec
from .bus import Bus, verify_chain
from .conformance import PROTOCOL
from .signing import KeyStore, header


def _signatures_available() -> bool:
    try:
        import cryptography  # noqa: F401
    except ImportError:
        return False
    return True


def hello() -> dict:
    features = ["schemas", "sensitivity", "tier0", "label_checks", "notifications", "streaming"]
    if _signatures_available():
        features += ["signatures", "audit_chain"]
    return {"protocol": PROTOCOL, "name": "osa-reference-bus", "version": __version__, "spec": "osa/0.8",
            "level": "L0", "runtime": "bus", "features": features}


def validate(schema: str, document) -> dict:
    if "#" in schema:  # a part of a schema, such as notification#/$defs/payload
        name, pointer = schema.split("#", 1)
        v = Draft202012Validator({"$ref": spec.schema(name)["$id"] + "#" + pointer}, registry=spec._registry())
        return {"valid": v.is_valid(document)}
    return {"valid": spec.validate(schema, document)["valid"]}


def route(subscriptions, envelope) -> dict:
    bus = Bus()
    for s in subscriptions:
        bus.subscribe(s)
    r = bus.publish(envelope)
    return {"delivered": r.delivered, "undecided": r.undecided, "dlq": r.dlq}


def _audit(bus, result, action):
    rec = next((bus.explain(d) for d in result.decisions if (bus.explain(d) or {}).get("action") == action), None)
    return rec


def sensitivity(given) -> dict:
    env = given["envelope"]
    bus = Bus()
    h = bus.handling(env)
    bus.publish(env)
    in_history = any(e.get("id") == env.get("id") for e in bus.history_query(["*"], limit=10**6))
    return {"strict": h.strict, "in_digests": h.may_digest, "in_briefings": h.may_brief, "repairable": h.repairable,
            "max_tier": h.max_tier, "in_history": in_history, "handled_sensitivity": h.sensitivity}


def label_checks(given) -> dict:
    env = given["envelope"]
    bus = Bus(floors=[given["floor"]] if "floor" in given else [])
    r = bus.publish(env)
    h = r.handling
    relabel = _audit(bus, r, "relabel")
    reason = (relabel or {}).get("reason", "")
    quoted = any(len(v) >= 4 and v in reason for v in _strings(env.get("data")))
    return {"handled_sensitivity": h.sensitivity, "strict": h.strict, "label_checks_include": h.label_checks,
            "audit_action": relabel["action"] if relabel else None, "reason_quotes_match": quoted,
            "in_digests": h.may_digest}


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)


def _keystore(fixture) -> KeyStore:
    ks = KeyStore()
    keys = (fixture.get("test_keys") or {}).get("keys", [])
    for k in keys:
        ks.register(k["subject"], k["kid"], k["public_jwk"], not_before=k.get("not_before"), not_after=k.get("not_after"))
    return ks


def signatures(fixture, given) -> dict:
    ks = _keystore(fixture)
    if "revoked" in given:
        ks.revoke(given["revoked"]["kid"], given["revoked"]["revoked_at"])
    checked_at = given.get("checked_at") or (given.get("envelope") or {}).get("time")
    policy = given.get("policy") or {}
    bus = Bus(keystore=ks, require_signature=policy.get("require_signature", ()), clock=lambda: checked_at)

    if "subscription" in given:  # match.signed against envelopes with each osa.signature value
        sub = given["subscription"]
        topic = sub["match"]["topics"][0].replace("*", "x") if sub["match"].get("topics") else None
        delivered = []
        for status in given["osa_signature"]:
            env = {"topic": topic, "osa": {"signature": status} if status else {}}
            delivered.append(bus.tier0(sub, env) == "match")
        return {"delivered": delivered}

    env = given["envelope"]
    if "delivery_changed_by" in given:
        clearance = "pii:none" if given["delivery_changed_by"] == "redaction" else "pii:full"
        bus.subscribe({"subscriber": "probe", "match": {"topics": ["*"]}, "clearance": clearance})
    r = bus.publish(env)
    h = r.handling
    out = {"routed": r.dlq is None, "osa_signature": h.signature if h else None,
           "signature_valid": bool(h) and h.signature == "verified",
           "handled_as": "signed" if h and h.signature == "verified" else "unsigned"}
    if r.dlq:
        entry = next(e for e in bus.dlq_list() if e["envelope_id"] == r.envelope_id)
        out.update(dlq_class=entry["class"], repaired=entry["repairable"])
    sig = _audit(bus, r, "signature")
    if sig:
        out.update(audit_action=sig["action"], audit_outcome=sig["outcome"])
    if "delivery_changed_by" in given:
        delivered = bus.consume("probe")
        d = delivered[0] if delivered else {}
        out.update(delivery_has_signature="signature" in d, delivery_osa_signature=(d.get("osa") or {}).get("signature"))
    return out


def audit_chain(fixture, given) -> dict:
    ks = _keystore(fixture)
    chain = given["chain"]
    signed = next((r for r in chain if r.get("action") == "checkpoint" or ("signature" in r and not r.get("tombstone"))),
                  None)
    subject = None
    if signed:  # the bus is whoever holds the key that signed its records; here, the fixture's bus key
        kid = header(signed["signature"])["kid"]
        subject = next((e["subject"] for e in ks.entries if e["kid"] == kid), None)
    v = verify_chain(chain, ks, subject)
    return {"chain_valid": v["valid"], "first_bad_seq": v["first_bad_seq"], "signed_through": v["signed_through"]}


def handle(request: dict) -> dict:
    feature, given = request["feature"], request["given"]
    fixture = spec.fixture(request["fixture"])
    if feature == "sensitivity":
        return {"observed": sensitivity(given)}
    if feature == "label_checks":
        return {"observed": label_checks(given)}
    if feature == "signatures":
        return {"observed": signatures(fixture, given["given"])}
    if feature == "audit_chain":
        return {"observed": audit_chain(fixture, given["given"])}
    return {"unsupported": f"feature {feature!r} is not offered by the reference bus"}


def answer(request: dict) -> dict:
    op = request.get("op")
    try:
        if op == "hello":
            return hello()
        if op == "validate":
            return validate(request["schema"], request["document"])
        if op == "route":
            return route(request["subscriptions"], request["envelope"])
        if op == "handle":
            return handle(request)
        return {"error": f"unknown op {op!r}"}
    except Exception as e:  # report, don't die: the runner records it as a failure of this case
        return {"error": f"{type(e).__name__}: {e}"}


def main():
    for line in sys.stdin:
        if line.strip():
            sys.stdout.write(json.dumps(answer(json.loads(line))) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
