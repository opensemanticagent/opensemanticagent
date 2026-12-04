# Conformance runner protocol (`osa-conformance/1`)

The conformance runner (`osa-conformance`, in the `open-semantic-agent` package) runs an implementation against the fixtures in `conformance/fixtures/` and reports what passes, per feature and for the conformance level the implementation claims (SPEC §10).

```bash
pip install "open-semantic-agent[signatures]"
osa-conformance                                  # the built-in minimal bus
osa-conformance --impl "node my-bus/adapter.js"  # your implementation
osa-conformance --impl "..." --json report.json  # also write a JSON report
osa-conformance --fixture envelopes_v0_8         # one fixture
```

The exit status is 0 when the implementation passes at its claimed level, and 1 otherwise. Include the JSON report when you add an implementation to `IMPLEMENTATIONS.md`.

## The adapter

An implementation takes part through an **adapter**: a program that reads one JSON request per line on stdin and writes one JSON response per line on stdout, in order. It can drive the implementation in any way it likes (in process, over the network, through its MCP server). `osa/adapter.py` is the adapter for the built-in minimal bus and can be used as a model.

An adapter that cannot answer a request writes `{"error": "..."}`. The runner records that case as a failure and goes on.

### `hello`

```json
{"op": "hello", "protocol": "osa-conformance/1"}
```
```json
{"protocol": "osa-conformance/1", "name": "my-bus", "version": "1.2.0", "spec": "osa/0.9",
 "level": "L0", "runtime": "bus", "features": ["schemas", "sensitivity", "tier0", "idempotency", "clearance", "audit"]}
```

- `spec`: the newest spec version the implementation follows. Fixtures for later versions are not run.
- `level`: `L0`, `L1` or `L2` (§10). `runtime` is `bus` or `edge` (an L1 edge library, §10).
- `features`: what the implementation offers, from the table below. A level fails if a feature it requires is missing. Optional features are run only when declared; cases for the others are reported as skipped.

| Feature | Required at | What the runner checks |
|---|---|---|
| `schemas` | L0 | Envelope, subscription and audit schema cases: the implementation accepts exactly the valid documents |
| `sensitivity` | L0 | `labels.sensitivity` and `hints.strict` handling (§3), `envelopes_v0_3` |
| `tier0` | L0 | Tier 0 patterns (§5, 0.9), and Tier 0 routing on the routing fixtures with only their topic-only subscriptions |
| `idempotency` | L0 | Idempotent publish by `source` and `id`, and `duplicate` records with `payload_differs` (§3, 0.9) |
| `clearance` | L0 | `labels.pii` paths and the mask, per clearance; no clearance is `pii:none` (§6.8, 0.9) |
| `audit` | L0 | Which decisions get `route` and `drop` records, `input_hash`, and `explain` (§8, 0.9) |
| `semantic_routing` | L1 | Routing with every subscription; precision, recall and injections delivered are reported per fixture, not pass/fail (§10) |
| `mediation` | L2 | Schema mediation: no model call when data fits, the redacted view, strict envelopes never transformed (§6.2, 0.9) |
| `digests` | L2 | Digest windows, what is never summarised, the digest envelope (§6.4, 0.9) |
| `label_checks` | optional | Label checks, floors and stricter-only labels (§3, 0.5) |
| `recommendations` | optional | Recommendation lifecycle and commands (§6.11) |
| `notifications` | optional | The device notification payload schema (§9.4) |
| `streaming` | optional | Stream message schema cases (§9.3) |
| `claims` | optional | Claims, requirements, assembly and process state (§6.13–6.16, §13) |
| `edge` | optional | Edge placement and the model manifest (§14) |
| `signatures` | optional | Signed envelopes and `match.signed` (§15.1, §15.2) |
| `audit_chain` | optional | The hash-chained, signed audit log (§15.3) |
| `dlq_repair` | optional | One automatic repair, never for strict or secret envelopes, repaired deliveries (§6.5, 0.9). Declare it if your bus proposes repairs |
| `tenancy` | optional | Tenant isolation and shares, and the budget ledger (§16, 0.9); also the `tenants` schema cases |
| `bindings` | optional | Transport bindings for Kafka, NATS JetStream, Redis Streams and SQS (Appendix C, 0.9) |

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

