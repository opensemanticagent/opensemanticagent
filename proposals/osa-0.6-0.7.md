# OSA amendments 0.6 and 0.7 — draft proposal

| | |
|---|---|
| Status | Adopted: Part A as spec 0.6, Part B as spec 0.7 (§14); open items resolved in Part G. `spec/SPEC.md` is binding |
| Base | OSA 0.5 (draft), opensemanticagent.org |
| Author | Mallikarjunayya Hiremath Sangamesh |
| Date | 3 December 2026 |
| License | Apache-2.0 (as OSA) |

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY follow RFC 2119, as in OSA 0.5.

---

## 0. Summary

This proposal adds two releases to OSA, both additive. Every 0.5 implementation stays conformant.

- **OSA 0.6 — claims, requirements and assembly.** Parties publish requirements and evidence-backed claims in one shared language. The existing decision engine matches them. Outputs (documents, messages, reports) are assembled only from approved claims, and no model may add a fact. Adds a profile mechanism so domains such as hiring (ORA) and documents (OMDA) extend OSA without forking it.
- **OSA 0.7 — edge placement.** Any tier of the decision engine may run on the sender's or receiver's device, using micro-models of a few megabytes. Edge decisions are signed, replayable and verified by the broker by sample. The broker becomes a thin relay with an audit log, and backend load, traffic and large-model calls fall.

The motivating implementation is **pyj** (pyj.sangamesh.ai), the hiring reference implementation. Nothing in the core is hiring-specific.

Throughout, "the bus" and "the broker" mean the same thing: an OSA bus as defined in 0.5 §1. Part B says "broker" to contrast it with the edge.

---

## 1. Motivation

1. **Trust broke between parties.** AI made producing text free on both sides of every exchange. Claims (a CV, a job posting, a supplier quote) can no longer be taken at face value, and decisions about them are opaque. OSA 0.5 already routes by meaning and audits every decision; it lacks a way to say *what is being claimed*, *what is required*, and *what evidence backs it*.
2. **Backends carry work the edge could do.** Most routing, filtering, redaction and de-duplication decisions are cheap. With micro-models they can run where the data is, before anything is sent. OSA 0.5 defines what each tier does but not where it runs.

---

## 2. Design principles

1. **Additive only.** No 0.5 normative text changes meaning. New behaviour is new fields, new content types, new capabilities and new conformance targets.
2. **Direction rules cap damage.** A publisher's labels may only be raised by the bus (0.5). New in 0.6: trust may only be lowered by the bus or a consumer. New in 0.7: an edge device may only make a decision stricter, never looser.
3. **Decide fast at the edge, verify by sample at the broker.** No single device is trusted; the system is.
4. **No model invents facts.** Every fact in an assembled output traces to an approved claim. Models may select, rank, edit and connect; they may not assert.
5. **Everything replayable.** Every decision records the inputs, model and placement needed to reproduce it.
6. **Follow 0.5's shapes.** Typed payloads use `content_type: application/vnd.osa.<kind>+json` and topics `<kind>.<…>`, as metrics, alerts, recommendations and notification records do (0.5 §6.9–§6.12). The `osa` key stays bus-derived only.

---

## 3. Mapping onto OSA 0.5

| New concept | Builds on (0.5) | What is new |
|---|---|---|
| Requirement | Subscription manifest §4 (`match.intent`, `threshold`, `model_policy`) | `level` (must, should), `min_trust`, `evidence_types` |
| Claim | Envelope §3, `subject` §3 (0.3) | `application/vnd.osa.claim+json`: `evidence`, `trust`, `approved_by`, length variants |
| Matching | Decision engine Tiers 0–2 §5 | Trust recorded per match; `not_evidenced` and `pending_confirmation` outcomes |
| Trust level | Labels are publisher claims, bus may only raise §3 | Mirror rule: bus and consumers may only lower trust |
| Must-requirements | `hints.strict`, `model_policy.tier: strict` | Never accepted on a Tier 2 verdict alone |
| Fact check | Label checks are deterministic and stated as a floor §3 (0.5) | Deterministic fact check, stated as a floor in the same way |
| Decision record | Audit record and replay guarantee §8 | Actions `match`, `verify`, `assemble`, `state`, `confirm`, `edge_decision` |
| Evidence in outputs | Recommendations carry `evidence` §6.11; briefings cite sources §6.6 | Every assembled segment cites claim ids |
| Status events | Notification records §6.12, delivery §9.4 | Process state machine with a declared timeout to a terminal state |
| On-device run | `model_policy.tier: max_tier_1` | Embedder provenance (0.6); placement, signing, manifests (0.7) |
| Signing | Signed envelopes and signed audit records, planned for 0.5 (ROADMAP) | 0.7 edge signatures use the same signature format once 0.5 defines it |

---

# Part A — OSA 0.6: claims, requirements and assembly

## A.1 §3 Envelope — new optional field and content types

