# Changelog

## 1.0.0 (package), 2026-12-04
The package serves spec 1.0 (stable).
- **Spec 1.0**: 0.9 declared stable, with no new rules. SPEC §12 says what stays stable within 1.x: documents valid under 1.0 stay valid with the same meaning, nothing is removed or redefined (deprecations last until 2.0), fixtures change only when they contradict the text, and levels keep their meaning. Implementations accept `osa/0.1` to `osa/1.0` envelopes.
- The 0.9 fixtures are the 1.0 fixtures; an implementation that passes a level under 0.9 passes it under 1.0.
- 1.0 does not wait for more implementations or for neutral governance; both remain on the roadmap.

## 0.9.1 (package), 2026-12-04
The package serves spec 0.9 (draft), unchanged.
- **Fixtures**: the `envelopes_v0_9` repair case `q-1` gave data a deterministic coercion could already fix (`"12.50"`), so a bus that repairs without a model failed it although §6.5 allows that. The case now uses `"twelve fifty"`, which only a model can repair.
- **Implementations**: Cortex Bus, the reference implementation (Python, L2), is listed, with its conformance report in `conformance/reports/cortex-bus.json`.

## 0.9.0 (package), 2026-12-04
The package serves spec 0.9 (draft), which includes everything from 0.8. Pull request #35.
- **Spec 0.9 draft**: everything left on the roadmap that the spec itself can settle.
  - *Clarified* rules that earlier drafts left open, so every implementation gives the same answer: Tier 0 patterns (§5: `*` matches any run of characters, dots included, `?` one character, nothing else is special); idempotent publish keyed by `source` and `id`, invalid envelopes not remembered, `payload_differs` on `duplicate` records (§3); `labels.pii` paths through objects and arrays and one format-preserving mask, `clearance` defaulting to `pii:none` (§6.8, §4); `input_hash` and which routing decisions get a `route` record (§8).
  - L2, deterministic parts: schema mediation calls no model when the data already fits and never transforms a strict envelope (§6.2); digest windows, strict and secret envelopes delivered on their own, the digest envelope (§6.4); DLQ entries and statuses, what is never repaired, one automatic attempt, repaired deliveries (§6.5); `transform`, `digest` and `repair` records.
  - Tenants and budgets (§16, new): tenants from authentication, never from the envelope; isolation with explicit one-way shares checked at Tier 0; no prompts or caches across tenants; budget scopes per subscription, tenant and bus in fixed UTC windows, with a reservation before each model call and a stated policy when one runs out; `osa.tenant`, `tenant://`, budget metrics and the read-only `budget_status` tool. New schema `tenants`; `envelope` and `audit` updated.
  - Transport bindings (Appendix C, informative): Apache Kafka, NATS JetStream, Redis Streams and Amazon SQS, with destinations, ordering keys, common headers, one deduplication key, acknowledgement after the audit record, lag, broker dead-letter queues and a claim check for large envelopes. §7: TenantDirectory, `put_blob`/`get_blob`, usage on model calls. §10, §11 additions.
- **Fixtures**: `envelopes_v0_9` (14 schema and 48 handling cases) and `bindings_v0_9` (23 cases), with expectations written from the spec text, not produced by the reference bus (`tools/make_fixtures_v0_9.py`). L2 cases use scripted model answers.
- **Conformance runner**: L0 now requires `idempotency`, `clearance` and `audit`; L2 requires `mediation` and `digests`; new optional features `dlq_repair`, `tenancy` and `bindings`. `conformance/PROTOCOL.md` documents every 0.9 case.
- **Reference code**: `osa.patterns` (the §5 glob and the §6.8 mask), `osa.tenancy` (tenants, shares and the budget ledger), `osa.bindings` (what to send on each broker), and in `osa.bus` mediation, digests and repair through a model adapter (`ScriptedModel` for fixtures), tenants, and `dlq_resolve` with a repair. The reference bus passes L0 with every feature it declares.

## 0.8.1 (package), 2026-12-04
The package serves spec 0.8 (draft), unchanged, and adds a conformance runner and a reference bus. Pull request #33.
- **Conformance runner** `osa-conformance`: starts an implementation's adapter (one JSON request per line on stdio, protocol `osa-conformance/1`, `conformance/PROTOCOL.md`), runs the schema, handling and routing fixtures that apply to the spec version, level and features it declares, and reports pass, fail and skip per feature, with precision and recall for semantic routing. Exit status 0 when the claimed level passes.
- **Reference bus** `osa.bus`: an in-memory L0 bus (envelopes, Tier 0, redaction and clearance, audit records) with idempotent publish, sensitivity handling, label checks, signed envelopes and a signed, hash-chained audit log with checkpoints and tombstones. `osa.adapter` connects it to the runner; it passes L0 with every optional feature it declares. No Tier 1 or Tier 2: a subscription that needs an intent is recorded as undecided.
- `osa.signing`: JCS (RFC 8785, ECMAScript number form), detached JWS with `EdDSA` and `ES256`, record hashes and a KeyStore. New optional extra `open-semantic-agent[signatures]` installs `cryptography`.
- Spec gap found while writing the bus: §4/§5 say topics match by "glob" without defining it. The reference bus reads it as a shell glob over the whole topic (`*` matches dots too) until the spec says otherwise.

