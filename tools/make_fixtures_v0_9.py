#!/usr/bin/env python3
"""Write conformance/fixtures/envelopes_v0_9.json and bindings_v0_9.json.

Every expectation here is written out by hand from the spec text (§3, §5, §6.2, §6.4, §6.5, §6.8, §8, §16,
Appendix C). Only hashes are computed, with hashlib and the JCS function, never with the reference bus, so the
fixtures check the bus rather than repeat it.

Run: python3 tools/make_fixtures_v0_9.py
"""
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from osa.signing import jcs  # noqa: E402

OUT = ROOT / "conformance" / "fixtures"
T = "2026-12-05T10:00:00Z"


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def input_hash(env: dict) -> str:
    return "sha256:" + sha(jcs({k: v for k, v in env.items() if k != "osa"}))


def env(i, topic="orders.created", source="svc://shop", time=T, data=None, **kw):
    e = {"spec": "osa/0.9", "id": i, "source": source, "time": time, "data": data if data is not None else {"n": 1}}
    if topic is not None:
        e["topic"] = topic
    e.update(kw)
    return e


def sub(name, topics=None, **kw):
    s = {"subscriber": name, "match": {"topics": topics} if topics else {}}
    s.update(kw)
    return s


cases, handling = [], []


def schema_case(name, schema, document, valid):
    cases.append({"name": name, "schema": schema, "document": document, "valid": valid})


def case(name, section, given, expect):
    handling.append({"name": name, "section": section, "given": given, "expect": expect})


# ---- schema cases ------------------------------------------------------------------------------------------------
schema_case("envelope with osa.tenant", "envelope", env("s-1", osa={"tenant": "acme"}), True)
schema_case("osa.tenant must not be empty", "envelope", env("s-2", osa={"tenant": ""}), False)
schema_case("envelope with a tenant:// subject", "envelope", env("s-3", subject="tenant://acme"), True)
AUD = {"decision_id": "dc-1", "envelope_id": "o-1", "tier": 0, "time": T}
schema_case("duplicate record with payload_differs", "audit", {**AUD, "action": "duplicate", "outcome": "dropped",
                                                                  "payload_differs": True}, True)
schema_case("payload_differs is a boolean", "audit", {**AUD, "action": "duplicate", "outcome": "dropped",
                                                        "payload_differs": "yes"}, False)
schema_case("digest record with covers", "audit", {**AUD, "envelope_id": "digest-1", "action": "digest",
                                                    "outcome": "delivered", "tier": 2, "subscriber": "ops",
                                                    "covers": ["a1", "a2"]}, True)
schema_case("route record with tenant and budget scope", "audit",
            {**AUD, "action": "route", "outcome": "not_delivered", "subscriber": "acme-fraud", "tier": 1,
             "tenant": "acme", "budget_fallback": True, "budget_scope": "tenant", "tokens": 0}, True)
schema_case("budget_scope is subscription, tenant or bus", "audit",
            {**AUD, "action": "route", "outcome": "not_delivered", "budget_scope": "global"}, False)
schema_case("tokens are not negative", "audit", {**AUD, "action": "transform", "outcome": "valid", "tokens": -1}, False)
TEN = {"tenants": [{"tenant": "acme", "publishers": ["svc://acme-*"], "subscribers": ["acme-*"],
                    "budget": {"tokens_per_hour": 1000, "tokens_per_day": 20000, "on_exhausted": "skip"},
                    "shares": [{"topics": ["status.*"], "tenants": ["globex"]}]}],
       "bus_budget": {"tokens_per_hour": 100000}}
schema_case("tenants configuration", "tenants", TEN, True)
schema_case("tenants: unknown field", "tenants", {"tenants": [{"tenant": "acme", "quota": 5}]}, False)
schema_case("tenants: on_exhausted is threshold or skip", "tenants",
            {"tenants": [{"tenant": "acme", "budget": {"on_exhausted": "drop"}}]}, False)
schema_case("tenants: an id has no spaces", "tenants", {"tenants": [{"tenant": "acme corp"}]}, False)
schema_case("tenants: a share names tenants", "tenants",
            {"tenants": [{"tenant": "acme", "shares": [{"topics": ["status.*"]}]}]}, False)

