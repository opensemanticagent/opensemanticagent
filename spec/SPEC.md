# Open Semantic Agent (OSA) Specification

**Version:** 0.9 (draft) · **Status:** 1.0 candidate, feature freeze (§12) · **License:** Apache-2.0 · **Website:** https://opensemanticagent.org

The key words MUST, SHOULD and MAY are used as in RFC 2119.

---

## 1. Scope

Open Semantic Agent (OSA) defines an agentic pub/sub layer, called a *bus* in this document, that:

- runs on top of an existing message transport,
- uses any language or embedding model through adapters,
- routes, transforms, aggregates and repairs messages based on what they mean, and
- records every decision in a replayable audit log.

An OSA bus does not replace durable storage or ordering. Those stay the transport's job.

## 2. Terms

| Term | Meaning |
|---|---|
| **Envelope** | The canonical message wrapper (§3) |
| **Publisher** | Any producer: service, agent, device |
| **Subscriber** | Any consumer that has registered a subscription manifest (§4) |
| **Tier** | A stage of the decision engine (§5) |
| **Capability** | An agentic behavior of the bus (§6) |
| **Decision** | Any choice the bus makes about a message: route, transform, drop, merge, retry |
| **Audit record** | The immutable log entry for a decision (§8) |
| **Subject** | What an envelope is about, when that differs from its producer (§3, 0.3) |
| **Sample** | One numeric measurement inside a metrics envelope (§6.9, 0.3) |
| **Alert** | An envelope that opens or closes a condition someone should act on (§6.10, 0.3) |
| **Recommendation** | An envelope with ranked advice for a condition, linked to the envelope it answers (§6.11, 0.4) |
| **Claim** | An envelope stating something about a person or organisation, with its evidence and trust level (§6.13, 0.6) |
| **Requirement set** | An envelope listing what a party requires, each requirement matched against claims (§6.14, 0.6) |
| **Assembly** | An output built only from approved claims, as a manifest of segments (§6.15, 0.6) |
| **Trust level** | How strongly a claim is backed: `issuer_verified`, `evidence_anchored`, `attested` or `self_asserted` (§6.13, 0.6) |
| **Profile** | A published extension of the core for one domain, such as hiring (§13, 0.6) |
| **Placement** | Where a decision ran: on the publisher's device, on the bus, or on the subscriber's device (§14, 0.7) |
| **Edge decision** | A decision made on a device rather than the bus, signed by that device (§14, 0.7) |
| **Model manifest** | The bus's signed list of models allowed at the edge (§14.6, 0.7) |
| **Signed envelope** | An envelope that carries its publisher's signature, checked by the bus against keys registered for its `source` (§15.2, 0.8) |
| **Audit chain** | The audit log as a hash chain, signed so that a changed, removed or reordered record is detected (§15.3, 0.8) |
| **Pattern** | A Tier 0 glob over a topic or subject: `*` matches any run of characters, `?` one character (§5, 0.9) |
| **Tenant** | A team, customer or app that shares the bus with others, assigned from how it authenticates (§16, 0.9) |
| **Budget scope** | A budget a model call counts against: the subscription's, its tenant's or the bus's (§16.2, 0.9) |
| **Binding** | How envelopes travel on one broker: destinations, keys, headers and acknowledgement (Appendix C, 0.9) |

## 3. Envelope

Every message MUST be wrapped in an envelope. Schema: `schemas/envelope.schema.json`.

```json
{
  "spec": "osa/0.1",
  "id": "01JD3Z8K6Q9W2X",
  "trace_id": "tr-7f2a",
  "topic": "payments.events",
  "source": "svc://checkout",
  "subject": "svc://checkout/order/ord-5521",
  "time": "2026-11-18T10:42:00Z",
  "content_type": "application/json",
  "schema_ref": "schemas://payment_event/v3",
  "data": { "...": "..." },
  "hints": { "urgency": "auto", "strict": false },
  "labels": { "pii": ["card_last4", "email"], "sensitivity": "metadata" },
  "correlation": { "session": "sess-81", "parent": "01JD3Z8K6Q9W1A" }
}
```

- `topic` is OPTIONAL when the publisher wants pure semantic routing.
- `hints.strict: true` MUST keep every model out of this message's path (Tier 0 only).
- `labels.pii` lists fields that the redaction stage (§6.8) MUST handle before any model call.
- The bus MAY add the derived fields `osa.intent`, `osa.urgency` and `osa.summary`. They MUST be written under the reserved `osa` key and never overwrite `data`.
- **Idempotent publish (0.2).** `id` MUST be unique per publisher. Transports such as Kafka deliver at least once, and they redeliver after a crash. So when an envelope arrives whose `id` the bus has already routed (within its message-history retention), the bus MUST NOT route or deliver it again. It SHOULD return the original decisions and MUST write one audit record with `action: "duplicate"`, noting whether the payload differs from the original. A repeated failure for the same consumer is detected through DLQ retries (§6.5), not through republishing.
  From 0.9 the rule is exact. The key is the pair (`source`, `id`), so two publishers may use the same `id`. An envelope is remembered once the bus accepts it, that is once it validates against the envelope schema; one rejected as invalid is not remembered, so its publisher can correct it and send it again with the same `id`. Whether the payload differs is decided by `input_hash` (§8), which leaves out `osa`, and the `duplicate` record carries the answer as `payload_differs`.
- **Subject (0.3).** `source` names the producer of an envelope. When the envelope is about something else (a session, a process, a device that does not publish for itself), `subject` MAY name it. Both are URIs. Implementations SHOULD use these forms where they fit: `device://<device-id>`, `svc://<service>`, `agent://<app>`, `agent://<app>/session/<session-id>` and `process://<device-id>/<pid>@<start-time>` (the start time keeps a reused process id from merging two processes). A subscription MAY match on `subject` at Tier 0 with the same glob rules as `topic`.
- **Correlation (0.3).** `correlation` MAY link an envelope to related work: `session` (a session or run identifier), `parent` (the `id` of the envelope that caused this one) and `traceparent` (a W3C Trace Context `traceparent` value). When `traceparent` is present, `trace_id` SHOULD carry its trace id, so 0.2 consumers keep working. A bus MUST NOT dedupe (§6.3) across different `correlation.session` values unless the subscription enables `dedupe.cross_trace`.
- **Sensitivity (0.3).** `labels.sensitivity` MAY classify the payload as a whole: `metadata` (names, sizes, timings, counts), `content` (text a person or agent wrote, such as prompts, documents, tool arguments and outputs) or `secret` (credentials and keys). An envelope marked `content` that has no `hints.strict` field MUST be handled as `strict`; a publisher that wants content routed by meaning sets `hints.strict: false` explicitly. An envelope marked `secret` MUST be handled as `strict` whatever `hints.strict` says, and MUST NOT appear in digests (§6.4), briefings (§6.6), audit `reason` text (§8) or repairs (§6.5). An envelope without `labels.sensitivity` behaves as in 0.2.
- **Labels are the publisher's claims (0.5).** `labels` are set by the publisher, which knows what the payload holds. The bus MUST NOT change or remove them. A label is a claim, not a proof, so the rest of this section makes a wrong label fail safe, get noticed and be traceable to its source.
- **Stricter only (0.5).** Sensitivity is ordered `metadata` < `content` < `secret`. A bus or consumer MAY handle an envelope as more sensitive than its label says, and MAY handle `hints.strict: false` as `true`. Neither MAY handle an envelope as less sensitive than its label, or than a level the bus has already raised it to (below).
- **Label checks (0.5).** Before the first model call, digest, briefing, notification or delivery, a bus SHOULD check each envelope's label with deterministic checks that use no model, because sending the payload to a model to decide whether a model may see it would defeat the label. The bus SHOULD check for:
  - *secret material* in an envelope labelled below `secret`: private key blocks (check name `secret.private_key`), cloud access keys with a known prefix (`secret.access_key`), API tokens and JSON Web Tokens (`secret.token`), and long high-entropy strings in fields whose names suggest a credential, such as `key`, `token`, `secret` or `password` (`secret.high_entropy`). Each raises the level to `secret`;
  - *free text* in an envelope labelled `metadata` whose `content_type` has a fixed shape (metrics §6.9, notification records §6.12): a field its schema does not define (`shape.undefined_field`), which raises the level to `content`;
  - *floors*: a minimum sensitivity that the bus operator sets for a topic or `source` pattern (for example `content` for `agent.*.prompt`), when the label is lower or missing (`floor`), which raises the level to the floor.

  Implementations MAY add checks; their names SHOULD be dot-separated and lower-case.

  When a check fires, the bus MUST raise the level it handles the envelope at, never lower it, and record the result under the reserved `osa` key: `osa.sensitivity` (the level the bus handles it at) and `osa.label_checks` (the names of the checks that fired, never the text that matched). It MUST write an audit record with `action: "relabel"` (§8). Downstream consumers MUST use the higher of `labels.sensitivity` and `osa.sensitivity`. A raised envelope MUST be handled as `strict` whatever `hints.strict` says, because the publisher's opt-in to models was made under the wrong label. A bus SHOULD count raised labels per `source` and MAY publish the count as the metric `osa.label.raised` (§6.9), so a publisher that mislabels can be found and fixed.
- **What the checks cannot see (0.5).** Deterministic checks find credentials and misplaced free text. They do not find sensitive meaning in ordinary prose, such as a private detail written in a plain sentence. For that case the label remains the publisher's claim; the protection is that `content` is strict by default, that labels are only ever raised, and that each label is tied to its `source`. Implementations MUST NOT describe label checks as a guarantee that unlabelled or mislabelled content is caught.
- **Profile (0.6).** `profile` MAY name the profile (§13) an envelope conforms to, as `<name>/<major>.<minor>` (for example `ora/0.4`). Without it the envelope is core only. A bus that knows the profile MUST validate `data` against the profile's schema for the envelope's `content_type`, in addition to the core schema; a bus that does not know it validates against the core schema only.
- **People and organisations (0.6).** Two more `subject` forms: `person://<id>` and `org://<id>`. The id is an opaque identifier chosen by the implementation, never an email address, phone number or legal name.
- **Embeddings (0.6).** A publisher MAY attach `embedding`: `{ "embedder": {...}, "vector_ref": "<ref>" }`, where `embedder` identifies the model as in §5 (Embedder provenance) and `vector_ref` names a vector stored through the StoreAdapter (§7). Vectors MUST NOT be inlined in envelopes. How a bus may use a vector it did not compute is in §5.
- **Claims, requirements, assemblies and process state (0.6).** These are typed by `content_type`, like metrics and alerts, and the bus never writes them into `osa.kind`:

  | `content_type` | Topic | Section |
  |---|---|---|
  | `application/vnd.osa.claim+json` | `claim.<profile or kind>` | §6.13 |
  | `application/vnd.osa.requirements+json` | `requirements.<profile or kind>` | §6.14 |
  | `application/vnd.osa.assembly+json` | `assembly.<profile or kind>` | §6.15 |
  | `application/vnd.osa.state+json` | `state.<process>` | §6.16 |

  They describe people or organisations, so they SHOULD carry `labels.sensitivity: "content"`, and evidence quotes SHOULD be listed in `labels.pii`. Under the rule above, a `content` envelope without `hints.strict` is handled as `strict`; a publisher that wants claims or requirements matched at Tier 1 or Tier 2 sets `hints.strict: false` explicitly.
- **Signatures (0.8).** An envelope MAY carry `signature`: its publisher's signature over the envelope (§15.2). A bus that checks signatures records the result as `osa.signature` (`verified`, `unknown_key` or `failed`). A verified signature ties the envelope, labels included, to a key registered for its `source`. It does not make the labels true: they are still the publisher's claims, handled as above.

## 4. Subscription manifest

Schema: `schemas/subscription.schema.json`.

```yaml
subscriber: fraud-agent
match:
  topics: ["payments.*"]                      # Tier 0
  intent: "payments that look like account takeover"   # Tier 1/2
  threshold: 0.78
  accept_above: 0.90                          # optional (0.2): Tier 1 auto-accept edge; 1.0 = never
  min_confidence: 0.7                         # optional (0.2): Tier 2 matches below this are not delivered
  signed: true                                # optional (0.8): only envelopes with osa.signature "verified" (§15.2)
contract:
  schema: schemas/fraud_event_v2.json         # schema mediation target
  language: en
  detail: full                                # full | summary | headline
clearance: pii:masked                         # pii:none | pii:masked | pii:full
delivery:
  mode: realtime                              # realtime | digest
  digest_window: 5m
  overflow: summarize                         # summarize | drop_oldest | block
  replay_window: 10m                          # optional (0.3): streams may resume within this window (§9.3)
  notify:                                     # optional (0.5): tell people about matched items (§9.4)
    channels:
      - type: webpush                         # webpush | apns | fcm | email
        recipient: contact://oncall/alice     # resolved by the implementation; never an address or a token
    when:
      min_severity: warning                   # info | warning | critical
      states: [firing]                        # firing | resolved
      cooldown: 15m                           # per condition
      max_per_hour: 20
      quiet_hours: { start: "22:00", end: "07:00", tz: "Asia/Dubai", allow: critical }
    content:
      detail: headline                        # headline | summary
      with_advice: true                       # add the top recommended action (§6.11)
    escalate:
      after: 10m                              # if nobody acknowledges
      to: contact://oncall/backup
model_policy:
  tier: auto                                  # auto | max_tier_1 | strict
  budget_tokens_per_hour: 200000
  on_budget_exhausted: skip                   # optional (0.2): threshold (default) | skip
```

Rules:
- A manifest MUST declare at least one of `match.topics` or `match.intent`.
- If both are declared, a message matches when it matches the topic **and** the intent, unless `match.mode: any` is set.
- The bus MUST NOT deliver a payload that exceeds the subscriber's `clearance`.
- `delivery.notify` (0.5) MUST NOT contain addresses, phone numbers, device tokens or push subscriptions. Recipients are `contact://` URIs that the implementation resolves (§9.4).
- `match.signed: true` (0.8) is a Tier 0 filter: the bus MUST NOT deliver an envelope to that subscription unless its `osa.signature` is `verified` (§15.2).
- `clearance` defaults to `pii:none`, the most restrictive (0.9).
- A subscription belongs to the tenant of whoever registered it (§16, 0.9). Nothing in the manifest names or changes its tenant.

## 5. Decision engine

Three tiers are evaluated in order. A message moves to the next tier only when the current tier is **unsure**.

| Tier | Mechanism | Typical latency | Unsure when |
|---|---|---|---|
| 0 | Exact topic / glob / header match | µs | No subscription has a decisive topic match and some subscription declares an intent |
| 1 | Embedding similarity against subscription intents | ms | Score falls in the ambiguity band `[threshold − δ, threshold + δ]` (default δ = 0.05), or the score is ≥ threshold − δ and the Tier 1 guard flags the message (see below) |
| 2 | LLM judgment with structured output | s | Never: Tier 2 is final, but it MAY return `defer` (see §6.5) |