## 0.8.0 (package), 2026-12-04
The package serves spec 0.8 (draft), which includes everything from 0.7.
- **Spec 0.8 draft** (additive): signatures (§15). One signature format for everything OSA signs: a JWS with a detached JCS payload, `EdDSA` or `ES256` (§15.1), with keys per subject, rotation and revocation (KeyStore, §7). Signed envelopes (§15.2): the publisher signs everything except `osa`; the bus records `osa.signature` (`verified`, `unknown_key`, `failed`); a failed signature goes to the DLQ and is never repaired; operators may require signatures per topic or source, and subscriptions with `match.signed` (§4); deliveries the bus changed drop the publisher's signature. Signed audit log (§15.3): a hash chain per `chain` with `seq` and `prev_hash`, signed per record or by `checkpoint` records, with tombstones so erasure does not break the chain; read-only `audit_range` tool (§9.1). Schemas `envelope`, `subscription` and `audit` updated (and the 0.5 `relabel` condition now applies only to records with an action); new fixture `envelopes_v0_8` with real Ed25519 signatures made with test-only keys. CI installs `cryptography`, so signature tests run there. Pull request #31.

## 0.7.1 (package), 2026-12-04
The package serves spec 0.7 (draft) with the proposal's open items resolved.
- **Spec 0.7 draft**: the seven open items from the 0.6/0.7 proposal are resolved. Fact normalisation is the core rules plus a closed profile equivalence list, with no stemming, fuzzy matching or models (§13). The trust order is kept and its meaning stated (§6.13). A presented `verify` record must be signed by a key the verifier has registered (`verifier`, `signature`; §6.13). The sampling rate must be above zero and cover every device each period (§14.5). Registration methods are recorded as `key_method` (§14.4). Each bus signs its own manifest, and edge rights are per bus (§14.6). `tolerance` is per model and widens the edge ambiguity band (§14.6). Schema `audit` updated; `envelopes_v0_6` and `envelopes_v0_7` gain cases; the tests carry a reference normaliser. Proposal: issue #23, pull request #29.

## 0.7.0 (package), 2026-12-04
The package serves spec 0.7 (draft), which includes everything from 0.6.
- **Spec 0.7 draft** (additive): edge placement (§14). Every decision has a `placement` (`publisher_edge`, `broker`, `subscriber_edge`). Edge decisions may only make handling stricter, and `strict` envelopes and `critical` alerts are never withheld at the edge. Edge decisions are signed with non-exportable device keys (JWS with a detached JCS payload); the bus re-decides every `content` and `secret` release and a sample of the rest, and suspends the edge rights of devices that disagree too often. A signed model manifest lists edge models by content hash, with golden outputs, tolerance, staged rollout by a hash of device and model, and revocation. A pinned CPU reference path for replay, capability levels and reporting. §5: a vector with a valid signed edge decision counts as computed by the bus, below `content`. New schema `manifest`; `audit` gains `edge_decision`, `edge_disagreement`, `edge_rights` and `model_status`; new fixture `envelopes_v0_7`, with a real Ed25519 signature made with a test-only key. Proposal: issue #23, `proposals/osa-0.6-0.7.md` Part B; pull request #27.

## 0.6.0 (package), 2026-12-04
The package serves spec 0.6 (draft), which includes everything from 0.5.
- **Spec 0.6 draft** (additive): claims, requirements and assembly. `profile`, `person://` and `org://` subjects, and embeddings by reference on the envelope (§3); embedder provenance, and vectors the bus did not compute never auto-accept (§5); claims and evidence with trust that is only ever lowered (§6.13); requirement sets with `must` and `should`, minimum trust and evidence types, `not_evidenced`, and `must` never accepted on a Tier 2 verdict alone (§6.14); assembly from approved claims with a deterministic fact check that fails closed (§6.15); process state with overdue reports and timeouts (§6.16); `match`, `verify`, `confirm` and `assemble` audit records (§8); the `runtime: edge` L1 library target (§10); profiles (§13). New schemas `claim`, `requirements`, `assembly` and `state`; `envelope` and `audit` updated; new fixture `envelopes_v0_6`; the MCP server serves the new schemas. Proposal: issue #23, pull requests #24 and #25.
- Proposal for 0.6 and 0.7 (edge placement, not normative yet) in `proposals/osa-0.6-0.7.md`; roadmap rows for both.