# ---- §5 patterns ---------------------------------------------------------------------------------------------------
for pattern, topic, hit in [
    ("payments.*", "payments.events", True),
    ("payments.*", "payments.eu.refunds", True),          # * crosses dots
    ("payments.*", "payments", False),                     # the dot is literal
    ("*.events", "payments.events", True),
    ("a.*.c", "a.b.b.c", True),
    ("pay?ents.events", "payments.events", True),
    ("pay?ents.events", "paments.events", False),          # ? is exactly one character
    ("[ab].x", "a.x", False),                              # no character classes
    ("[ab].x", "[ab].x", True),
    ("orders.{created,paid}", "orders.created", False),    # no braces
    ("Payments.*", "payments.events", False),              # case-sensitive
    ("payments.events", "payments.events", True),
    ("payments.event", "payments.events", False),          # the whole value must match
    ("*", None, False),                                    # never an absent topic
]:
    case(f"pattern {pattern!r} {'matches' if hit else 'does not match'} {topic!r}", "5",
         {"subscriptions": [sub("s", [pattern])], "envelope": env("p-1", topic=topic)},
         {"delivered": ["s"] if hit else []})

# ---- §3 idempotent publish -----------------------------------------------------------------------------------------
S = [sub("s", ["orders.*"], clearance="pii:full")]
o1 = env("o-1")
case("the same envelope twice is delivered once", "3", {"subscriptions": S, "publish": [o1, o1]},
     {"delivered": [["s"], []], "duplicates": [{"envelope_id": "o-1", "payload_differs": False}], "queued": {"s": 1}})
case("same id and source with another payload is a duplicate that differs", "3",
     {"subscriptions": S, "publish": [o1, env("o-1", data={"n": 2})]},
     {"delivered": [["s"], []], "duplicates": [{"envelope_id": "o-1", "payload_differs": True}], "queued": {"s": 1}})
case("the same id from another source is not a duplicate", "3",
     {"subscriptions": S, "publish": [o1, env("o-1", source="svc://other")]},
     {"delivered": [["s"], ["s"]], "duplicates": [], "queued": {"s": 2}})
case("osa is not part of the payload", "3",
     {"subscriptions": S, "publish": [o1, {**o1, "osa": {"summary": "an order"}}]},
     {"delivered": [["s"], []], "duplicates": [{"envelope_id": "o-1", "payload_differs": False}], "queued": {"s": 1}})
bad = {k: v for k, v in o1.items() if k != "time"}
case("an invalid envelope is not remembered", "3", {"subscriptions": S, "publish": [bad, o1]},
     {"delivered": [[], ["s"]], "duplicates": [], "queued": {"s": 1}})
case("each repeat gets its own duplicate record", "3", {"subscriptions": S, "publish": [o1, o1, o1]},
     {"delivered": [["s"], [], []], "queued": {"s": 1},
      "duplicates": [{"envelope_id": "o-1", "payload_differs": False}, {"envelope_id": "o-1", "payload_differs": False}]})

# ---- §6.8 clearance ------------------------------------------------------------------------------------------------
C4 = [sub("none", ["orders.*"], clearance="pii:none"), sub("masked", ["orders.*"], clearance="pii:masked"),
      sub("full", ["orders.*"], clearance="pii:full"), sub("default", ["orders.*"])]
d = {"order": "o-77", "email": "ana@example.com", "amount": 42.5}
case("a top-level field: removed, masked, kept; no clearance is pii:none", "6.8",
     {"subscriptions": C4, "envelope": env("c-1", data=d, labels={"pii": ["email"]})},
     {"deliveries": {"none": {"order": "o-77", "amount": 42.5},
                     "masked": {"order": "o-77", "email": "xxx@xxxxxxx.xxx", "amount": 42.5},
                     "full": d, "default": {"order": "o-77", "amount": 42.5}}})
d = {"customer": {"name": "Ana López", "email": "ana@example.com", "vip": True},
     "items": [{"sku": "A1", "card_last4": "4242"}, {"sku": "B2", "card_last4": "0005"}], "total": 99.9}