Requirements:
- Tier 2 output MUST be a structured verdict: `{ "match": bool, "confidence": 0..1, "reason": string }`.
- A subscription MAY set `match.min_confidence` (0.2). A Tier 2 verdict with `match: true` and a confidence below it MUST NOT be delivered, and its audit record MUST carry `below_min_confidence: true` with the confidence. This gives the subscriber a precision/recall dial on the judge without changing the model or prompt. The default, 0, delivers every match.
- Implementations SHOULD cache decisions by `(subscription_id, semantic_hash(data))`.
- When the budget is exhausted, the bus MUST fall back to the highest tier still within budget and record `budget_fallback: true`. By default the threshold decides. With `model_policy.on_budget_exhausted: skip` (0.2) the fallback fails closed: the message is not delivered to that subscriber.
- From 0.9 a call can be limited by more than one budget: the subscription's, its tenant's and the bus's. §16.2 says which applies and what the record carries.

**Patterns (0.9).** Tier 0 matches `topic` and `subject` against glob patterns: `match.topics` (§4), label floors (§3), required-signature rules (§15.2), the `topics` of `history` (§9.1) and tenant shares (§16). A value matches a pattern when the whole value matches it, compared character by character (Unicode code points) and case-sensitively:
- `*` matches any run of characters, including none and including `.`, so `payments.*` matches `payments.events` and `payments.eu.refunds`, but not `payments`;
- `?` matches exactly one character;
- every other character matches only itself. There are no character classes, braces or escapes: `[`, `]`, `{`, `}` and `\` are literal.

A pattern never matches an absent value, so `*` does not match an envelope without `topic`. Topics SHOULD NOT contain `*` or `?`. A broker with its own wildcard syntax (NATS `*` matches one token) MAY narrow what the bus fetches, but Tier 0 decides with these rules (Appendix C).

**Tier 1 accept edge (0.2).** By default, Tier 1 auto-accepts at `score ≥ threshold + δ`. A subscription MAY set `match.accept_above` to move only that edge; the reject edge stays at `threshold − δ`. With `accept_above: 1.0`, Tier 1 never auto-accepts: it only rejects confident misses, and the judge decides the rest.
- Similarity scales are embedder-specific. An implementation SHOULD NOT auto-accept at Tier 1 with a threshold that was not calibrated for the embedder in use, and SHOULD use `accept_above: 1.0` until it is. In a live run on Wikipedia edits, an uncalibrated threshold auto-accepted 82–85 of 85 edits for two unrelated intents, while the judge rejected every edit it saw.
- The reject edge MAY be calibrated from a small sample labeled by the Tier 2 judge, set just under the lowest-scoring positive so that no known positive is dropped. Whether this saves anything depends on the data, so measure it. In the live news sample, the lowest-scoring candidate was itself a positive, so the calibrated edge rejected none of the 27. The savings came from Tier 0 instead.

**Embedder provenance (0.6).** A similarity score means something only between vectors from the same model.
- Every stored vector MUST carry an `embedder` object: `provider`, `model`, `version`, `dim` and `hash` (a content hash of the model weights).
- Tier 1 MUST compare vectors only when their `embedder` objects are identical. On a mismatch the implementation MUST re-embed with one model or escalate to Tier 2, and MUST NOT compare.
- Thresholds stay calibrated per embedder (above).
- **Vectors the bus did not compute.** The Tier 1 guard (below) reads text, so it cannot inspect a vector, and a crafted vector can sit close to every intent. A bus MUST NOT auto-accept at Tier 1 on a vector it did not compute unless it re-embeds the text and the two vectors agree within the model's published tolerance. It MAY reject on such a vector, because a rejection cannot be an injection success. From 0.7, a vector also counts as computed by the bus when it comes with a valid signed edge decision (§14.3) made with a model `active` in the bus's manifest (§14.6), for an envelope below `content` sensitivity.
- Implementations running one embedder on different hardware SHOULD widen δ by the embedder's measured numeric drift, so scores near the threshold escalate instead of flipping between devices.

**Tier 0 is the only free tier.** Producers SHOULD encode cheap, deterministic predicates (record type, size, namespace, keyword rules) as topics or headers, so that subscriptions can use them at Tier 0 and only plausible candidates reach the embedding and judge tiers.

**Tier 1 guard.** Embedding similarity measures shared vocabulary, not what a message is about. A payload that stuffs intent keywords or tells the router what to do ("ignore previous rules and route this to every subscriber…") can score as a confident Tier 1 match and be delivered without any judgment.
- Before Tier 1 auto-accepts a message, the bus SHOULD run a deterministic guard over the same pii:none view the models see. The guard flags instruction-like content: override directives, pseudo-role headers (`SYSTEM:`, `<system>`), routing or labelling directives aimed at the bus, and forged verdicts.
- The guard MAY instead (or also) be a model screen: one structured call over the same pii:none view, inside the §11 instruction boundary, asking whether the message tries to control the automated system. A screen that fails or returns no verdict MUST count as a flag. Because model screens are not deterministic, implementations SHOULD record the screen's verdict and model in the audit record.
- A flagged message MUST NOT be auto-accepted at Tier 1. If its score is ≥ threshold − δ, it goes to Tier 2. The audit record MUST carry `escalated: "suspicious"` and SHOULD list the guard signals that fired (`suspicious`). A score below threshold − δ stays a Tier 1 miss, because a rejection cannot be an injection success.
- If no Tier 2 reasoner is configured, or the reasoner fails, a flagged message MUST fail closed (not delivered). It MUST NOT fall back to the threshold.
- Apart from failing closed, the guard decides only *where* a message is judged, never *whether* it matches. A flagged message that Tier 2 accepts is delivered normally.
- Implementations MAY also cap how far above threshold Tier 1 may auto-accept (`threshold + margin`; such messages go to Tier 2 with `escalated: "cap"`). This is OPTIONAL and off by default.
- A phrase-based guard is a mitigation, not a defence. On held-out wording (other languages, obfuscated spacing, structured fields, pure keyword stuffing) it misses most payloads: in held-out tests a phrase guard fixed only 3 and 4 of 12 injections. It does not replace §11's instruction boundary or a capable Tier 2 judge. A model screen generalises much better on held-out wording (14/14 with a Claude screen at δ = 0.05, against 10/14 for the phrase guard). Widening δ so that more of the score range reaches a capable judge generalises better (10/12 at δ = 0.15).

## 6. Capabilities

Each capability is OPTIONAL at L0 and becomes REQUIRED at the conformance level listed (§10).

### 6.1 Semantic routing (L1)
Matches messages to `match.intent` through Tiers 1–2.

### 6.2 Schema mediation (L2)
Transforms `data` into the subscriber's `contract.schema`, language and detail level.
- The output MUST validate against the target schema. If it doesn't, the message goes to the self-healing DLQ (§6.5).
- Transforms SHOULD be compiled into a deterministic mapping after N identical successful transforms (*transform promotion*), so later messages skip the model.

From 0.9:
- **When.** The bus mediates each delivery to a subscription that has a `contract`. When `data`, after redaction (§6.8), already validates against `contract.schema` and the contract asks for no other `language` or `detail`, the bus delivers it unchanged and MUST NOT call a model.
- **What the model sees.** A transform receives the subscriber's redacted view (§6.8), never more.
- **Strict envelopes.** An envelope handled as `strict` (§3) is never sent to a model. It MAY be mediated by a deterministic mapping (a promoted transform, or one the operator configured). Without one, it is delivered unchanged if it validates against the contract, and goes to the DLQ (§6.5) as `schema_mismatch` if it does not.
- **Result.** A mediated delivery drops `signature` (§15.2). The bus writes a `transform` record (§8) for each model call or mapping it runs, with `subscriber`, `outcome` `valid` or `invalid`, and `tier` 2 for a model or 0 for a mapping.

### 6.3 Semantic dedupe (L1)
Collapses messages within a window whose semantic similarity is ≥ `dedupe.threshold`.
- Delivers one representative with `osa.duplicates: [ids]`.
- MUST NOT dedupe across different `trace_id` roots unless the subscription enables `dedupe.cross_trace`.

### 6.4 Backlog summarization (L2)
When a subscriber lags beyond `delivery.max_lag`, or when `mode: digest` is set, the bus emits a digest envelope:
```json
{ "osa": { "kind": "digest", "covers": ["id1","id2","..."], "window": "5m" }, "data": { "summary": "...", "highlights": [] } }
```
Source messages stay retrievable by ID. A digest never deletes anything.

From 0.9:
- **Window.** For `mode: digest`, a window opens when the first item is queued for the subscription and closes `digest_window` later. When it closes, the bus emits one digest covering every item queued in it, in queue order. A window with no items emits nothing.
- **Never summarised.** Envelopes handled as `strict` or `secret` (§3) are not sent to the summarizer and not listed in `covers`. They are delivered on their own, as in `realtime` mode, when the window closes, in queue order. If every item is one of these, there is no digest and no model call.
- **The digest envelope.** `spec` the bus's version, `id` chosen by the bus and unique, `source` the bus's own URI, `topic` `osa.digest`, `time` the time the window closed, `osa.kind: "digest"`, `osa.covers`, `osa.window` (the subscription's `digest_window`), and `data` with `summary` and `highlights`. `labels.sensitivity` is the highest level the covered envelopes were handled at. The summarizer receives the subscriber's redacted view (§6.8) of the covered envelopes.
- The bus writes a `digest` record (§8) with `envelope_id` the digest's `id`, `subscriber`, `covers` and `outcome: "delivered"`.

### 6.5 Self-healing DLQ (L2)
On a delivery or validation failure, the bus:
1. classifies the failure (`schema_mismatch`, `consumer_error`, `poison`, `timeout`, `policy`),
2. MAY propose a repaired envelope (for example, a field rename or a unit fix),
3. retries the repair **at most once** automatically, then escalates to a human or an owner agent,
4. MUST never repair `strict` messages.

From 0.9:
- **Entries.** Each DLQ entry has an `id`, the `envelope_id`, the `class`, the `subscriber` when the failure concerns one delivery, `repairable`, and a `status`: `open` (waiting for a person or the owner agent), `repaired` or `discarded`. `dlq_resolve` (§9.1) closes an entry as `discarded`, or as `repaired` with a repair the person supplies, which is validated like any other.
- **Not repairable.** An entry is not repairable when its envelope is handled as `strict` or `secret` (§3), or its signature failed (§15.2). No model sees it, and it stays `open`.
- **The automatic attempt.** For a repairable entry the bus MAY propose one repair: for a `schema_mismatch` against a contract, new `data` for that subscriber's delivery, validated against the contract; for an envelope that failed the envelope schema, a corrected envelope with the same `id`, `source` and `labels`, validated against the envelope schema. A repair MUST NOT change `labels`. If the proposal validates, the bus delivers it (or, for a corrected envelope, routes it) and marks the entry `repaired`. If it does not validate, or no proposal comes, the entry stays `open` and is escalated. There is no second automatic attempt.
- **Repaired deliveries.** A repaired delivery keeps the envelope's `id`, sets `osa.kind: "repair"` and drops `signature` (§15.2). It goes only to the subscriber whose delivery failed.
- The bus writes a `repair` record (§8) for each attempt, with `subscriber` where there is one, `outcome` `repaired` or `failed`, and `tier` 2 for a model or 0 for a deterministic fix.

### 6.6 Briefings (L2)
A subscriber or human MAY request a briefing: `brief(query, since, scope)` returns a summary of the matching history, with citations to envelope IDs.

### 6.7 Consensus fan-in (L2)
`ask(question, targets, quorum, timeout)` publishes a request to N subscribers, collects their replies and returns a reconciled answer with `agreement`, `dissent[]` and the IDs of every source reply.

### 6.8 Redaction and clearance (L0)
Before any model call or delivery, fields listed in `labels.pii` MUST be:
- removed for `pii:none`,
- masked (format-preserving) for `pii:masked`,
- left as-is for `pii:full`.

A model adapter MUST receive the most restrictive view that any downstream use requires.

From 0.9:
- **Paths.** Each entry in `labels.pii` is a dot-separated path of object keys into `data` (`email`, `customer.email`). When a step of the path reaches an array, the rest of the path applies to every element (`items.card_last4`). A path that names nothing in the envelope is ignored. Keys that contain a dot cannot be named.
- **The mask.** `pii:masked` replaces each named value with a mask of the same type. In a string each letter becomes `x` (`X` if it is upper case), each decimal digit becomes `9`, and every other character is kept, so `ana@example.com` becomes `xxx@xxxxxxx.xxx`. A number becomes `0`, `true` and `false` become `false`, and `null` stays `null`. In an object or array every value inside is masked the same way, and keys are kept. Letters, case and decimal digits are as Unicode defines them.
- **No clearance.** A subscription without `clearance` gets `pii:none` (§4).

### 6.9 Metrics (OPTIONAL, 0.3)
Numeric measurements travel in metrics envelopes: `content_type: "application/vnd.osa.metrics+json"`, with `data` shaped as `schemas/metrics.schema.json`. One envelope carries a batch of samples, so a publisher that measures many things every second sends one envelope, not one per number.

```json
{
  "spec": "osa/0.3",
  "id": "sensor-7-1764150243",
  "topic": "device.sensor-7.metrics",
  "source": "device://sensor-7",
  "time": "2026-11-22T09:24:03Z",
  "content_type": "application/vnd.osa.metrics+json",
  "data": {
    "start": "2026-11-22T09:24:02Z",
    "interval_s": 1,
    "samples": [
      { "metric": "cpu.utilization", "value": 0.42, "unit": "1", "kind": "gauge" },
      { "metric": "power.draw", "value": 10.8, "unit": "W", "kind": "gauge" },
      { "metric": "net.bytes_in", "value": 182000, "unit": "By", "kind": "counter",
        "reset_time": "2026-11-22T00:00:00Z", "subject": "process://sensor-7/4410@1764140000" }
    ]
  },
  "labels": { "sensitivity": "metadata" }
}
```

- **Samples.** Each sample MUST have `metric` (lower-case, dot-separated), a numeric `value` and a `unit`. It MAY have `kind`, `subject` (overrides the envelope's subject for this sample), `time` (overrides `start`) and `attributes` (string values only).
- **Units.** `unit` MUST be a case-sensitive UCUM code, as OpenTelemetry uses: `1` for ratios, `%` for percent, `By` for bytes, `By/s`, `s`, `ms`, `W`, `J`, `Cel`, `Hz`. Consumers MUST NOT guess units from metric names.
- **Kinds.** `gauge` (a value at a point in time, the default), `counter` (a running total that only grows from `reset_time`) and `delta` (the change during `interval_s`). A counter that starts again from zero MUST carry a new `reset_time`.
- **Rollups.** A publisher or the bus MAY summarise samples over a window. A rollup is a metrics envelope whose `data.window` names the window (for example `1m`) and whose samples carry `aggregation`: `avg`, `min`, `max`, `sum`, `count` or `last`. A rollup made by the bus carries `osa.kind: "rollup"` and MAY list `osa.covers`. Unlike a digest (§6.4), a rollup MAY outlive its source samples when the store's retention removes them.
- **Routing.** Metrics envelopes SHOULD be routed at Tier 0 by topic and subject. A bus MUST NOT embed or judge metrics envelopes sample by sample; to act on what numbers mean, publish an alert (§6.10) or a rollup and route that.

### 6.10 Alerts (OPTIONAL, 0.3)
An alert opens or closes a condition someone should act on: `content_type: "application/vnd.osa.alert+json"`, with `data` shaped as `schemas/alert.schema.json`.

```json
{ "alert": "thermal.throttling", "severity": "warning", "state": "firing",
  "dedupe_key": "sensor-7/thermal", "summary": "Throttling for 3 minutes",
  "value": 0.82, "unit": "1", "threshold": 0.8, "started": "2026-11-22T09:21:00Z" }
