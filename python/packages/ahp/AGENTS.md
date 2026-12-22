# AHP Wire Models (`agent-framework-ahp`)

Agent Host Protocol (AHP) wire models and codec shared by AHP hosts and clients. Design:
[ADR 0064](../../../docs/decisions/0064-python-agent-host-protocol-bindings.md).

## Layout

- `agent_framework_ahp/wire/_generated.py` — generated Pydantic models. Never edit by hand.
- `agent_framework_ahp/wire/__init__.py` — public `wire` namespace: generated models plus routed unions.
- `agent_framework_ahp/_base.py` — `WireModel` (strict, rejects explicit `null`, drops unknown keys) and
  `PreservingWireModel` (keeps unknown keys) base classes used by the generated models.
- `agent_framework_ahp/_routing.py` — `StateAction`, `ChatAction` (routed by `type`, unknown types become
  `UnknownAction`), and `Turn` (routed by `isDeferred`).
- `agent_framework_ahp/_codec.py` — `decode`, `decode_as`, `decode_jsonrpc_message`, `encode`, `encode_json`.
- `agent_framework_ahp/_jsonrpc.py` — JSON-RPC 2.0 envelope models; the schemas do not define them.
- `scripts/generate_wire_models.py` — regeneration script.
- `tests/ahp/fixtures/round_trips/` — upstream round-trip fixtures (MIT, unchanged); `tests/ahp/test_round_trips.py`
  runs them and lists the expected failures.

## Rules

- The package must not depend on `agent-framework-core` or any agent runtime.
- Keep handwritten code out of `wire/_generated.py`. Fix generator gaps in `_base.py`, `_routing.py`, or the codec,
  with tests, and list them in ADR 0064 if the ADR does not cover them.
- Decode with `decode`/`decode_as` (strict) and encode with `encode`/`encode_json` (`exclude_unset`, wire names,
  whole numbers without `.0`).

## Regenerating

From `python/packages/ahp`:

```bash
uv run poe generate-wire-models
```

The script downloads the pinned `microsoft/agent-host-protocol` revision, checks the schema SHA-256 hashes, merges
the five schemas, and runs `datamodel-code-generator` 0.112.0. Set `UV_DEFAULT_INDEX` if you install through a
package mirror. To move the pin, update `AHP_REVISION` and `SCHEMA_SHA256` in the script and
`AHP_SOURCE_REVISION` in `agent_framework_ahp/__init__.py`, copy `types/test-cases/round-trips/` from the new
revision into `tests/ahp/fixtures/round_trips/`, regenerate, review the diff, and rerun the tests.

The script derives the types that keep unknown keys from upstream `@preserveUnknownMembers` annotations and marks
those declarations, including their inline objects and inline union variants, with `PreservingWireModel`.

## Not yet covered

Reducers and their fixtures, transport (including the method-to-params map and version negotiation), and the six
round-trip fixtures marked as expected failures
([issue 24](https://github.com/jpalvarezl/agent-framework/issues/24)): unknown variants nested in other unions,
unknown snapshot states, and `PartialSessionSummary`.