case("nested paths and arrays", "6.8",
     {"subscriptions": C4, "envelope": env("c-2", data=d,
                                           labels={"pii": ["customer.name", "customer.vip", "items.card_last4"]})},
     {"deliveries": {
         "none": {"customer": {"email": "ana@example.com"}, "items": [{"sku": "A1"}, {"sku": "B2"}], "total": 99.9},
         "masked": {"customer": {"name": "Xxx Xxxxx", "email": "ana@example.com", "vip": False},
                    "items": [{"sku": "A1", "card_last4": "9999"}, {"sku": "B2", "card_last4": "9999"}],
                    "total": 99.9},
         "full": d,
         "default": {"customer": {"email": "ana@example.com"}, "items": [{"sku": "A1"}, {"sku": "B2"}],
                     "total": 99.9}}})
d = {"patient": {"id": "P-001", "dob": "1990-04-12"}, "weight_kg": 71.5, "note": None}
case("objects, numbers and null are masked by type; a missing path is ignored", "6.8",
     {"subscriptions": C4, "envelope": env("c-3", data=d,
                                           labels={"pii": ["patient", "weight_kg", "note", "missing.field"]})},
     {"deliveries": {"none": {}, "default": {}, "full": d,
                     "masked": {"patient": {"id": "X-999", "dob": "9999-99-99"}, "weight_kg": 0, "note": None}}})

# ---- §8 audit records ----------------------------------------------------------------------------------------------
a1 = env("r-1", hints={"strict": True}, data={"order": "o-9"})
case("route records for deliveries and for unsure subscriptions only", "8",
     {"subscriptions": [sub("a", ["orders.*"]), sub("b", ["payments.*"]),
                        {"subscriber": "c", "match": {"intent": "orders that look fraudulent"}},
                        {"subscriber": "d", "match": {"topics": ["payments.*"], "intent": "refund requests"}},
                        {"subscriber": "e", "match": {"topics": ["orders.*"], "intent": "big orders", "mode": "any"}}],
      "envelope": a1},
     {"route_outcomes": {"a": "delivered", "c": "not_delivered", "e": "delivered"}, "input_hash": input_hash(a1),
      "records_valid": True, "explain_finds_every_record": True})
a2 = env("r-2", osa={"summary": "written by the publisher"})
case("input_hash leaves out osa", "8", {"subscriptions": [sub("a", ["orders.*"])], "envelope": a2},
     {"route_outcomes": {"a": "delivered"}, "input_hash": input_hash(a2), "records_valid": True})
a3 = {k: v for k, v in env("r-3").items() if k != "source"}
case("an invalid envelope gets one drop record", "8", {"subscriptions": [sub("a", ["orders.*"])], "envelope": a3},
     {"actions": ["drop"], "drop_outcome": "dlq", "dlq_class": "schema_mismatch", "route_outcomes": {},
      "records_valid": True})

# ---- §6.2 schema mediation and §6.5 repair ---------------------------------------------------------------------------
CONTRACTS = {"schemas://order_v2": {"type": "object", "required": ["order_id", "amount"], "additionalProperties": False,
                                    "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"},
                                                   "email": {"type": "string"}}}}
B = [sub("billing", ["orders.*"], contract={"schema": "schemas://order_v2"}, clearance="pii:none")]
case("data that fits the contract is delivered without a model call", "6.2",
     {"subscriptions": B, "envelope": env("m-1", data={"order_id": "o-1", "amount": 12.5}), "model": {}},
     {"delivered": True, "delivered_data": {"order_id": "o-1", "amount": 12.5}, "transform_calls": 0})
case("the model transforms the subscriber's redacted view", "6.2",
     {"subscriptions": B, "envelope": env("m-2", data={"id": "o-2", "total_cents": 1250, "email": "ana@example.com"},
                                          labels={"pii": ["email"]}, hints={"strict": False}),
      "model": {"transform": [{"order_id": "o-2", "amount": 12.5}]}},
     {"delivered": True, "delivered_data": {"order_id": "o-2", "amount": 12.5}, "transform_calls": 1,
      "transform_inputs": [{"id": "o-2", "total_cents": 1250}], "transform_outcomes": ["valid"]})
case("a transform that does not fit goes to the DLQ", "6.2",
     {"subscriptions": B, "envelope": env("m-3", data={"id": "o-3"}, hints={"strict": False}),
      "model": {"transform": [{"order_id": "o-3"}]}},
     {"delivered": False, "transform_calls": 1, "transform_outcomes": ["invalid"], "dlq_class": "schema_mismatch"})
