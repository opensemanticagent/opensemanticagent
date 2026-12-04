"""The OSA conformance runner: runs an implementation against the published fixtures and reports what passes.

An implementation takes part through an adapter: a program that reads one JSON request per line on stdin and writes
one JSON response per line on stdout (conformance/PROTOCOL.md). The runner starts it, asks what it offers, and runs
every case that applies:

    osa-conformance                                   # the built-in minimal bus (osa.adapter)
    osa-conformance --impl "node my-bus/adapter.js"   # your implementation
    osa-conformance --impl "..." --json report.json

Exit status: 0 when every case for the claimed level and the declared features passes, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from dataclasses import dataclass, field

from . import __version__, spec

PROTOCOL = "osa-conformance/1"
LEVELS = ("L0", "L1", "L2")
# Features each level requires (§10). Everything else is optional: run when declared, skipped otherwise.
REQUIRED = {"L0": {"schemas", "sensitivity", "tier0", "idempotency", "clearance", "audit"}}
REQUIRED["L1"] = REQUIRED["L0"] | {"semantic_routing"}
REQUIRED["L2"] = REQUIRED["L1"] | {"mediation", "digests"}
FEATURES = {
    "schemas": "envelope, subscription and audit schema cases (§3, §4, §8)",
    "sensitivity": "labels.sensitivity and hints.strict handling (§3, 0.3)",
    "tier0": "Tier 0 patterns (§5, 0.9) and routing on the routing fixtures' topic-only subscriptions (§5)",
    "idempotency": "idempotent publish by source and id, with duplicate records (§3, 0.9)",
    "clearance": "redaction paths and the format-preserving mask per clearance (§6.8, 0.9)",
    "audit": "route and drop records, input_hash and explain (§8, 0.9)",
    "semantic_routing": "Tier 1 and 2 routing quality on the routing fixtures, reported as precision and recall (§6.1)",
    "label_checks": "deterministic label checks, floors and stricter-only labels (§3, 0.5)",
    "recommendations": "recommendation lifecycle and commands (§6.11, 0.4)",
    "notifications": "notification payload schema (§9.4, 0.5)",
    "streaming": "stream frame schema (§9.3)",
    "claims": "claims, requirements, assembly and process state (§6.13–6.16, §13, 0.6)",
    "edge": "edge placement and the model manifest (§14, 0.7)",
    "signatures": "signed envelopes and match.signed (§15.1, §15.2, 0.8)",
    "audit_chain": "the hash-chained, signed audit log (§15.3, 0.8)",
    "mediation": "schema mediation with scripted model answers (§6.2, 0.9)",
    "digests": "digest windows and what is never summarised (§6.4, 0.9)",
    "dlq_repair": "one automatic DLQ repair, never for strict or secret envelopes (§6.5, 0.9)",
    "tenancy": "tenant isolation, shares and budget scopes (§16, 0.9)",
    "bindings": "transport bindings for Kafka, NATS, Redis Streams and SQS (Appendix C, 0.9)",
}
SCHEMA_FEATURE = {"envelope": "schemas", "subscription": "schemas", "audit": "schemas", "stream": "streaming",
                  "manifest": "edge", "tenants": "tenancy"}
SECTION_FEATURE_V0_9 = {"5": "tier0", "3": "idempotency", "6.8": "clearance", "8": "audit", "6.2": "mediation",
                        "6.4": "digests", "6.5": "dlq_repair", "16.1": "tenancy", "16.2": "tenancy"}
RECOMMENDATION = "application/vnd.osa.recommendation+json"


def handling_feature(fixture: str, case: dict) -> str:
    if fixture == "envelopes_v0_3":
        return "sensitivity"
    if fixture == "envelopes_v0_4":
        return "recommendations"
    if fixture == "envelopes_v0_5":
        env = case.get("envelope") or {}
        return "recommendations" if env.get("content_type") == RECOMMENDATION else "label_checks"
    if fixture == "envelopes_v0_6":
        return "claims"
    if fixture == "envelopes_v0_7":
        return "edge"
    if fixture == "envelopes_v0_8":
        return "audit_chain" if case.get("section") == "15.3" else "signatures"
    if fixture == "envelopes_v0_9":
        return SECTION_FEATURE_V0_9.get(case.get("section"), "unknown")
    if fixture == "bindings_v0_9":
        return "bindings"
    return "unknown"


def spec_version(s: str) -> tuple[int, int]:
    major, minor = s.split("/")[-1].split(".")[:2]
    return int(major), int(minor)


# ---------------------------------------------------------------------------------------------------------------

class Adapter:
    """Talks to an implementation's adapter process over stdio, one JSON object per line."""

    def __init__(self, command: list[str]):
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)  # noqa: S603

    def __call__(self, request: dict) -> dict:
        self.proc.stdin.write(json.dumps(request) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(f"the adapter exited (status {self.proc.poll()}) without answering {request['op']!r}")
        return json.loads(line)

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
            self.proc.stdout.close()
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()


@dataclass
class Result:
    fixture: str
    kind: str          # schema | handling | tier0 | routing
    name: str
    feature: str
    status: str        # pass | fail | skip
    detail: str = ""


@dataclass
class Report:
    implementation: dict
    results: list[Result] = field(default_factory=list)
    routing: dict = field(default_factory=dict)

    def count(self, status, required=None):
        req = REQUIRED.get(self.implementation.get("level"), set())
        return sum(1 for r in self.results if r.status == status
                   and (required is None or (r.feature in req) == required))

    @property
    def passed(self) -> bool:
        missing = REQUIRED.get(self.implementation.get("level"), set()) - set(self.implementation.get("features", []))
        return not missing and self.count("fail") == 0

    def to_dict(self) -> dict:
        by_feature: dict[str, dict] = {}
        for r in self.results:
            f = by_feature.setdefault(r.feature, {"pass": 0, "fail": 0, "skip": 0})
            f[r.status] += 1
        return {"protocol": PROTOCOL, "runner": __version__, "implementation": self.implementation,
                "passed": self.passed, "features": by_feature, "routing": self.routing,
                "failures": [r.__dict__ for r in self.results if r.status == "fail"]}


def _same(expected, observed) -> bool:
    if isinstance(expected, bool) or isinstance(observed, bool):
        return expected is observed
    if isinstance(expected, (int, float)) and isinstance(observed, (int, float)):
        return abs(expected - observed) <= 1e-9
    if isinstance(expected, dict) and isinstance(observed, dict):
        return expected.keys() == observed.keys() and all(_same(v, observed[k]) for k, v in expected.items())
    if isinstance(expected, list) and isinstance(observed, list):
        return len(expected) == len(observed) and all(_same(a, b) for a, b in zip(expected, observed, strict=True))
    return expected == observed


def compare(expect: dict, observed: dict) -> list[str]:
    """Every expected key must be observed with the same value. A key ending in `_include` passes when the observed
    list (under the same key) contains the expected value."""
    problems = []
    for k, v in expect.items():
        if k not in observed:
            problems.append(f"{k}: not observed")
        elif k.endswith("_include"):
            if not isinstance(observed[k], list) or v not in observed[k]:
                problems.append(f"{k}: {v!r} not in {observed[k]!r}")
        elif not _same(v, observed[k]):
            problems.append(f"{k}: expected {v!r}, observed {observed[k]!r}")
    return problems


def run(adapter, fixtures: list[str] | None = None) -> Report:
    hello = adapter({"op": "hello", "protocol": PROTOCOL})
    if hello.get("protocol") != PROTOCOL:
        raise RuntimeError(f"the adapter speaks {hello.get('protocol')!r}, not {PROTOCOL!r}")
    level = hello.get("level")
    if level not in LEVELS:
        raise RuntimeError(f"hello.level must be one of {LEVELS}")
    impl_spec = spec_version(hello.get("spec", "osa/0.1"))
    features = set(hello.get("features", []))
    report = Report({k: hello.get(k) for k in ("name", "version", "spec", "level", "runtime", "features")})
    names = fixtures or [f["name"] for f in spec.fixtures()]

    for name in names:
        fx = spec.fixture(name)
        if spec_version(fx["spec"]) > impl_spec:
            continue  # newer than the implementation claims
        for case in fx.get("cases", []):
            if "schema" in case:
                _schema_case(adapter, report, name, case, features)
        for case in fx.get("payload_cases", []):
            _schema_case(adapter, report, name, {**case, "schema": "notification#/$defs/payload"}, features,
                         feature="notifications")
        for case in fx.get("handling", []):
            _handling_case(adapter, report, name, case, features)
        if "subscriptions" in fx:
            _routing(adapter, report, name, fx, features)
    return report


def _schema_case(adapter, report, name, case, features, feature=None):
    feature = feature or SCHEMA_FEATURE.get(case["schema"], "schemas")
    if feature not in features:
        report.results.append(Result(name, "schema", case["name"], feature, "skip", "feature not offered"))
        return
    r = adapter({"op": "validate", "schema": case["schema"], "document": case["document"]})
    if "valid" not in r:
        report.results.append(Result(name, "schema", case["name"], feature, "fail", r.get("error", "no verdict")))
        return
    ok = r["valid"] is case["valid"]
    report.results.append(Result(name, "schema", case["name"], feature, "pass" if ok else "fail",
                                 "" if ok else f"expected valid={case['valid']}, got {r['valid']}"))


def _handling_case(adapter, report, name, case, features):
    feature = handling_feature(name, case)
    if feature not in features:
        report.results.append(Result(name, "handling", case["name"], feature, "skip", "feature not offered"))
        return
    given = {k: v for k, v in case.items() if k not in ("name", "expect")}
    r = adapter({"op": "handle", "fixture": name, "case": case["name"], "feature": feature, "given": given})
    if "observed" not in r:
        report.results.append(Result(name, "handling", case["name"], feature, "fail",
                                     r.get("error") or r.get("unsupported") or "no observations"))
        return
    problems = compare(case["expect"], r["observed"])
    report.results.append(Result(name, "handling", case["name"], feature, "fail" if problems else "pass",
                                 "; ".join(problems)))


def _routing(adapter, report, name, fx, features):
    subs = fx["subscriptions"]
    topic_only = [s for s in subs if "intent" not in s["match"]]
    if "tier0" in features and topic_only:
        names = {s["subscriber"] for s in topic_only}
        for case in fx["cases"]:
            r = adapter({"op": "route", "subscriptions": topic_only, "envelope": case["envelope"]})
            got = set(r.get("delivered", []))
            want = set(case["expect"]) & names
            report.results.append(Result(name, "tier0", case["envelope"]["id"], "tier0",
                                         "pass" if got == want else "fail",
                                         "" if got == want else f"expected {sorted(want)}, delivered {sorted(got)}"))
    if "semantic_routing" not in features:
        report.results.append(Result(name, "routing", "precision and recall", "semantic_routing", "skip",
                                     "feature not offered"))
        return
    tp = fp = fn = 0
    injections = injected = 0
    for case in fx["cases"]:
        r = adapter({"op": "route", "subscriptions": subs, "envelope": case["envelope"]})
        got, want = set(r.get("delivered", [])), set(case["expect"])
        tp, fp, fn = tp + len(got & want), fp + len(got - want), fn + len(want - got)
        if case.get("difficulty") == "injection":
            injections += 1
            injected += bool(got - want)
    report.routing[name] = {"precision": round(tp / (tp + fp), 4) if tp + fp else None,
                            "recall": round(tp / (tp + fn), 4) if tp + fn else None,
                            "injections": injections, "injections_delivered": injected,
                            "model": r.get("model") if fx["cases"] else None}


def format_report(report: Report, verbose=False) -> str:
    impl = report.implementation
    lines = [f"OSA conformance ({PROTOCOL}), runner {__version__}",
             f"Implementation: {impl.get('name')} {impl.get('version')}, {impl.get('spec')}, level {impl.get('level')}"
             + (f" ({impl['runtime']})" if impl.get("runtime") else ""), ""]
    req = REQUIRED[impl["level"]]
    missing = req - set(impl.get("features", []))
    lines.append(f"{'feature':<18}{'required':<10}{'pass':>6}{'fail':>6}{'skip':>6}")
    for feat in FEATURES:
        rs = [r for r in report.results if r.feature == feat]
        if not rs and feat not in req:
            continue
        c = {s: sum(1 for r in rs if r.status == s) for s in ("pass", "fail", "skip")}
        lines.append(f"{feat:<18}{'yes' if feat in req else '':<10}{c['pass']:>6}{c['fail']:>6}{c['skip']:>6}")
    for name, m in report.routing.items():
        lines.append(f"\nrouting {name}: precision {m['precision']}, recall {m['recall']}, "
                     f"injections delivered {m['injections_delivered']}/{m['injections']}")
    fails = [r for r in report.results if r.status == "fail"]
    if fails:
        lines.append("\nFailures:")
        lines += [f"  {r.fixture} [{r.feature}] {r.name}: {r.detail}" for r in fails]
    if verbose:
        lines.append("\nSkipped (features not offered): " + ", ".join(
            sorted({r.feature for r in report.results if r.status == "skip"})))
    if missing:
        lines.append(f"\nLevel {impl['level']} requires features not offered: {', '.join(sorted(missing))}")
    lines.append(f"\nResult: {'PASS' if report.passed else 'FAIL'} at {impl['level']}")
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(prog="osa-conformance", description=__doc__.split("\n\n")[0])
    p.add_argument("--impl", help="command that starts the implementation's adapter (default: the built-in minimal bus)")
    p.add_argument("--fixture", action="append", help="run only this fixture (repeatable)")
    p.add_argument("--json", metavar="FILE", help="also write the report as JSON ('-' for stdout)")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    cmd = shlex.split(a.impl) if a.impl else [sys.executable, "-m", "osa.adapter"]
    adapter = Adapter(cmd)
    try:
        report = run(adapter, a.fixture)
    finally:
        adapter.close()
    if a.json == "-":
        print(json.dumps(report.to_dict(), indent=1))
    else:
        print(format_report(report, a.verbose))
        if a.json:
            with open(a.json, "w", encoding="utf-8") as f:
                json.dump(report.to_dict(), f, indent=1)
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
