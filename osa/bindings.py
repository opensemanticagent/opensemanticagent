"""Transport bindings (SPEC Appendix C): how an envelope travels on Kafka, NATS JetStream, Redis Streams and SQS.

Pure functions, no broker clients: they say what to send, so an adapter for any client library can send it.

    from osa import bindings
    msg = bindings.message("kafka", envelope)            # {"topic", "key", "headers", "value"}
    bindings.nats_filter("payments.*")                   # "osa.payments.>"
"""
from __future__ import annotations

import hashlib
import json
import re

BINDINGS = ("kafka", "nats", "redis", "sqs")
PREFIX = {"kafka": "osa.", "nats": "osa.", "redis": "osa:", "sqs": "osa-"}
CONTENT_TYPE = "application/vnd.osa.envelope+json"
KAFKA_MAX, SQS_MAX, SQS_GROUP_MAX = 249, 80, 128


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def dedupe_key(envelope: dict) -> str:
    """C.1: hex SHA-256 of source, a line feed and id: the pair idempotent publish uses (§3)."""
    return _sha(f"{envelope['source']}\n{envelope['id']}")


def ordering_key(envelope: dict) -> str:
    """C.1: subject when present, else source."""
    return envelope.get("subject") or envelope["source"]


def headers(envelope: dict) -> dict:
    """C.1: the common headers. Never data, subject, pii fields or the signature."""
    h = {"osa-spec": envelope["spec"], "osa-id": envelope["id"], "osa-source": envelope["source"]}
    if envelope.get("topic") is not None:
        h["osa-topic"] = envelope["topic"]
    sensitivity = (envelope.get("labels") or {}).get("sensitivity")
    if sensitivity:
        h["osa-sensitivity"] = sensitivity
    h["content-type"] = CONTENT_TYPE
    return h


def _prefix(binding: str, prefix: str | None) -> str:
    if binding not in BINDINGS:
        raise ValueError(f"unknown binding {binding!r}; one of {', '.join(BINDINGS)}")
    return PREFIX[binding] if prefix is None else prefix


def body(envelope: dict) -> str:
    return json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))


# -- names --------------------------------------------------------------------------------------------------------

def _kafka_name(prefix: str, name: str) -> str:
    out = prefix + re.sub(r"[^A-Za-z0-9._-]", "_", name)
    return out if len(out) <= KAFKA_MAX else prefix + "_h." + _sha(name)


def _nats_name(prefix: str, name: str) -> str:
    tokens = [re.sub(r"[\s*>]", "_", t) or "_" for t in name.split(".")]
    return prefix + ".".join(tokens)


def _sqs_name(prefix: str, name: str, fifo: bool) -> str:
    mapped = re.sub(r"[^A-Za-z0-9_-]", "-", prefix + name)
    suffix = ".fifo" if fifo else ""
    if len(mapped) + len(suffix) <= SQS_MAX:
        return mapped + suffix
    return re.sub(r"[^A-Za-z0-9_-]", "-", prefix) + "h-" + _sha(mapped)[:32] + suffix


def destination(binding: str, envelope: dict, prefix: str | None = None, layout: str = "per_topic",
                fifo: bool = False) -> str:
    """Where a publisher sends the envelope (C.1 Destinations; SQS always uses the ingress queue)."""
    prefix = _prefix(binding, prefix)
    if binding == "sqs":
        return _sqs_name(prefix, "ingress", fifo)
    if layout not in ("per_topic", "single"):
        raise ValueError("layout is per_topic or single")
    topic = envelope.get("topic")
    name = "envelopes" if layout == "single" else ("_untopiced" if topic is None else topic)
    if binding == "kafka":
        return _kafka_name(prefix, name)
    if binding == "nats":
        return _nats_name(prefix, name)
    return prefix + name  # redis: keys are binary safe


def delivery_destination(binding: str, subscriber: str, prefix: str | None = None, fifo: bool = False) -> str:
    """C.1 Ingress and delivery: one destination per subscription."""
    prefix = _prefix(binding, prefix)
    if binding == "sqs":
        return _sqs_name(prefix, "deliver-" + subscriber, fifo)
    name = "_deliver." + subscriber
    return {"kafka": _kafka_name, "nats": _nats_name}.get(binding, lambda p, n: p + n)(prefix, name)


def nats_filter(pattern: str, prefix: str | None = None) -> str:
    """C.3 Subscribing: a NATS filter subject that includes every subject the §5 pattern can match."""
    prefix = PREFIX["nats"] if prefix is None else prefix
    if "*" not in pattern and "?" not in pattern:
        return _nats_name(prefix, pattern)
    if pattern.endswith(".*") and "*" not in pattern[:-2] and "?" not in pattern[:-2]:
        return _nats_name(prefix, pattern[:-2]) + ".>"
    return prefix + ">"


# -- messages -----------------------------------------------------------------------------------------------------

def message(binding: str, envelope: dict, prefix: str | None = None, layout: str = "per_topic",
            fifo: bool = False) -> dict:
    """The broker message for one envelope, as the binding describes it."""
    dest = destination(binding, envelope, prefix, layout, fifo)
    h = headers(envelope)
    if binding == "kafka":
        return {"topic": dest, "key": ordering_key(envelope), "headers": h, "value": body(envelope)}
    if binding == "nats":
        return {"subject": dest, "headers": {**h, "Nats-Msg-Id": dedupe_key(envelope)}, "data": body(envelope)}
    if binding == "redis":
        return {"stream": dest, "fields": {"envelope": body(envelope), **h}}
    msg = {"queue": dest, "body": body(envelope),
           "attributes": {k: {"DataType": "String", "StringValue": v} for k, v in h.items()}}
    if fifo:
        group = ordering_key(envelope)
        msg["message_group_id"] = group if len(group) <= SQS_GROUP_MAX else _sha(group)
        msg["message_deduplication_id"] = dedupe_key(envelope)
    return msg


def claim_check(ref: str, stored: bytes) -> dict:
    """C.1 Large envelopes: the body sent in place of an envelope that is too large."""
    return {"osa_claim_check": ref, "sha256": hashlib.sha256(stored).hexdigest()}


def envelope_from_body(raw: str | bytes, get_blob=None) -> dict:
    """Parse a received body, following a claim check through `get_blob`. Raises ValueError for a body that is not an
    envelope (leave it to the broker's dead-letter queue) or a claim check whose hash does not match (poison)."""
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("not a JSON object, so not an envelope")
    if "osa_claim_check" in obj:
        if get_blob is None:
            raise ValueError("a claim check needs get_blob")
        stored = get_blob(obj["osa_claim_check"])
        if hashlib.sha256(stored).hexdigest() != obj.get("sha256"):
            raise ValueError("poison: claim check hash does not match")
        obj = json.loads(stored)
    return obj