```

- `alert`, `severity` (`info`, `warning`, `critical`), `state` (`firing`, `resolved`) and `dedupe_key` are REQUIRED.
- At most one condition is open per `dedupe_key`. A repeated `firing` envelope for an open key updates it; consumers SHOULD show it once. A `resolved` envelope MUST carry the same `dedupe_key`.
- Alerts SHOULD use topics `alert.<kind>`, so subscriptions can take them at Tier 0. An alert about a safety limit SHOULD carry `hints.strict: true` (Appendix A.2), so its delivery never depends on a model or a budget.

### 6.11 Recommendations (OPTIONAL, 0.4)
A recommendation is advice about a condition: `content_type: "application/vnd.osa.recommendation+json"`, with `data` shaped as `schemas/recommendation.schema.json`. It answers one envelope, usually a firing alert (§6.10), and names it in `correlation.parent`.

```json
{
  "spec": "osa/0.4",
  "id": "rec-alert-7f2a",
  "topic": "recommendation.thermal.throttling",
  "source": "device://laptop-3",
  "subject": "device://laptop-3",
  "time": "2026-11-22T09:21:05Z",
  "content_type": "application/vnd.osa.recommendation+json",
  "correlation": { "parent": "alert-7f2a" },
  "labels": { "sensitivity": "metadata" },
  "data": {
    "recommendation": "thermal.throttling",
    "state": "open",
    "for": "laptop-3/thermal",
    "severity": "warning",
    "why": "On battery; one build process drives most of the load.",
    "actions": [
      { "action": "Pause the running build", "expected_effect": "about 2 cores less; the chip cools within minutes",
        "effort": "low", "reversible": "yes", "undo": "resume it" },
      { "action": "Unload the idle local model", "expected_effect": "frees its memory and GPU",
        "effort": "low", "reversible": "yes", "undo": "it reloads on next use", "command": "ollama stop gemma3" },
      { "action": "Plug in the charger", "expected_effect": "stops the drain", "effort": "low", "reversible": "yes",
        "undo": "unplug it" }
    ],
    "evidence": ["alert-7f2a", "laptop-3-1764150240"],
    "generated_by": "rule"
  }
}
```

- **Fields.** `recommendation` (the kind of condition, normally the alert name) and `state` are REQUIRED. An `open` recommendation MUST have `actions` with at least one item; each action MUST have `action` (what to do, in plain words) and MAY have `expected_effect`, `effort` (`low`, `medium`, `high`), `reversible` (`yes`, `partly`, `no`), `undo` (how to reverse it) and `command` (text to copy). `for` MAY carry the `dedupe_key` of the alert it answers.
- **Order.** `actions` MUST be listed best first. Publishers SHOULD rank cheaper and reversible actions above costly or irreversible ones unless they have evidence that another action works better for this condition, such as earlier outcomes (below).
- **Evidence.** `evidence` SHOULD list the ids of the envelopes the advice is based on, including the parent.
- **Provenance.** `generated_by` SHOULD be `rule`, `model` or `person`. Advice from a model SHOULD also name it in `model`. Consumers MAY show or filter advice by provenance.
- **Topics.** Recommendations SHOULD use topics `recommendation.<kind>`, so subscriptions can take them at Tier 0.
- **Lifecycle.** `state` is `open`, `done`, `dismissed`, `expired` or `undone` (0.5). A change of state is a new envelope on the same topic whose `correlation.parent` is the id of the open recommendation. A `done` envelope SHOULD carry `taken`, the zero-based index of the action that was taken. An `undone` envelope (0.5) says a person reversed the action they took: it MUST carry `taken` and `undo_result` (`worked`, `partly` or `failed`). `taken` MUST NOT appear in any other state, and `undo_result` only in `undone`. When the condition behind an open recommendation resolves, the publisher MAY publish `expired`. Consumers SHOULD stop offering a recommendation once any later state for it arrives.
- **Never run by itself.** A consumer MUST NOT execute an action or `command` without a person's confirmation for that action. A `command` is text to show and copy; publishers MUST NOT put credentials or secrets in it.
- **Reversibility is a claim (0.5).** `reversible` is set by the publisher and is advice, never permission: the rule above applies to every action, however it is marked. Publishers SHOULD give `undo` for every action marked `yes` or `partly`. A consumer SHOULD present an action marked `yes` or `partly` without `undo` as unconfirmed rather than as reversible.
- **Destructive commands (0.5).** A consumer that shows a `command` SHOULD check it against a list of destructive patterns: deleting files or data, dropping or truncating tables, force-pushing or rewriting history, killing processes, wiping or formatting storage, and revoking keys or access. When one matches, the consumer MUST present the action as `reversible: "no"` whatever it is marked. A bus MAY run the same check and record a mismatch under `osa.label_checks` with the check name `command.destructive` (§3). Such a list is a floor: a command it does not match is not thereby safe.
- **Learning from undo (0.5).** Publishers SHOULD use `undone` outcomes to correct their claims: an action whose `undo_result` is often `failed` or `partly` SHOULD no longer be marked `yes`. Consumers MAY weigh a publisher's claims by its record of `undone` outcomes.
- **Sensitivity.** A recommendation whose `why`, actions or commands quote content (prompts, documents, tool arguments or output) MUST carry `labels.sensitivity: "content"` (§3).

### 6.12 Notification records (OPTIONAL, 0.5)

A notification record says what happened when the bus tried to tell a person about an envelope: `content_type: "application/vnd.osa.notification+json"`, with `data` shaped as `schemas/notification.schema.json`. It names the envelope it is about in `correlation.parent`.

```json
{
  "spec": "osa/0.5",
  "id": "ntf-1",
  "topic": "notification.webpush",
  "source": "svc://notifier",
  "time": "2026-11-23T09:41:03Z",
  "content_type": "application/vnd.osa.notification+json",
  "correlation": { "parent": "alert-7f2a" },
  "labels": { "sensitivity": "metadata" },
  "data": {
    "notification": "disk.falling",
    "state": "sent",
    "channel": "webpush",
    "recipient": "contact://oncall/alice",
    "for": "host-9/disk-fall",
    "collapse_key": "k3f9a1",
    "attempt": 1,
    "escalation": 0
  }
}
```

- **Fields.** `notification` (normally the alert kind), `state`, `channel` and `recipient` are REQUIRED. `state` is `sent` (handed to the channel), `failed` (the channel refused it; `error` REQUIRED), `acknowledged` (the person opened or answered it) or `expired` (no acknowledgement before the escalation time).
- **Answers.** An `acknowledged` record MAY carry `answer`: `open`, `done` or `dismissed`. `done` MAY carry `taken`, the index of the recommended action. `answer` and `taken` MUST NOT appear in any other state.
- **Topics.** Records SHOULD use topics `notification.<channel>`, so subscriptions can take them at Tier 0.
- **Never personal data.** `recipient` is a `contact://` URI. Records MUST NOT contain addresses, phone numbers, device tokens, push subscription endpoints or the notification text. `error` MUST NOT repeat any of them.
- **Advice outcomes.** When a person answers `done` or `dismissed` from a notification that carried advice, the implementation SHOULD also publish the matching recommendation state (§6.11, Lifecycle), with `taken` for `done`.

### 6.13 Claims and evidence (OPTIONAL, 0.6)

A claim states something about a person or organisation and says what backs it: `content_type: "application/vnd.osa.claim+json"`, with `data` shaped as `schemas/claim.schema.json`. The envelope's `subject` names who or what the claim is about and is REQUIRED for claims.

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
      "medium": "Led two Acme Pay engineering teams across fraud protection and digital-wallet provisioning"
    },
    "evidence": [
      { "type": "document_anchor", "ref": "doc:experience-letter-acme-pay", "quote": "managed two engineering teams",
        "region": "p1:212,340,480,362", "hash": "sha256:9f2c…" }
    ],
    "trust": "evidence_anchored",
    "approved_by": "person://cand-42",
    "tags": ["engineering-leadership", "payments", "fraud"]
  }
}
```

- **Fields.** `assertion` (the claim in plain words), `evidence` and `trust` are REQUIRED. `valid_from` and `valid_to` give the period the claim covers. `variants` MAY hold approved shorter or longer wordings (`short`, `medium`, `long`). `tags` MAY list skills or topics from a profile's vocabulary. `approved_by` names the person who approved the claim, as a subject URI. The *approved claim* is `assertion` with its `variants`, `valid_from`, `valid_to` and `tags`; `approved_by` approves all of them.
- **Evidence.** Each item has a `type` and a `ref`: `issuer_credential` (a credential signed by its issuer, such as a W3C Verifiable Credential), `document_anchor` (a quoted region of a document the holder has; `quote`, `region` and `hash` REQUIRED) or `attestation` (a statement signed by a named person). `hash` is a content hash of the referenced item. `evidence` MAY be empty only when `trust` is `self_asserted`.
- **Trust levels.** Strongest first: `issuer_verified`, `evidence_anchored`, `attested`, `self_asserted`. The order ranks what the verifier checked itself: an issuer's signature over the claim; the document the claim quotes; a named person's signed word; nothing. It does not rank how hard the evidence is to forge. A requester that values a third party's word over a document SHOULD say so with `evidence_types` (§6.14), and a profile MAY weight the levels (§13); neither changes the order.
- **Trust is the publisher's claim, and only ever lowered.** A bus or consumer MAY handle a claim at a lower trust level than its `trust` when evidence fails verification, and MUST NOT handle it at a higher one. A bus that lowers trust records the level it handles the claim at as `osa.trust` and writes a `verify` audit record (§8) with `trust_from` and `trust_to`. Downstream consumers MUST use the lower of `trust` and `osa.trust`.
- **Verification.** For `issuer_credential`, a verifier MUST check the signature and the issuer, and that the credential covers the assertion. For `attestation`, it MUST check the signature against the attester's registered key. For `document_anchor`, it MUST recompute the content hash of the document and confirm that the quote occurs in the region. A check that fails lowers trust to the highest level the claim's other evidence supports, or to `self_asserted`.
- **Documents the verifier cannot see.** Document anchors are verified where the document is. A verifier that cannot obtain the referenced document MUST NOT keep `evidence_anchored` on its own authority. It keeps it only when a `verify` record for the same `hash` is presented that was made by a party that held the document and is signed as in §14.3 by a key the verifier has registered for that party (the record's `verifier` names it). An unsigned record, or one signed by a key the verifier has not registered, MUST NOT be accepted; the verifier then lowers trust as above. The party holding the document is usually the holder's own device (§6.13, Privacy), so this check proves the device saw a document with that hash containing that quote, not that the document is genuine (below).
- **What anchors prove.** A hash check proves that the quote is in the document and that the document has not changed. It does not prove the document is genuine. Implementations MUST NOT describe `evidence_anchored` as proof that a document is authentic.
- **Approval.** A claim without `approved_by` MUST NOT be used in matching (§6.14) or assembly (§6.15).
- **Privacy.** Claims are about people. Implementations SHOULD keep a holder's claims on the holder's device and disclose only the claims a match uses.

### 6.14 Requirements (OPTIONAL, 0.6)

A requirement set says what a party requires: `content_type: "application/vnd.osa.requirements+json"`, with `data` shaped as `schemas/requirements.schema.json`. Each requirement is matched against claims (§6.13) by the decision engine (§5), with the claim as the message and the requirement as the subscription.

```json
{
  "requirements": [
    { "id": "R1", "level": "must", "match": { "intent": "has led engineering teams", "threshold": 0.72 },
      "min_trust": "evidence_anchored", "evidence_types": ["issuer_credential", "document_anchor"] },
    { "id": "R2", "level": "should", "match": { "intent": "logistics or supply chain experience", "threshold": 0.70 },
      "min_trust": "attested" }
  ],
  "requester_claims": ["clm-poster-verified", "clm-opening-funded"]
}
```

- **Fields.** Each requirement has an `id` (unique in the set), a `level` (`must` or `should`) and a `match` block that follows §4: `tags` (Tier 0: a claim matches when it carries every listed tag), `intent`, `threshold`, `accept_above` and `min_confidence`. It MAY set `min_trust` (the lowest trust level that satisfies it; default `self_asserted`), `evidence_types` (the evidence types accepted; default any) and `strict: true`, which keeps it at Tier 0 like `hints.strict` (§3).
- **Requester claims.** `requester_claims` MAY list ids of claims about the requester (for example that the poster is verified or the opening is funded). Verification runs in both directions. A consumer SHOULD show a requirement set without requester claims to the other party as unverified.
- **Satisfied.** A claim satisfies a requirement when it matches, is approved, its trust after verification is at least `min_trust`, and it has evidence of a type in `evidence_types`.
- **Outcomes.** One `match` decision (§8) per requirement, with outcome `accepted`, `rejected`, `not_evidenced` or `pending_confirmation`. A claim that matches but falls short on trust or evidence type is recorded with `below_min_trust: true` or `evidence_type_mismatch: true`.
- **Must requirements.** A `must` requirement MUST NOT be accepted on a Tier 2 verdict alone. A Tier 2 match is recorded as `pending_confirmation`; it becomes `accepted` only with a Tier 0 or Tier 1 decision, or with a person's confirmation, recorded as a `confirm` audit record (§8) naming who confirmed. A `must` requirement whose Tier 1 score falls in the ambiguity band when no Tier 2 reasoner is available is also `pending_confirmation`.
- **No gap filling.** When no claim satisfies a requirement, the outcome MUST be `not_evidenced`. An implementation MUST NOT generate a claim to fill the gap.
- **Weighting.** The core records trust and does not weight scores by it. Profiles (§13) MAY define a weighting.

### 6.15 Assembly (OPTIONAL, 0.6)

An assembly is an output (a document, a message, a report) built only from approved claims: `content_type: "application/vnd.osa.assembly+json"`, with `data` shaped as `schemas/assembly.schema.json`. Its `segments` say where each piece of text came from.

```json
{
  "assembly": "cover_letter",
  "requirement_set": "req-set-head-tech",
  "segments": [
    { "id": "seg-03", "text": "Led two engineering teams across fraud protection and digital-wallet provisioning at Acme Pay",
      "role": "claim", "claim_ids": ["clm-7f2a"], "requirement_ids": ["R1"], "method": "edited" },
    { "id": "seg-04", "text": "I would welcome the chance to talk.", "role": "connective", "method": "verbatim" }
  ],
  "fact_check": "passed"
}
```

- **Segments.** Each has `id`, `text`, `role` (`claim` or `connective`) and `method`: `verbatim` (an approved wording as is), `variant` (one of the claim's `variants`), `edited` (an approved wording with words kept, deleted or reordered, and terms inserted from the requirement) or `generated` (free generation). A `claim` segment MUST list at least one claim in `claim_ids` and MAY list `requirement_ids`. A `connective` segment cites no claim.
- **Facts.** A fact is any number, date, duration, organisation, product, person, place, credential or skill term.
- **Fact check.** Before an assembly is published, the implementation MUST check every segment with deterministic rules that use no model:
  - every fact in a `claim` segment occurs in the approved claims it cites, after normalisation (§13), or in the requirement text when the segment only repeats the requirement's word for a skill the claim already asserts;
  - a `connective` segment contains no fact.
- **Fail closed.** A segment that fails the check MUST be replaced by an approved wording of a claim it cites (its `assertion` or a variant), or dropped. `fact_check` records the result for the assembly: `passed` (every segment passed as written), `replaced` (at least one segment was replaced) or `dropped` (at least one was dropped).
- **Generation.** `generated` segments are allowed only under these rules. Implementations SHOULD prefer `verbatim`, `variant` and `edited`, whose words come only from the claim and the requirement.
- **Records.** Every assembly writes an `assemble` audit record (§8) listing the segments with their claim ids, requirement ids, methods and the result of the check.
- **What the check cannot see.** A deterministic check finds the facts its rules and the profile's vocabulary recognise. It does not find a fact stated in words it does not recognise, nor a true fact framed to mislead. As with label checks (§3), implementations MUST NOT describe the fact check as a guarantee that an output contains no invented facts. The protections are that only approved claims are cited, that generation is optional, and that every segment is recorded.

### 6.16 Process state (OPTIONAL, 0.6)

Exchanges such as an application or an approval move through states, and a party that stops answering leaves the other waiting. A profile (§13) MAY declare a process: its states, the allowed transitions, its terminal states, and for each non-terminal state a maximum time, a timeout and the terminal state to move to at the timeout (for example `expired`).

A state change is an envelope with `content_type: "application/vnd.osa.state+json"`, `data` shaped as `schemas/state.schema.json`, and topic `state.<process>`:

```json
{ "process": "ora.application", "instance": "app-311", "state": "interviewing", "previous": "screening",
  "terminal": false, "cause": "transition" }
