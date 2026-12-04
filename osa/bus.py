"""A reference OSA bus: small, in memory, and written to be read next to the spec.

It implements L0 Classic (§10): envelopes (§3), Tier 0 (§5), redaction and clearance (§6.8) and audit records (§8),
with idempotent publish (§3), sensitivity handling (§3, 0.3), deterministic label checks (§3, 0.5), signed envelopes
(§15.2), a hash-chained, signed audit log (§15.3) and tenants (§16.1). Given a model adapter it also runs the L2
stages that use one per delivery: schema mediation (§6.2), digests (§6.4) and one automatic DLQ repair (§6.5). It
has no Tier 1 or Tier 2: a subscription that needs an intent is reported as undecided, never guessed. It is a
reference for reading and for the conformance runner, not a production broker: no transport, no persistence, one
process. Budgets (§16.2) are in osa.tenancy; this bus does not meter its model calls.

    from osa.bus import Bus
    bus = Bus()
    bus.subscribe({"subscriber": "ledger", "match": {"topics": ["ledger.*"]}, "clearance": "pii:full"})
    result = bus.publish(envelope)
    bus.consume("ledger")
"""
from __future__ import annotations

import copy
import hashlib
import math
import re
import time as _time
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from jsonschema import Draft202012Validator

from . import SPEC_VERSION, spec
from .patterns import glob, redact
from .signing import KeyStore, Signer, jcs, record_hash

SENSITIVITY = ("metadata", "content", "secret")
CLEARANCE = ("pii:none", "pii:masked", "pii:full")
ENVELOPE_SIGNATURE_EXCLUDE = ("signature", "osa")  # §15.2: what a publisher signs

# Content types whose data has a fixed shape (§3 label checks, shape.undefined_field) and the schema that defines it.
FIXED_SHAPE = {"application/vnd.osa.metrics+json": "metrics", "application/vnd.osa.notification+json": "notification"}
METRICS = "application/vnd.osa.metrics+json"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def level(name: str | None) -> int:
    return SENSITIVITY.index(name) if name in SENSITIVITY else -1


# ---------------------------------------------------------------------------------------------------------------
# Label checks (§3, 0.5): deterministic, no model. Each returns the check names that fired, never the matched text.

_PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")
_ACCESS_KEY = re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_\-]{35}\b")
_TOKEN = re.compile(r"\beyJ[\w-]{5,}\.eyJ[\w-]{5,}\.[\w-]{5,}"          # JWT
                    r"|\bgh[pousr]_[A-Za-z0-9]{36,}\b"                 # GitHub
                    r"|\bglpat-[A-Za-z0-9_\-]{20,}\b"                  # GitLab
                    r"|\bxox[abprs]-[A-Za-z0-9-]{10,}"                 # Slack
                    r"|\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}"         # common API key form
                    r"|\b[Bb]earer\s+[A-Za-z0-9._~+/\-]{20,}=*")
_CREDENTIAL_NAME = re.compile(r"(key|token|secret|passw(or)?d|credential|auth)", re.I)


def _entropy(s: str) -> float:
    counts = Counter(s)
    return -sum(c / len(s) * math.log2(c / len(s)) for c in counts.values())


def _strings(value, name=""):
    if isinstance(value, str):
        yield name, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, str(k))
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, name)


def secret_checks(data) -> list[str]:
    fired = []
    for name, s in _strings(data):
        if _PRIVATE_KEY.search(s):
            fired.append("secret.private_key")
        if _ACCESS_KEY.search(s):
            fired.append("secret.access_key")
        if _TOKEN.search(s):
            fired.append("secret.token")
        if (_CREDENTIAL_NAME.search(name) and len(s) >= 20 and " " not in s.strip()
                and _entropy(s) >= 3.5):
            fired.append("secret.high_entropy")
    return sorted(set(fired))