- `profile` — the profile the envelope conforms to, as `<name>/<major>.<minor>` (for example `ora/0.4`). Absent means core only. A bus that knows the profile MUST validate `data` against the profile's schema for the envelope's `content_type`; a bus that does not know it validates against core only.
- **Content types.** 0.6 defines four, each with a schema in `schemas/`:

  | `content_type` | Topic | Section |
  |---|---|---|
  | `application/vnd.osa.claim+json` | `claim.<profile-or-kind>` | §6.13 |
  | `application/vnd.osa.requirements+json` | `requirements.<profile-or-kind>` | §6.14 |
  | `application/vnd.osa.assembly+json` | `assembly.<profile-or-kind>` | §6.15 |
  | `application/vnd.osa.state+json` | `state.<process>` | §6.16 |

  Topics let subscriptions take these envelopes at Tier 0, as for alerts and recommendations.
- **Subject forms.** 0.6 adds two forms to the 0.3 list: `person://<id>` and `org://<id>`. The id is an opaque identifier chosen by the implementation, never an email address, phone number or legal name.
- **Embeddings.** A publisher MAY attach `embedding`: `{ "embedder": <embedder object>, "vector_ref": <string> }`. Vectors MUST NOT be inlined in envelopes; they are stored through the StoreAdapter (§7, below).
- **Sensitivity.** Claims, requirement sets and assemblies are about people or organisations. They SHOULD carry `labels.sensitivity: "content"`, and fields such as evidence `quote` SHOULD be listed in `labels.pii`. Under 0.5 a `content` envelope without `hints.strict` is handled as `strict`, so a publisher that wants a claim matched by Tier 1 or Tier 2 sets `hints.strict: false` explicitly. An implementation running under `runtime: edge` (A.9) keeps these envelopes on the device and is not affected.

### §7 Adapter interfaces — additions

```
ModelAdapter
  meta() -> { provider, model, version, cost_per_1k, dim?, hash? }   # dim and hash REQUIRED for embedders (0.6)

StoreAdapter
  put_vector(ref, embedder, vector)                                   # OPTIONAL, 0.6
  get_vector(ref) -> { embedder, vector }                             # OPTIONAL, 0.6
```

## A.2 §5 Decision engine — embedder provenance

- Every stored vector MUST carry an `embedder` object: `provider`, `model`, `version`, `dim`, `hash` (content hash of the weights).
- Tier 1 MUST compare vectors only when their `embedder` objects are identical. On a mismatch the implementation MUST re-embed or escalate, and MUST NOT compare.
- **Publisher-supplied vectors.** A vector is not text, so the Tier 1 guard (0.5 §5) cannot inspect it, and a crafted vector can sit close to every intent. A bus MUST NOT use a publisher-supplied vector for a Tier 1 accept unless it re-embeds the text and the result agrees within the model's tolerance, or the vector comes with a valid signed edge decision under 0.7 (B.2, B.5). It MAY use a supplied vector to reject, because a rejection cannot be an injection success.
- Thresholds remain calibrated per embedder, as in 0.5.
- **Boundary margin.** A Tier 1 score within the 0.5 band `[threshold − δ, threshold + δ]` MUST escalate rather than be decided, as in 0.5. Where no Tier 2 reasoner is available (for example under `model_policy.tier: max_tier_1`), a `must` requirement in the band ends as `pending_confirmation` (§6.14). Implementations running on heterogeneous hardware SHOULD widen δ by the measured numeric drift of the embedder (see B.6).

## A.3 §6.13 Claims and evidence (OPTIONAL capability, L1)

A claim is an envelope with `content_type: application/vnd.osa.claim+json`. The envelope's `subject` (0.3) names who or what the claim is about and is REQUIRED for claims.

**`data` fields**

| Field | Required | Meaning |
|---|---|---|
| `assertion` | yes | The claim in plain language |
| `valid_from`, `valid_to` | no | Period the claim covers |
| `variants` | no | `{ short, medium, long }` approved wordings |
| `evidence` | yes | List of evidence items (may be empty only when `trust` is `self_asserted`) |
| `trust` | yes | Trust level, see below |
| `approved_by` | yes for use | Subject URI of the approver |
| `tags` | no | Skills or topics, profile-defined vocabulary |

The approved claim is `assertion` together with its `variants`, `valid_from`, `valid_to` and `tags`; `approved_by` approves all of them.

**Evidence item**

| Field | Meaning |
|---|---|
| `type` | `issuer_credential` (a signed credential, e.g. W3C VC), `document_anchor` (a quoted region of a document the holder has), `attestation` (a signed statement by a named person) |
| `ref` | Reference to the credential, document or attestation |
| `quote` | For `document_anchor`: the exact text relied on |
| `region` | For `document_anchor`: page and coordinates of the quote |
| `hash` | Content hash of the referenced item |

**Trust levels**, strongest first as proposed: `issuer_verified` › `evidence_anchored` › `attested` › `self_asserted`. (See open item G.6 on the order of the middle two.)

**Rules**

