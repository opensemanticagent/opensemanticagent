import base64
import hashlib
import io
import json
import re
import string
import unicodedata
import unittest

from jsonschema import Draft202012Validator

from osa import mcp, spec


_NUMBERS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                             "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
_MONTHS = {w: f"{i:02d}" for i, w in enumerate("january february march april may june july august september october "
                                               "november december".split(), 1)}


def normalise(fact, equivalences=()):
    """A reference for the §13 core rules plus a profile equivalence list."""
    s = " ".join(unicodedata.normalize("NFKC", fact).casefold().split()).strip(string.punctuation + " ")
    s = " ".join(_NUMBERS.get(w, w) for w in s.split())
    m = re.fullmatch(r"([a-z]+) (\d{4})", s)
    if m and m.group(1) in _MONTHS:
        s = f"{m.group(2)}-{_MONTHS[m.group(1)]}"
    for cls in equivalences:
        forms = [normalise(t) for t in cls]
        if s in forms:
            return forms[0]
    return s


def record_hash(r):
    if r.get("tombstone"):
        return r["record_hash"]
    return "sha256:" + hashlib.sha256(json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                                      .encode()).hexdigest()


def check_chain(records):
    """A reference for §15.3: seq from 1 with no gaps, and each prev_hash the record hash of the record before.
    Returns (valid, seq of the first record that fails)."""
    prev = None
    for i, r in enumerate(records, 1):
        if r["seq"] != i or r.get("prev_hash") != (record_hash(prev) if prev else None):
            return False, r["seq"]
        prev = r
    return True, None


def rpc(method, params=None, mid=1):
    return mcp.handle({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}})