case("a strict envelope is never sent to a model", "6.2",
     {"subscriptions": B, "envelope": env("m-4", data={"id": "o-4"}, hints={"strict": True}),
      "model": {"transform": [{"order_id": "o-4", "amount": 1}], "repair": [{"order_id": "o-4", "amount": 1}]}},
     {"delivered": False, "transform_calls": 0, "repair_calls": 0, "dlq_class": "schema_mismatch",
      "repairable": False, "dlq_status": "open"})
case("a strict envelope that fits is delivered unchanged", "6.2",
     {"subscriptions": B, "envelope": env("m-5", data={"order_id": "o-5", "amount": 3}, hints={"strict": True}),
      "model": {"transform": [{"order_id": "x", "amount": 0}]}},
     {"delivered": True, "delivered_data": {"order_id": "o-5", "amount": 3}, "transform_calls": 0})
case("a content envelope without hints.strict is strict, so not transformed", "6.2",
     {"subscriptions": B, "envelope": env("m-6", data={"id": "o-6"}, labels={"sensitivity": "content"}),
      "model": {"transform": [{"order_id": "o-6", "amount": 1}]}},
     {"delivered": False, "transform_calls": 0, "dlq_class": "schema_mismatch", "repairable": False})

# The data needs a model to repair: a deterministic fix (renaming a key, "12.50" to 12.5) is also a valid repair
# (§6.5, tier 0), so a case that expects a model call must not be fixable without one.
case("one automatic repair that fits is delivered as a repair", "6.5",
     {"subscriptions": B, "envelope": env("q-1", data={"order_id": "o-7", "amount": "twelve fifty",
                                                       "email": "a@b.co"},
                                          labels={"pii": ["email"]}, hints={"strict": False}),
      "model": {"transform": [{"order_id": "o-7", "amount": "twelve fifty"}],
                "repair": [{"order_id": "o-7", "amount": 12.5}]}},
     {"delivered": True, "delivered_data": {"order_id": "o-7", "amount": 12.5}, "osa_kind": "repair",
      "repair_calls": 1, "repair_inputs": [{"order_id": "o-7", "amount": "twelve fifty"}],
      "repair_outcomes": ["repaired"], "dlq_status": "repaired"})
case("a repair that does not fit is not retried", "6.5",
     {"subscriptions": B, "envelope": env("q-2", data={"order_id": "o-8", "amount": "x"}, hints={"strict": False}),
      "model": {"transform": [{"order_id": "o-8"}], "repair": [{"order_id": "o-8"}, {"order_id": "o-8", "amount": 1}]}},
     {"delivered": False, "repair_calls": 1, "repair_outcomes": ["failed"], "dlq_status": "open"})
case("a secret envelope is never repaired", "6.5",
     {"subscriptions": B, "envelope": env("q-3", data={"order_id": "o-9"}, labels={"sensitivity": "secret"}),
      "model": {"transform": [{"order_id": "o-9", "amount": 1}], "repair": [{"order_id": "o-9", "amount": 1}]}},
     {"delivered": False, "transform_calls": 0, "repair_calls": 0, "repairable": False, "dlq_status": "open"})

# ---- §6.4 digests ----------------------------------------------------------------------------------------------------
DG = [sub("ops", ["alerts.*"], delivery={"mode": "digest", "digest_window": "5m"}, clearance="pii:full")]


def al(i, minute, **kw):
    kw.setdefault("hints", {"strict": False})
    kw.setdefault("labels", {"sensitivity": "metadata"})
    return env(i, topic="alerts.disk", source="device://db-1", time=f"2026-12-05T10:0{minute}:00Z",
               data={"text": f"disk {i}"}, **kw)


SUM = {"summary": "Disk alerts on db-1", "highlights": ["a1"]}
case("items in one window become one digest", "6.4",
     {"subscriptions": DG, "publish": [al("a1", 0), al("a2", 1), al("a3", 2)], "flush_at": "2026-12-05T10:05:00Z",
      "model": {"summarize": [SUM]}},
     {"digests": [{"covers": ["a1", "a2", "a3"], "summary": "Disk alerts on db-1", "window": "5m"}],
      "individual": [], "summarize_calls": 1, "summarizer_inputs": [["a1", "a2", "a3"]],
      "digest_sensitivity": ["metadata"]})