## 0.5.1 (package), 2026-11-28
The package serves spec 0.5 (draft) with label trust added.
- **Spec 0.5 draft** (additive): label trust. Labels are the publisher's claims and are only ever raised after publishing (§3). A bus checks labels with deterministic checks that use no model (secret material, undefined fields in fixed-shape envelopes, operator floors), records `osa.sensitivity` and `osa.label_checks`, writes a `relabel` audit record (§8) and handles raised envelopes as strict; the spec states what the checks cannot find. Recommendations (§6.11): reversibility is a claim, `undo` is expected for reversible actions, consumers show destructive commands as not reversible, and a new `undone` state with `undo_result` lets publishers learn which claims hold. §11: wrong labels. Schemas `envelope`, `recommendation` and `audit` updated; `envelopes_v0_5` gains schema and handling cases. Proposal: issue #20, pull request #21.

## 0.5.0 (package), 2026-11-23
The package serves spec 0.5 (draft), which includes everything from 0.4.
- **Spec 0.5 draft** (additive): notifications. `delivery.notify` in the subscription manifest (§4): channels (Web Push, APNs, FCM, email) to `contact://` recipients, rules (minimum severity, states, cooldown, hourly cap, quiet hours with a critical override), content limits and escalation. Notification records (§6.12, `application/vnd.osa.notification+json`): sent, failed, acknowledged or expired, with the person's answer. Notification delivery (§9.4): once per condition change, minimal payloads, no secrets, no content except over end-to-end encrypted channels when allowed, never a command, critical and strict alerts never wait on a model or budget, and an exact Web Push binding (RFC 8030, 8291, 8292). New schema `notification`, `subscription` and `envelope` updated, new fixture `envelopes_v0_5`. Proposal: issue #15, pull request #16.
- Site: the delivery map (`/delivery/`) shows notifications as part of the spec (§9.4).

## 0.4.0 (package), 2026-11-23
The package serves spec 0.4 (draft), which includes everything from 0.3. Package 0.3.0 was never released.
- Governance: before 1.0 and while no outside implementation is listed, additive normative changes may merge without the 14-day comment window; breaking changes always keep it.
- **Spec 0.4 draft** (additive): recommendations (§6.11) with `content_type: application/vnd.osa.recommendation+json`, topic `recommendation.<kind>`, `correlation.parent` = the envelope answered; ranked actions with expected effect, effort, reversibility and an optional command that consumers never run without confirmation; evidence, provenance and a lifecycle (open, done, dismissed, expired). New schema `recommendation`, envelope schema checks recommendation data, new fixture `envelopes_v0_4`. Package 0.4.0.
- **Spec 0.3 draft** (all additive): `subject`, `correlation` and `labels.sensitivity` on the envelope (§3); metrics envelopes with batched samples, UCUM units, gauge, counter and delta kinds, and rollups (§6.9); alerts with severity, state and dedupe key (§6.10); stream resume with `delivery.replay_window` (§9.3); read-only `history` and `metrics_query` MCP tools and required tool annotations (§9.1); OpenTelemetry mapping (Appendix B).
- New schemas `metrics` and `alert`; `envelope`, `subscription` and `stream` updated. New fixture `envelopes_v0_3` with schema and handling cases.
- MCP server: `osa_get_schema` and `osa_validate` cover metrics and alerts; envelope validation checks metrics and alert data; cross-schema references resolve locally.
- MCP tool annotations are written out on each tool, so static scanners (M8ven) can read them. Same values, same behavior.

## 0.2.3 (package), 2026-11-21
- OpenSSF Best Practices passing badge (project 16976).
- CI runs ruff (lint and security checks) and CodeQL; workflows default to a read-only token; CONTRIBUTING requires tests for new behavior.
- Zenodo DOI 10.5281/zenodo.24417032 in CITATION.cff and the README.

## 0.2.2 (package), 2026-11-21
- Community files: contributing guide, code of conduct, security policy, governance, roadmap, implementations list, citation metadata, issue and pull request templates.
- SPEC §10 and "Changes in 0.2" no longer point to a results file outside this repo.

## 0.2.1 (package), 2026-11-21
- Wire identifiers are `osa`: `"spec": "osa/0.2"`, the `osa` envelope key, and the `osa.v0.2` WebSocket subprotocol.
- `open-semantic-agent` MCP server: `osa_list_sections`, `osa_get_section`, `osa_search_spec`, `osa_get_schema`, `osa_validate`, `osa_list_fixtures`, `osa_get_fixture`. All read-only. Published on PyPI and the MCP Registry as `io.github.opensemanticagent/opensemanticagent`.
- Website at https://opensemanticagent.org.

## Spec 0.2
All additive over 0.1; implementations accept both `osa/0.1` and `osa/0.2` envelopes.
- §3: idempotent publish by envelope `id`, with a `duplicate` audit record.
- §4, §5: `match.accept_above`, `match.min_confidence`, calibration guidance, and `model_policy.on_budget_exhausted`.
- §5: Tier 0 guidance on source-side topics.
- §9.1: `consume`. §9.3: streaming delivery with SSE and WebSocket bindings.
- Appendix A (informative): deployment next to request/response APIs, and wired devices through a phone.

## Spec 0.1
- Envelope, subscription manifest, three-tier decision engine (topic match, embeddings, AI judge under budgets), capabilities, adapter interfaces, audit records, MCP and A2A agent interfaces, conformance levels L0 to L2.