1. Trust is a publisher claim. The bus or a consumer MAY lower it when evidence fails verification and MUST NOT raise it. Every change writes a `verify` audit record with `trust_from` and `trust_to`.
2. For `issuer_credential` evidence, verification MUST check the credential's signature and issuer and that the credential covers the assertion. For `attestation` evidence, it MUST check the signature against the attester's registered key. A failed check lowers trust.
3. For `document_anchor` evidence, verification MUST recompute the content hash and confirm the quote occurs in the referenced region before `evidence_anchored` is kept. Verification runs where the document is. A verifier that cannot obtain the referenced item MUST NOT keep `evidence_anchored` on its own authority: it lowers trust to the highest level the claim's other evidence supports, or `self_asserted`, unless a `verify` record for the same hash from a party that held the document is presented (and, under 0.7, signed).
4. A hash check proves the quote is in the document and the document has not changed. It does not prove the document is genuine. Implementations MUST NOT describe `evidence_anchored` as proof that a document is authentic.
5. A claim without `approved_by` MUST NOT be used in matching or assembly.
6. Claims describe people or organisations. Implementations SHOULD keep claim libraries on the holder's device and disclose only the claims a match uses.

## A.4 §6.14 Requirements (OPTIONAL capability, L1)

A requirement set is an envelope with `content_type: application/vnd.osa.requirements+json`. Each requirement extends the §4 `match` block:

| Field | Meaning |
|---|---|
| `id` | Requirement id, unique in the set |
| `level` | `must` or `should` |
| `match` | As §4 (`intent`, `threshold`, `accept_above`, `min_confidence`) |
| `min_trust` | Lowest trust level that can satisfy it |
| `evidence_types` | Evidence types accepted |

**Outcomes.** A `match` decision for one requirement has outcome `accepted`, `rejected`, `not_evidenced` or `pending_confirmation`.

**Rules**

1. A requirement set MAY carry claims about the requester in `requester_claims` (for example a verified poster, a funded opening). Verification runs in both directions. A requirement set with no requester claims SHOULD be shown to the other party as unverified.
2. A `must` requirement MUST NOT be accepted on a Tier 2 verdict alone. A Tier 2 match is recorded with outcome `pending_confirmation`; acceptance needs a Tier 0 or Tier 1 decision or a human `confirm`.
3. A requirement carrying `hints.strict` follows 0.5: it never reaches a model.
4. A claim satisfies a requirement only if it matches, is approved, its trust after verification is at least `min_trust`, and it has evidence of a type in `evidence_types`. A claim that matches but fails trust or evidence type is recorded with `below_min_trust: true` or `evidence_type_mismatch: true`.
5. When no claim satisfies a requirement, the outcome MUST be `not_evidenced`. An implementation MUST NOT generate a claim to fill the gap.
6. Profiles MAY define how trust level weights a score. Core records trust but does not weight it.

## A.5 §6.15 Assembly (OPTIONAL capability, L1)

An assembly is an output (document, message, report) built from approved claims. It is an envelope with `content_type: application/vnd.osa.assembly+json` whose `data` is a manifest of segments.

**Segment fields:** `id`, `text`, `claim_ids` (list), `requirement_ids` (list), `role` (`claim` or `connective`), `method` (`verbatim`, `variant`, `edited`, `generated`).

**Rules**

1. A segment with `role: claim` MUST cite at least one approved claim. Its `text` MUST NOT contain any fact absent from the cited claims (the approved claim as defined in §6.13).
2. A **fact** is any number, date, duration, organisation, product, person, place, credential or skill term. Implementations MUST check facts deterministically, without a model: every fact found in the segment text must occur in the cited claims (after normalisation defined by the profile), or in the requirement text when the segment only mirrors the requirement's vocabulary for a skill the claim already asserts.
3. Text that cites no claim MUST have `role: connective`. Connective text MUST contain no facts as defined in rule 2.
4. Any segment failing rules 1–3 MUST be replaced by the cited claim's approved wording (`assertion` or a `variant`), or dropped. The implementation MUST fail closed.
5. `method: edited` covers edit-based tailoring (keep, delete, reorder, insert requirement terms). `method: generated` covers free generation; it is allowed only under rules 1–4.
6. Every assembly writes an `assemble` audit record listing segments, claim ids, requirement ids, methods and the result of the fact check.
7. **What the check cannot see.** A deterministic check finds the facts its rules and the profile's vocabulary recognise. It does not find a fact stated in words it does not recognise, nor a true fact framed misleadingly. As with label checks (0.5 §3), implementations MUST NOT describe the fact check as a guarantee that an output contains no invented facts; the protections are that only approved claims are cited, that generation is optional, and that every segment is recorded.

## A.6 §6.16 Process state (OPTIONAL capability)

1. A profile MAY declare a process: states, allowed transitions, terminal states, a maximum time in each non-terminal state, and for each non-terminal state a timeout terminal state (for example `expired`) with a timeout.
2. A state change is an envelope with `content_type: application/vnd.osa.state+json` and writes a `state` audit record.
3. An instance past its maximum time MUST be reported as `overdue` to every party. Where §9.4 is offered, notification uses it.
4. An instance still in a non-terminal state at its timeout MUST be moved to the declared timeout terminal state, with a `state` record. `overdue` is not a state and not terminal. This makes "every instance ends" testable: no instance stays open past its timeout.

## A.7 §8 Audit record — additions

**New actions:** `match`, `verify`, `assemble`, `state`, `confirm`.

**New conditional fields:** `requirement_id`, `claim_ids`, `trust_from`, `trust_to`, `below_min_trust`, `evidence_type_mismatch`, `segments`, `fact_check` (`passed` | `replaced` | `dropped`), `confirmed_by`.

