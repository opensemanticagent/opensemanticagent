# Conformance runner protocol (`osa-conformance/1`)

The conformance runner (`osa-conformance`, in the `open-semantic-agent` package) runs an implementation against the fixtures in `conformance/fixtures/` and reports what passes, per feature and for the conformance level the implementation claims (SPEC §10).

```bash
pip install "open-semantic-agent[signatures]"
osa-conformance                                  # the reference bus
osa-conformance --impl "node my-bus/adapter.js"  # your implementation
osa-conformance --impl "..." --json report.json  # also write a JSON report
osa-conformance --fixture envelopes_v0_8         # one fixture
```

The exit status is 0 when the implementation passes at its claimed level, and 1 otherwise. Include the JSON report when you add an implementation to `IMPLEMENTATIONS.md`.

## The adapter

An implementation takes part through an **adapter**: a program that reads one JSON request per line on stdin and writes one JSON response per line on stdout, in order. It can drive the implementation in any way it likes (in process, over the network, through its MCP server). `osa/adapter.py` is the adapter for the reference bus and can be used as a model.

An adapter that cannot answer a request writes `{"error": "..."}`. The runner records that case as a failure and goes on.

### `hello`

```json
{"op": "hello", "protocol": "osa-conformance/1"}
```
```json
{"protocol": "osa-conformance/1", "name": "my-bus", "version": "1.2.0", "spec": "osa/0.8",
 "level": "L0", "runtime": "bus", "features": ["schemas", "sensitivity", "tier0", "signatures"]}
```

- `spec`: the newest spec version the implementation follows. Fixtures for later versions are not run.
- `level`: `L0`, `L1` or `L2` (§10). `runtime` is `bus` or `edge` (an L1 edge library, §10).
- `features`: what the implementation offers, from the table below. A level fails if a feature it requires is missing. Optional features are run only when declared; cases for the others are reported as skipped.

| Feature | Required at | What the runner checks |
|---|---|---|
| `schemas` | L0 | Envelope, subscription and audit schema cases: the implementation accepts exactly the valid documents |
| `sensitivity` | L0 | `labels.sensitivity` and `hints.strict` handling (§3), `envelopes_v0_3` |
| `tier0` | L0 | Tier 0 routing (§5) on the routing fixtures, with only their topic-only subscriptions |
| `semantic_routing` | L1 | Routing with every subscription; precision, recall and injections delivered are reported per fixture, not pass/fail (§10) |
| `label_checks` | optional | Label checks, floors and stricter-only labels (§3, 0.5) |
| `recommendations` | optional | Recommendation lifecycle and commands (§6.11) |
| `notifications` | optional | The device notification payload schema (§9.4) |
| `streaming` | optional | Stream message schema cases (§9.3) |
| `claims` | optional | Claims, requirements, assembly and process state (§6.13–6.16, §13) |
| `edge` | optional | Edge placement and the model manifest (§14) |
| `signatures` | optional | Signed envelopes and `match.signed` (§15.1, §15.2) |
| `audit_chain` | optional | The hash-chained, signed audit log (§15.3) |

### `validate`

```json
{"op": "validate", "schema": "envelope", "document": {...}}
```
```json
{"valid": true}
```

`schema` is a schema name (`envelope`, `subscription`, `audit`, `stream`, `manifest`, …) or a name and a JSON pointer into it, such as `notification#/$defs/payload`.

### `route`

```json
{"op": "route", "subscriptions": [{...}, ...], "envelope": {...}}
```
```json
{"delivered": ["fraud-agent"], "model": {"provider": "...", "model": "..."}}
```

Start from a clean state: register exactly these subscriptions, publish the envelope, and list the subscribers it was delivered to. `model` is optional and is copied into the routing report.

### `handle`

```json
{"op": "handle", "fixture": "envelopes_v0_8", "case": "a label changed after signing fails",
 "feature": "signatures", "given": {...}}
```
```json
{"observed": {"osa_signature": "failed", "routed": false, "dlq_class": "policy", ...}}
```

`given` is the fixture's handling case without its `name` and `expect`: for 0.3 to 0.5 fixtures an `envelope` (and sometimes a `floor`), from 0.6 a `section` and a `given` object. Keys like `test_keys` that the case needs are in the fixture itself, which the adapter reads from `conformance/fixtures/` or from the package (`osa.spec.fixture(name)`).

Set the implementation up as the case describes, run it, and report what happened under the keys of the case's `expect`. The runner compares each expected key:

- the key must be in `observed`, with an equal value (numbers to within 1e-9; `true` is not `1`);
- a key ending in `_include` passes when the observed value is a list that contains the expected value.

Extra observed keys are ignored. Observations must come from what the implementation did, not from the expectation.

## What passing means

Passing shows that an implementation agrees with the published fixtures. It does not show that the implementation follows every rule in the spec, and the fixtures do not yet cover all of L0 (idempotent publish, clearance and audit records have no fixtures yet). Semantic routing quality is measured, not graded: publish your precision and recall per model and provider (§10).
