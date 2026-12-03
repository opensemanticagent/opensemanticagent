# Roadmap

| Milestone | Target | Contents |
|---|---|---|
| **0.2** | Nov 2026 | Idempotent publish, confidence edges and budget-exhaustion policy, streaming delivery (SSE, WebSocket), deployment guidance (Appendix A); JSON Schemas; conformance fixtures; `open-semantic-agent` MCP server on PyPI and the MCP Registry |
| **0.3** | Nov 2026 | Metrics envelopes with batched samples, units and rollups; alerts; subject, correlation and sensitivity on the envelope; stream resume; read-only history and metrics query tools with tool annotations; OpenTelemetry mapping; 0.3 conformance fixtures |
| **0.3.x** | Q1 2027 | Conformance runner that any implementation can use against the fixtures; L2 fixtures for schema mediation, digests and dead-letter repair; first external implementation listed |
| **0.4** | Nov 2026 | Recommendations: advice linked to the alert it answers, with ranked actions, evidence, provenance and a lifecycle; 0.4 conformance fixtures |
| **0.5** | Nov 2026 – Q2 2027 | Released in 0.5.0: notifications, telling people on their phone or by email, with shared rules, records and a Web Push binding (#15). Released in 0.5.1: label trust (stricter-only labels, deterministic label checks, `relabel` audit records, destructive-command check, `undone` outcomes; #20). Moved to later drafts: transport bindings and multi-tenant budgets (still to come); signed envelopes and signed audit records (0.8) |
| **0.6** | Dec 2026 | Released in 0.6.0: claims, requirements and assembly: evidence-backed claims and requirement sets matched by the decision engine, outputs assembled only from approved claims with a deterministic fact check, process state, profiles (ORA, OMDA), and an edge library conformance target (#23). Proposal: `proposals/osa-0.6-0.7.md` |
| **0.7** (current draft) | Dec 2026 – 2027 | Released in 0.7.0: edge placement: signed, replayable decisions on the sender's or receiver's device with micro-models, stricter-only edge rules, sampled broker verification, a signed model manifest with golden vectors and revocation. Defines its own signature format (JWS over JCS), which signed envelopes and audit records can reuse. Proposal: `proposals/osa-0.6-0.7.md`. Released in 0.7.1: the proposal's open items resolved (fact normalisation, sampling, device registration, several buses, tolerance, trust order, who verifies anchors; #29). |
| **0.8** (draft in progress) | Dec 2026 – 2027 | Signatures: signed envelopes tied to keys registered for their source, and a signed, hash-chained audit log with tombstones for erasure. Still to come: transport bindings (Kafka, NATS, Redis Streams, SQS) as informative annexes; multi-tenant budgets |
| **1.0** | late 2027 | Stability freeze, three independent implementations, neutral governance (see `GOVERNANCE.md`) |

Open questions are tracked as issues labelled `spec` and in GitHub Discussions.
