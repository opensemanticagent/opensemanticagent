# Open Semantic Agent (OSA)

[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/16976/badge)](https://www.bestpractices.dev/projects/16976) [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24417032.svg)](https://doi.org/10.5281/zenodo.24417032) [![PyPI](https://img.shields.io/pypi/v/open-semantic-agent)](https://pypi.org/project/open-semantic-agent/) [![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE) [![opensemanticagent/opensemanticagent MCP server](https://glama.ai/mcp/servers/opensemanticagent/opensemanticagent/badges/score.svg)](https://glama.ai/mcp/servers/opensemanticagent/opensemanticagent)

**An open spec for publish/subscribe that routes messages by what they mean.**

Website: **https://opensemanticagent.org** · Spec: [`spec/SPEC.md`](spec/SPEC.md)

OSA sits on top of the message transport you already run (Kafka, NATS, Redis Streams, SQS) and works with whichever model you choose. Each message goes through three checks in order: a free topic match, a cheap similarity check, and an AI judge only when the first two are unsure, under token budgets. Every decision is audited and replayable.

| Conventional broker | Open Semantic Agent |
|---|---|
| String topics | Semantic subscriptions: subscribe by meaning |
| Payload delivered as-is | Schema mediation: each subscriber gets its own contract |
| Dedupe by message ID | Semantic dedupe: 40 alerts about one incident become 1 |
| Static priority | Reasoned urgency, with a recorded rationale |
| Slow consumer → lag or drop | Backlog summarization: a digest instead of a loss |
| Dead-letter queue | Self-healing DLQ: diagnose, repair, retry or escalate |
| Replay the raw log | Briefings: "catch me up on order 123 since Monday" |
| One reply | Consensus fan-in: ask N agents, reconcile the answers |
| Per-topic ACLs | Per-subscriber redaction by clearance |
| Opaque routing | Every decision audited and replayable |


## Use it from an AI assistant

The spec ships as a small MCP server, so any MCP client (Claude, Cursor, VS Code and others) can read it and check documents against it:

```bash
uvx open-semantic-agent          # or: pip install open-semantic-agent
```

Tools, all read-only: `osa_list_sections`, `osa_get_section`, `osa_search_spec`, `osa_get_schema`, `osa_validate` (envelope, subscription manifest, audit record, stream message), `osa_list_fixtures`, `osa_get_fixture`. It is listed in the MCP Registry as `io.github.opensemanticagent/opensemanticagent`.

<!-- mcp-name: io.github.opensemanticagent/opensemanticagent -->

## Test an implementation

The package also has a conformance runner and a small built-in bus. The runner starts your implementation through an adapter (one JSON request per line on stdin, one response per line on stdout; see [`conformance/PROTOCOL.md`](conformance/PROTOCOL.md)), runs every fixture that applies, and reports what passes for the level you claim:

```bash
pip install "open-semantic-agent[signatures]"
osa-conformance                                  # the built-in minimal bus
osa-conformance --impl "node my-bus/adapter.js"  # yours
```

The fixtures cover every L0 rule with a deterministic outcome (Tier 0 patterns, idempotent publish, clearance and audit records) and the deterministic parts of L2 (schema mediation, digests and DLQ repair, with scripted model answers in place of a model), as well as tenants and budgets and the transport bindings.

The reference implementation of OSA is Cortex Bus (Python, L2; see [`IMPLEMENTATIONS.md`](IMPLEMENTATIONS.md)). The minimal bus in this package (`osa/bus.py`) is an in-memory bus written to be read next to the spec: Tier 0 routing, redaction, idempotent publish, label checks, signed envelopes, a signed, hash-chained audit log and tenants, plus mediation, digests and repair when given a model adapter. It has no Tier 1 or Tier 2 and no transport, so it is for reading, not a broker. `osa.bindings` says what to send on Kafka, NATS JetStream, Redis Streams and SQS (Appendix C), and `osa.tenancy` holds the budget ledger (§16.2).

## What's here

| Path | What it is |
|---|---|
| `spec/SPEC.md` | The specification (0.9, draft; the 1.0 candidate, feature-frozen) |
| `schemas/` | JSON Schemas for the envelope, subscription manifest, audit record and stream messages. Each `$id` resolves on the website. |
| `conformance/fixtures/` | Test vectors that implementations run against: schema, handling and routing cases |
| `conformance/PROTOCOL.md` | How the conformance runner talks to an implementation |
| `osa/`, `tests/` | The MCP server, the conformance runner, the minimal bus and their tests. The package bundles the spec, schemas and fixtures. |
| `tools/build_site.py`, `docs/` | The website. `pip install markdown && python3 tools/build_site.py` rebuilds `docs/`, which GitHub Pages serves. |

## Implementations

Building one? Open an issue and we'll list it here.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Spec changes go through a pull request against `spec/SPEC.md`; changes that affect routing add or update fixtures in `conformance/fixtures/`. Questions and ideas go to [Discussions](https://github.com/opensemanticagent/opensemanticagent/discussions). Security issues: see [SECURITY.md](SECURITY.md).

If you cite the spec, use [CITATION.cff](CITATION.cff) or DOI [10.5281/zenodo.24417032](https://doi.org/10.5281/zenodo.24417032) (all versions).

## License

Apache-2.0.