case("strict and secret envelopes are delivered on their own", "6.4",
     {"subscriptions": DG, "publish": [al("a1", 0), al("s1", 1, labels={"sensitivity": "secret"}),
                                       al("c1", 2, labels={"sensitivity": "content"}, hints={}),
                                       al("a2", 3, hints={"strict": True})],
      "flush_at": "2026-12-05T10:05:00Z", "model": {"summarize": [SUM]}},
     {"digests": [{"covers": ["a1"], "summary": "Disk alerts on db-1", "window": "5m"}],
      "individual": ["s1", "c1", "a2"], "summarize_calls": 1, "summarizer_inputs": [["a1"]]})
case("no digest and no model call when every item is strict", "6.4",
     {"subscriptions": DG, "publish": [al("a1", 0, hints={"strict": True}), al("a2", 1, hints={"strict": True})],
      "flush_at": "2026-12-05T10:05:00Z", "model": {"summarize": [SUM]}},
     {"digests": [], "individual": ["a1", "a2"], "summarize_calls": 0})
case("a window closes digest_window after its first item", "6.4",
     {"subscriptions": DG, "publish": [al("a1", 0), al("a2", 3)], "flush_at": "2026-12-05T10:04:59Z",
      "model": {"summarize": [SUM]}},
     {"digests": [], "individual": [], "summarize_calls": 0})
case("a digest is labelled with the highest level it covers", "6.4",
     {"subscriptions": DG, "publish": [al("a1", 0), al("c1", 1, labels={"sensitivity": "content"})],
      "flush_at": "2026-12-05T10:05:00Z", "model": {"summarize": [SUM]}},
     {"digests": [{"covers": ["a1", "c1"], "summary": "Disk alerts on db-1", "window": "5m"}],
      "digest_sensitivity": ["content"]})

# ---- §16 tenants and budgets -----------------------------------------------------------------------------------------
TC = {"tenants": [{"tenant": "acme", "publishers": ["svc://acme-*"], "subscribers": ["acme-*"],
                   "shares": [{"topics": ["status.*"], "tenants": ["globex"]}]},
                  {"tenant": "globex", "publishers": ["svc://globex-*"], "subscribers": ["globex-*"]}]}
TS = [sub("acme-ops", ["*"]), sub("globex-ops", ["*"])]
case("an envelope reaches only its own tenant", "16.1",
     {"tenants": TC, "subscriptions": TS, "envelope": env("t-1", topic="payments.events", source="svc://acme-shop")},
     {"delivered": ["acme-ops"], "osa_tenant": "acme", "recorded_subscribers": ["acme-ops"]})
case("a shared topic reaches the tenants it is shared with", "16.1",
     {"tenants": TC, "subscriptions": TS, "envelope": env("t-2", topic="status.api", source="svc://acme-shop")},
     {"delivered": ["acme-ops", "globex-ops"], "osa_tenant": "acme"})
case("a share is one-way", "16.1",
     {"tenants": TC, "subscriptions": TS, "envelope": env("t-3", topic="status.api", source="svc://globex-app")},
     {"delivered": ["globex-ops"], "osa_tenant": "globex"})
case("a publisher with no tenant is not routed", "16.1",
     {"tenants": TC, "subscriptions": TS, "envelope": env("t-4", topic="status.api", source="svc://other")},
     {"delivered": [], "dlq_class": "policy"})
case("a tenant written by the publisher is ignored", "16.1",
     {"tenants": TC, "subscriptions": TS,
      "envelope": env("t-5", topic="payments.events", source="svc://acme-shop", osa={"tenant": "globex"})},
     {"delivered": ["acme-ops"], "osa_tenant": "acme"})

OK = {"allowed": True, "budget_scope": None, "fallback": None}


def no(scope, fallback="threshold"):
    return {"allowed": False, "budget_scope": scope, "fallback": fallback}


BC = {"tenants": [{"tenant": "acme", "subscribers": ["acme-*"], "budget": {"tokens_per_hour": 1000}},
                  {"tenant": "globex", "subscribers": ["globex-*"],
                   "budget": {"tokens_per_hour": 500, "on_exhausted": "skip"}}],
      "bus_budget": {"tokens_per_hour": 100000}}
BS = [sub("acme-fraud", ["*"], model_policy={"budget_tokens_per_hour": 600}), sub("acme-ops", ["*"]),
      sub("globex-risk", ["*"])]


