# AHP Wire Models (`agent-framework-ahp`)

Agent Host Protocol (AHP) wire models, codec, and state reducers shared by AHP hosts and clients. Design:
[ADR 0064](../../../docs/decisions/0064-python-agent-host-protocol-bindings.md).

## Layout

- `agent_framework_ahp/wire/_generated.py` — generated Pydantic models. Never edit by hand.
- `agent_framework_ahp/wire/__init__.py` — generated public `wire` namespace: explicit imports of the generated
  models plus the routed unions. Do not edit; the generator rewrites it with `_generated.py`.
- `agent_framework_ahp/_base.py` — `WireModel` (strict, rejects explicit `null`, drops unknown keys) and
  `PreservingWireModel` (keeps unknown keys) base classes used by the generated models.
- `agent_framework_ahp/_routing.py` — `StateAction`, `ChatAction` (routed by `type`, unknown types become
  `UnknownAction`), and `Turn` (routed by `isDeferred`).
- `agent_framework_ahp/_codec.py` — `decode`, `decode_as`, `decode_jsonrpc_message`, `encode`, `encode_json`.
- `agent_framework_ahp/_reducers.py` — `reduce_root`, `reduce_session`, and `reduce_chat` apply decoded actions to
  channel state without mutation. Unknown and unsupported actions leave state unchanged.
- `agent_framework_ahp/_jsonrpc.py` — JSON-RPC 2.0 envelope models; the schemas do not define them.
- `scripts/generate_wire_models.py` — regeneration script.
- `tests/ahp/test_round_trips.py` — runs the official AHP round-trip fixtures from an external checkout (see
  [Official AHP tests](#official-ahp-tests)); skipped when `AHP_ROUND_TRIPS_DIR` is not set.
- `tests/ahp/test_reducer_fixtures.py` — manually replays supported upstream state transitions; skipped when
  `AHP_REDUCER_FIXTURES_DIR` is not set.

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
`AHP_SOURCE_REVISION` in `agent_framework_ahp/__init__.py`, regenerate, review the diff, and rerun the tests,
including the official AHP tests below at the new commit.

The script derives the types that keep unknown keys from upstream `@preserveUnknownMembers` annotations and marks
those declarations, including their inline objects and inline union variants, with `PreservingWireModel`.

## Official AHP tests

The official AHP test cases are not copied into this repository. They live in
[microsoft/agent-host-protocol](https://github.com/microsoft/agent-host-protocol) at the pinned commit
`47e5e83367002182b13cbd5acb6587790edda77a` (MIT license):

- [`types/test-cases/round-trips`](https://github.com/microsoft/agent-host-protocol/tree/47e5e83367002182b13cbd5acb6587790edda77a/types/test-cases/round-trips)
  — wire round-trips, run by `tests/ahp/test_round_trips.py`.
- [`types/test-cases/reducers`](https://github.com/microsoft/agent-host-protocol/tree/47e5e83367002182b13cbd5acb6587790edda77a/types/test-cases/reducers)
  — reducer cases, run manually by `tests/ahp/test_reducer_fixtures.py`. The local `tests/ahp/test_reducers.py`
  unit tests run independently of this corpus.

Fetch them next to the repository and run the tests from `python/packages/ahp`:

```bash
git clone --filter=blob:none --sparse https://github.com/microsoft/agent-host-protocol.git ../../../../ahp-upstream
git -C ../../../../ahp-upstream sparse-checkout set types/test-cases
git -C ../../../../ahp-upstream checkout 47e5e83367002182b13cbd5acb6587790edda77a
AHP_ROUND_TRIPS_DIR=../../../../ahp-upstream/types/test-cases/round-trips uv run pytest tests/ahp/test_round_trips.py
AHP_REDUCER_FIXTURES_DIR=../../../../ahp-upstream/types/test-cases/reducers uv run pytest tests/ahp/test_reducer_fixtures.py -rsx
```

In PowerShell, set the appropriate variable first:

```powershell
$env:AHP_ROUND_TRIPS_DIR = "..\..\..\..\ahp-upstream\types\test-cases\round-trips"
$env:AHP_REDUCER_FIXTURES_DIR = "..\..\..\..\ahp-upstream\types\test-cases\reducers"
```

Run the reducer fixtures manually after significant changes to the reducers. They are not vendored or run in CI;
the long-term testing approach is tracked in [issue 12](https://github.com/jpalvarezl/agent-framework/issues/12).
Expected reducer result: `43 passed, 329 skipped, 1 xfailed`. That is 42 matching fixtures plus the corpus check,
329 cases requiring unsupported reducers or actions, and one strict expected failure
(`103-delta-skips-parts-without-id`): the codec cannot decode an unknown response-part kind. Use `-rsx` for
reasons; unexpected mismatches fail. When moving the pin, update the reducer `EXPECTED_FIXTURE_COUNT` and
`EXPECTED_CORPUS_SHA256` as needed, and review the deferred cases.

Expected round-trip result: `144 passed, 6 xfailed`. That is 143 of the 149 fixtures plus the corpus check; the other 6 are
strict expected failures ([issue 24](https://github.com/jpalvarezl/agent-framework/issues/24)):

- `customization-unknown-type-preserved`, `session-origin-unknown-kind-preserved`,
  `automation-target-unknown-kind-preserved`: an unknown variant nested in another union fails to decode instead of
  being kept.
- `snapshot-unknown-state`, `snapshot-unknown-state-lookalike`: an unknown snapshot state loses its contents.
- `partial-summary-all-null`: the schemas do not define `PartialSessionSummary`.

If one of these starts passing, the strict marker fails the run; remove it from `EXPECTED_FAILURES`. The corpus check
compares the file names and parsed contents with a digest of the pinned commit's 149 fixtures, so a wrong directory
or another revision fails. When moving the pin, update `EXPECTED_CORPUS_SHA256` in the test.

## Not yet covered

Actions outside the initial agent catalog, session readiness and default-chat routing, and basic streamed chat turn
reducers; transport (including the method-to-params map and version negotiation); and the six round-trip fixtures
listed above as expected failures.
