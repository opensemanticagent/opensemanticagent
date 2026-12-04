# Implementations

Implementations of the Open Semantic Agent spec. Add yours with a pull request: name, language, the conformance level it claims (SPEC §10: L0 Classic, L1 Semantic, L2 Agentic, or L1 (runtime: edge) for an on-device library), and a link. List the transport bindings you follow (Appendix C), if any. Include your conformance report: `osa-conformance --impl "<your adapter>" --json report.json` (see `conformance/PROTOCOL.md`).

**Independent, for the 1.0 criteria (`ROADMAP.md`):** a separate codebase, not the reference implementation and not derived from the code in `osa/`, used in its own product or deployment, and listed with a passing `osa-conformance` report against the current fixtures. One of the three may come from the spec's maintainers if it meets all of that; the others must be written and maintained by other people. Mark it *independent* in the Level column; maintainers check the claim when they merge the listing.

| Name | Language | Level | Link |
|---|---|---|---|
| Cortex Bus 0.5.0 (**reference implementation**) | Python | L2, plus `dlq_repair` and `streaming`; no bindings | Not public yet. Conformance report: [`conformance/reports/cortex-bus.json`](conformance/reports/cortex-bus.json). As the reference implementation it is maintained with the spec, so it does not count toward the three independent implementations for 1.0 |

## Tools
| Name | What it does | Link |
|---|---|---|
| `open-semantic-agent` | MCP server: read the spec, get the schemas and fixtures, validate documents | https://pypi.org/project/open-semantic-agent/ |
| `osa-conformance` | Conformance runner: runs an implementation against the fixtures through an adapter and reports per feature and level | `conformance/PROTOCOL.md` |
| Minimal bus (`osa/bus.py`) | An in-memory L0 bus to read next to the spec, smaller than the reference implementation (Cortex Bus); passes L0 with every optional feature except semantic routing, recommendations, claims and edge placement. Maintained with the spec, so it does not count as an independent implementation | `osa/bus.py` |
| `osa.bindings` | What to send for an envelope on Kafka, NATS JetStream, Redis Streams and SQS (Appendix C), without broker clients | `osa/bindings.py` |