def call(t, est, act=None, **who):
    c = {"time": f"2026-12-05T{t}:00Z", "estimate": est, **who}
    if act is not None:
        c["actual"] = act
    return c


case("subscription and tenant scopes, actual usage, isolation and hourly windows", "16.2",
     {"tenants": BC, "subscriptions": BS, "calls": [
         call("10:00", 400, 400, subscriber="acme-fraud"),
         call("10:05", 300, subscriber="acme-fraud"),
         call("10:10", 500, 550, subscriber="acme-ops"),
         call("10:15", 100, subscriber="acme-ops"),
         call("10:20", 400, 400, subscriber="globex-risk"),
         call("10:25", 200, subscriber="globex-risk"),
         call("11:00", 100, 100, subscriber="acme-ops"),
         call("11:01", 100, 100, subscriber="acme-fraud")]},
     {"results": [OK, no("subscription"), OK, no("tenant"), OK, no("tenant", "skip"), OK, OK]})
case("the bus scope is shared, and the first exhausted scope is reported", "16.2",
     {"tenants": {**BC, "tenants": [{**t, "budget": {"tokens_per_hour": 800}} for t in BC["tenants"]],
                  "bus_budget": {"tokens_per_hour": 1000}},
      "subscriptions": BS, "calls": [
          call("10:00", 800, 800, subscriber="acme-ops"),
          call("10:10", 300, subscriber="globex-risk"),
          call("10:20", 50, subscriber="acme-ops")]},
     {"results": [OK, no("bus"), no("tenant")]})
case("daily budgets, work charged to a tenant alone, and a subscription that fails closed", "16.2",
     {"tenants": {"tenants": [{"tenant": "acme", "subscribers": ["acme-*"], "budget": {"tokens_per_day": 1000}}]},
      "subscriptions": [sub("acme-fraud", ["*"], model_policy={"budget_tokens_per_hour": 10000,
                                                               "on_budget_exhausted": "skip"})],
      "calls": [call("23:00", 900, 900, subscriber="acme-fraud"),
                call("23:30", 200, tenant="acme"),
                call("23:40", 200, subscriber="acme-fraud"),
                {"time": "2026-12-06T00:10:00Z", "estimate": 200, "actual": 200, "subscriber": "acme-fraud"}]},
     {"results": [OK, no("tenant"), no("tenant", "skip"), OK]})

envelopes = {
    "name": "envelopes_v0_9",
    "spec": "osa/0.9",
    "description": "OSA 0.9 draft: the deterministic rules. Tier 0 patterns (§5), idempotent publish (§3), clearance "
                   "paths and the mask (§6.8) and audit records (§8), required at L0; schema mediation (§6.2), digests "
                   "(§6.4) and DLQ repair (§6.5) with scripted model answers in `model` (an adapter answers each "
                   "operation's calls in order and answers nothing once they run out); tenants and budgets (§16). "
                   "Contract schemas are in `contracts`. Schema cases cover osa.tenant, the new audit fields and the "
                   "tenants configuration.",
    "contracts": CONTRACTS,
    "cases": cases,
    "handling": handling,
}

# ---- Appendix C bindings -----------------------------------------------------------------------------------------------
bh = []
E = {"spec": "osa/0.9", "id": "01JD3Z8K6Q9W2X", "topic": "payments.events", "source": "svc://checkout",
     "subject": "svc://checkout/order/ord-5521", "time": T, "data": {"order": "ord-5521", "email": "ana@example.com"},
     "labels": {"pii": ["email"], "sensitivity": "metadata"}}
K = sha("svc://checkout\n01JD3Z8K6Q9W2X")
H = {"osa-spec": "osa/0.9", "osa-id": "01JD3Z8K6Q9W2X", "osa-source": "svc://checkout",
     "osa-topic": "payments.events", "osa-sensitivity": "metadata", "content-type": "application/vnd.osa.envelope+json"}


def b(name, given, expect):
    bh.append({"name": name, "section": "C", "given": given, "expect": expect})


bare = {k: v for k, v in E.items() if k not in ("topic", "subject", "labels")}
b("deduplication key and common headers", {"binding": "kafka", "envelope": E},
  {"dedupe_key": K, "headers": H, "body_is_envelope": True})
b("kafka: per-topic destination, keyed by subject", {"binding": "kafka", "envelope": E},
  {"destination": "osa.payments.events", "key": "svc://checkout/order/ord-5521"})
