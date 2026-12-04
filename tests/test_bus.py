import contextlib
import copy
import io
import json
import unittest

from osa import adapter, conformance, spec
from osa.bus import Bus, glob, redact, verify_chain
from osa.signing import KeyStore, jcs, record_hash

try:
    import cryptography  # noqa: F401
    from osa.signing import Signer
    HAVE_CRYPTO = True
except ImportError:  # pragma: no cover
    HAVE_CRYPTO = False

T = "2026-12-04T12:00:00Z"


def env(i="e1", **kw):
    e = {"spec": "osa/0.8", "id": i, "topic": "ledger.entries", "source": "svc://ledger", "time": T,
         "data": {"amount": 12, "email": "ana@example.com"}, "labels": {"pii": ["email"], "sensitivity": "metadata"}}
    e.update(kw)
    return e


class InProcess:
    """The reference adapter without a subprocess."""
    def __call__(self, request):
        return adapter.answer(request)


class RunnerTest(unittest.TestCase):
    def test_reference_bus_passes_l0(self):
        report = conformance.run(InProcess())
        failures = [r for r in report.results if r.status == "fail"]
        self.assertEqual(failures, [])
        self.assertTrue(report.passed)
        req = conformance.REQUIRED["L0"]
        for feat in req:
            self.assertTrue(any(r.feature == feat and r.status == "pass" for r in report.results), feat)

    def test_a_wrong_answer_fails(self):
        class Lenient(InProcess):  # treats every content envelope as not strict
            def __call__(self, request):
                r = super().__call__(request)
                if request.get("op") == "handle" and request["feature"] == "sensitivity":
                    r["observed"]["strict"] = False
                return r
        report = conformance.run(Lenient())
        self.assertFalse(report.passed)
        self.assertTrue(any(r.feature == "sensitivity" and r.status == "fail" for r in report.results))

    def test_missing_required_feature_fails(self):
        class NoTier0(InProcess):
            def __call__(self, request):
                r = super().__call__(request)
                if request.get("op") == "hello":
                    r["features"] = [f for f in r["features"] if f != "tier0"]
                return r
        self.assertFalse(conformance.run(NoTier0()).passed)

    def test_undeclared_features_are_skipped_not_failed(self):
        report = conformance.run(InProcess(), ["envelopes_v0_7"])
        self.assertTrue(all(r.status == "skip" for r in report.results if r.feature == "edge"))

    def test_compare(self):
        self.assertEqual(conformance.compare({"a": 1, "c_include": "x"}, {"a": 1.0, "c_include": ["x", "y"]}), [])
        self.assertEqual(len(conformance.compare({"a": True}, {"a": 1})), 1)
        self.assertEqual(conformance.compare({"a": None}, {}), ["a: not observed"])

    def test_cli_over_stdio(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(conformance.main(["--fixture", "envelopes_v0_3", "--json", "-"]), 0)
        self.assertTrue(json.loads(out.getvalue())["passed"])


class BusTest(unittest.TestCase):
    def test_tier0_and_redaction(self):
        bus = Bus(clock=lambda: T)
        bus.subscribe({"subscriber": "ledger", "match": {"topics": ["ledger.*"]}, "clearance": "pii:full"})
        bus.subscribe({"subscriber": "masked", "match": {"topics": ["ledger.*"]}, "clearance": "pii:masked"})
        bus.subscribe({"subscriber": "none", "match": {"topics": ["ledger.*"]}})
        bus.subscribe({"subscriber": "other", "match": {"topics": ["payments.*"]}})
        bus.subscribe({"subscriber": "intent", "match": {"intent": "ledger corrections"}})
        r = bus.publish(env())
        self.assertEqual(sorted(r.delivered), ["ledger", "masked", "none"])
        self.assertEqual(r.undecided, ["intent"])
        self.assertEqual(bus.consume("ledger")[0]["data"]["email"], "ana@example.com")
        self.assertEqual(bus.consume("masked")[0]["data"]["email"], "xxx@xxxxxxx.xxx")
        self.assertNotIn("email", bus.consume("none")[0]["data"])

    def test_mode_any_and_all(self):
        bus = Bus()
        all_ = {"subscriber": "a", "match": {"topics": ["ledger.*"], "intent": "x"}}
        any_ = {"subscriber": "b", "match": {"topics": ["ledger.*"], "intent": "x", "mode": "any"}}
        self.assertEqual(bus.tier0(all_, env()), "unsure")
        self.assertEqual(bus.tier0(any_, env()), "match")
        self.assertEqual(bus.tier0(all_, env(topic="pay.x")), "no_match")
        self.assertEqual(bus.tier0(any_, env(topic="pay.x")), "unsure")

    def test_idempotent_publish(self):
        bus = Bus()
        bus.subscribe({"subscriber": "s", "match": {"topics": ["*"]}})
        first = bus.publish(env())
        again = bus.publish(env(data={"amount": 13}))
        self.assertTrue(again.duplicate)
        self.assertEqual(again.delivered, [])
        dup = bus.explain(again.decisions[-1])
        self.assertEqual(dup["action"], "duplicate")
        self.assertIn("differs", dup["reason"])
        self.assertEqual(len(bus.consume("s", 10)), 1)
        self.assertEqual(first.decisions, again.decisions[:-1])

    def test_invalid_envelope_goes_to_dlq(self):
        bus = Bus()
        r = bus.publish({"id": "x"})
        self.assertEqual(r.dlq, "schema_mismatch")
        self.assertEqual(bus.dlq_list()[0]["class"], "schema_mismatch")
        bus.dlq_resolve(bus.dlq_list()[0]["id"])
        self.assertEqual(bus.dlq_list(), [])

    def test_label_checks(self):
        bus = Bus(floors=[{"source": "agent://*", "min_sensitivity": "content"}])
        h = bus.handling(env(data={"token": "ghp_" + "a1B2c3D4" * 5}))
        self.assertEqual((h.sensitivity, h.strict, h.label_checks), ("secret", True, ["secret.token"]))
        h = bus.handling(env(source="agent://cli", labels={}))
        self.assertEqual((h.sensitivity, h.label_checks, h.strict), ("content", ["floor"], True))
        h = bus.handling(env(data={"password": "correct horse battery staple"}))
        self.assertEqual(h.label_checks, [])  # spaces: a phrase, not a high-entropy string
        h = bus.handling(env(data={"api_key": "Zk3t9QpL0vXw2mN8rB5yH7cJ"}))
        self.assertEqual(h.label_checks, ["secret.high_entropy"])

    def test_secret_never_in_history(self):
        bus = Bus()
        bus.publish(env("s1", labels={"sensitivity": "secret"}))
        bus.publish(env("m1"))
        self.assertEqual([e["id"] for e in bus.history_query(["ledger.*"])], ["m1"])

    def test_glob(self):
        self.assertTrue(glob("payments.*", "payments.events"))
        self.assertTrue(glob("agent.*.prompt", "agent.cli.prompt"))
        self.assertFalse(glob("payments.*", "refunds.events"))
        self.assertFalse(glob("*", None))

    def test_redact_reports_change(self):
        self.assertEqual(redact({"a": 1}, [], "pii:none"), ({"a": 1}, False))
        self.assertEqual(redact({"a": {"b": "x1"}}, ["a.b"], "pii:masked"), ({"a": {"b": "x9"}}, True))

    def test_every_audit_record_is_valid(self):
        bus = Bus(floors=[{"topic": "ledger.*", "min_sensitivity": "content"}])
        bus.subscribe({"subscriber": "s", "match": {"topics": ["*"]}})
        bus.publish(env())
        bus.publish(env())
        bus.publish({"id": "bad"})
        for r in bus.audit:
            v = spec.validate("audit", r)
            self.assertTrue(v["valid"], (r, v["errors"]))
        self.assertTrue(verify_chain(bus.audit)["valid"])


class SigningTest(unittest.TestCase):
    def test_jcs(self):
        self.assertEqual(jcs({"b": [1e21, 1e-7, 1e-6, 0.1, 123.0], "a": "é"}), '{"a":"é","b":[1e+21,1e-7,0.000001,0.1,123]}')

    @unittest.skipUnless(HAVE_CRYPTO, "needs cryptography")
    def test_signed_envelope_end_to_end(self):
        pub, bus_key = Signer.ed25519("ledger-k1"), Signer.es256("bus-k1")
        ks = KeyStore()
        ks.register("svc://ledger", "ledger-k1", pub.public_jwk())
        ks.register("svc://bus", "bus-k1", bus_key.public_jwk())
        bus = Bus(keystore=ks, signer=bus_key, checkpoint_every=3, clock=lambda: T)
        bus.subscribe({"subscriber": "full", "match": {"topics": ["*"], "signed": True}, "clearance": "pii:full"})
        bus.subscribe({"subscriber": "none", "match": {"topics": ["*"]}})
        e = env()
        e["signature"] = pub.sign(e, ("signature", "osa"))
        r = bus.publish(e)
        self.assertEqual(r.handling.signature, "verified")
        self.assertEqual(sorted(r.delivered), ["full", "none"])
        self.assertIn("signature", bus.consume("full")[0])       # unchanged delivery keeps it
        self.assertNotIn("signature", bus.consume("none")[0])    # redacted delivery drops it

        tampered = copy.deepcopy(e)
        tampered["id"] = "e2"
        r = bus.publish(tampered)
        self.assertEqual((r.handling.signature, r.dlq, r.delivered), ("failed", "policy", []))
        self.assertFalse(bus.dlq_list()[0]["repairable"])

        unsigned = env("e3")
        self.assertEqual(bus.publish(unsigned).delivered, ["none"])  # match.signed skips it

        for i in range(4, 9):
            bus.publish(env(f"e{i}"))
        checkpoints = [x for x in bus.audit if x["action"] == "checkpoint"]
        self.assertGreaterEqual(len(checkpoints), 2)
        for x in bus.audit:
            self.assertTrue(spec.validate("audit", x)["valid"], x)
        v = verify_chain(bus.audit, ks, "svc://bus")
        self.assertTrue(v["valid"])
        self.assertEqual(v["signed_through"], checkpoints[-1]["seq"])

        erased = bus.audit[1]["decision_id"]
        bus.erase(erased)
        self.assertTrue(verify_chain(bus.audit, ks, "svc://bus")["valid"])
        self.assertTrue(spec.validate("audit", bus.audit[1])["valid"])

        bus.audit[2]["reason"] = "edited"
        self.assertEqual(verify_chain(bus.audit, ks, "svc://bus")["first_bad_seq"], 4)

        rng = bus.audit_range("bus/a", 4, 5)
        self.assertEqual([x["seq"] for x in rng][:2], [4, 5])
        self.assertEqual(rng[-1]["action"], "checkpoint")

    @unittest.skipUnless(HAVE_CRYPTO, "needs cryptography")
    def test_key_validity(self):
        s = Signer.ed25519("k1")
        ks = KeyStore()
        ks.register("svc://a", "k1", s.public_jwk(), not_before="2026-12-01T00:00:00Z")
        obj = {"x": 1}
        jws = s.sign(obj)
        self.assertEqual(ks.check(jws, obj, "svc://a", T), "verified")
        self.assertEqual(ks.check(jws, obj, "svc://b", T), "unknown_key")
        self.assertEqual(ks.check(jws, obj, "svc://a", "2026-11-30T00:00:00Z"), "unknown_key")
        self.assertEqual(ks.check(jws, {"x": 2}, "svc://a", T), "failed")
        ks.revoke("k1", "2026-12-04T11:00:00Z")
        self.assertEqual(ks.check(jws, obj, "svc://a", T), "unknown_key")

    def test_record_hash_of_tombstone(self):
        self.assertEqual(record_hash({"tombstone": True, "record_hash": "sha256:ab"}), "sha256:ab")


if __name__ == "__main__":
    unittest.main()