`envelope_id` stays REQUIRED: for `match` it is the requirement set, for `verify` the claim, for `assemble` the assembly, for `state` the state envelope.

**Replay:** the 0.5 replay guarantee extends to `match` and `assemble`. Replaying with the same claims, requirements and embedder MUST reproduce the result. Assemblies with `method: generated` segments reproduce the fact-check result and the final text, not the model's draft.

## A.8 §13 Profiles (new section)

1. A profile is a published document with: name, version, the core version it targets, vocabulary, JSON Schemas for its `data` shapes, capabilities it requires, process declarations (if any), fact normalisation rules for §6.15, and its own conformance fixtures.
2. A profile MUST NOT redefine core fields, content types, trust levels, direction rules or audit semantics. It MAY add vocabulary and constraints.
3. Profiles version independently as `<name>/<major>.<minor>`.
4. Initial profiles: **ORA** (Open Resume Agent — hiring) and **OMDA** (Open Mobile Document Agent — documents). They are published separately and are not part of this proposal.

## A.9 §10 Conformance — 0.6 additions

1. §6.13–§6.16 are OPTIONAL at every level. An implementation that offers one MUST follow it as written.
2. **Library target `runtime: edge`.** An implementation MAY conform at L1 as a library without a bus. It runs Tiers 0–1 locally under `model_policy.tier: max_tier_1`, makes no network calls while matching or assembling, MUST pass the fixtures offline, and is not required to implement the §9.1 MCP server. `IMPLEMENTATIONS.md` lists it as `L1 (runtime: edge)`.
3. New fixtures (`envelopes_v0_6`): trust lowering; trust never raised; unverifiable document anchor lowered; `not_evidenced`; `below_min_trust`; embedder-mismatch refusal; publisher-supplied vector not used to accept; must-requirement `pending_confirmation` on Tier 2 alone; fact-check replacement and dropping; connective text with a fact rejected; process timeout to a terminal state; replay of `match` and `assemble`; acceptance of `osa/0.1`–`osa/0.6` envelopes.

## A.10 §11 Security — 0.6 additions

- **Fabricated claims:** the `approved_by` gate and the trust-lowering rule stop unapproved or unevidenced claims from passing as strong ones.
- **Evidence spoofing:** document-anchor hashes are recomputed before trust is kept, and credentials and attestations are signature-checked. A forged document with a matching quote still passes the hash check; `evidence_anchored` does not mean authentic.
- **Crafted vectors:** publisher-supplied vectors are not used to accept without re-embedding or a signed edge decision.
- **Model-written facts:** the §6.15 fact check stops recognised facts a model adds to an output. It is a floor, not a guarantee.
- **Claim-library privacy:** claim libraries stay on the holder's device by default; only matched claims are disclosed. Claims are `content` and strict by default.
- **Requester honesty:** requirement sets without requester claims are shown as unverified.

## A.11 Decisions recorded

| # | Decision |
|---|---|
| D1 | Claims, requirement sets, assemblies and state changes are typed by `content_type` (`application/vnd.osa.<kind>+json`), as in 0.3–0.5. There is no top-level `kind` field, and nothing is mirrored into `osa.kind`, which stays bus-derived (`digest`, `rollup`, …). *(Changed in review: the first draft proposed a top-level `kind`.)* |
| D2 | Vectors are referenced, never inlined; stored via the StoreAdapter. |
| D3 | Core records trust; profiles define trust weighting. |
| D4 | Human confirmation of a must-requirement is its own audit action, `confirm`, with the confirmer's identity. |
| D5 | A library-only target `runtime: edge` conforms at L1 without the §9.1 MCP server. |

---

# Part B — OSA 0.7: edge placement

## B.1 Placement

Every decision records where it ran:

| `placement` | Meaning |
|---|---|
| `publisher_edge` | On the sender's device, before sending |
| `broker` | On the bus, as in 0.5 |
| `subscriber_edge` | On the receiver's device, after delivery |

Any tier MAY run at any placement, subject to B.3, B.4 and B.7. Capabilities suited to the publisher edge: Tier 0–1 intent classification, §6.8 redaction and clearance, §6.3 de-duplication, §6.4 summarisation, label checks. Suited to the subscriber edge: final filtering, §6.13–§6.15 matching and assembly.

Whatever an edge decided, the broker MUST still apply clearance and redaction (§6.8), label checks (§3) and `hints.strict` to every delivery it makes. An edge decision can narrow what the broker does, never widen it.

## B.2 Signed edge decisions

1. A device making an edge decision MUST sign it with a key it cannot export (for example a WebCrypto non-extractable key, or a platform-bound key).
2. The signature covers: `decision_id`, `envelope_id`, `input_hash`, `model_hash`, `tier`, `outcome`, `score`, `placement`, `time`. The signed object MUST be canonicalised with JCS (RFC 8785) before signing.
3. The signature format and algorithms are the ones 0.5 defines for signed envelopes and signed audit records (ROADMAP). Until then, implementations SHOULD use JWS (RFC 7515) with Ed25519 or ECDSA P-256, detached over the canonical object.
4. The device's public key is registered with the broker under the device's subject URI.
5. The broker MUST reject unsigned edge decisions, decisions signed by an unregistered key, and decisions naming a model hash not `active` in the manifest (B.5).

