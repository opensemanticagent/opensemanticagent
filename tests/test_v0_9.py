import json
import unittest
from fnmatch import fnmatchcase
from unittest import mock

from osa import adapter, bindings, bus as busmod, conformance, patterns, spec
from osa.bus import Bus, ScriptedModel
from osa.tenancy import Budgets, Tenancy

T = "2026-12-05T10:00:00Z"


def env(i="e1", **kw):
    e = {"spec": "osa/0.9", "id": i, "topic": "orders.created", "source": "svc://shop", "time": T, "data": {"n": 1}}
    e.update(kw)
    return e


def run(fixtures=("envelopes_v0_9", "bindings_v0_9")):
    return conformance.run(adapter.answer, list(fixtures))


def failing(report, feature):
    return [r for r in report.results if r.feature == feature and r.status == "fail"]


class FixturesTest(unittest.TestCase):
    def test_reference_bus_passes_every_0_9_case(self):
        report = run()
        self.assertEqual([r for r in report.results if r.status == "fail"], [])
        for feat in ("tier0", "idempotency", "clearance", "audit", "mediation", "digests", "dlq_repair", "tenancy",
                     "bindings"):
            self.assertTrue(any(r.feature == feat and r.status == "pass" for r in report.results), feat)

    def test_a_shell_glob_fails_the_pattern_cases(self):
        with mock.patch.object(busmod, "glob", lambda p, v: v is not None and fnmatchcase(v, p)):
            self.assertTrue(failing(run(["envelopes_v0_9"]), "tier0"))

    def test_another_mask_fails_the_clearance_cases(self):
        with mock.patch.object(patterns, "mask", lambda v: "***"):
            self.assertTrue(failing(run(["envelopes_v0_9"]), "clearance"))

    def test_a_bus_that_transforms_strict_envelopes_fails(self):
        real = Bus._mediate

        def eager(self, envelope, h, *a):
            return real(self, envelope, busmod.Handling(h.sensitivity, False, [], False, None, 2), *a)
        with mock.patch.object(Bus, "_mediate", eager):
            self.assertTrue(failing(run(["envelopes_v0_9"]), "mediation"))

    def test_l2_requires_mediation_and_digests(self):
        self.assertTrue({"mediation", "digests"} <= conformance.REQUIRED["L2"])
        self.assertTrue({"idempotency", "clearance", "audit"} <= conformance.REQUIRED["L0"])

    def test_every_handling_case_has_a_feature(self):
        for name in ("envelopes_v0_9", "bindings_v0_9"):
            for case in spec.fixture(name)["handling"]:
                self.assertIn(conformance.handling_feature(name, case), conformance.FEATURES, case["name"])


class PatternsTest(unittest.TestCase):
    def test_glob(self):
        g = patterns.glob
        self.assertTrue(g("payments.*", "payments.eu.refunds"))
        self.assertFalse(g("payments.*", "payments"))
        self.assertTrue(g("a?c", "abc"))
        self.assertFalse(g("[ab]", "a"))
        self.assertTrue(g("[ab]", "[ab]"))
        self.assertTrue(g("a\\b", "a\\b"))
        self.assertTrue(g("*", ""))
        self.assertFalse(g("*", None))
        self.assertTrue(g("x*", "x\ny"))

    def test_mask(self):
        self.assertEqual(patterns.mask("Ana López 42!"), "Xxx Xxxxx 99!")
        self.assertEqual(patterns.mask({"a": [1, True, None, 2.5]}), {"a": [0, False, None, 0]})