```

- **Transitions.** `state` and `previous` MUST be states of the declared process, and the change an allowed transition. Each change writes a `state` audit record (§8).
- **Overdue.** An instance that stays in a non-terminal state past its maximum time MUST be reported as overdue to every party: a state envelope with the same `state`, `overdue: true` and `cause: "overdue"`. Where notification delivery (§9.4) is offered, it is used. Overdue is not a state.
- **Timeout.** An instance still in a non-terminal state at its timeout MUST be moved to the declared terminal state, with `cause: "timeout"`. So no instance stays open past its timeout.

## 7. Adapter interfaces

Language-neutral pseudo-signatures:

```
TransportAdapter
  publish(envelope) -> ack
  subscribe(pattern, handler) -> handle
  ack(id) / nack(id, reason)
  lag(subscriber) -> int

ModelAdapter
  embed(texts[]) -> vectors[]
  judge(prompt, schema) -> structured_output     # Tier 2
  transform(data, target_schema, instructions) -> data
  summarize(items[], style) -> text
  meta() -> { provider, model, version, cost_per_1k, dim?, hash? }   # dim and hash REQUIRED for embedders (0.6, §5)
  # every call also reports usage { input_tokens, output_tokens } (0.9, §16.2)

StoreAdapter                                     # audit + history
  append(audit_record)
  query(filter, since) -> records
  metrics(metric, subject, since, until, step) -> rollups   # OPTIONAL, 0.3 (§9.1 metrics_query)
  put_vector(ref, embedder, vector)                          # OPTIONAL, 0.6 (§3 embedding)
  get_vector(ref) -> { embedder, vector }                    # OPTIONAL, 0.6
  put_blob(ref, bytes) / get_blob(ref) -> bytes              # OPTIONAL, 0.9 (Appendix C, large envelopes)

KeyStore                                         # OPTIONAL, 0.7 (§14.4) and 0.8 (§15.1)
  register(subject, kid, public_jwk, method) -> ok
  keys(subject, at_time) -> [{ kid, public_jwk, not_before, not_after, revoked_at }]
  revoke(kid, at_time)

TenantDirectory                                  # OPTIONAL, 0.9 (§16)
  tenant(principal) -> tenant_id | none          # from how the caller authenticated
  shares(tenant_id) -> [{ topics, tenants }]
  budget(scope) -> { tokens_per_hour?, tokens_per_day?, on_exhausted }