## B.3 Direction rules at the edge

An edge decision may only make things stricter:

- raise sensitivity or labels, never lower them;
- lower trust, never raise it;
- redact more, never less;
- withhold or drop a message, never release one the broker's policy would withhold.

A decision that would loosen anything MUST be deferred to the broker. A lying device can therefore only over-protect, not leak.

**Stricter is not always safer.** Withholding protects confidentiality but costs availability. So:

- An edge device MUST NOT drop or withhold an envelope that carries `hints.strict: true` or is a `critical` alert (§6.10). Those go to the broker as published, as safety alarms do in 0.5 (§6.10, Appendix A.2).
- An edge device MUST NOT run Tier 1 or Tier 2 on an envelope the 0.5 rules handle as `strict` (§3), at any placement.
- A publisher-edge drop SHOULD still send an `edge_decision` record (with `input_hash`, without the payload), so drops are counted and can be sampled (B.4).

## B.4 Broker verification and device reputation

1. The broker MUST re-decide every edge decision that releases or routes an envelope labelled `content` or `secret`, or raised to either by a label check.
2. The broker MUST re-decide a random sample of other edge decisions it can see. The sample rate is a broker policy, SHOULD be at least 1%, and MUST be recorded in the audit log.
3. Decisions over data the broker never receives (for example matching a claim library that stays on the holder's device, §6.13 rule 6) cannot be re-decided by the broker. Their records are signed and replayable (B.6) by any party the holder discloses them to; they are not broker-verified, and reports (B.8) MUST count them separately.
4. Each device has a disagreement rate: the share of re-decided decisions where the broker's outcome differs. When it exceeds a policy threshold over at least a policy minimum number of re-decided decisions, the device loses edge rights and its messages route through the broker until it is cleared.
5. Disagreements write an audit record with action `edge_disagreement`, both outcomes, and both placements.

## B.5 Model manifest

The broker publishes a signed manifest of models allowed at the edge.

| Field | Meaning |
|---|---|
| `model_hash` | Content hash of the model file; the model's identity |
| `name`, `version` | Human-readable identity |
| `task` | The tier or capability it serves |
| `format` | For example ONNX, GGUF |
| `size_bytes` | Download size |
| `url` | CDN location; loaded with Subresource Integrity against `model_hash` |
| `runtimes` | Runtimes and paths it is listed for (for example `wasm-cpu`, `webgpu`) |
| `golden_ref` | Reference to golden vectors in the conformance fixtures |
| `tolerance` | Allowed numeric difference from golden outputs |
| `rollout` | Share of devices allowed to use it (for example 0.01, 0.1, 1.0) |
| `status` | `active`, `deprecated` or `revoked` |

**Rules**

1. A model is listed only after it reproduces its golden outputs within `tolerance` on every runtime in `runtimes`.
2. New versions roll out in stages. A device is in the rollout when a hash of its subject URI and `model_hash`, mapped to [0, 1), is below `rollout`, so the same devices stay in as the share grows. The broker watches disagreement rates (B.4) at each stage before widening.
3. Setting `status: revoked` is the kill switch. Devices MUST stop using a revoked model on the next manifest fetch and fall back to the broker.
4. Decisions arriving from offline devices that name a revoked model are rejected on reconnect and re-decided by the broker.

## B.6 Deterministic replay

1. The reference path for replay is CPU inference with a pinned runtime version, single-threaded, with no relaxed or fused floating-point operations (for example WebAssembly without relaxed SIMD). It is the path the golden vectors are made on. GPU paths are permitted for speed.
2. Edge audit records MUST carry `input_hash`, `model_hash`, `outcome`, `score` and `placement`, and be signed (B.2).
3. Replay reruns the decision on the reference path. If the live GPU result and the reference result differ in outcome, replay reports it; the boundary margin (A.2) keeps these cases rare.

## B.7 Capability levels and fallback

On load, a device runs a capability check and takes one of three levels:

| Level | Runs at the edge |
|---|---|
| `edge_full` | Tiers 0–1 and the assigned capabilities |
| `edge_tier0` | Tier 0 and label checks only |
| `broker_only` | Nothing; the broker decides, as in 0.5 |

A device MAY move down a level at any time (low battery, revoked model, lost edge rights). Moving up requires a fresh capability check.

## B.8 Reporting

Implementations offering edge placement SHOULD publish these measures, per period:

1. Share of decisions made at the edge.
2. Bytes not sent because of edge decisions.
3. Broker compute saved, compared with broker-only routing.
4. Tier 2 calls avoided.
5. Edge–broker disagreement rate, per model version.
6. Share of edge decisions that could not be broker-verified (B.4 rule 3).

They MAY be published as metrics (§6.9) under `osa.edge.*`.

## B.9 §8 Audit record — 0.7 additions

**New actions:** `edge_decision`, `edge_disagreement`, `edge_rights` (granted, suspended, restored), `model_status`.

**New fields:** `placement`, `device`, `model_hash`, `signature`, `sample` (true when re-decided by sampling), `broker_outcome`.

## B.10 §10 Conformance — 0.7 additions

1. Edge placement is OPTIONAL at every level.
2. New fixtures (`envelopes_v0_7`): unsigned edge decision rejected; unlisted model rejected; revoked model rejected on reconnect; loosening decision deferred to the broker; edge drop of a `strict` or `critical` envelope refused; sampled re-decision and disagreement record; golden-vector reproduction within tolerance; replay on the reference path; capability fallback.

## B.11 §11 Security — 0.7 additions

- **Lying devices:** signatures, direction rules, sampled verification and edge-rights suspension. A lying device can over-protect, which costs availability; strict and critical envelopes cannot be withheld at the edge.
- **Model tampering:** content-hashed models, Subresource Integrity, signed manifest.
- **Model drift:** golden vectors, tolerance, boundary margin.
- **Stale devices:** revocation checked on reconnect.
- **Key theft:** non-extractable keys; a compromised device loses edge rights once its disagreement rate crosses the threshold.
- **Unverifiable local decisions:** decisions over data that never leaves the device are signed and replayable but not broker-verified, and are reported as such.

---

# Part C — Informative: edge micro-model pipeline (pyj reference)

This part is informative. It shows how §6.13–§6.15 run in a browser with micro-models of 1–5 MB each, under `runtime: edge`.

## C.1 Principle: edit, don't generate

The pipeline splits writing into small decisions, mostly classifying, tagging and ranking. Bullet tailoring uses **edit tagging**: each word of an approved claim is labelled keep, delete or move, and terms may be inserted from the requirement. Output words come only from the claim and the requirement, so facts cannot be invented; the §6.15 fact check still runs.

## C.2 Micro-models

| Task | Model type | Approx. size (4-bit) |
|---|---|---|
| Split a job description into requirements, must or should | Sentence classifier | ~1 MB |
| Normalise skill terms | Lookup table + character n-gram model | 1–3 MB |
| Match requirements to claims | Distilled static embedding model | 2–5 MB |
| Choose claim length | Classifier | <1 MB |
| Tailor a bullet to a requirement | Edit tagger | 2–5 MB |
| Choose opening verb and tone | Classifier over a fixed verb list | <1 MB |
| Cover letter | Templates filled from the above | 0 |
| Fact check | Deterministic rules | 0 |

Total pipeline: roughly 10–15 MB, cached after first load. These sizes are targets, not measurements.

## C.3 Training

1. A large model labels training examples for each task (requirement splits, matches, edit sequences).
2. Every label that fails the §6.15 fact check is discarded.
3. Each micro-model is trained for its single task, quantised, and exported to ONNX or GGUF for in-browser runtimes.
4. Each model is listed in the B.5 manifest with golden vectors.
5. Evaluation per task against the large model's labels, plus end-to-end on real job descriptions: fact preservation after checking (target ≈100%), preference against approved wording, latency.

## C.4 Modes

| Mode | When | Output |
|---|---|---|
| Instant | Any device | Approved claim wording, assembled |
| Tailored | Micro-models loaded | Edit-tagged bullets, fact-checked |
| Rich | A larger local model available (for example a browser built-in model) | Tailored, plus smoother connective text, fact-checked |

All three produce the same assembly manifest and audit records.

---

# Part D — Limits and residual risks

| Limit | Countermeasure | Residual risk |
|---|---|---|
| A device lies about decisions | B.2 signing, B.3 direction rules, B.4 sampling and reputation | Lies on unsampled, non-sensitive messages cost accuracy; over-protective lies cost availability, except for strict and critical envelopes, which cannot be withheld at the edge |
| Some edge decisions never reach the broker | B.4 rule 3: signed, replayable, reported separately | Holder-local matching is only as honest as the holder's device, until someone replays it |
| Devices run different models | A.2 embedder provenance, B.5 manifest and golden vectors | Small hardware drift, absorbed by the boundary margin |
| Edge decisions can't be replayed | B.6 reference path and signed records | GPU/CPU disagreements are visible, not hidden |
| Distributing and revoking models | B.5 content hashes, staged rollout, kill switch | Offline devices; rejected on reconnect |
| Weak devices | B.7 capability levels | Oldest devices get no edge benefit, and are no worse off |
| Forged documents | A.3 rule 4: `evidence_anchored` is not called authentic; issuer credentials and attestations are signed | A forged document with a matching quote passes the hash check |
| Fact check misses a fact | A.5 rule 7: stated as a floor; only approved claims are cited | Facts in wording the rules don't recognise |
| Micro-models write plainly | C.4 modes; template library | Cover letters can feel formulaic without good templates |
| "Edge filtering already exists" | Claim only what is new: standardised, signed, replayable meaning-based decisions at the edge, with public fixtures and published measures (B.8) | Others may standardise similar ideas; openness and proof matter more than being first |

---

# Part E — Examples (illustrative values, made-up data)

## E.1 Claim

```json
{
  "spec": "osa/0.6",
  "profile": "ora/0.4",
  "id": "clm-7f2a",
  "topic": "claim.ora",
  "source": "agent://pyj/holder/cand-42",
  "subject": "person://cand-42",
  "time": "2026-12-03T13:00:00Z",
  "content_type": "application/vnd.osa.claim+json",
  "hints": { "strict": false },
  "labels": { "sensitivity": "content", "pii": ["evidence.quote"] },
  "data": {
    "assertion": "Led two engineering teams across fraud protection and digital-wallet provisioning",
    "valid_from": "2022-08",
    "valid_to": "2025-02",
    "variants": {
      "short": "Led two Acme Pay teams in fraud and wallets",
      "medium": "Led two Acme Pay engineering teams across fraud protection and digital-wallet provisioning",
      "long": "At Acme Pay I led two engineering teams across risk mitigation, digital-wallet provisioning and fraud protection."
    },
    "evidence": [
      {
        "type": "document_anchor",
        "ref": "doc:experience-letter-acme-pay",
        "quote": "managed two engineering teams",
        "region": "p1:212,340,480,362",
        "hash": "sha256:…"
      }
    ],
    "trust": "evidence_anchored",
    "approved_by": "person://cand-42",
    "tags": ["engineering-leadership", "payments", "fraud"]
  },
  "embedding": {
    "embedder": { "provider": "osa-micro", "model": "match-static", "version": "1", "dim": 256, "hash": "sha256:…" },
    "vector_ref": "vec:clm-7f2a"
  }
}
```

## E.2 Requirement set

```json
{
  "spec": "osa/0.6",
  "profile": "ora/0.4",
  "id": "req-set-head-tech",
  "topic": "requirements.ora",
  "source": "agent://pyj/requester/org-17",
  "subject": "org://org-17",
  "time": "2026-12-03T12:55:00Z",
  "content_type": "application/vnd.osa.requirements+json",
  "hints": { "strict": false },
  "labels": { "sensitivity": "content" },
  "data": {
    "requirements": [
      {
        "id": "R1",
        "level": "must",
        "match": { "intent": "has led engineering teams", "threshold": 0.72 },
        "min_trust": "evidence_anchored",
        "evidence_types": ["issuer_credential", "document_anchor"]
      },
      {
        "id": "R2",
        "level": "should",
        "match": { "intent": "logistics or supply chain experience", "threshold": 0.70 },
        "min_trust": "attested",
        "evidence_types": ["issuer_credential", "document_anchor", "attestation"]
      }
    ],
    "requester_claims": ["clm-poster-verified", "clm-opening-funded"]
  }
}
```

## E.3 Match audit record

```json
{
  "decision_id": "dec-91c0",
  "envelope_id": "req-set-head-tech",
  "action": "match",
  "requirement_id": "R1",
  "claim_ids": ["clm-7f2a"],
  "outcome": "accepted",
  "tier": 1,
  "score": 0.81,
  "trust_from": "evidence_anchored",
  "trust_to": "evidence_anchored",
  "model": { "provider": "osa-micro", "model": "match-static", "version": "1" },
  "input_hash": "sha256:…",
  "placement": "subscriber_edge",
  "time": "2026-12-03T13:00:02Z"
}
```

## E.4 Assembly segment

```json
{
  "id": "seg-03",
  "text": "Led two engineering teams across fraud protection and digital-wallet provisioning at Acme Pay",
  "role": "claim",
  "claim_ids": ["clm-7f2a"],
  "requirement_ids": ["R1"],
  "method": "edited"
}
```

"Acme Pay" passes the fact check because it occurs in the claim's approved variants.

## E.5 Signed edge decision

```json
{
  "decision_id": "dec-a17e",
  "action": "edge_decision",
  "envelope_id": "env-55b1",
  "tier": 1,
  "outcome": "route",
  "score": 0.88,
  "placement": "publisher_edge",
  "device": "device://browser/7c1e…",
  "model_hash": "sha256:…",
  "input_hash": "sha256:…",
  "time": "2026-12-03T13:05:10Z",
  "signature": "base64:…"
}
```

## E.6 Model manifest entry

```json
{
  "model_hash": "sha256:…",
  "name": "match-static",
  "version": "1",
  "task": "tier1.embedding",
  "format": "onnx",
  "size_bytes": 3145728,
  "url": "https://cdn.example.org/osa/models/sha256-….onnx",
  "runtimes": ["wasm-cpu", "webgpu"],
  "golden_ref": "conformance/fixtures/golden/match-static-1.json",
  "tolerance": 0.002,
  "rollout": 0.1,
  "status": "active"
}
```

---

# Part F — Versioning and change log

- `osa/0.6` and `osa/0.7` are additive minor versions. Implementations MUST accept `osa/0.1` through the highest version they support.
- Profiles declare the core version they target and version independently.
- 0.7 depends on signed envelopes and signed audit records, which the ROADMAP lists as still to come in 0.5.

**0.6**
- Envelope: `profile`, `embedding`; subject forms `person://`, `org://`; content types `claim`, `requirements`, `assembly`, `state`.
- §5: embedder provenance; no cross-embedder comparison; publisher-supplied vectors not used to accept.
- §7: embedder `dim` and `hash` in `meta()`; StoreAdapter `put_vector`, `get_vector`.
- New capabilities §6.13 Claims and evidence, §6.14 Requirements, §6.15 Assembly, §6.16 Process state.
- §8: actions `match`, `verify`, `assemble`, `state`, `confirm`; new fields.
- §10: `runtime: edge` library target at L1; new fixtures.
- §11: fabricated claims, evidence spoofing, crafted vectors, model-written facts, claim-library privacy, requester honesty.
- New §13 Profiles.

**0.7**
- Placement for every decision; the broker still enforces clearance, labels and strict on every delivery.
- Signed edge decisions (JCS-canonical); edge direction rules; strict and critical envelopes never withheld at the edge.
- Broker verification by sample; unverifiable local decisions reported; device reputation and edge rights.
- Signed model manifest with runtimes, golden vectors, staged rollout and revocation.
- Deterministic replay reference path.
- Capability levels and fallback.
- §8: actions `edge_decision`, `edge_disagreement`, `edge_rights`, `model_status`; new fields.
- §10, §11 additions.

---

# Part G — Open items (resolved)

All seven were resolved in the spec (0.7 draft). The binding text is in `spec/SPEC.md`; this list says where.

1. **Fact normalisation.** Normalisation is exactly the core rules (NFKC, case folding, white space, end punctuation, number words up to twenty, ISO and month-name dates) plus the profile's closed equivalence list. No stemming, edit distance, embeddings or models, and a class never joins different facts (`5 years` ≠ `5+ years`, `Java` ≠ `JavaScript`). SPEC §13.
2. **Sampling floor.** No fixed floor: the rate MUST be above zero, SHOULD be at least 1%, and MUST cover every device that made edge decisions in the period. SPEC §14.5.
3. **Device identity.** The key MUST be non-exportable; the method is recorded as `key_method` (`webcrypto`, `passkey`, `platform_attestation`, `operator`, `other`) on the `edge_rights` record that grants rights. Which methods to accept is bus policy. SPEC §14.4.
4. **Manifest signing key.** Each bus signs its own manifest; devices use only the manifest of the bus they registered with; a bus verifies golden outputs itself before listing another bus's model; edge rights are per bus. SPEC §14.6.
5. **Golden-vector tolerance.** Per model, defined as the largest absolute difference per output element, and it widens the edge ambiguity band (δ + `tolerance`). SPEC §14.6.
6. **Trust order.** Kept: `issuer_verified` › `evidence_anchored` › `attested` › `self_asserted`. The order ranks what the verifier checked itself, not how hard evidence is to forge; requesters who value a third party's word use `evidence_types`, and profiles may weight levels. Changing the order would have changed the meaning of `min_trust` in published requirement sets. SPEC §6.13.
7. **Who verifies document anchors.** A party that held the document, usually the holder's device. A presented `verify` record counts only when signed (§14.3 format) by a key the verifier has registered for that party, named in `verifier`. SPEC §6.13.

---

# Appendix — Review notes (changes from the first draft)

Reviewed against `spec/SPEC.md` (0.5 draft) and `schemas/`. Changes made:

1. **`kind` replaced by `content_type`** (A.1, D1). The draft's top-level `kind`, mirrored into `osa.kind`, would collide with the bus-derived `osa.kind` values (`digest`, `rollup`, …; the envelope schema's `osa.kind` is a closed enum) and departs from how 0.3–0.5 type metrics, alerts, recommendations and notification records. Topics `claim.*`, `requirements.*`, `assembly.*`, `state.*` added for Tier 0.
2. **Claim subject uses the envelope's `subject`** instead of a duplicate `data.subject`; `person://` and `org://` forms added, as opaque ids.
3. **Sensitivity of claims** (A.1): claims are personal `content`, which 0.5 handles as strict, so matching needs `hints.strict: false`; this was unstated.
4. **Publisher-supplied vectors** (A.2): not usable for a Tier 1 accept, since the Tier 1 guard cannot inspect a vector.
5. **Evidence verification** (A.3): signature checks for credentials and attestations; document-anchor verification needs the document, which rule 6 keeps on the device, so a verifier without it cannot keep `evidence_anchored` alone; a hash check does not prove authenticity.
6. **Match outcomes** (A.4): `pending_confirmation`, `below_min_trust`, `evidence_type_mismatch` defined.
7. **Fact check stated as a floor** (A.5 rule 7), mirroring 0.5's "what the checks cannot see"; "cited claims" defined to include approved variants, so E.4 passes.
8. **Process termination made testable** (A.6): declared timeout to a terminal state, instead of "MUST eventually reach".
9. **Audit `envelope_id`** stays required (schema); E.3 fixed.
10. **Edge drops vs. safety** (B.3): stricter is not always safer; strict and critical envelopes cannot be withheld at the edge, and edge Tier 1/2 on strict envelopes is refused.
11. **Broker cannot verify local-only decisions** (B.4 rule 3, B.8 measure 6, Part D), which conflicted with keeping claim libraries on device.
12. **Signing** (B.2): JCS canonicalisation; aligned with 0.5's planned signed envelopes and audit records.
13. **Reference path** (B.6): pinned, single-threaded, no relaxed SIMD; plain "WebAssembly is deterministic" is not true in general.
14. **Manifest** (B.5): `runtimes` instead of "every supported browser"; deterministic rollout assignment.
15. **Cross-reference** B.1 "subject to B.8" corrected to B.3, B.4 and B.7.
16. **Examples** use made-up data (CONTRIBUTING: never real personal data), and carry the envelope's required fields (`source`, `time`) plus `topic`, `content_type` and labels.
17. **Open items 6 and 7** added (trust order; who verifies anchors).