## 0.9 handling cases

`envelopes_v0_9` cases have a `section` and a `given` object, like 0.6 to 0.8. Shared parts of a case's setup:

- `subscriptions`: register exactly these, on a clean bus.
- `contracts` (in the fixture): JSON Schemas by name, for `contract.schema` in subscriptions.
- `tenants`: a configuration in the form of `schemas/tenants.schema.json`. Assign tenants with its `publishers` and `subscribers` patterns, as if each publisher and subscriber had authenticated that way.
- `model`: scripted model answers by operation (`transform`, `summarize`, `repair`). Use them in place of a model: the n-th call to an operation gets the n-th answer, and once the answers run out the model answers nothing (no transform, no summary, no proposal). Report what each call was given.
- Times: the bus's clock reads `2026-12-05T10:00:00Z` unless a case publishes envelopes at their own `time` (digests), in which case the clock reads each envelope's `time` as it is published.

What to report, by feature (sort lists of subscribers; keep everything else in the order it happened):

| Feature | `given` | Observations |
|---|---|---|
| `tier0` (section 5) | `subscriptions`, `envelope` | `delivered` |
| `idempotency` | `subscriptions`, `publish` (envelopes, in order) | `delivered` (one sorted list per publish), `duplicates` (`envelope_id`, `payload_differs` for each `duplicate` record), `queued` (deliveries per subscriber) |
| `clearance` | `subscriptions`, `envelope` | `deliveries`: each subscriber's delivered `data` |
| `audit` | `subscriptions`, `envelope` | `route_outcomes` (subscriber to `outcome` of its `route` record), `actions` (record actions, checkpoints left out), `input_hash`, `drop_outcome`, `dlq_class`, `records_valid` (every record valid against the audit schema), `explain_finds_every_record` |
| `mediation`, `dlq_repair` | `subscriptions` (one), `envelope`, `model` | `delivered`, `delivered_data`, `osa_kind` (`osa.kind` of the delivery, `message` when absent), `transform_calls`, `transform_inputs`, `transform_outcomes` and `repair_calls`, `repair_inputs`, `repair_outcomes` (from the `transform` and `repair` records), and for a DLQ entry `dlq_class`, `dlq_status`, `repairable` |
| `digests` | `subscriptions` (one), `publish`, `flush_at`, `model` | `digests` (`covers`, `data.summary` and `osa.window` of each), `digest_sensitivity` (each digest's `labels.sensitivity`), `individual` (ids delivered on their own), `summarize_calls`, `summarizer_inputs` (the ids given to each call) |
| `tenancy` (16.1) | `tenants`, `subscriptions`, `envelope` | `delivered`, `osa_tenant`, `recorded_subscribers` (subscribers named in any audit record), `dlq_class` |
| `tenancy` (16.2) | `tenants`, `subscriptions`, `calls` (`time`, `estimate`, `actual`, and `subscriber` or `tenant`) | `results`: for each call, `allowed`, `budget_scope` and `fallback` (`threshold` or `skip`; null when allowed) |

`bindings_v0_9` cases (section C) give a `binding` (`kafka`, `nats`, `redis`, `sqs`) and optionally `prefix`, `layout` and `fifo`, and one of:
- `envelope`: report `destination` (topic, subject, stream key or queue), `headers` (Kafka and NATS headers; for Redis and SQS the common headers), `dedupe_key`, `body_is_envelope` (the body parses back to the envelope), `key` (Kafka), `field_names` (Redis), and `attribute_names`, `message_group_id`, `message_deduplication_id` (SQS; null when not set);
- `pattern` (NATS): report `filter`, the filter subject;
- `subscriber`: report `delivery_destination`.

## What passing means

Passing shows that an implementation agrees with the published fixtures. It does not show that the implementation follows every rule in the spec. From 0.9 the fixtures cover every L0 rule with a deterministic outcome and the deterministic parts of L2; what a model decides (Tier 1 and Tier 2, the text of a transform, summary or repair) is not graded. Semantic routing quality is measured instead: publish your precision and recall per model and provider (§10).