class BusL2Test(unittest.TestCase):
    CONTRACT = {"type": "object", "required": ["amount"], "properties": {"amount": {"type": "number"}}}

    def bus(self, **model):
        b = Bus(model=ScriptedModel(**model), contracts={"c": self.CONTRACT}, clock=lambda: T)
        b.subscribe({"subscriber": "s", "match": {"topics": ["orders.*"]}, "contract": {"schema": "c"}})
        return b

    def test_mediated_delivery_drops_the_signature(self):
        b = self.bus(transform=[{"amount": 1}])
        b.publish(env(data={"total": "1"}, hints={"strict": False}, signature="x..y"))
        got = b.consume("s")[0]
        self.assertEqual(got["data"], {"amount": 1})
        self.assertNotIn("signature", got)

    def test_dlq_resolve_with_a_repair(self):
        b = self.bus(transform=[{"bad": 1}])
        b.publish(env(data={"total": "1"}, hints={"strict": False}))
        entry = b.dlq_list()[0]
        self.assertEqual((entry["class"], entry["subscriber"], entry["status"]), ("schema_mismatch", "s", "open"))
        with self.assertRaises(ValueError):
            b.dlq_resolve(entry["id"], "repair", {"amount": "no"})
        b.dlq_resolve(entry["id"], "repair", {"amount": 2})
        self.assertEqual(b.consume("s")[0]["osa"]["kind"], "repair")
        self.assertEqual(b.dlq_list(), [])

    def test_digest_without_a_model_delivers_each_item(self):
        b = Bus(clock=lambda: T)
        b.subscribe({"subscriber": "d", "match": {"topics": ["*"]}, "delivery": {"mode": "digest", "digest_window": "1m"}})
        b.publish(env("a", hints={"strict": False}))
        b.publish(env("b", hints={"strict": False}))
        self.assertEqual(b.consume("d"), [])
        b.flush(force=True)
        self.assertEqual([e["id"] for e in b.consume("d")], ["a", "b"])

    def test_every_new_audit_record_is_valid(self):
        b = self.bus(transform=[{"x": 1}], repair=[{"amount": 3}])
        b.subscribe({"subscriber": "d", "match": {"topics": ["*"]}, "delivery": {"mode": "digest", "digest_window": "1m"}})
        b.model.answers["summarize"] = ["one order"]
        b.publish(env(data={"total": "1"}, hints={"strict": False}))
        b.publish(env())
        b.flush(force=True)
        actions = {r["action"] for r in b.audit}
        self.assertTrue({"transform", "repair", "digest", "duplicate", "route"} <= actions, actions)
        for r in b.audit:
            self.assertTrue(spec.validate("audit", r)["valid"], r)


class TenancyTest(unittest.TestCase):
    CONFIG = {"tenants": [{"tenant": "a", "publishers": ["svc://a-*"], "subscribers": ["a-*"],
                           "budget": {"tokens_per_hour": 100}},
                          {"tenant": "b", "publishers": ["svc://b-*"], "subscribers": ["b-*"]}]}

    def test_history_is_per_tenant(self):
        b = Bus(tenancy=Tenancy(self.CONFIG), clock=lambda: T)
        b.publish(env("1", source="svc://a-x"))
        b.publish(env("2", source="svc://b-x"))
        self.assertEqual([e["id"] for e in b.history_query(["*"], tenant="b")], ["2"])
        self.assertEqual(b.history_query(["*"]), [])  # a caller with no tenant sees nothing

    def test_budget_status(self):
        budgets = Budgets(Tenancy(self.CONFIG), {"a-1": {"subscriber": "a-1", "match": {"topics": ["*"]},
                                                         "model_policy": {"budget_tokens_per_hour": 50}}})
        budgets.request(T, 30, subscriber="a-1")
        status = {(s["scope"], s["window"]): s["used"] for s in budgets.status("a", T)}
        self.assertEqual(status, {("tenant", "hour"): 30, ("subscription", "hour"): 30})
        self.assertEqual(budgets.status("b", T), [])

    def test_invalid_config(self):
        with self.assertRaises(ValueError):
            Tenancy({"tenants": [{"tenant": "a b"}]})


class BindingsTest(unittest.TestCase):
    def test_claim_check_round_trip(self):
        e = env()
        stored = json.dumps(e).encode()
        cc = json.dumps(bindings.claim_check("blob-1", stored))
        self.assertEqual(bindings.envelope_from_body(cc, {"blob-1": stored}.get), e)
        with self.assertRaises(ValueError):
            bindings.envelope_from_body(cc, {"blob-1": stored + b" "}.get)
        with self.assertRaises(ValueError):
            bindings.envelope_from_body("[1]")

    def test_headers_never_carry_data_or_subject(self):
        h = bindings.headers(env(subject="person://p1", signature="a..b", labels={"pii": ["n"]}))
        self.assertFalse({"data", "subject", "signature", "osa-subject"} & set(h))

    def test_unknown_binding(self):
        with self.assertRaises(ValueError):
            bindings.destination("mqtt", env())


if __name__ == "__main__":
    unittest.main()