def _undefined_fields(value, schema: dict, root: dict) -> bool:
    """True when `value` has an object key its schema does not define (properties only; $refs into $defs)."""
    while "$ref" in schema and schema["$ref"].startswith("#/$defs/"):
        schema = root["$defs"][schema["$ref"].split("/")[-1]]
    if isinstance(value, dict) and "properties" in schema:
        props = schema["properties"]
        if isinstance(schema.get("additionalProperties"), dict):
            return False  # a map: any key is defined
        for k, v in value.items():
            if k not in props or _undefined_fields(v, props[k], root):
                return True
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        return any(_undefined_fields(v, schema["items"], root) for v in value)
    return False


def shape_checks(envelope: dict) -> list[str]:
    name = FIXED_SHAPE.get(envelope.get("content_type"))
    if not name:
        return []
    root = spec.schema(name)
    return ["shape.undefined_field"] if _undefined_fields(envelope.get("data"), root, root) else []


# ---------------------------------------------------------------------------------------------------------------

_DURATION = re.compile(r"^(\d+)([smhd])$")


def duration(text: str) -> timedelta:
    m = _DURATION.match(text or "")
    if not m:
        raise ValueError(f"not a duration: {text!r} (use 30s, 5m, 1h or 1d)")
    return timedelta(**{{"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[m.group(2)]: int(m.group(1))})


def utc(t: str) -> datetime:
    return datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(timezone.utc)


def _fits(schema: dict, value) -> bool:
    return Draft202012Validator(schema).is_valid(value)


class ScriptedModel:
    """A ModelAdapter (§7) that gives fixed answers, in order, per operation, and records what it was given. The
    conformance fixtures use it in place of a model for the L2 stages (§10). When the answers for an operation run
    out it answers None: no transform, no summary, no repair proposal."""

    def __init__(self, transform=(), summarize=(), repair=()):
        self.answers = {"transform": list(transform), "summarize": list(summarize), "repair": list(repair)}
        self.calls: list[tuple[str, object]] = []

    def _next(self, op, given):
        self.calls.append((op, copy.deepcopy(given)))
        return copy.deepcopy(self.answers[op].pop(0)) if self.answers[op] else None

    def transform(self, data, target_schema, contract):
        return self._next("transform", data)

    def summarize(self, items, style="summary"):
        return self._next("summarize", items)

    def repair(self, kind, payload, schema):
        return self._next("repair", payload)

    def meta(self) -> dict:
        return {"provider": "scripted", "model": "fixture", "version": "1"}


@dataclass
class Handling:
    """How the bus handles one envelope, after label checks and signature checks."""
    sensitivity: str | None          # the level handled at: the higher of the label and osa.sensitivity
    strict: bool                      # §3: no model in the path
    label_checks: list[str]           # checks that fired (§3, 0.5)
    raised: bool                      # a check raised the level above the label
    signature: str | None             # osa.signature (§15.2), or None when unsigned
    max_tier: int                     # the highest tier the envelope may reach

    @property
    def may_digest(self) -> bool:     # §3: secret never in digests, briefings, reasons or repairs
        return self.sensitivity != "secret"

    may_brief = may_digest

    @property
    def repairable(self) -> bool:     # §6.5: strict messages are never repaired; §15.2: nor signed ones that failed
        return not self.strict and self.signature != "failed"


@dataclass
class PublishResult:
    envelope_id: str
    decisions: list[str]
    delivered: list[str]
    undecided: list[str] = field(default_factory=list)  # subscriptions that would need Tier 1 or 2
    dlq: str | None = None                               # failure class when the envelope went to the DLQ
    duplicate: bool = False
    handling: Handling | None = None


class Bus:
    """An in-memory L0 bus. All arguments are optional.

    keystore           KeyStore for publisher keys; without it signed envelopes are not checked (no osa.signature)
    signer             the bus's own Signer for the audit log (§15.3); without it the log is chained but unsigned
    sign_every_record  sign each record instead of writing checkpoints
    checkpoint_every   records between checkpoints (at most 1,000, §15.3)
    checkpoint_seconds seconds between checkpoints while records are written (at most 60)
    floors             [{"topic" or "source": pattern, "min_sensitivity": level}] (§3 floors)
    require_signature  topic or source patterns where only verified envelopes are routed (§15.2)
    chain              the audit chain id
    clock              callable returning an RFC 3339 time; used for audit times and key validity
    model              a ModelAdapter (transform, summarize, repair, meta) for §6.2, §6.4 and §6.5; without it the
                       bus never mediates with a model, never summarises and never proposes repairs
    contracts          {schema name: JSON Schema} for subscriptions' contract.schema (§6.2)
    tenancy            osa.tenancy.Tenancy: tenants and shares (§16.1); without it there is one tenant
    uri                the bus's own URI, the source of the digests it emits (§6.4)
    """

    def __init__(self, *, keystore: KeyStore | None = None, signer: Signer | None = None,
                 sign_every_record: bool = False, checkpoint_every: int = 1000, checkpoint_seconds: float = 60,
                 floors=(), require_signature=(), chain: str = "bus/a", clock=now, history_size: int = 10000,
                 model=None, contracts: dict | None = None, tenancy=None, uri: str = "svc://osa-bus"):
        if not 1 <= checkpoint_every <= 1000 or not 0 < checkpoint_seconds <= 60:
            raise ValueError("§15.3: a checkpoint at least every 1,000 records or 60 seconds")
        self.keystore, self.signer, self.sign_every_record = keystore, signer, sign_every_record
        self.checkpoint_every, self.checkpoint_seconds = checkpoint_every, checkpoint_seconds
        self.floors, self.require_signature = list(floors), list(require_signature)
        self.chain, self.clock = chain, clock
        self.subscriptions: dict[str, dict] = {}
        self.queues: dict[str, deque] = {}
        self.audit: list[dict] = []
        self.dlq: list[dict] = []
        self.history: deque = deque(maxlen=history_size)
        self.seen: dict[tuple[str, str], tuple[str, PublishResult]] = {}
        self.raised_per_source: Counter = Counter()
        self._since_checkpoint, self._last_checkpoint = 0, _time.monotonic()
        self._n = 0
        self.model, self.contracts, self.tenancy, self.uri = model, dict(contracts or {}), tenancy, uri
        self.windows: dict[str, dict] = {}   # digest windows per subscriber (§6.4)
        self._digests = 0

    # -- subscriptions -------------------------------------------------------------------------------------------

    def subscribe(self, manifest: dict) -> str:
        r = spec.validate("subscription", manifest)
        if not r["valid"]:
            raise ValueError(f"invalid subscription: {r['errors'][0]['message']}")
        name = manifest["subscriber"]
        self.subscriptions[name] = copy.deepcopy(manifest)  # replaces a manifest with the same name (§9.1)
        self.queues.setdefault(name, deque())
        return name

    def unsubscribe(self, name: str) -> bool:
        self.queues.pop(name, None)
        return self.subscriptions.pop(name, None) is not None

    # -- handling ------------------------------------------------------------------------------------------------

    def handling(self, envelope: dict) -> Handling:
        """Sensitivity, strictness and signature result for an envelope, without publishing it."""
        label = (envelope.get("labels") or {}).get("sensitivity")
        prior = (envelope.get("osa") or {}).get("sensitivity")  # a level already raised upstream: never lowered
        current = max((label, prior), key=level)
        raises: dict[str, str] = {}  # check name -> the level it raises to
        if level(label) < level("secret"):
            raises.update(dict.fromkeys(secret_checks(envelope.get("data")), "secret"))
        if label == "metadata":
            raises.update(dict.fromkeys(shape_checks(envelope), "content"))
        floor = self._floor(envelope)
        if floor and level(floor) > level(label):
            raises["floor"] = floor
        to = max(raises.values(), key=level, default=None)
        handled = max((current, to), key=level)
        raised = level(to) > level(current)            # the bus raises it now: osa fields and a relabel record
        hints = envelope.get("hints") or {}
        strict = (hints.get("strict") is True or handled == "secret" or level(handled) > level(label)
                  or (handled == "content" and "strict" not in hints))
        sig = self._check_signature(envelope)
        max_tier = 0 if strict or envelope.get("content_type") == METRICS else 2
        return Handling(handled if handled in SENSITIVITY else None, strict, sorted(raises) if raised else [],
                        raised, sig, max_tier)

    def _floor(self, envelope):
        best = None
        for f in self.floors:
            if (("topic" in f and glob(f["topic"], envelope.get("topic")))
                    or ("source" in f and glob(f["source"], envelope.get("source")))):
                if level(f["min_sensitivity"]) > level(best):
                    best = f["min_sensitivity"]
        return best

    def _check_signature(self, envelope):
        if "signature" not in envelope or self.keystore is None:
            return None
        return self.keystore.check(envelope["signature"], envelope, envelope.get("source", ""), self.clock(),
                                   ENVELOPE_SIGNATURE_EXCLUDE)

    # -- publish ---------------------------------------------------------------------------------------------------

    def publish(self, envelope: dict) -> PublishResult:
        envelope = copy.deepcopy(envelope)
        env_id = envelope.get("id", "none")
        input_hash = "sha256:" + hashlib.sha256(jcs({k: v for k, v in envelope.items() if k != "osa"}).encode()).hexdigest()

        key = (envelope.get("source", ""), env_id)
        if key in self.seen:  # idempotent publish (§3)
            original_hash, original = self.seen[key]
            differs = original_hash != input_hash
            d = self._record(env_id, "duplicate", "dropped", input_hash=input_hash, payload_differs=differs,
                             reason="payload differs from the original" if differs else "same payload as the original")
            return PublishResult(env_id, original.decisions + [d], [], duplicate=True, handling=original.handling)

        valid = spec.validate("envelope", envelope)
        if not valid["valid"]:
            d = self._record(env_id, "drop", "dlq", input_hash=input_hash, reason="schema_mismatch: envelope")
            self._to_dlq(envelope, "schema_mismatch", valid["errors"][0]["message"], d)
            return PublishResult(env_id, [d], [], dlq="schema_mismatch")

        h = self.handling(envelope)
        decisions = []
        osa = envelope.setdefault("osa", {})
        if h.raised:
            osa["sensitivity"], osa["label_checks"] = h.sensitivity, h.label_checks
            self.raised_per_source[envelope.get("source", "")] += 1
            label = (envelope.get("labels") or {}).get("sensitivity") or "none"
            decisions.append(self._record(env_id, "relabel", h.sensitivity, input_hash=input_hash,
                                          sensitivity_from=label, sensitivity_to=h.sensitivity,
                                          label_checks=h.label_checks, reason="label checks fired"))
        if h.signature is not None:
            osa["signature"] = h.signature
            if h.signature != "verified":
                decisions.append(self._record(env_id, "signature", h.signature, input_hash=input_hash))

        tenant = None
        if self.tenancy is not None:  # §16.1: the publisher's tenant, never what the envelope says
            osa.pop("tenant", None)
            tenant = self.tenancy.publisher_tenant(envelope.get("source"))
            if tenant:
                osa["tenant"] = tenant

        result = PublishResult(env_id, decisions, [], handling=h)
        dlq_reason = None
        if self.tenancy is not None and tenant is None:
            dlq_reason = "no tenant"
        elif h.signature == "failed":
            dlq_reason = "signature failed"
        elif h.signature != "verified" and any(glob(p, envelope.get("topic")) or glob(p, envelope.get("source"))
                                               for p in self.require_signature):
            dlq_reason = "signature required"
        if dlq_reason:
            d = self._record(env_id, "drop", "dlq", input_hash=input_hash, reason=f"policy: {dlq_reason}",
                             tenant=tenant)
            self._to_dlq(envelope, "policy", dlq_reason, d, repairable=False)
            result.decisions.append(d)
            result.dlq = "policy"
        else:
            self._route(envelope, h, input_hash, result)
            if h.sensitivity != "secret":
                self.history.append(envelope)
        self.seen[key] = (input_hash, result)
        return result

    def tier0(self, manifest: dict, envelope: dict) -> str:
        """Tier 0 for one subscription: `match`, `no_match` or `unsure` (an intent decides, which needs Tier 1)."""
        m = manifest["match"]
        if m.get("signed") and (envelope.get("osa") or {}).get("signature") != "verified":
            return "no_match"  # §4: match.signed is a Tier 0 filter
        topics, intent = m.get("topics"), m.get("intent")
        topic_hit = bool(topics) and any(glob(p, envelope.get("topic")) for p in topics)
        if not intent:
            return "match" if topic_hit else "no_match"
        if not topics:
            return "unsure"
        if m.get("mode") == "any":
            return "match" if topic_hit else "unsure"
        return "unsure" if topic_hit else "no_match"  # mode all: the topic must match and so must the intent

    def _route(self, envelope, h: Handling, input_hash, result: PublishResult):
        env_id = envelope.get("id", "none")
        tenant = (envelope.get("osa") or {}).get("tenant")
        for name, manifest in self.subscriptions.items():
            if self.tenancy is not None and not self.tenancy.may_receive(
                    tenant, envelope.get("topic"), self.tenancy.subscriber_tenant(name)):
                continue  # §16.1: part of Tier 0; no record, no model
            t0 = self.tier0(manifest, envelope)
            if t0 == "match":
                delivery, why = self.delivery(envelope, manifest), "topic match"
                if (manifest.get("contract") or {}).get("schema"):
                    delivery, why = self._mediate(envelope, h, manifest, delivery, input_hash, result)
                if delivery is None:
                    result.decisions.append(self._record(env_id, "route", "not_delivered", subscriber=name,
                                                         input_hash=input_hash, reason=why, tenant=tenant))
                    continue
                self._queue(name, manifest, delivery, h)
                result.delivered.append(name)
                result.decisions.append(self._record(env_id, "route", "delivered", subscriber=name,
                                                     input_hash=input_hash, reason=why, tenant=tenant))
            elif t0 == "unsure":
                result.undecided.append(name)
                why = "strict: Tier 0 only" if h.strict else "needs Tier 1, which this bus does not offer"
                result.decisions.append(self._record(env_id, "route", "not_delivered", subscriber=name,
                                                     input_hash=input_hash, reason=why, tenant=tenant))

    # -- schema mediation (§6.2) and repair (§6.5) -----------------------------------------------------------------

    def _contract(self, ref: str) -> dict:
        if ref not in self.contracts:
            raise ValueError(f"no contract schema registered as {ref!r}")
        return self.contracts[ref]

    def _mediate(self, envelope, h: Handling, manifest, delivery, input_hash, result):
        """Returns (delivery or None, reason)."""
        name, contract = manifest["subscriber"], manifest["contract"]
        schema = self._contract(contract["schema"])
        view = delivery.get("data")
        needs = bool(contract.get("language")) or contract.get("detail", "full") != "full"
        fits = _fits(schema, view)
        if fits and (not needs or h.strict or self.model is None):
            return delivery, "topic match; data fits the contract"
        env_id = envelope.get("id", "none")
        if not h.strict and self.model is not None:
            out = self.model.transform(view, schema, contract)  # the subscriber's redacted view, never more
            ok = out is not None and _fits(schema, out)
            result.decisions.append(self._record(env_id, "transform", "valid" if ok else "invalid", tier=2,
                                                 subscriber=name, input_hash=input_hash, model=self.model.meta()))
            if ok:
                mediated = copy.deepcopy(delivery)
                mediated["data"] = out
                mediated.pop("signature", None)
                return mediated, "topic match; mediated"
        entry = self._to_dlq(envelope, "schema_mismatch", "data does not fit the contract", None, subscriber=name)
        proposal = self._repair(entry, "data", view, schema, input_hash, result)
        if proposal is None:
            return None, "schema_mismatch: dlq"
        repaired = copy.deepcopy(delivery)
        repaired["data"] = proposal
        repaired.pop("signature", None)
        repaired.setdefault("osa", {})["kind"] = "repair"
        return repaired, "topic match; repaired"

    def _repair(self, entry, kind, payload, schema, input_hash, result):
        """§6.5: at most one automatic attempt, never for strict, secret or failed-signature envelopes."""
        if not entry["repairable"] or self.model is None:
            return None
        proposal = self.model.repair(kind, payload, schema)
        ok = proposal is not None and _fits(schema, proposal)
        entry["repair_attempts"] += 1
        entry["status"] = "repaired" if ok else "open"
        result.decisions.append(self._record(entry["envelope_id"], "repair", "repaired" if ok else "failed", tier=2,
                                             subscriber=entry.get("subscriber"), input_hash=input_hash,
                                             model=self.model.meta()))
        return proposal if ok else None

    # -- queues and digests (§6.4) ---------------------------------------------------------------------------------

    def _queue(self, name, manifest, delivery, h: Handling):
        if (manifest.get("delivery") or {}).get("mode") == "digest":
            w = self.windows.setdefault(name, {"opened": self.clock(), "items": []})
            w["items"].append((delivery, h))
        else:
            self.queues[name].append(delivery)

    def flush(self, at_time: str | None = None, force: bool = False) -> list[str]:
        """Close every digest window that has run its `digest_window` by `at_time` (or all, with force). Returns the
        subscribers whose windows closed."""
        at = at_time or self.clock()
        closed = []
        for name, w in list(self.windows.items()):
            manifest = self.subscriptions.get(name) or {}
            window = (manifest.get("delivery") or {}).get("digest_window", "5m")
            if not force and utc(at) < utc(w["opened"]) + duration(window):
                continue
            del self.windows[name]
            self._emit_digest(name, manifest, w["items"], at, window)
            closed.append(name)
        return closed

    def _emit_digest(self, name, manifest, items, at, window):
        covered = [d for d, h in items if not h.strict and h.sensitivity != "secret"]
        summary = None
        if covered and self.model is not None:
            summary = self.model.summarize(covered, (manifest.get("contract") or {}).get("detail", "summary"))
        if isinstance(summary, str):
            summary = {"summary": summary, "highlights": []}
        if not summary:  # no model or no summary: deliver everything on its own
            for d, _ in items:
                self.queues[name].append(d)
            return
        self._digests += 1
        ids = [d.get("id") for d in covered]
        levels = [h.sensitivity for d, h in items if d in covered and h.sensitivity]
        digest = {"spec": f"osa/{SPEC_VERSION}", "id": f"digest-{self._digests}", "source": self.uri,
                  "topic": "osa.digest", "time": at,
                  "data": {"summary": summary.get("summary", ""), "highlights": summary.get("highlights", [])},
                  "osa": {"kind": "digest", "covers": ids, "window": window}}
        if levels:
            digest["labels"] = {"sensitivity": max(levels, key=level)}
        placed = False
        for d, _ in items:
            if d in covered:
                if not placed:
                    self.queues[name].append(digest)
                    placed = True
            else:
                self.queues[name].append(d)
        self._record(digest["id"], "digest", "delivered", tier=2, subscriber=name, covers=ids, model=self.model.meta())

    def delivery(self, envelope: dict, manifest: dict) -> dict:
        """The envelope as one subscriber receives it: redacted to its clearance (§6.8); a changed delivery loses the
        publisher's `signature` but keeps `osa.signature` (§15.2)."""
        clearance = manifest.get("clearance", "pii:none")
        pii = (envelope.get("labels") or {}).get("pii") or []
        data, changed = redact(envelope.get("data"), pii, clearance)
        out = copy.deepcopy(envelope)
        if "data" in envelope:
            out["data"] = data
        if changed:
            out.pop("signature", None)
        return out

    def consume(self, subscriber: str, n: int = 10) -> list[dict]:
        q = self.queues.get(subscriber, deque())
        return [q.popleft() for _ in range(min(n, len(q)))]

    # -- read-only tools (§9.1) ----------------------------------------------------------------------------------

    def history_query(self, topics, since=None, until=None, limit=100, subject=None, clearance="pii:none",
                      tenant=None) -> list[dict]:
        """§9.1 history. On a bus with tenants, `tenant` is the caller's, and only what it may receive is returned."""
        out = []
        for env in reversed(self.history):
            if not any(glob(p, env.get("topic")) for p in topics):
                continue
            if self.tenancy is not None and not self.tenancy.may_receive(
                    (env.get("osa") or {}).get("tenant"), env.get("topic"), tenant):
                continue
            if since and env.get("time", "") < since or until and env.get("time", "") > until:
                continue
            if subject and not (env.get("subject") == subject or (env.get("subject") or "").startswith(subject + "/")):
                continue
            if self.handling(env).sensitivity == "secret":
                continue  # §9.1: never returned
            out.append(self.delivery(env, {"clearance": clearance}))
            if len(out) >= limit:
                break
        return out

    def explain(self, decision_id: str) -> dict | None:
        return next((r for r in self.audit if r.get("decision_id") == decision_id), None)

    def audit_range(self, chain: str, from_seq: int, to_seq: int) -> list[dict]:
        """§9.1 audit_range: records of one chain in order, with the checkpoints that cover the range."""
        records = [r for r in self.audit if r.get("chain") == chain and from_seq <= r["seq"] <= to_seq]
        after = next((r for r in self.audit if r.get("chain") == chain and r["seq"] > to_seq
                      and (r.get("action") == "checkpoint" or "signature" in r)), None)
        return records + ([after] if after else [])

    def dlq_list(self) -> list[dict]:
        return [dict(e) for e in self.dlq if e["status"] == "open"]

    def dlq_resolve(self, entry_id: str, action: str = "discard", data=None) -> dict:
        """Close a DLQ entry (§6.5): `discard`, or `repair` with new `data` for the failed delivery, supplied by a
        person or the owner agent and validated against the subscriber's contract like any other repair."""
        entry = next(e for e in self.dlq if e["id"] == entry_id)
        if entry["status"] != "open":
            raise ValueError(f"entry {entry_id} is {entry['status']}")
        if action == "discard":
            entry["status"] = "discarded"
            self._record(entry["envelope_id"], "drop", "discarded", reason="dlq entry discarded")
        elif action == "repair":
            manifest = self.subscriptions.get(entry.get("subscriber") or "")
            if not manifest or not (manifest.get("contract") or {}).get("schema"):
                raise ValueError("only a delivery that failed its contract can be repaired here")
            if not _fits(self._contract(manifest["contract"]["schema"]), data):
                raise ValueError("the repair does not fit the contract")
            d = self.delivery(entry["envelope"], manifest)
            d["data"] = data
            d.pop("signature", None)
            d.setdefault("osa", {})["kind"] = "repair"
            self.queues[manifest["subscriber"]].append(d)
            entry["status"] = "repaired"
            self._record(entry["envelope_id"], "repair", "repaired", subscriber=manifest["subscriber"],
                         reason="repair supplied through dlq_resolve")
        else:
            raise ValueError("action is discard or repair")
        return {k: v for k, v in entry.items() if k != "envelope"}

    def erase(self, decision_id: str) -> dict:
        """Replace a record by a tombstone (§15.3). The chain still verifies."""
        i = next(i for i, r in enumerate(self.audit) if r.get("decision_id") == decision_id)
        r = self.audit[i]
        tomb = {"decision_id": r["decision_id"], "chain": r["chain"], "seq": r["seq"], "tombstone": True,
                "record_hash": record_hash(r)}
        if "prev_hash" in r:
            tomb["prev_hash"] = r["prev_hash"]
        self.audit[i] = tomb
        return tomb

    # -- audit log -------------------------------------------------------------------------------------------------

    def _to_dlq(self, envelope, cls, reason, decision_id, repairable=True, subscriber=None) -> dict:
        try:
            h_ok = self.handling(envelope).repairable
        except Exception:  # an envelope too broken to classify is not repaired automatically
            h_ok = False
        entry = {"id": f"dlq-{len(self.dlq) + 1}", "envelope_id": envelope.get("id", "none"), "class": cls,
                 "reason": reason, "decision_id": decision_id, "status": "open", "repair_attempts": 0,
                 "repairable": repairable and h_ok, "envelope": envelope}
        if subscriber:
            entry["subscriber"] = subscriber
        self.dlq.append(entry)
        return entry

    def _append(self, record: dict) -> dict:
        prev = next((r for r in reversed(self.audit) if r.get("chain") == self.chain), None)
        record["chain"], record["seq"] = self.chain, (prev["seq"] + 1 if prev else 1)
        if prev:
            record["prev_hash"] = record_hash(prev)
        if self.signer and (self.sign_every_record or record.get("action") == "checkpoint"):
            record["signature"] = self.signer.sign(record)
        self.audit.append(record)
        return record

    def _record(self, envelope_id, action, outcome, tier=0, **fields) -> str:
        self._n += 1
        rec = {"decision_id": f"dc-{self._n}", "envelope_id": envelope_id, "action": action, "outcome": outcome,
               "tier": tier, "time": self.clock()}
        rec.update({k: v for k, v in fields.items() if v is not None})
        self._append(rec)
        if self.signer and not self.sign_every_record:
            self._since_checkpoint += 1
            if (self._since_checkpoint >= self.checkpoint_every
                    or _time.monotonic() - self._last_checkpoint >= self.checkpoint_seconds):
                self.checkpoint()
        return rec["decision_id"]

    def checkpoint(self) -> dict:
        """Write a signed checkpoint over every record before it (§15.3)."""
        if not self.signer:
            raise ValueError("a checkpoint needs a signer")
        self._n += 1
        cp = self._append({"decision_id": f"dc-{self._n}", "envelope_id": "none", "action": "checkpoint",
                           "outcome": "signed", "tier": 0, "time": self.clock()})
        self._since_checkpoint, self._last_checkpoint = 0, _time.monotonic()
        return cp


def verify_chain(records: list[dict], keystore: KeyStore | None = None, bus_subject: str | None = None,
                 at_time: str | None = None, start: int = 1) -> dict:
    """§15.3 Verifying: `seq` increases by one, `prev_hash` is the hash of the record before, signatures verify.

    Returns {"valid", "first_bad_seq", "signed_through"}: `signed_through` is the highest seq covered by a signature
    that verifies (a checkpoint covers itself and everything before it). Signatures are checked only when a keystore
    and the bus's subject are given. `start` is the seq the range should begin at: 1 for a whole chain, or
    `from_seq` for a range from `audit_range`, whose first record's prev_hash is then taken on trust.
    """
    prev, signed_through = None, 0
    for i, r in enumerate(records):
        if r.get("seq") != start + i or (prev is not None and r.get("prev_hash") != record_hash(prev)) \
                or (prev is None and r.get("seq") == 1 and "prev_hash" in r):
            return {"valid": False, "first_bad_seq": r.get("seq"), "signed_through": signed_through}
        # an edge_decision keeps its device's signature (§15.3 Edge records); the bus covers it with a checkpoint
        if "signature" in r and r.get("action") != "edge_decision" and keystore and bus_subject:
            status = keystore.check(r["signature"], r, bus_subject, at_time or r.get("time") or now())
            if status != "verified":
                return {"valid": False, "first_bad_seq": r["seq"], "signed_through": signed_through}
            signed_through = r["seq"]
        prev = r
    return {"valid": True, "first_bad_seq": None, "signed_through": signed_through}