b("kafka: characters outside the topic set become _", {"binding": "kafka",
                                                      "envelope": {**E, "topic": "agent.cli/session 7.prompt"}},
  {"destination": "osa.agent.cli_session_7.prompt"})
b("kafka: no topic, no subject, no labels", {"binding": "kafka", "envelope": bare},
  {"destination": "osa._untopiced", "key": "svc://checkout",
   "headers": {k: v for k, v in H.items() if k not in ("osa-topic", "osa-sensitivity")}})
b("kafka: single layout", {"binding": "kafka", "layout": "single", "envelope": E}, {"destination": "osa.envelopes"})
long_topic = "metrics." + "x" * 250
b("kafka: a name over 249 characters is hashed", {"binding": "kafka", "envelope": {**E, "topic": long_topic}},
  {"destination": "osa._h." + sha(long_topic)})
b("kafka: a delivery topic per subscription", {"binding": "kafka", "subscriber": "fraud-agent"},
  {"delivery_destination": "osa._deliver.fraud-agent"})
b("kafka: a custom prefix", {"binding": "kafka", "prefix": "prod.osa.", "envelope": E},
  {"destination": "prod.osa.payments.events"})
b("nats: subject and Nats-Msg-Id", {"binding": "nats", "envelope": E},
  {"destination": "osa.payments.events", "headers": {**H, "Nats-Msg-Id": K}})
b("nats: whitespace, wildcards and empty tokens become _", {"binding": "nats", "envelope": {**E, "topic": "a..b c.*"}},
  {"destination": "osa.a._.b_c._"})
for pattern, flt in [("payments.*", "osa.payments.>"), ("payments.events", "osa.payments.events"),
                     ("*.events", "osa.>"), ("pay?ents.*", "osa.>"), ("*", "osa.>"), ("a.*.c", "osa.>")]:
    b(f"nats: filter for {pattern!r}", {"binding": "nats", "pattern": pattern}, {"filter": flt})
b("redis: stream key and fields", {"binding": "redis", "envelope": E},
  {"destination": "osa:payments.events",
   "field_names": sorted(["envelope", *H.keys()]), "body_is_envelope": True})
b("redis: keys are not mapped", {"binding": "redis", "envelope": {**E, "topic": "agent.cli/session 7"}},
  {"destination": "osa:agent.cli/session 7"})
b("sqs: FIFO ingress with group and deduplication ids", {"binding": "sqs", "fifo": True, "envelope": E},
  {"destination": "osa-ingress.fifo", "message_group_id": "svc://checkout/order/ord-5521",
   "message_deduplication_id": K, "attribute_names": sorted(H.keys())})
b("sqs: a standard queue sets neither id", {"binding": "sqs", "envelope": E},
  {"destination": "osa-ingress", "message_group_id": None, "message_deduplication_id": None})
long_subject = "svc://checkout/order/" + "9" * 120
b("sqs: a group id over 128 characters is hashed", {"binding": "sqs", "fifo": True,
                                                    "envelope": {**E, "subject": long_subject}},
  {"message_group_id": sha(long_subject)})
b("sqs: delivery queue names", {"binding": "sqs", "subscriber": "fraud.agent v2"},
  {"delivery_destination": "osa-deliver-fraud-agent-v2"})
long_sub = "s" * 90
b("sqs: a queue name over 80 characters is hashed", {"binding": "sqs", "fifo": True, "subscriber": long_sub},
  {"delivery_destination": "osa-h-" + sha("osa-deliver-" + long_sub)[:32] + ".fifo"})

bindings = {
    "name": "bindings_v0_9",
    "spec": "osa/0.9",
    "description": "OSA 0.9 draft, Appendix C: what a publisher sends for an envelope on Kafka, NATS JetStream, Redis "
                   "Streams and SQS (destination, key, headers, deduplication key, SQS ids), NATS filter subjects for "
                   "Tier 0 patterns, and delivery destinations. `prefix`, `layout` and `fifo` default to the binding's "
                   "defaults (osa., osa., osa:, osa-; per_topic; standard queues).",
    "handling": bh,
}

for name, doc in (("envelopes_v0_9", envelopes), ("bindings_v0_9", bindings)):
    (OUT / f"{name}.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(name, len(doc.get("cases", [])), "schema cases,", len(doc["handling"]), "handling cases")