def tool(tool_name, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    return r


class McpTest(unittest.TestCase):
    def test_initialize_and_list(self):
        r = rpc("initialize", {"protocolVersion": "2025-06-18"})["result"]
        self.assertEqual(r["serverInfo"]["name"], "open-semantic-agent")
        tools = rpc("tools/list")["result"]["tools"]
        self.assertEqual(len(tools), 7)
        for t in tools:  # MCP directories require all four hints as booleans
            for h in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
                self.assertIsInstance(t["annotations"][h], bool, (t["name"], h))
            self.assertTrue(t["annotations"]["readOnlyHint"])

    def test_sections(self):
        ids = [s["id"] for s in tool("osa_list_sections")["structuredContent"]["sections"]]
        self.assertTrue({"1", "3", "6.3", "9.3", "A", "A.2"} <= set(ids), ids)
        s = tool("osa_get_section", section="§6.3")["structuredContent"]
        self.assertIn("Semantic dedupe", s["title"])
        self.assertEqual(tool("osa_get_section", section="dedupe")["structuredContent"]["id"], "6.3")
        whole = tool("osa_get_section", section="6")["structuredContent"]["text"]
        self.assertIn("### 6.8", whole)  # a top-level section includes its subsections
        self.assertTrue(tool("osa_get_section", section="nope-nothing")["isError"])

    def test_search(self):
        hits = tool("osa_search_spec", query="budget_tokens_per_hour")["structuredContent"]["matches"]
        self.assertTrue(hits and all(h["section"] for h in hits))

    def test_schemas_and_validation(self):
        self.assertIn("opensemanticagent.org", tool("osa_get_schema", name="envelope")["structuredContent"]["$id"])
        good = {"spec": "osa/0.3", "id": "e1", "source": "app://x", "time": "2026-11-21T10:00:00Z",
                "topic": "orders.placed", "data": {"n": 1}}
        self.assertTrue(tool("osa_validate", kind="envelope", document=good)["structuredContent"]["valid"])
        bad = tool("osa_validate", kind="envelope", document={"spec": "nope", "data": {}})["structuredContent"]
        self.assertFalse(bad["valid"])
        self.assertTrue(any("required" in e["message"] for e in bad["errors"]))
        self.assertTrue(tool("osa_validate", kind="unknown", document={})["isError"])

    def test_every_fixture_subscription_is_a_valid_manifest(self):
        names = [f["name"] for f in tool("osa_list_fixtures")["structuredContent"]["fixtures"]]
        self.assertIn("routing_v1", names)
        for n in names:
            for sub in tool("osa_get_fixture", name=n)["structuredContent"].get("subscriptions", []):
                r = spec.validate("subscription", sub)
                self.assertTrue(r["valid"], (n, sub.get("subscriber"), r["errors"]))

    def test_v0_3_schema_cases(self):
        fx = tool("osa_get_fixture", name="envelopes_v0_3")["structuredContent"]
        self.assertGreaterEqual(len(fx["cases"]), 16)
        for c in fx["cases"]:
            r = tool("osa_validate", kind=c["schema"], document=c["document"])["structuredContent"]
            self.assertEqual(r["valid"], c["valid"], (c["name"], r["errors"]))
        for h in fx["handling"]:  # handling cases must at least be valid envelopes
            self.assertTrue(spec.validate("envelope", h["envelope"])["valid"], h["name"])

    def test_v0_3_sections_and_schemas(self):
        ids = [s["id"] for s in tool("osa_list_sections")["structuredContent"]["sections"]]
        self.assertTrue({"6.9", "6.10", "B"} <= set(ids), ids)
        self.assertIn("Alerts", tool("osa_get_section", section="6.10")["structuredContent"]["title"])
        for k in ("metrics", "alert"):
            self.assertIn(k, tool("osa_get_schema", name=k)["structuredContent"]["$id"])

    def test_v0_4_recommendation_cases(self):
        fx = tool("osa_get_fixture", name="envelopes_v0_4")["structuredContent"]
        self.assertGreaterEqual(len(fx["cases"]), 12)
        for c in fx["cases"]:
            r = tool("osa_validate", kind=c["schema"], document=c["document"])["structuredContent"]
            self.assertEqual(r["valid"], c["valid"], (c["name"], r["errors"]))
        for h in fx["handling"]:
            self.assertTrue(spec.validate("envelope", h["envelope"])["valid"], h["name"])
        open_rec = fx["cases"][0]["document"]["data"]
        self.assertTrue(spec.validate("recommendation", open_rec)["valid"])
        self.assertFalse(spec.validate("recommendation", {**open_rec, "taken": 0})["valid"])  # taken only when done

    def test_v0_4_section_and_schema(self):
        self.assertIn("Recommendations", tool("osa_get_section", section="6.11")["structuredContent"]["title"])
        self.assertIn("recommendation", tool("osa_get_schema", name="recommendation")["structuredContent"]["$id"])
        hits = tool("osa_search_spec", query="Never run by itself")["structuredContent"]
        self.assertTrue(hits)

    def test_v0_5_notification_cases(self):
        fx = tool("osa_get_fixture", name="envelopes_v0_5")["structuredContent"]
        self.assertGreaterEqual(len(fx["cases"]), 11)
        for c in fx["cases"]:
            r = tool("osa_validate", kind=c["schema"], document=c["document"])["structuredContent"]
            self.assertEqual(r["valid"], c["valid"], (c["name"], r["errors"]))
        payload = {"$ref": spec.schema("notification")["$id"] + "#/$defs/payload"}
        v = Draft202012Validator(payload, registry=spec._registry())
        for c in fx["payload_cases"]:
            self.assertEqual(v.is_valid(c["document"]), c["valid"], c["name"])

    def test_v0_5_sections_and_schema(self):
        self.assertIn("Notification records", tool("osa_get_section", section="6.12")["structuredContent"]["title"])
        self.assertIn("Notification delivery", tool("osa_get_section", section="9.4")["structuredContent"]["title"])
        self.assertIn("notification", tool("osa_get_schema", name="notification")["structuredContent"]["$id"])
        self.assertTrue(tool("osa_search_spec", query="Never a command")["structuredContent"])

    def test_v0_5_label_trust_cases(self):
        fx = tool("osa_get_fixture", name="envelopes_v0_5")["structuredContent"]
        text = tool("osa_get_section", section="3")["structuredContent"]["text"]
        order = ["metadata", "content", "secret"]
        for h in fx["handling"]:  # valid envelopes, and expectations that follow the stricter-only rule
            env = h["envelope"]
            self.assertTrue(spec.validate("envelope", env)["valid"], (h["name"], spec.validate("envelope", env)["errors"]))
            want = h["expect"].get("handled_sensitivity")
            if want:
                for given in (env.get("labels", {}).get("sensitivity"), env.get("osa", {}).get("sensitivity")):
                    if given:
                        self.assertGreaterEqual(order.index(want), order.index(given), h["name"])
            check = h["expect"].get("label_checks_include")
            if check:
                self.assertIn(f"`{check}`", text, check)  # every check a fixture expects is named in §3
        rec = spec.validate("recommendation", {"recommendation": "x", "state": "undone", "taken": 0, "undo_result": "worked"})
        self.assertTrue(rec["valid"], rec["errors"])
        self.assertFalse(spec.validate("recommendation", {"recommendation": "x", "state": "open",
                                                          "actions": [{"action": "a"}], "undo_result": "failed"})["valid"])
        self.assertTrue(tool("osa_search_spec", query="Stricter only")["structuredContent"]["matches"])

    def test_v0_6_schema_cases(self):
        fx = tool("osa_get_fixture", name="envelopes_v0_6")["structuredContent"]
        self.assertGreaterEqual(len(fx["cases"]), 30)
        for c in fx["cases"]:
            r = tool("osa_validate", kind=c["schema"], document=c["document"])["structuredContent"]
            self.assertEqual(r["valid"], c["valid"], (c["name"], r["errors"]))
        for h in fx["handling"]:  # every envelope a handling case gives is valid
            for k, v in h["given"].items():
                if isinstance(v, dict) and "spec" in v:
                    self.assertTrue(spec.validate("envelope", v)["valid"], (h["name"], k))

    def test_v0_6_handling_follows_the_rules(self):
        fx = tool("osa_get_fixture", name="envelopes_v0_6")["structuredContent"]
        order = spec.schema("claim")["$defs"]["trust"]["enum"]  # strongest first
        ids = {s["id"] for s in tool("osa_list_sections")["structuredContent"]["sections"]}
        for h in fx["handling"]:
            g, e = h["given"], h["expect"]
            self.assertIn(h["section"], ids, h["name"])
            if "handled_trust" in e:  # trust is only ever lowered
                self.assertGreaterEqual(order.index(e["handled_trust"]), order.index(g["claim"]["data"]["trust"]), h["name"])
                lowered = e["handled_trust"] != g["claim"]["data"]["trust"]
                self.assertEqual(e["audit_outcome"], "lowered" if lowered else "kept", h["name"])
            if e.get("outcome") == "not_evidenced":  # no claim is used and none is generated
                self.assertEqual((e["used_claims"], e["generated_claims"]), ([], 0), h["name"])
            if "requirements" in g and "tier2" in g:  # a must requirement never accepted on Tier 2 alone
                req = next(r for r in g["requirements"]["data"]["requirements"] if r["id"] == g["requirement"])
                if req["level"] == "must":
                    self.assertNotEqual(e["outcome"], "accepted", h["name"])
            if "facts_in_segment" in g:  # the expected result follows from the facts listed, after §13 normalisation
                eq = g.get("equivalences", [])
                allowed = {normalise(f, eq) for f in g.get("facts_in_claim", [])} if g["segment"]["role"] == "claim" else set()
                missing = [f for f in g["facts_in_segment"] if normalise(f, eq) not in allowed]
                self.assertEqual(missing, e["unsupported_facts"], h["name"])
                self.assertEqual(e["check"] == "passed", not missing, h["name"])
                if e["check"] == "replaced":
                    self.assertEqual(g["segment"]["role"], "claim", h["name"])  # only claim segments can be replaced

    def test_v0_6_sections_and_schemas(self):
        for sid, title in (("6.13", "Claims"), ("6.14", "Requirements"), ("6.15", "Assembly"), ("6.16", "Process state"),
                           ("13", "Profiles")):
            self.assertIn(title, tool("osa_get_section", section=sid)["structuredContent"]["title"])
        for k in ("claim", "requirements", "assembly", "state"):
            self.assertIn(k, tool("osa_get_schema", name=k)["structuredContent"]["$id"])
        self.assertTrue(tool("osa_search_spec", query="MUST NOT generate a claim")["structuredContent"]["matches"])
        old = {"spec": "osa/0.6", "id": "x", "source": "svc://a", "time": "2026-12-03T10:00:00Z", "data": {},
               "osa": {"kind": "claim"}}
        self.assertFalse(spec.validate("envelope", old)["valid"])  # osa.kind stays bus-only; claims are typed by content_type

    def test_v0_7_schema_cases(self):
        fx = tool("osa_get_fixture", name="envelopes_v0_7")["structuredContent"]
        self.assertGreaterEqual(len(fx["cases"]), 18)
        for c in fx["cases"]:
            r = tool("osa_validate", kind=c["schema"], document=c["document"])["structuredContent"]
            self.assertEqual(r["valid"], c["valid"], (c["name"], r["errors"]))

    def test_v0_7_handling_follows_the_rules(self):
        fx = tool("osa_get_fixture", name="envelopes_v0_7")["structuredContent"]
        ids = {s["id"] for s in tool("osa_list_sections")["structuredContent"]["sections"]}
        sens, trust = ["metadata", "content", "secret"], spec.schema("claim")["$defs"]["trust"]["enum"]
        for h in fx["handling"]:
            g, e = h["given"], h["expect"]
            self.assertIn(h["section"], ids, h["name"])
            if "loosens" in e:  # a decision that loosens anything is deferred to the bus
                if "label" in g:
                    loosens = sens.index(g["edge_outcome"]["sensitivity"]) < sens.index(g["label"])
                else:
                    loosens = trust.index(g["edge_outcome"]["trust"]) < trust.index(g["trust"])
                self.assertEqual((e["loosens"], e["deferred"]), (loosens, loosens), h["name"])
            env = g.get("envelope")
            if env and g.get("edge_outcome") == "drop":  # strict envelopes and critical alerts are never withheld
                critical = env.get("data", {}).get("severity") == "critical"
                self.assertTrue(env.get("hints", {}).get("strict") or critical, h["name"])
                self.assertFalse(e["allowed"], h["name"])
            if "policy" in g:  # suspension needs the threshold and the minimum count
                rate = g["disagreed"] / g["redecided"]
                self.assertAlmostEqual(rate, e["rate"], 6)
                p = g["policy"]
                self.assertEqual(e["suspended"], rate > p["threshold"] and g["redecided"] >= p["min_redecided"], h["name"])
            if "in_rollout" in e:  # §14.6 rollout rule, recomputed
                for d, want in e["in_rollout"].items():
                    h8 = hashlib.sha256(f"{d}\n{g['model_hash']}".encode()).digest()[:8]
                    self.assertEqual(int.from_bytes(h8, "big") / 2**64 < g["rollout"], want, d)
            if "max_difference" in g:
                self.assertEqual(e["listed"], all(v <= g["tolerance"] for v in g["max_difference"].values()))
            if "sample_rate" in g:  # §14.5: above zero, and every device sampled
                self.assertEqual(e.get("allowed", True), g["sample_rate"] > 0, h["name"])
                if "decisions" in g:
                    self.assertEqual(len(g["decisions"]), g["devices_with_edge_decisions"])
                    self.assertGreaterEqual(e["min_sampled_per_device"], 1)
            if "tolerance" in g and "score" in g:  # §14.6: the edge band is δ + tolerance on each side
                band = g["delta"] + g["tolerance"]
                want = ("accept" if g["score"] >= g["threshold"] + band else
                        "reject" if g["score"] < g["threshold"] - band else "escalate")
                self.assertEqual(e["decision"], want, h["name"])
            if "device_registered_at" in g and g["device_registered_at"] != g["bus"]:  # edge rights are per bus
                self.assertFalse(e["accepted"], h["name"])
            if "record" in g and not g["registered"]:  # a presented verify record needs a registered key
                self.assertFalse(e["accepted"], h["name"])
            if "record" in g and "signature" not in g["record"]:
                self.assertFalse(e["accepted"], h["name"])
            if "record" in g and not e["accepted"]:
                self.assertEqual(e["handled_trust"], "self_asserted", h["name"])
            if "signing_input" in g:  # the payload is the JCS form of the record without its signature
                d = {k: v for k, v in g["decision"].items() if k != "signature"}
                self.assertEqual(g["signing_input"], json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False))

    def test_v0_7_signatures_verify(self):
        try:
            from cryptography.exceptions import InvalidSignature
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        except ImportError:
            self.skipTest("cryptography is not installed")
        fx = spec.fixture("envelopes_v0_7")
        key = Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(fx["test_key"]["public_key_jwk"]["x"] + "="))

        def verifies(record):
            head, _, sig = record["signature"].partition("..")
            body = {k: v for k, v in record.items() if k != "signature"}
            payload = base64.urlsafe_b64encode(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                                          ensure_ascii=False).encode()).rstrip(b"=").decode()
            try:
                key.verify(base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)), f"{head}.{payload}".encode())
                return True
            except InvalidSignature:
                return False
        for h in fx["handling"]:
            if "signature_valid" in h["expect"]:
                record = h["given"].get("decision") or h["given"]["record"]
                self.assertEqual(verifies(record), h["expect"]["signature_valid"], h["name"])

    def test_v0_7_sections_and_schema(self):
        self.assertIn("Edge placement", tool("osa_get_section", section="14")["structuredContent"]["title"])
        for sid in ("14.1", "14.3", "14.6", "14.9"):
            self.assertTrue(tool("osa_get_section", section=sid)["structuredContent"]["text"])
        self.assertIn("manifest", tool("osa_get_schema", name="manifest")["structuredContent"]["$id"])
        self.assertTrue(tool("osa_search_spec", query="cannot be withheld at the edge")["structuredContent"]["matches"])

    def test_v0_8_schema_cases(self):
        fx = tool("osa_get_fixture", name="envelopes_v0_8")["structuredContent"]
        self.assertGreaterEqual(len(fx["cases"]), 18)
        for c in fx["cases"]:
            r = tool("osa_validate", kind=c["schema"], document=c["document"])["structuredContent"]
            self.assertEqual(r["valid"], c["valid"], (c["name"], r["errors"]))
        for h in fx["handling"]:
            if "envelope" in h["given"]:
                self.assertTrue(spec.validate("envelope", h["given"]["envelope"])["valid"], h["name"])
            for r in h["given"].get("chain", []):
                self.assertTrue(spec.validate("audit", r)["valid"], h["name"])

    def test_v0_8_chains_follow_the_rules(self):
        fx = spec.fixture("envelopes_v0_8")
        ids = {s["id"] for s in spec.sections()}
        for h in fx["handling"]:
            g, e = h["given"], h["expect"]
            self.assertIn(h["section"], ids, h["name"])
            if "chain" in g:
                ok, bad = check_chain(g["chain"])
                self.assertEqual(ok, e["chain_valid"], h["name"])
                if not ok:
                    self.assertEqual(bad, e["first_bad_seq"], h["name"])
            if e.get("osa_signature") == "failed":  # never routed, never repaired
                self.assertEqual((e["routed"], e["dlq_class"], e["repaired"]), (False, "policy", False), h["name"])
            if "delivered" in e:  # match.signed delivers only verified envelopes
                self.assertEqual(e["delivered"], [v == "verified" for v in g["osa_signature"]], h["name"])
            if "delivery_changed_by" in g:
                self.assertEqual(e["delivery_has_signature"], g["delivery_changed_by"] is None, h["name"])

    def test_v0_8_signatures_verify(self):
        try:
            from cryptography.exceptions import InvalidSignature
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        except ImportError:
            self.skipTest("cryptography is not installed")
        fx = spec.fixture("envelopes_v0_8")
        keys = {k["kid"]: k for k in fx["test_keys"]["keys"]}

        def verifies(obj, exclude, subject):
            head, _, sig = obj["signature"].partition("..")
            kid = json.loads(base64.urlsafe_b64decode(head + "=" * (-len(head) % 4)))["kid"]
            k = keys.get(kid)
            if not k or k["subject"] != subject:
                return None  # unknown_key
            pub = Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(k["public_jwk"]["x"] + "="))
            body = json.dumps({f: v for f, v in obj.items() if f not in exclude}, sort_keys=True, separators=(",", ":"),
                              ensure_ascii=False).encode()
            payload = base64.urlsafe_b64encode(body).rstrip(b"=").decode()
            try:
                pub.verify(base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)), f"{head}.{payload}".encode())
                return True
            except InvalidSignature:
                return False
        for h in fx["handling"]:
            g, e = h["given"], h["expect"]
            if "envelope" in g and "signature" in g["envelope"] and "revoked" not in g and "osa_signature" in e:
                got = verifies(g["envelope"], ("signature", "osa"), g["envelope"]["source"])
                want = {"verified": True, "failed": False, "unknown_key": None}[e["osa_signature"]]
                self.assertEqual(got, want, h["name"])
            for r in g.get("chain", []):
                if r.get("action") == "checkpoint":
                    self.assertTrue(verifies(r, ("signature",), "svc://bus-1"), h["name"])

    def test_v0_8_sections_and_schemas(self):
        self.assertIn("Signatures", tool("osa_get_section", section="15")["structuredContent"]["title"])
        for sid in ("15.1", "15.2", "15.3"):
            self.assertTrue(tool("osa_get_section", section=sid)["structuredContent"]["text"])
        self.assertIn("signed", spec.schema("subscription")["properties"]["match"]["properties"])
        self.assertTrue(tool("osa_search_spec", query="MUST NOT be repaired")["structuredContent"]["matches"])

    def test_stdio(self):
        out = io.StringIO()
        mcp.serve(io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\nnot json\n'), out)
        lines = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual(lines[0]["result"], {})
        self.assertEqual(lines[1]["error"]["code"], -32700)


if __name__ == "__main__":
    unittest.main()