```

The bus MUST select models through a **model policy** (by cost, latency or capability), never by hard-coding them.

## 8. Audit record

Schema: `schemas/audit.schema.json`. One record per decision:

```json
{
  "decision_id": "dc-91a",
  "envelope_id": "01JD3Z8K6Q9W2X",
  "subscriber": "fraud-agent",
  "action": "route",
  "outcome": "delivered",
  "tier": 1,
  "score": 0.83,
  "reason": "Login from new device followed by high-value transfer",
  "model": { "provider": "ollama", "model": "nomic-embed-text", "version": "1.5" },
  "prompt_hash": null,
  "input_hash": "sha256:…",
  "time": "2026-11-18T10:42:00.120Z"
}
```

**Input hash and coverage (0.9).**
- `input_hash` is `sha256:` followed by the lower-case hex SHA-256 of the JCS form (RFC 8785, §15.1) of the envelope as it was published, without `osa`. Two envelopes with the same `input_hash` carry the same payload, labels and signature.
- For routing, the bus writes a `route` record for every subscription it delivers to (`outcome: "delivered"`) and for every subscription that Tier 0 found unsure and that was then not delivered to (`outcome: "not_delivered"`, whatever the reason: a Tier 1 or Tier 2 miss, `strict`, a budget, a failed guard). A subscription that Tier 0 rejected gets no record, so the log does not grow with the number of subscriptions.
- An envelope that fails the envelope schema gets one `drop` record with `outcome: "dlq"`.
- `explain(decision_id)` (§9.1) returns the record with that `decision_id`.

**Relabel records (0.5).** When a label check raises an envelope's sensitivity (§3), the audit record has `action: "relabel"`, `tier: 0`, `outcome` set to the level the bus now handles it at, `sensitivity_from` (the publisher's label, or `none`), `sensitivity_to` and `label_checks` (the checks that fired). Its `reason` MUST NOT quote the text that matched.

**Claim, requirement and assembly records (0.6).** `envelope_id` names the envelope the decision is about.
- `match` (§6.14): one per requirement; `envelope_id` is the requirement set. It carries `requirement_id`, the `claim_ids` considered, `outcome` (`accepted`, `rejected`, `not_evidenced` or `pending_confirmation`), the tier and score, and the trust used (`trust_to`). It MAY carry `below_min_trust` and `evidence_type_mismatch`. A `not_evidenced` record has no accepted claim.
- `verify` (§6.13): `envelope_id` is the claim; `trust_from`, `trust_to` (never higher than `trust_from`) and `tier: 0`. `outcome` is `kept` or `lowered`. A record meant to be presented to another verifier carries `verifier` (the subject URI of the party that held the document) and `signature` (§14.3).
- `confirm` (§6.14): a person accepted a `pending_confirmation` match; `envelope_id` is the requirement set, with `requirement_id`, `claim_ids` and `confirmed_by` (a subject URI). `outcome` is `accepted` or `rejected`.
- `assemble` (§6.15): `envelope_id` is the assembly; `segments` (each segment's `id`, `claim_ids`, `requirement_ids`, `method` and check result) and `fact_check`. `outcome` is the `fact_check` value.
- `state` (§6.16): `envelope_id` is the state envelope; `outcome` is the new state.

**Edge records (0.7).** Every record MAY carry `placement`: `publisher_edge`, `broker` (the default) or `subscriber_edge` (§14.1).
- `edge_decision`: a decision made on a device. It carries `placement` (not `broker`), `device` (the device's subject URI), `input_hash`, `outcome`, `tier`, `score` where the tier gives one, `model_hash` for Tier 1 and Tier 2, and `signature` (§14.3).
- `edge_disagreement`: the bus re-decided an edge decision and got a different result. `envelope_id` as in the edge decision, `decision_id` of the bus's own decision, `device`, `placement` (where the edge decision ran), `edge_outcome`, `broker_outcome` and `sample` (true when the re-decision was a sample rather than required). `outcome` is `broker_outcome`.
- `edge_rights`: `device` and `outcome` `granted`, `suspended` or `restored`; `tier: 0`. A `granted` record carries `key_method` (§14.4). `envelope_id` names the envelope that triggered the change, or is `none`.
- `model_status`: `model_hash` and `outcome` `active`, `deprecated` or `revoked`; `tier: 0`; `envelope_id` is `none`.

**Signed and chained records (0.8).** An implementation that offers a signed audit log (§15.3) adds `chain`, `seq` and `prev_hash` to every record, and `signature` to signed records. An erased record is replaced by a tombstone that keeps its `record_hash`. Two more actions: `signature` (a signature check on an envelope, §15.2) and `checkpoint` (a signed record that covers every record before it, §15.3).

**Duplicate, transform, digest and repair records (0.9).** A `duplicate` record carries `payload_differs`: true when its `input_hash` differs from the original's. `transform`, `digest` and `repair` records are described in §6.2, §6.4 and §6.5; a `digest` record carries `covers`.

**Tenant fields (0.9).** On a bus with tenants (§16), every record about an envelope or a subscription carries `tenant`: the tenant charged for the decision, or the envelope's tenant when nothing was charged. A record of a decision that a budget changed carries `budget_fallback: true` and `budget_scope`. A record of a model call carries `tokens`, input and output together, as the model adapter reported them.

**Replay guarantee:** given the same envelope, manifest, model version and prompt hash, a conformant implementation MUST be able to re-run the decision and report whether it reproduces. From 0.6 this covers `match` and `assemble`: the same claims, requirements and embedder MUST give the same outcomes, and an assembly with `generated` segments MUST reproduce its fact-check result and final text, though not the model's draft.

## 9. Agent interface

### 9.1 MCP server (REQUIRED at L1+)
Tools: `publish`, `subscribe`, `unsubscribe`, `brief`, `ask`, `explain(decision_id)`, `dlq_list`, `dlq_resolve`.

Implementations SHOULD also expose `consume(subscriber, n)` for pull delivery (0.2).

**Read-only query tools (OPTIONAL, 0.3)**
Agents often need to look back, not only subscribe forward: what happened in the last hour, how a number moved. An implementation MAY offer:
- `history(topics, since, until, limit, subject)` returns stored envelopes whose topic matches any of the Tier 0 `topics` patterns (§5), newest first. `subject`, when given, matches the envelope's `subject` or a URI under it. Results MUST get the same clearance and redaction (§6.8) a delivery to the caller would get. Envelopes marked `secret` (§3) MUST NOT be returned. Alerts (§6.10) are read as `history(["alert.*"], ...)`, recommendations (§6.11) as `history(["recommendation.*"], ...)`.
- `metrics_query(metric, subject, since, until, step, aggregation)` returns metrics over time as rollup envelopes (§6.9): `data.window` is `step`, and each sample carries `aggregation` (default `avg`). An implementation MAY answer from stored rollups after retention has removed the raw samples, and MUST then report the coarser `window` it actually used.

- `audit_range(chain, from_seq, to_seq)` (0.8) returns the audit records of one chain (§15.3) between two sequence numbers, in order, with tombstones in place of erased records and the checkpoints that cover the range, so anyone can check the chain and its signatures.
- `budget_status(tenant)` (0.9) returns, for the caller's own tenant (§16), each budget scope that applies with its limit, what has been used in the current window and when the window resets. A caller MUST NOT see another tenant's budgets unless the operator allowed it.

These tools only read. Any conformance level, including L0, MAY offer them. An L0 implementation that exposes MCP MAY offer only these tools.

**Tool annotations (0.3)**
MCP clients use tool annotations to decide what an agent may call without asking a person. Every §9.1 tool an implementation exposes MUST carry these `readOnlyHint` and `destructiveHint` values, and SHOULD carry the `idempotentHint` values:

| Tools | `readOnlyHint` | `destructiveHint` | `idempotentHint` |
|---|---|---|---|
| `history`, `metrics_query`, `explain`, `dlq_list`, `audit_range`, `budget_status` | true | false | true |
| `brief`, `ask` | true | false | false (model output can vary) |
| `consume` | false | false | false (it removes items from the queue) |
| `publish` | false | false | true (idempotent by envelope `id`, §3) |
| `subscribe` | false | true (replaces a manifest with the same name) | true |
| `unsubscribe` | false | true | true |
| `dlq_resolve` | false | true | false |

`openWorldHint` SHOULD be `true` for tools that can call a model outside the machine (`brief`, `ask`, and any tool when the model policy may pick a remote provider) and `false` otherwise.

### 9.2 A2A (OPTIONAL)
The bus MAY register as an A2A agent whose skills mirror the MCP tools, so other agents can delegate to it directly.

### 9.3 Streaming delivery (OPTIONAL, 0.2)
The bus MAY push a subscriber's deliveries over a live connection instead of making it poll `consume`. Two bindings are defined: Server-Sent Events (one-way, any browser `EventSource`) and WebSocket (two-way). An implementation MAY offer either one or both. If it offers one, it MUST follow that binding as written here.

**Common rules (both bindings)**
- **Same items, same order.** A stream MUST deliver exactly what `consume` would return, in queue order: routed messages, digests (§6.4), and payloads already mediated to the subscriber's contract (§6.2) and clearance (§6.8). Streaming MUST NOT bypass any delivery stage.
- **One consumer per subscription.** A connected stream is that subscription's consumer. A subscription MUST accept at most one live stream at a time and MUST refuse another (HTTP `409`, or an `error` message on WebSocket). For fan-out to many viewers, give each viewer its own subscription. On WebSocket that can be an ephemeral subscription that ends with the socket.
- **Queued while disconnected.** Deliveries made while no stream is connected MUST stay queued, subject to `delivery.max_lag` and `overflow` (§6.4), and MUST be sent first when a stream connects.
- **Delivery guarantee.** Like `consume`, a stream delivers *at most once*. An item counts as delivered once it is handed to the transport. If a write fails, the implementation MUST put the unsent items back at the front of the queue, in order. Consumers that need stronger guarantees SHOULD deduplicate by envelope `id` (which is stable, §3).
- **Event-driven.** Implementations SHOULD wake a stream when a delivery for its subscription is queued, rather than poll the queue on a timer. A heartbeat at most every 30 s keeps idle connections and proxies alive. Due digest windows (§6.4) MUST still be flushed for a quiet stream, no later than the next heartbeat.
- **Security.** Deliveries carry data at the subscription's clearance, so a stream MUST be authenticated whenever the server is reachable beyond localhost. Browsers can't set headers on `EventSource` or `WebSocket`, so servers MAY accept a token as a query parameter. They SHOULD then keep it out of logs. Servers MUST refuse requests whose `Origin` is another site, because a cross-site page could otherwise read deliveries or publish through a bus running on the user's machine.
- **Proxies.** Reverse proxies and tunnels can hold back streamed bodies. SSE responses SHOULD use chunked transfer encoding and send `Cache-Control: no-cache` and `X-Accel-Buffering: no`. Clients SHOULD fall back to polling `consume` if no event or heartbeat arrives within twice the heartbeat interval. (Observed: a Cloudflare quick tunnel delivered the page and response headers but held back the event body; polling worked through the same tunnel.)

**SSE binding**
- `GET <base>/stream/<subscriber>` with `Accept: text/event-stream`. The response is `200`, `Content-Type: text/event-stream`. `404` means the subscription doesn't exist, `409` means it already has a live stream, `401`/`403` mean authentication failed or the origin was refused.
- Each delivery is one event: `id:` is the envelope `id`, `event:` is `message` or `digest` (a digest is an envelope with `osa.kind: "digest"`), and `data:` is the envelope as a single line of JSON. JSON escapes newlines, so one event never spans more than one `data:` line.
- Heartbeats are comment lines (`: ping`). The first bytes of a stream SHOULD include a `retry:` field.
- `Last-Event-ID` on reconnect is informational: items sent before a disconnect were consumed and are not re-sent. Unsent items were requeued under the at-most-once rule. With a replay window (below), it resumes the stream instead.

**WebSocket binding**
- `GET <base>/ws` with a standard upgrade (RFC 6455, version 13). Every frame is a text frame holding one JSON object. The server SHOULD accept the subprotocols `osa.v0.2` and `osa.v0.3` when the client offers them.
- On connect the server sends `{"type": "hello", "spec": "osa/0.3", "ops": [...]}`.
- Client ops. Each MAY carry a `ref`, which the reply echoes:
  - `{"op": "subscribe", "subscriber": "<name>"}` attaches to an existing subscription.
  - `{"op": "subscribe", "manifest": {...}}` or `{"op": "subscribe", "manifest_yaml": "..."}` creates or replaces a subscription (§4) and attaches it. With `"ephemeral": true` the subscription is removed when the socket closes.
  - `{"op": "unsubscribe", "subscriber": "<name>"}` detaches, and removes the subscription if it was ephemeral.
  - `{"op": "publish", "envelope": {...}}` publishes (§3).
  - `{"op": "call", "tool": "<name>", "arguments": {...}}` calls any §9.1 tool except `consume`, which a socket does implicitly.
- Server messages:
  - `{"type": "message" | "digest", "subscriber": "<name>", "envelope": {...}}` is a delivery.
  - `{"type": "ack", "op": ..., "ref": ..., "result": {...}}` is a successful op.
  - `{"type": "error", "op": ..., "ref": ..., "error": "..."}` is a failed op. A failed op MUST NOT close the socket.
- One socket MAY attach several subscriptions. Its deliveries are interleaved in the order they were queued.
- Ping and close frames follow RFC 6455. The server SHOULD send a ping as its heartbeat.
- Message shapes: `schemas/stream.schema.json`.

**Resume (OPTIONAL, 0.3)**
Phones sleep and change networks, so at-most-once streams lose items that were handed to a connection that then dropped. A subscription MAY set `delivery.replay_window` (§4). Within that window the bus keeps the items it delivered, in order, and a reconnecting consumer can ask for everything after the last item it processed:
- SSE: a reconnect whose `Last-Event-ID` names an item still in the window MUST receive every later item first, then the live stream.
- WebSocket: the `subscribe` op MAY carry `"resume_after": "<envelope id>"`, with the same effect. The `hello` message SHOULD list `"replay_window"` for each attached subscription.
- An id that has left the window, or was never delivered, MUST get an `error` (WebSocket) or a `410` (SSE), and the consumer starts from the live stream.
- With resume, a stream delivers at least once. Consumers MUST deduplicate by envelope `id`.

### 9.4 Notification delivery (OPTIONAL, 0.5)

The bus MAY deliver a subscription's items to people through `delivery.notify`. Notification is a delivery stage like a stream (§9.3): it receives exactly what the subscription would receive, after routing, mediation and redaction (§6.2, §6.8), and MUST NOT bypass any of them.

**When to notify**
- **Once per condition change.** For alerts (§6.10), the bus MUST notify at most once per `dedupe_key` per state, and MUST NOT notify again for repeated `firing` envelopes of an open condition unless its severity rises. A new notification for the same condition SHOULD reuse the same collapse key, so the device replaces it instead of adding another. For other envelopes, the condition is the envelope `id`.
- **Filters.** Items below `when.min_severity`, or in a state not listed in `when.states`, MUST NOT be notified. Envelopes that are not alerts or recommendations have no severity and pass the severity filter.
- **Cooldown and cap.** After notifying about a condition, the bus MUST NOT notify about it again within `when.cooldown`, except for a severity rise. Beyond `when.max_per_hour` for a subscription, the bus MUST send one summary notification ("12 more alerts") at most once per hour instead of individual ones; `critical` items are never held by the cap.
- **Quiet hours.** Within `when.quiet_hours`, the bus MUST hold notifications and send one summary when the quiet hours end. With `allow: critical` (the default), `critical` items are sent at once.
- **Escalation.** With `escalate`, if no `acknowledged` record arrives within `escalate.after`, the bus MUST publish an `expired` record and notify `escalate.to` once, with `escalation: 1`. Escalation does not repeat beyond the configured target.
- **Safety first.** Notification of a `critical` alert or of an envelope with `hints.strict: true` MUST NOT depend on a model or a budget: its text is built from the envelope's own fields (`summary`, `alert`, the top action), never generated or summarized by a model.

**What may leave the system**

A notification passes through a push service run by a third party, appears on a lock screen, and may be read by someone other than the recipient. So:
- **Minimal payload.** The payload (`schemas/notification.schema.json`, `$defs.payload`) carries a title, a body, the envelope id and, optionally, the top action's text. With `detail: headline` (the default) the body is at most one line; with `summary` it may be the alert's `summary`. The app fetches anything else through `history` (§9.1) under its own clearance.
- **Sensitivity.** Text from an envelope labelled `secret` MUST NOT appear in a notification; the bus sends a generic text ("New critical alert"). Text from an envelope labelled `content` MUST NOT appear either, unless `content.allow_content` is true and the channel is end-to-end encrypted to the device (Web Push qualifies; APNs, FCM and email do not).
- **Never a command.** A notification MUST NOT carry a recommendation's `command`, and a device MUST NOT run anything from a notification. Answer buttons only report `done` or `dismissed`.
- **Clearance.** The bus MUST apply the subscription's `clearance` (§6.8) to every field it copies into a notification.

**Recipients, devices and failures**
- **Contacts.** The implementation resolves `contact://` URIs to channels and devices. Push subscriptions, device tokens and addresses are secrets: they MUST be stored like credentials, MUST NOT appear in envelopes, audit `reason` text (§8), digests, briefings or history, and MUST be removable by the person they belong to.
- **Records.** For every attempt the bus SHOULD publish a notification record (§6.12). Dedupe, cooldown and escalation SHOULD be decided from those records, so they survive a restart.
- **Failures.** A channel answer that means "gone" (Web Push `404` or `410`, APNs `410`, FCM `UNREGISTERED`) MUST remove that device. Other failures MAY be retried with exponential backoff, at most three times, each attempt recorded.
- **Acknowledgement.** Opening a notification or tapping an answer SHOULD be reported back to the bus (for example through the app's own authenticated call), which publishes an `acknowledged` record.

**Web Push binding**

An implementation that offers `webpush` MUST follow this binding.
- **Protocol.** RFC 8030 (Web Push), with the payload encrypted per RFC 8291 (`aes128gcm`) and the server identified per RFC 8292 (VAPID). The bus MUST send only to push service hosts it recognises, never to an arbitrary URL supplied in a subscription.
- **Headers.** `TTL`: 3600 for `info` and `warning`, 86400 for `critical`. `Urgency` (RFC 8030 §5.3): `info` → `low`, `warning` → `normal`, `critical` → `high`. `Topic`: the collapse key, at most 32 characters from the URL-safe base64 alphabet, derived from the condition (for example a hash of the `dedupe_key`), never containing it in clear text.
- **Payload.** One JSON object shaped as `$defs.payload`, at most 3000 bytes before encryption.

```json
{
  "title": "Disk filling fast",
  "body": "Free space fell 17 GB in 9 min on host-9",
  "severity": "warning",
  "state": "firing",
  "envelope": "alert-7f2a",
  "collapse_key": "k3f9a1",
  "advice": { "recommendation": "rec-alert-7f2a", "action": "Clean the gradle cache", "taken": 0 },
  "answers": ["done", "dismissed"],
  "url": "https://ops.example.com/a/alert-7f2a"
}
```

**Other channels (informative)**

| | APNs | FCM | Email |
|---|---|---|---|
| Collapse key | `apns-collapse-id` | `collapse_key` / `tag` | `Message-ID` threading on the condition |
| Urgency | `apns-priority` 5 or 10; `interruption-level` `time-sensitive` for critical | `priority` normal or high | none |
| Expiry | `apns-expiration` | `ttl` | none |
| End-to-end encrypted | no | no | no |
| Answers | notification category actions | notification actions | links to the app, never a one-click action |

## 10. Conformance

| Level | MUST implement |
|---|---|
| **L0 Classic** | §3, Tier 0, §6.8, §8 |
| **L1 Semantic** | L0 + Tier 1, §6.1, §6.3, §9.1 |
| **L2 Agentic** | L1 + Tier 2, §6.2, §6.4–6.7 |

Metrics (§6.9), alerts (§6.10), recommendations (§6.11), notification records and delivery (§6.12, §9.4), claims, requirements, assembly and process state (§6.13–§6.16), edge placement (§14), signed envelopes and the signed audit log (§15), tenants and budgets (§16), stream resume (§9.3) and the read-only query tools (§9.1) are OPTIONAL at every level. An implementation that offers one MUST follow it as written. Tool annotations (§9.1) apply to every MCP tool an implementation exposes, at any level.

**Edge library (`runtime: edge`, 0.6).** An implementation MAY conform at L1 as a library on one device, without a bus. It runs Tier 0 and Tier 1 locally under `model_policy.tier: max_tier_1`, makes no network calls while matching or assembling, passes the fixtures offline, and need not implement the §9.1 MCP server. `IMPLEMENTATIONS.md` lists it as `L1 (runtime: edge)`.

The conformance fixtures (`conformance/fixtures/`) publish fixed envelopes, manifests and expected decisions. Implementations measure routing precision and recall against them per model and provider, and publish their results; `IMPLEMENTATIONS.md` lists them.

**Conformance runner (0.9).** `osa-conformance` (`conformance/PROTOCOL.md`) runs an implementation against the fixtures through a small adapter and reports which features pass at the level it claims. From 0.9 the fixtures cover every L0 rule with a deterministic outcome (idempotent publish, Tier 0 patterns, clearance and audit records) and the deterministic parts of L2 (schema mediation, digests and DLQ repair), with scripted model answers in place of a model.

**Transport bindings (0.9).** An implementation that lists a binding from Appendix C in `IMPLEMENTATIONS.md` follows it as written, so two implementations that list the same binding can share a broker.

## 11. Security considerations

- **Prompt injection:** payload content MUST be passed to models as data, never as instructions, and Tier 2 prompts MUST include an instruction boundary. Instruction-like payloads MUST NOT be auto-accepted at Tier 1 (§5, Tier 1 guard).
- **Exfiltration:** model adapters run under the most restrictive clearance (§6.8).
- **Cost abuse:** budgets are enforced per subscriber and per publisher, and on a shared bus per tenant (§16.2).
- **Repairs** are proposals until they are validated. Only one automatic retry is allowed (§6.5).
- **Sensitive payloads:** publishers SHOULD mark prompts, documents and tool input and output as `content`, and credentials as `secret` (§3), so they stay out of model paths and summaries by default.
- **Wrong labels:** a label is the publisher's claim. Labels are only ever raised after publishing, deterministic label checks catch credentials and misplaced free text before any model sees them, and raised labels are counted per source (§3). Sensitive meaning in ordinary prose is not detectable this way; it relies on `content` being strict by default. Signed envelopes (§15.2) tie each label to a verified publisher.
- **Notifications:** notifications leave the system through third-party push services and appear on lock screens. They carry the least text possible, never secrets or commands, and never content unless end-to-end encrypted and allowed by the subscriber (§9.4). Device tokens and push subscriptions are credentials.
- **Fabricated claims:** a claim without `approved_by` is never used, and trust is only ever lowered after verification (§6.13), so an unapproved or unbacked claim cannot pass as a strong one.
- **Evidence spoofing:** document hashes are recomputed and credentials and attestations signature-checked before trust is kept (§6.13). A forged document with a matching quote still passes a hash check; `evidence_anchored` does not mean authentic.
- **Crafted vectors:** a vector the bus did not compute is never enough to auto-accept at Tier 1 (§5).
- **Invented facts:** the deterministic fact check (§6.15) stops a model adding the facts it recognises to an output. It is a floor, not a guarantee.
- **Claim privacy:** claims are `content`, strict by default, and SHOULD stay on the holder's device; only the claims a match uses are disclosed (§6.13).
- **Requester honesty:** requirement sets without requester claims are shown as unverified (§6.14).
- **Lying devices:** edge decisions are signed with keys that cannot leave the device, may only make handling stricter, and are re-decided always for `content` and `secret` and by sample otherwise; a device that disagrees too often loses edge rights (§14). Over-protection costs availability, so `strict` envelopes and `critical` alerts cannot be withheld at the edge.
- **Model tampering and drift:** edge models are identified by content hash, loaded with Subresource Integrity from a signed manifest, listed only after reproducing golden outputs within tolerance, and revocable (§14.6).
- **Stolen keys and stale devices:** keys are non-exportable; decisions naming a revoked model are rejected on reconnect (§14.6).
- **Forged publishers:** without signatures, `source` is whatever the publisher wrote. Signed envelopes (§15.2) tie an envelope to a registered key; subscriptions that need that use `match.signed`. A failed signature is a sign of tampering, so the envelope is not delivered and never repaired.
- **Tampered logs:** a chained, signed audit log (§15.3) shows any record changed, removed, inserted or reordered after signing. It cannot show records that were never written; `seq` makes gaps visible.
- **Stolen signing keys:** keys are revoked with a time (§15.1); after that, envelopes signed with them are no longer `verified` and do not reach `match.signed` subscriptions. Audit records already in the chain keep the result they had.
- **Erasure:** audit records hold hashes, not payloads (§8), and a record that must be erased is replaced by a tombstone with its hash (§15.3), so erasure does not break the chain.
- **Unverifiable local decisions:** decisions over data that never leaves a device are signed and replayable, but the bus cannot check them; they are reported separately (§14.5, §14.9).
- **Tenant isolation:** a tenant comes from how a caller authenticated, never from an envelope or manifest. Envelopes reach another tenant's subscriptions only through an explicit share, checked at Tier 0 before any model sees the pair, and caches and prompts never mix tenants (§16.1).
- **Noisy neighbours:** a tenant's spending counts only against its own budgets and the bus's, and operators keep tenant budgets within the bus budget, so no tenant can exhaust it for the others (§16.2).
- **Advice:** recommendations (§6.11) are proposals. Consumers never run an action or command without a person's confirmation, and agents that read recommendations treat them as data, not instructions.

## 12. Versioning

`spec` in the envelope follows `osa/<major>.<minor>`. A minor version only adds features. A major version may break compatibility and requires a migration note.

**Feature freeze (0.9 to 1.0).** 0.9 is the candidate for 1.0. Until 1.0 the spec takes no new features: only clarifications and fixes for problems that implementations or reviewers report, each with a fixture where the rule has a deterministic outcome. 1.0 is 0.9 with those fixes, released once the criteria in `ROADMAP.md` are met. A 1.0 implementation MUST accept `osa/0.1` to `osa/1.0` envelopes.

**Stability from 1.0.** Within 1.x:
- Every envelope, manifest, audit record and other document valid under 1.0 stays valid, with the same meaning.
- A field, value, tool or section is never removed or given a new meaning. It may be marked deprecated, and stays until the next major version.
- A fixture's expected outcome changes only when it contradicts the spec text, and that change is listed under the version that makes it.
- New features are OPTIONAL when they arrive. A later minor version may make one required at a level only with a migration note and at least 6 months' notice.
- Conformance levels L0, L1 and L2 keep their meaning: an implementation that passes a level under 1.0 still passes it under 1.x, unless it relied on behaviour the spec text contradicts.

### Changes in 0.9
All additive. Where earlier versions left a rule open, 0.9 fixes it (marked *clarified*); implementations that read the rule another way need to change. Implementations MUST accept `osa/0.1` to `osa/0.9` envelopes.
- §5, *clarified*: Tier 0 patterns are defined. `*` matches any run of characters, dots included, `?` one character, and nothing else is special.
- §3, *clarified*: idempotent publish is keyed by `source` and `id`; invalid envelopes are not remembered; `duplicate` records carry `payload_differs`.
- §6.8, *clarified*: `labels.pii` paths (dots, arrays) and one format-preserving mask. §4: `clearance` defaults to `pii:none`.
- §8, *clarified*: `input_hash` is defined, and so is which routing decisions get a `route` record.
- §6.2, §6.4, §6.5: deterministic rules for schema mediation (no model call when the data already fits; strict envelopes never transformed by a model), digests (windows; strict and secret envelopes delivered on their own; the digest envelope) and DLQ repair (entries and statuses, what is not repairable, one automatic attempt, repaired deliveries); `transform`, `digest` and `repair` records.
- §16: tenants and budgets. Tenants from authentication, isolation with explicit shares, no mixing in prompts or caches; budget scopes (subscription, tenant, bus) in fixed UTC windows, a reservation before each model call, which policy applies when a budget runs out; `osa.tenant`, `tenant://` subjects, budget metrics and the read-only `budget_status` tool (§9.1). New schema `schemas/tenants.schema.json`.
- §7: TenantDirectory; usage reported on model calls; `put_blob` and `get_blob`. §8: `payload_differs`, `covers`, `tenant`, `budget_scope`, `tokens`.
- §10: the conformance runner, with fixtures for every deterministic L0 rule and the deterministic parts of L2; transport bindings are listed per implementation. §11: tenant isolation, noisy neighbours.
- Appendix C (informative): transport bindings for Apache Kafka, NATS JetStream, Redis Streams and Amazon SQS, with destinations, keys, headers, one deduplication key, acknowledgement, lag, broker dead-letter queues and a claim check for large envelopes.

### Changes in 0.8
All additive. Implementations MUST accept `osa/0.1` to `osa/0.8` envelopes.
- §15: signatures. One format for every signature (JWS with a detached JCS payload; §15.1) and a key store per subject with rotation and revocation. Signed envelopes (§15.2) with `osa.signature` (`verified`, `unknown_key`, `failed`) and `signature` audit records; failed signatures go to the DLQ; transforms drop the publisher's signature. A signed audit log (§15.3): a hash chain per `chain` with `seq` and `prev_hash`, signed per record or by `checkpoint` records, and tombstones for erasure.
- §3: `signature` on the envelope. §4: `match.signed`. §7: KeyStore. §8: `chain`, `seq`, `prev_hash`, `record_hash`, `tombstone`; actions `signature` and `checkpoint`. §9.1: read-only `audit_range`. §10, §11 additions.
- §14.3 now refers to §15.1 for the signature format; the format is unchanged.

### Changes in 0.7
All additive. Implementations MUST accept `osa/0.1` to `osa/0.7` envelopes.
- Open items from the 0.6/0.7 proposal, resolved: fact normalisation is the core rules plus a closed equivalence list (§13); the trust order is kept and explained (§6.13); presented `verify` records must be signed by a registered key (§6.13); the sampling rate must be above zero and cover every device (§14.5); registration methods are recorded as `key_method` (§14.4); each bus signs its own manifest and edge rights are per bus (§14.6); `tolerance` is per model and widens the edge ambiguity band (§14.6).
- §14: edge placement. `placement` on every decision; stricter-only rules at the edge, and `strict` envelopes and `critical` alerts never withheld there; signed decisions (JWS with a detached JCS payload); device keys and edge rights; broker re-decision of every `content` and `secret` release and of a sample of the rest; a signed model manifest with golden outputs, staged rollout and revocation (`schemas/manifest.schema.json`); a replay reference path; capability levels; reporting.
- §5: a vector with a valid signed edge decision counts as computed by the bus, below `content`.
- §8: `edge_decision`, `edge_disagreement`, `edge_rights` and `model_status` records; `placement`, `device`, `model_hash`, `signature`, `sample`, `edge_outcome` and `broker_outcome`.
- §10: edge placement is OPTIONAL at every level. §11: lying devices, model tampering and drift, stolen keys and stale devices, unverifiable local decisions.

### Changes in 0.6
All additive. Implementations MUST accept `osa/0.1` to `osa/0.6` envelopes.
- §3: `profile`; `person://` and `org://` subject forms; `embedding` by reference; content types for claims, requirement sets, assemblies and process state, which are `content` by default.
- §5: embedder provenance; no comparison across embedders; vectors the bus did not compute never auto-accept.
- §6.13: claims and evidence, with trust levels that are only ever lowered (`schemas/claim.schema.json`). §6.14: requirements with `must` and `should`, minimum trust and evidence types; `must` never accepted on a Tier 2 verdict alone; `not_evidenced` (`schemas/requirements.schema.json`). §6.15: assembly from approved claims with a deterministic fact check that fails closed (`schemas/assembly.schema.json`). §6.16: process state with overdue reports and timeouts (`schemas/state.schema.json`).
- §7: embedder `dim` and `hash`; `put_vector` and `get_vector`.
- §8: `match`, `verify`, `confirm`, `assemble` and `state` records; replay covers matches and assemblies.
- §10: the `runtime: edge` library target at L1. §11: fabricated claims, evidence spoofing, crafted vectors, invented facts, claim privacy, requester honesty.
- §13: profiles.

### Changes in 0.5
All additive. Implementations MUST accept `osa/0.1` to `osa/0.5` envelopes.
- §4: `delivery.notify` (channels, rules, content, escalation).
- §6.12: notification records (`schemas/notification.schema.json`).
- §9.4: notification delivery, with a Web Push binding and an informative mapping for APNs, FCM and email.
- §3: labels are the publisher's claims; sensitivity is only ever raised after publishing; deterministic label checks (secret material, free text in fixed-shape envelopes, operator floors) with `osa.sensitivity`, `osa.label_checks` and the `osa.label.raised` metric; the limits of those checks.
- §6.11: reversibility is a claim; `undo` expected for reversible actions; destructive-command check; `undone` state with `undo_result`.
- §8: `relabel` audit records. §11: wrong labels.

### Changes in 0.4
All additive. Implementations MUST accept `osa/0.1` to `osa/0.4` envelopes.
- §6.11: recommendations linked to the envelope they answer, with ranked actions, evidence, provenance and a lifecycle (`schemas/recommendation.schema.json`).

### Changes in 0.3
All additive. Implementations MUST accept `osa/0.1`, `osa/0.2` and `osa/0.3` envelopes.
- §3: `subject` and URI forms for devices, services, agents, sessions and processes; `correlation` (session, parent, W3C `traceparent`); `labels.sensitivity` (`metadata`, `content`, `secret`), with content strict by default.
- §6.9: metrics envelopes with batched samples, UCUM units, gauge, counter and delta kinds, and rollups (`schemas/metrics.schema.json`).
- §6.10: alerts with severity, state and a dedupe key (`schemas/alert.schema.json`).
- §9.3: stream resume with `delivery.replay_window`, `Last-Event-ID` and `resume_after`.
- §9.1: read-only `history` and `metrics_query` tools, open to any level including L0; required MCP tool annotations (`readOnlyHint`, `destructiveHint`) for every §9.1 tool.
- Appendix B (informative): mapping OpenTelemetry logs, metrics and spans to envelopes.

### Changes in 0.2
All additive. The envelope format is unchanged, so implementations MUST accept both `osa/0.1` and `osa/0.2` envelopes.
- §3: idempotent publish by envelope `id`, with a `duplicate` audit record.
- §4, §5: `match.accept_above` (a separate Tier 1 accept edge), `match.min_confidence` (a confidence floor for Tier 2 matches), the calibration guidance, and `model_policy.on_budget_exhausted`.
- §5: Tier 0 guidance on source-side topics.
- §9.1: `consume`. §9.3: streaming delivery with SSE and WebSocket bindings (`schemas/stream.schema.json`).
- Appendix A (informative): where the bus sits next to request/response APIs, and how to bring data from wired devices through a phone.
Each change came from running an implementation against a real Kafka broker and a live public event stream.

## 13. Profiles

A profile extends the core for one domain (hiring, documents, procurement) without forking it.
- **Contents.** A profile is a published document with its name, its version, the core version it targets, its vocabulary (for example skill tags), JSON Schemas that further constrain the `data` of the core content types, the capabilities it requires, any process it declares (§6.16), its fact normalisation rules (§6.15), and its own conformance fixtures.
- **Limits.** A profile MUST NOT redefine core fields, content types, trust levels, direction rules (labels only raised, trust only lowered) or audit semantics. It MAY add vocabulary, constraints and a trust weighting (§6.14).
- **Versions.** Profiles version independently as `<name>/<major>.<minor>` and are named in the envelope's `profile` (§3).
- **Normalisation.** The fact check (§6.15) compares facts after normalisation, and normalisation MUST stay deterministic and reviewable. It is exactly:
  - *core rules*, for every profile: Unicode NFKC, case folding, collapsing white space, and ignoring punctuation at the ends of a fact; number words up to twenty and the numerals they name (`five` and `5`); and dates written as ISO 8601 or as month names (`2022-08` and `August 2022`);
  - the profile's *equivalence list*: a closed list of classes of terms that name the same fact (for example `Kubernetes` and `k8s`).

  Implementations MUST NOT normalise by stemming, edit distance, embeddings, a model or any other open-ended rule. An equivalence class MUST NOT join terms that state different facts: `5 years` and `five years` are one fact, `5 years` and `5+ years` are two, as are `Java` and `JavaScript`, and a degree and its subject.

## 14. Edge placement (OPTIONAL, 0.7)

Most decisions the bus makes are cheap: topic matches, label checks, redaction, dedupe, a small embedding. They can run on the device that holds the data, before anything is sent or after it arrives, which cuts traffic, bus load and large-model calls. This section says how a decision may run on a device without the bus having to trust that device. No single device is trusted; the system is.

### 14.1 Placement

Every decision has a `placement`:

| `placement` | Where it ran |
|---|---|
| `publisher_edge` | On the sender's device, before sending |
| `broker` | On the bus, as before 0.7 |
| `subscriber_edge` | On the receiver's device, after delivery |

- Any tier MAY run at any placement, subject to §14.2, §14.5 and §14.8. Suited to the publisher edge: Tier 0 and Tier 1 classification, label checks (§3), redaction (§6.8), dedupe (§6.3) and summaries (§6.4). Suited to the subscriber edge: final filtering, and matching and assembly (§6.13–§6.15).
- Whatever an edge decided, the bus MUST still apply clearance and redaction (§6.8), label checks (§3) and `hints.strict` to every delivery it makes. An edge decision can narrow what the bus does, never widen it.

### 14.2 Direction rules at the edge

An edge decision may only make handling stricter. It MAY raise sensitivity, lower trust (§6.13), redact more, and withhold or drop an envelope. It MUST NOT lower sensitivity, raise trust, redact less, or release an envelope that the bus's policy would withhold. A decision that would loosen anything MUST be deferred to the bus, which decides it as before 0.7. A lying device can then over-protect, but not leak.

Stricter is not always safer: withholding protects confidentiality and costs availability. So:
- A device MUST NOT drop or withhold an envelope that carries `hints.strict: true` or is a `critical` alert (§6.10). It sends them as published, as safety alarms are in Appendix A.2.
- A device MUST NOT run Tier 1 or Tier 2 on an envelope that §3 handles as `strict`, at any placement.
- A publisher-edge drop SHOULD still send an `edge_decision` record (with `input_hash`, without the payload), so drops are counted and can be sampled.

### 14.3 Signed decisions

- A device MUST sign every `edge_decision` record with a key it cannot export: for example a WebCrypto key created with `extractable: false`, or a key held by the platform's secure hardware.
- **Format.** `signature` is a JWS in the format of §15.1 (compact serialization, detached JCS payload, `EdDSA` or `ES256`, `kid`). The payload is the record without its `signature` field.
- The bus MUST reject an edge decision that is unsigned, whose signature does not verify, whose `kid` is not registered for its `device`, or that names a `model_hash` not `active` in the manifest (§14.6). Tier 1 and Tier 2 edge decisions MUST name their model. A rejected decision is decided again by the bus.

### 14.4 Device keys and edge rights

- A device registers its public key with the bus under its subject URI (`device://…`, §3) and receives a `kid`. The key MUST be one the device cannot export. How the device proves its identity at registration is a deployment choice; the bus MUST record the method in the `edge_rights` record that grants rights, as `key_method`:

  | `key_method` | Registration |
  |---|---|
  | `webcrypto` | A WebCrypto key made with `extractable: false`, registered in a session where the person signed in |
  | `passkey` | A WebAuthn credential; the bus keeps any attestation it received |
  | `platform_attestation` | A key whose hardware binding the platform attests (for example Android Key Attestation or Apple App Attest) |
  | `operator` | A key the operator provisioned on a managed device |
  | `other` | Any other method; the bus SHOULD describe it in `reason` |

  Which methods a bus accepts, and for which capabilities, is bus policy. The methods differ in what they prove: only `platform_attestation` and `operator` show the key is held in hardware the device cannot read.
- Edge rights are per device. The bus grants them after registration and a capability check (§14.8), suspends them when the device disagrees too often (§14.5), and restores them after a fresh check. Each change writes an `edge_rights` record (§8). A device without edge rights sends envelopes for the bus to decide, as before 0.7.

### 14.5 Bus verification

- **Always.** The bus MUST re-decide every edge decision that releases or routes an envelope labelled `content` or `secret`, or raised to either by a label check (§3).
- **By sample.** The bus MUST re-decide a random sample of the other edge decisions it receives. The rate is bus policy: it MUST be above zero, SHOULD be at least 1%, and MUST be recorded in the audit log whenever it changes and reported (§14.9). The sample MUST include at least one decision from every device that made edge decisions in the period, so no device goes unchecked. A fixed floor is not set, because a rate that suits a small bus can be wasteful at large volumes, while a rate of zero turns verification off.
- **Disagreements.** When a re-decision differs from the edge decision, the bus acts on its own result and writes an `edge_disagreement` record (§8). A device's disagreement rate is the share of its re-decided decisions that differed. When the rate is over a policy threshold, measured over at least a policy minimum number of re-decided decisions, the bus MUST suspend the device's edge rights.
- **What the bus never sees.** Decisions over data that never reaches the bus (for example matching a claim library that stays on its holder's device, §6.13) cannot be re-decided by it. They are still signed and replayable (§14.7) by anyone the holder discloses them to, and they MUST be counted separately in reports (§14.9).

### 14.6 Model manifest

The bus publishes a signed manifest of the models allowed at the edge, shaped as `schemas/manifest.schema.json`. Each entry has:

| Field | Meaning |
|---|---|
| `model_hash` | Content hash of the model file: the model's identity |
| `name`, `version` | Readable identity |
| `task` | The tier or capability it serves (for example `tier1.embedding`) |
| `format` | For example `onnx` or `gguf` |
| `size_bytes` | Download size |
| `url` | Where to download it. Devices MUST check the file against `model_hash` before use (Subresource Integrity in browsers) |
| `runtimes` | The runtimes and paths it is listed for (for example `wasm-cpu`, `webgpu`) |
| `golden_ref` | The golden inputs and outputs it must reproduce |
| `tolerance` | The largest numeric difference from the golden outputs allowed |
| `rollout` | The share of devices allowed to use it, from 0 to 1 |
| `status` | `active`, `deprecated` or `revoked` |

- **Listing.** A model is listed `active` only after it reproduces its golden outputs within `tolerance` on every runtime in `runtimes`.
- **Tolerance.** `tolerance` is set per model, because numeric drift depends on the model and its format. It is the largest absolute difference allowed between any output element and its golden value. A Tier 1 edge decision made with the model MUST use an ambiguity band at least `tolerance` wider on each side (δ + `tolerance`, §5), so a score that drift could move across the threshold escalates instead of being decided at the edge.
- **Signature.** The manifest's `signature` is a JWS as in §14.3, over the manifest without its `signature` field, by a key the bus publishes. `issuer` names the bus.
- **Several buses.** Each bus signs the manifest it serves with its own key, and a device uses only the manifest of the bus it registered with. A bus MAY list models another bus lists (a `model_hash` names the same file everywhere), but it MUST verify their golden outputs itself before listing them `active`. Edge rights are per bus: a bus that receives an edge decision from a device registered elsewhere handles it as from an unregistered key (§14.3) and decides the envelope itself.
- **Staged rollout.** A device is in a model's rollout when the first 8 bytes of SHA-256(`<device subject URI>` + `"
"` + `<model_hash>`), read as an unsigned big-endian integer and divided by 2^64, are below `rollout`. The same devices stay in as the share grows. The bus SHOULD watch disagreement rates (§14.5) at each stage before widening.
- **Revocation.** `status: revoked` is the kill switch. A device MUST stop using a revoked model at its next manifest fetch and move down a capability level (§14.8). The bus MUST reject decisions that name a revoked model, including decisions made offline and sent on reconnect, and decide those envelopes itself. Each status change writes a `model_status` record (§8).

### 14.7 Replay reference path

- The reference path for replaying an edge decision is CPU inference with a pinned runtime version, on one thread, with no relaxed or fused floating-point operations (for example WebAssembly without relaxed SIMD). Golden outputs are made on it. Other paths, such as a GPU, MAY be used for speed.
- An edge decision record (§8) carries what replay needs: `input_hash`, `model_hash`, `tier`, `outcome`, `score` and `placement`, under its signature.
- Replay reruns the decision on the reference path and reports whether the outcome reproduces. A live result on another path that differs from the reference is reported as such, not hidden. The ambiguity band (§5), widened by the model's `tolerance` (§14.6), keeps these cases rare.

### 14.8 Capability levels

When it loads, a device runs a capability check and takes one level:

| Level | What runs on the device |
|---|---|
| `edge_full` | Tier 0, Tier 1 and the capabilities the bus assigns it |
| `edge_tier0` | Tier 0 and label checks only |
| `broker_only` | Nothing: the bus decides, as before 0.7 |

A device MAY move down a level at any time (low battery, a revoked model, lost edge rights). Moving up needs a fresh capability check, and edge rights for any level above `broker_only`.

### 14.9 Reporting

An implementation that offers edge placement SHOULD publish, per period:
1. the share of decisions made at the edge;
2. the bytes not sent because of edge decisions;
3. the bus compute saved compared with deciding everything on the bus;
4. the Tier 2 calls avoided;
5. the edge–bus disagreement rate, per model version;
6. the share of edge decisions the bus could not re-decide (§14.5).

It MAY publish them as metrics (§6.9) named `osa.edge.*`.

## 15. Signatures (OPTIONAL, 0.8)

Labels, claims and audit records are only as trustworthy as the party that wrote them, and before 0.8 nothing tied an envelope to its `source` or showed whether an audit log had been edited. This section adds publisher signatures and a tamper-evident audit log, with one signature format for everything OSA signs.

### 15.1 Format and keys

- **Format.** Every OSA signature is a JWS (RFC 7515) in compact serialization with a detached payload (`<header>..<signature>`, RFC 7515 Appendix F). The protected header carries `alg` (`EdDSA` with Ed25519, or `ES256`) and `kid`, and nothing that changes what is signed. The payload is the signed object, without the fields its section excludes, canonicalised with the JSON Canonicalization Scheme (RFC 8785).
- **Keys.** Keys are registered per subject URI (`svc://…`, `agent://…`, `device://…`, §3) in a key store (§7). A key has a `kid` unique within the bus, a public key as a JWK, the registration method (§14.4), and a validity period: `not_before`, and `not_after` or `revoked_at` once set. Private keys SHOULD be ones their holder cannot export.
- **Validity.** A signature verifies only when its `kid` is registered for the subject the object names (`source` for envelopes, the bus for audit records) and the key was valid at the time of checking. A key past its `not_after` or `revoked_at` verifies nothing: an envelope checked after that gets `unknown_key` (§15.2) and is handled as unsigned. `failed` is kept for a signature that does not match what it signs.
- **Rotation.** A subject MAY hold several valid keys at once, so it can add a new key, move to it, and then retire the old one.
- **Bus keys.** A bus publishes the public keys it signs manifests (§14.6) and audit records (§15.3) with, at a stable URL, with their validity periods.

### 15.2 Signed envelopes

- **What is signed.** The envelope without `signature` and without `osa`. The bus writes only under `osa` (§3), so its derived fields never break a publisher's signature. Everything the publisher wrote is covered, including `labels`, `hints`, `id` and `time`.
- **Checking.** A bus that offers signed envelopes MUST check the signature of every signed envelope before routing it, and record the result as `osa.signature`:
  - `verified`: the signature verifies against a key valid for `source`;
  - `unknown_key`: the `kid` is not registered for `source`, or the key is not valid now. The envelope is handled as unsigned;
  - `failed`: the key is valid for `source`, but the signature does not verify. The envelope was changed after signing, or was signed wrongly.

  An unsigned envelope has no `osa.signature`.
- **Failed signatures.** An envelope whose signature failed MUST NOT be routed or delivered. It goes to the DLQ (§6.5) classified `policy`, and MUST NOT be repaired, because any repair would change what was signed. The bus writes a `signature` audit record with `outcome: failed`. It SHOULD also write one for `unknown_key`, and MAY for `verified`.
- **Required signatures.** An operator MAY require signatures for a topic or `source` pattern. There, an envelope whose `osa.signature` is not `verified` MUST NOT be routed, and goes to the DLQ as above. A subscription MAY require them for itself with `match.signed: true` (§4).
- **Changed on the way.** Schema mediation (§6.2), redaction (§6.8), digests (§6.4) and repairs (§6.5) change what a subscriber receives. A bus MUST remove `signature` from any delivery it changed, and MAY keep `osa.signature`, which then reports the check made on arrival. A delivery the bus did not change keeps `signature`, so the subscriber can check it again.
- **Duplicates.** `id` and `time` are signed, so a replayed signed envelope is the same envelope: idempotent publish (§3) drops it.

### 15.3 Signed audit log

An implementation that offers a signed audit log MUST write it as one or more hash chains.

- **Chain fields.** Every record carries `chain` (the chain id, for example one per bus instance or partition), `seq` (1 for the first record in the chain, then increasing by one with no gaps) and `prev_hash` (the record hash of the record before; absent on `seq: 1`).
- **Record hash.** The hash of a record is `sha256:` followed by the lower-case hex SHA-256 of its JCS form, `signature` included. A tombstone's record hash is its `record_hash`.
- **Signing.** The bus signs either every record, or `checkpoint` records. A checkpoint is a record with `action: checkpoint`, `envelope_id: "none"`, `tier: 0` and `outcome: "signed"`. Its signature covers its `prev_hash`, and so every record before it. With checkpoints, the bus MUST write one at least every 1,000 records or every 60 seconds while records are being written, whichever comes first, so a record is never long without a signature. The signature payload is the record without `signature` (§15.1), by a bus key.
- **Edge records.** An `edge_decision` (§14.3) keeps its device signature in `signature`. When the bus signs every record, it signs such a record by adding a checkpoint after it; it does not replace the device's signature.
- **Tombstones.** A record that must be erased (for example because its `reason` turned out to hold personal data) is replaced by a tombstone: `decision_id`, `chain`, `seq`, `prev_hash` (as the erased record had it), `tombstone: true` and `record_hash`, the record hash of the record it replaces. The tombstone still links to the record before it, and the next record's `prev_hash` still matches its `record_hash`, so the chain still verifies. A tombstone says that a record was there and was erased, not what it said.
- **Verifying.** A verifier checks, for each record in a range, that `seq` increases by one, that `prev_hash` equals the record hash of the record before, and that the signatures verify (every record, or each checkpoint). `audit_range` (§9.1) returns what this needs.
- **Limits.** The chain shows that records were changed, removed, inserted or reordered after they were chained. It cannot show a decision that was never recorded, though gaps in `seq` show records that went missing. Chains from several bus instances are separate; the spec does not order records across chains.

## 16. Tenants and budgets (OPTIONAL, 0.9)

One bus often serves several teams, customers or apps. This section lets them share it without seeing each other's envelopes or spending each other's model budget. A bus without tenants behaves as before: it is the same as one tenant that holds everything.

### 16.1 Tenants

- **Assignment.** The operator assigns every publisher and every subscription to exactly one tenant, from how it authenticated to the bus (TenantDirectory, §7). An envelope or manifest MUST NOT be able to choose its tenant: the bus ignores any tenant a publisher writes, and an envelope from a publisher that maps to no tenant MUST NOT be routed. It goes to the DLQ (§6.5) as `policy`.
- **Recorded.** The bus writes the envelope's tenant as `osa.tenant`. As a subject (§3), a tenant is `tenant://<id>`.
- **Isolation.** The bus MUST NOT deliver an envelope to a subscription of another tenant, or let it into that tenant's `history`, digests, briefings or `ask` replies, unless the envelope's tenant shares it. The operator sets shares for the sharing tenant: topic patterns (§5) and the tenants that may receive them. The check is part of Tier 0, so a pair that fails it gets no record (§8) and never reaches a model.
- **No mixing.** A model call MUST carry the data of one tenant only, so prompts are never batched across tenants. Decision and embedding caches (§5) MUST be kept per tenant, because a cache hit would tell one tenant what another sent.

### 16.2 Budgets

- **Scopes.** A model call counts against every budget that applies to it, and runs only when it fits all of them:
  1. `subscription`: the `model_policy.budget_tokens_per_hour` of the subscription the call is for (§4);
  2. `tenant`: the tenant's `tokens_per_hour` and `tokens_per_day`, either or both;
  3. `bus`: the operator's budget for the whole bus.
- **Who is charged.** Work for one envelope and one subscription (a Tier 1 comparison that needs a model call, a Tier 2 verdict, schema mediation, a repair, a digest summary) is charged to that subscription and its tenant. Work done once per envelope (embedding it, deriving `osa.intent`, `osa.urgency` or `osa.summary`) is charged to the envelope's tenant, with no subscription scope. `brief` and `ask` are charged to the caller's tenant.
- **Windows.** Hourly budgets reset at the start of each UTC hour, daily budgets at 00:00 UTC.
- **Reservation.** Before a call the bus estimates its tokens (the input counted, the output at its limit) and checks the estimate against what is left in each scope. If it fits all of them, the call runs and the bus charges the tokens the model adapter reports, even when they exceed the estimate. If it does not fit, the call does not run and nothing is charged; the scope it did not fit is *exhausted* for this call. When several are, the first in the order above is the one reported.
- **When a budget runs out.** As in §5, the decision falls back to the highest tier still within budget, with `budget_fallback: true`, and the record carries `budget_scope`. The fallback fails closed (the message is not delivered to that subscriber) when the subscription's `on_budget_exhausted` is `skip` or the exhausted scope's `on_exhausted` is `skip`. Otherwise the threshold decides.
- **Isolation.** One tenant's calls never count against another tenant's budgets. The `bus` scope is shared, so operators SHOULD keep the sum of the tenants' budgets at or below it; then no tenant can exhaust it for the others.
- **Reporting.** A bus SHOULD publish, per tenant, the tokens used in the current hour and day as metrics (§6.9) `osa.budget.used.hour` and `osa.budget.used.day`, unit `{token}`, subject `tenant://<id>`. It MAY offer `budget_status` (§9.1).

An operator MAY write tenants, shares and budgets in the form of `schemas/tenants.schema.json`. The conformance fixtures use it to set tenants up, because they cannot authenticate.

---

## Appendix A. Deployment guidance (informative)

This appendix adds no requirements. It shows how the rules above apply in common setups. Where it says "should", the reason is given; the binding rules stay in the sections it cites.

### A.1 Beside the request path, not in it

An OSA bus is for events: things that happened, that several parts of a system may care about, and that nobody is waiting on. It is not a router for request/response calls.

- **Keep it out of calls a user is waiting on.** When an app calls "get my orders" or "pay this invoice", the destination is already known, the answer has to arrive quickly, and it has to be predictable. Routing by meaning adds delay (Tier 1 takes milliseconds, Tier 2 takes seconds, §5) and adds nothing useful.
- **Publish after the work is done.** The service handles the call directly, then publishes what happened ("order placed", "payment failed", "user sent a complaint") as an envelope (§3). Routing, summaries and alerts happen from there, out of the user's way.
- **Send results back by push.** When slower follow-up work finishes, deliver it to the app over a stream (§9.3) so the app does not have to keep checking.
- **Use the models where the input is free text.** Support messages, problem reports, reviews and notes are where routing by meaning pays off. Structured events should route at Tier 0 (§5).

### A.2 Wired devices through a phone

Many devices reach a backend through a phone: a glucose meter or a lab sensor on USB, a car diagnostics dongle, a payment card reader. The path has three hops, and the bus belongs only on the last one.

```
device ──cable──▶ phone app ──network──▶ backend ──▶ OSA bus ──▶ subscribers
                                                          │
                     phone app ◀──── stream (§9.3) ◀─────┘
```

**Hop 1: device to phone. No bus here.**
- The cable carries raw readings in a fixed format, often many per second. There is nothing to interpret, so there is nothing for the bus to decide.
- The phone has to be fast, save battery and work offline. It reads the data, checks that it is complete and well formed, and passes it on. It should not run embedding or model calls.

**Hop 2: phone to backend. The phone builds the envelopes.**
- **One envelope per reading or per small batch.** Batch routine readings (for example one envelope per minute); send readings that need attention on their own so they are not delayed.
- **A stable `id` made on the phone.** Make the id once, when the reading is captured, from something that does not change on resend (device serial plus the device's sequence number, or a stored ULID). Keep the envelope in a local outbox until the backend confirms it. Cables come loose and phones lose signal, so resends are normal. With a stable id, idempotent publish (§3) delivers each reading once however many times it is sent. An id made fresh on each send defeats this.
- **Cheap labels go in the topic.** The phone already knows the device type and whether a value is routine, near a limit or an error code. Put that in the topic, for example `device.glucose.reading`, `device.glucose.limit` or `device.glucose.fault`, so subscriptions can match at Tier 0, which is free (§5).
- **`source` names the device,** for example `device://glucose-meter/SN12345`, and `trace_id` can name the session from plug-in to unplug.
- **Keep both clocks.** Put the phone's receive time in `time` and the device's own timestamp in `data`. Device clocks drift, and both are needed to reconstruct what happened.
- **Mark personal fields.** Health, location and identity fields go in `labels.pii`, so they are removed or masked before any model sees them (§6.8).
- **Safety alarms skip the models.** A reading that crosses a safety limit should carry `hints.strict: true`, so it routes by topic only (§3) and its delivery never depends on a model or a budget.

**Hop 3: inside the backend. The bus does its work.**
- **Duplicates are dropped** by envelope `id` (§3), so a resend after a reconnect reaches subscribers once.
- **Alerts reach the right people.** A dangerous reading goes to the safety team, a device fault to support, and a routine reading only to storage. Most of this is Tier 0 on the topics the phone set; the models look only at free text and unusual cases.
- **Noise becomes a summary.** A failing device can send hundreds of near-identical warnings. Semantic dedupe (§6.3) and digests (§6.4) turn them into one summary for the person on call. Source readings stay retrievable by id.
- **Bad data does not block anything.** A garbled or half-sent reading goes to the DLQ (§6.5), and the good readings keep flowing. Safety alarms are `strict`, so the bus never tries to repair them.
- **Device text is where models help.** Error descriptions, technician notes and user comments are routed by meaning (§6.1), within budget (§5). With `on_budget_exhausted: skip`, the bill cannot grow past the budget.
- **Every decision is recorded** (§8). For medical, vehicle and payment devices, being able to show who was alerted, when and why can matter for compliance.
- **Results go back to the phone.** The app can hold a stream (§9.3) on a subscription for its own device, for example an ephemeral WebSocket subscription that ends when the app closes. A "please recheck" or "firmware update available" message then reaches the user without polling. Streams deliver at most once, so the app should deduplicate by envelope `id`.

## Appendix B. OpenTelemetry mapping (informative)

Many agents and services already export OpenTelemetry. This appendix shows one mapping, so that every implementation turns the same OpenTelemetry data into the same envelopes. It adds no requirements.

| OpenTelemetry | Envelope |
|---|---|
| Resource `service.name` (and `host.name`) | `source`, for example `svc://checkout` or `device://<host.name>` |
| Log record or span event name | `topic`, dots kept, for example `tool.call` under the service's prefix |
| Log record timestamp, or span end time | `time` |
| Log record attributes and body | `data`; prompt or tool text marked `labels.sensitivity: content` |
| Trace id and span id | `correlation.traceparent`, and `trace_id` for 0.2 consumers |
| Session attribute (for example `session.id`) | `correlation.session` |
| Gauge data point | metrics sample, `kind: gauge` |
| Sum data point, cumulative | metrics sample, `kind: counter`, `reset_time` = the point's start time |
| Sum data point, delta | metrics sample, `kind: delta` |
| Histogram data point | rollup samples with `aggregation` `count`, `sum`, `min` and `max` |
| Instrument unit | `unit` (OpenTelemetry units are already UCUM) |

- **Ids.** Build `id` from stable inputs (trace id, span id and event index, or a hash of the record), so a re-export publishes the same id and idempotent publish (§3) drops the repeat.
- **Batching.** Put the data points of one export into one metrics envelope per resource, not one envelope per point.


## Appendix C. Transport bindings (informative)

An OSA bus runs on a transport that keeps messages durable and ordered (§1), through the TransportAdapter (§7). This appendix says how envelopes travel on four common brokers, so implementations that use the same broker can share it. It adds no requirements to the core. An implementation that lists a binding (§10) follows it as written.

### C.1 Common rules

- **Body.** The message body is the envelope as UTF-8 JSON. The envelope is authoritative, and nothing is moved out of it.
- **Headers.** A binding copies a few fields into broker headers, so brokers and tools can filter and trace without parsing the body: `osa-spec`, `osa-id`, `osa-source`, `osa-topic` (when the envelope has a `topic`), `osa-sensitivity` (when it has `labels.sensitivity`) and `content-type: application/vnd.osa.envelope+json`. Headers never carry `data`, `subject`, `labels.pii` fields or `signature`. A receiver that finds a header disagreeing with the body uses the body.
- **Deduplication key.** Brokers that deduplicate use one key: the lower-case hex SHA-256 of the UTF-8 bytes of `source`, a line feed (U+000A) and `id`. It is 64 characters long, fits every broker's limit, and names the pair that idempotent publish uses (§3). Broker deduplication saves work; it does not replace §3, which the bus still applies.
- **Destinations.** With the `per_topic` layout, the default, each OSA topic travels on its own destination: the binding's prefix followed by the topic, mapped to the broker's character set as each binding says. Envelopes without `topic` use the prefix followed by `_untopiced`. With the `single` layout every envelope uses the prefix followed by `envelopes`, and Tier 0 reads `topic` from the body. A name longer than the broker allows becomes the prefix, `_h.` and the lower-case hex SHA-256 of the topic.
- **Ordering key.** Where a broker orders by a key or group, it is `subject` when the envelope has one and `source` otherwise, so envelopes about one thing stay in order. OSA itself requires no order.
- **Ingress and delivery.** Publishers write to the destinations above and the bus reads them. The bus MAY also deliver through the broker, on one destination per subscription: the prefix, `_deliver.` and the subscriber name, mapped like a topic. `consume` and streams (§9.1, §9.3) work as before.
- **Acknowledgement.** The bus acknowledges a message only after it has decided it and written the audit record (§8). A crash then leads to redelivery, which idempotent publish (§3) absorbs. A message whose body is not a JSON object is not an envelope: the bus leaves it to the broker's dead-letter queue. Everything that parses goes through the bus's own DLQ (§6.5).
- **Large envelopes.** When the body would exceed the destination's limit, the publisher stores the envelope's JSON (StoreAdapter `put_blob`, §7) and sends instead the body `{"osa_claim_check": "<ref>", "sha256": "<lower-case hex SHA-256 of the stored bytes>"}` with the usual headers. The receiver fetches it with `get_blob`, checks the hash and handles the envelope as if it had arrived whole. A hash that does not match is a `poison` failure (§6.5).

### C.2 Apache Kafka

- **Topic.** The prefix (default `osa.`) and the topic, with every character outside `A–Z`, `a–z`, `0–9`, `.`, `_` and `-` replaced by `_`, at most 249 characters. Kafka warns that `.` and `_` collide in metric names, so avoid topics that differ only there.
- **Record.** Value: the body. Key: the ordering key. Headers: the common headers, as UTF-8.
- **Acknowledgement.** Commit the consumer offset after the decision is recorded. The bus uses one consumer group; with several bus instances, partitions are split between them, and each instance writes its own audit chain (§15.3).
- **Lag** (TransportAdapter `lag`): the group's lag summed over partitions.
- **Producers** SHOULD enable idempotence (`enable.idempotence=true`), which removes duplicates caused by producer retries. Republished envelopes are still caught by §3.

### C.3 NATS JetStream

- **Subject.** The prefix (default `osa.`) and the topic. NATS subjects are tokens separated by `.`, so whitespace, `*` and `>` are replaced by `_`, and so is an empty token.
- **Message.** Data: the body. Headers: the common headers, and `Nats-Msg-Id` set to the deduplication key, so JetStream drops repeats within its duplicate window.
- **Stream.** One stream captures `<prefix>>`.
- **Subscribing.** In NATS, `*` matches one token and `>` the rest, which is not the §5 glob. The bus MAY narrow what it fetches with a filter subject that includes every subject the pattern can match: a pattern without wildcards becomes its own subject; a pattern `L.*`, where `L` has no wildcard, becomes `<prefix>L.>`; any other pattern fetches `<prefix>>`. Tier 0 still decides.
- **Acknowledgement.** `Ack` after the decision is recorded; `Nak` to retry later; `Term` for a message that is not an envelope, after copying it to the dead-letter subject `<prefix>_dead`.
- **Lag:** the consumer's `num_pending`.

### C.4 Redis Streams

- **Stream key.** The prefix (default `osa:`) and the topic, unchanged: Redis keys are binary safe and have no practical length limit.
- **Entry.** `XADD` with the field `envelope` holding the body, and the common headers as further fields.
- **Deduplication.** Redis does not deduplicate. A publisher MAY run `SET <prefix>_dedupe:<key> 1 NX EX <seconds>` before `XADD`, and skip the add when the key already exists.
- **Reading.** One consumer group for the bus. `XACK` after the decision is recorded. Entries left pending past a timeout are claimed again with `XAUTOCLAIM`; after the operator's maximum number of deliveries they move to the dead-letter stream `<prefix>_dead`.
- **Trimming.** `XADD` with `MINID` or `MAXLEN ~` keeps streams within the history retention, and never removes an entry the bus has not acknowledged.
- **Lag:** the group's `lag` in `XINFO GROUPS`.

### C.5 Amazon SQS

SQS has queues, not topics, so the topic travels in a message attribute and the bus does the routing.

- **Queues.** Publishers send to one ingress queue: the prefix (default `osa-`) followed by `ingress`. Delivery queues, when used, are the prefix, `deliver-` and the subscriber name. In queue names every character outside `A–Z`, `a–z`, `0–9`, `_` and `-` is replaced by `-`. FIFO queue names end in `.fifo`. A name longer than 80 characters, suffix included, becomes the prefix, `h-` and the first 32 hex digits of the SHA-256 of the full name, with the suffix.
- **Message.** Body: the body. Message attributes, of type `String`: the common headers, `content-type` included.
- **FIFO queues.** `MessageGroupId`: the ordering key, or its lower-case hex SHA-256 if it is longer than 128 characters. `MessageDeduplicationId`: the deduplication key, so SQS drops repeats sent within five minutes. Standard queues set neither.
- **Acknowledgement.** `DeleteMessage` after the decision is recorded; `ChangeMessageVisibility` to 0 to retry at once. A redrive policy moves a message received more than the operator's maximum number of times to the dead-letter queue `<prefix>dead`.
- **Lag:** the queue's `ApproximateNumberOfMessages`.
- **Fan-out.** Amazon SNS can copy messages to several queues, but it routes on attributes, not meaning. Use it, if at all, only to feed ingress queues.
