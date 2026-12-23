---
status: proposed
date: 2026-12-23
deciders: ["@jpalvarezl"]
---

# Generate shared Python bindings for Agent Host Protocol

## Context and Problem Statement

The [scope ADR](https://github.com/jpalvarezl/agent-framework/blob/5b7fd089aafe0b8743cd0fd681c045dd6f574fe7/docs/decisions/0063-python-agent-host-protocol-scope.md)
calls for a Python host and client in a separate
Microsoft Agent Framework (MAF) package. Both sides need to read and write the same Agent Host Protocol (AHP)
messages and apply the same state updates. [AHP-03](https://github.com/jpalvarezl/agent-framework/issues/4)
asks how to keep those bindings aligned with Microsoft's draft 1.2.0 without depending on the MAF agent runtime.

## Decision Drivers

- Keep the wire format faithful to AHP, including fields that are omitted rather than set to `null`.
- Validate messages from peers without rejecting compatible additions to the protocol.
- Make source updates reviewable and run conformance tests against the pinned upstream test cases.
- Keep protocol code usable by both host and client, with or without a MAF agent.

## Considered Options

| Choice | Good | Neutral | Bad |
|---|---|---|---|
| Generate Pydantic v2 models from upstream JSON Schemas | Typed values and runtime validation at the wire boundary; fewer hand-maintained fields. | Needs an explicit codec policy for unions, unknown data, and serialization. | Adds Pydantic at runtime; schema generation can lose information present in TypeScript. |
| Generate `TypedDict` from the schemas | Keeps wire keys and dictionary behavior without a model-library dependency. | Type checking applies to Python callers, not incoming JSON. | A separate validator or decoder must handle incoming data and compatibility rules. |
| Generate directly from upstream TypeScript | Can read annotations and declarations not represented in JSON Schema. | Follows the input used by Microsoft's language generators. | Requires maintaining a TypeScript-aware generator for Python; more work for the first cut. |
| Write the wire models by hand | Easy to start with a small subset and tailor the Python API. | Still needs the same wire and compatibility tests. | Changes to the draft can drift from the Python definitions without a clear review signal. |

## Decision Outcome

**Propose generating Pydantic v2 wire models from pinned upstream JSON Schemas** with `datamodel-code-generator`
0.112.0 and a small handwritten codec for rules the generator cannot handle. Keep generated files checked in and separate from
handwritten code. Start with shared framing and the messages, errors, snapshots, and actions needed by the
scope ADR. Having a type for a message does not mean the host or client supports the feature.

- **Source and updates.** Start from the [Microsoft AHP revision already cited for reducer conformance](https://github.com/microsoft/agent-host-protocol/tree/47e5e83367002182b13cbd5acb6587790edda77a),
  whose [registry declares draft 1.2.0](https://github.com/microsoft/agent-host-protocol/blob/47e5e83367002182b13cbd5acb6587790edda77a/types/version/registry.ts).
  Use the five [checked-in schemas](https://github.com/microsoft/agent-host-protocol/tree/47e5e83367002182b13cbd5acb6587790edda77a/schema)
  (state, actions, commands, notifications, errors) for shapes. Use the same revision's
  [TypeScript definitions](https://github.com/microsoft/agent-host-protocol/tree/47e5e83367002182b13cbd5acb6587790edda77a/types)
  and specification for routing, version metadata, and wire rules the schemas do not encode. Record the full
  source revision and pin the generator version and flags. Do not fetch a moving draft at build, test, or runtime.
- **Keeping bindings current.** Regenerating from the pinned schemas is the update path: move the pin, regenerate,
  review the wire diff and compatibility impact, and run the checks, including the upstream test cases at the new
  pin. This does
  not keep the bindings fully current by itself. Number types (whole numbers versus decimals) and the cases the
  generator cannot express need handwritten fixes with their own tests, and each update must recheck them.
- **Wire behavior.** Validate in strict mode and reject explicit `null` where the schema disallows it.
  Serialize with `exclude_unset=True` and `by_alias=True` to omit unset fields and keep wire names, and write
  whole numbers without `.0`. Accept additive fields; re-emit unknown keys only for types upstream marks to
  preserve them, and drop them elsewhere as the upstream fixtures expect.
  Keep a small, reviewed list of handwritten pieces: routing for `StateAction`, `ChatAction`, and `Turn`;
  fallbacks for open-ended unions and enums; and the JSON-RPC envelope and method-to-params map. Keep unknown
  variants when required for round-trips; do not apply unknown actions to state. Apply the
  [negotiated version and capability rules](https://microsoft.github.io/agent-host-protocol/draft/specification/versioning.html)
  separately from decoding: the 1.2.0 source pin is not an exact-match handshake requirement, nor a promise to
  support all upstream versions or features.
- **Package.** Propose distribution `agent-framework-ahp`, import `agent_framework_ahp`, under `python/packages/ahp`.
  The shared package owns wire models, the codec, and pure state reducers. It has no MAF agent runtime
  dependency; the MAF integration depends on it, not the reverse. The host and client use the same bindings.
  Transport and integration API placement belong to the [transport ADR](https://github.com/jpalvarezl/agent-framework/issues/6)
  and [integration ADR](https://github.com/jpalvarezl/agent-framework/issues/8).
- **Reducers.** Handwrite one shared set of pure root, session, and chat reducers. An action and prior state
  produce the next state without mutating the input or touching sockets or agents. Use
  [Microsoft's reference reducers](https://github.com/microsoft/agent-host-protocol/blob/47e5e83367002182b13cbd5acb6587790edda77a/types/reducers.ts)
  and expected fixture results to guide behavior. Generating reducers from schemas cannot capture state transitions;
  separate host and client reducers could drift. Learn from other SDKs without copying their implementations.
- **Fixtures.** Do not copy the upstream test cases into this repository. Package tests read the
  [wire round-trip](https://github.com/microsoft/agent-host-protocol/tree/47e5e83367002182b13cbd5acb6587790edda77a/types/test-cases/round-trips)
  and, later, [reducer](https://github.com/microsoft/agent-host-protocol/tree/47e5e83367002182b13cbd5acb6587790edda77a/types/test-cases/reducers)
  fixtures from a local checkout of the pinned revision, given by a path in an environment variable, and skip when
  it is not set. The package `AGENTS.md` documents how to fetch the pinned revision, the command to run, and the
  expected result. List deferred cases by unsupported feature and do not rewrite upstream expectations. This keeps
  the shared cross-language check without carrying upstream data and its license in the repository; the cost is that
  default test runs do not include it, so changes to the codec or the pin must run it explicitly. Add local cases
  for gaps specific to the Python codec or initial scope.

## Validation

In the implementation, verify that regeneration is repeatable and the package imports in an environment without
the MAF agent runtime. Round-trip requests, responses, errors, snapshots, and action envelopes through the actual
codec; cover missing versus `null`, known and unknown action types, and additive fields. Exercise compatible
offers, including 1.1.0, and a no-match offer. Replay applicable reducer fixtures from the pinned upstream checkout
and compare the resulting
state with upstream expectations without changing the input state. See the [package](https://github.com/jpalvarezl/agent-framework/issues/7),
[reducers](https://github.com/jpalvarezl/agent-framework/issues/10), and [fixture](https://github.com/jpalvarezl/agent-framework/issues/12)
implementation issues.

## More Information

[Microsoft's specification](https://microsoft.github.io/agent-host-protocol/draft/specification/overview.html#json-schema)
identifies the TypeScript definitions as the source of the generated schemas.

**Generation trial.** An approved rerun used `datamodel-code-generator` 0.112.0 with Pydantic 2.14.4 in a
temporary environment, against the pinned schemas and all 149 upstream
[round-trip examples](https://github.com/microsoft/agent-host-protocol/tree/47e5e83367002182b13cbd5acb6587790edda77a/types/test-cases/round-trips).
Flags: `--output-model-type pydantic_v2.BaseModel --target-python-version 3.10 --infer-union-discriminators
--extra-fields allow --use-annotated --enum-field-as-literal all --open-enums all`. 136 examples passed and 13
did not:

- Passed: 81 matched upstream's expected output exactly, and 55 differed only by writing whole numbers as
  `7.0`. The number fix above is still needed for those 55.
- Mismatched: 3 kept extra keys that upstream expects to be dropped, because the trial allowed extra fields
  on every model. The per-type unknown-key rule above is needed for these.
- Failed: 6 need wire types the schemas do not define (the JSON-RPC envelope and a partial session summary),
  and 4 need unknown union variants kept.

All the gaps are handwritten codec work listed above, and each needs its own tests; none required generating
from TypeScript. Record maintainer approval before implementation.

**Implementation notes ([AHP-07](https://github.com/jpalvarezl/agent-framework/issues/7)).** The first package
refines the trial setup:

- Generation merges the five schemas into one module. Their shared definitions are identical except `AhpErrorCode`,
  where the open integer form is kept so that future error codes still decode.
- Flags target Python 3.11, the repository floor, and drop `--extra-fields allow`. A strict base model drops unknown
  keys; the generator script reads upstream `@preserveUnknownMembers` annotations and gives those declarations,
  including their inline objects and union variants, a base model that keeps them.
- The generator emits optional fields as `X | None = None`, so the base model rejects an explicit `null` unless the
  schema type allows it.
- `--type-overrides` points references to `StateAction`, `ChatAction`, and `Turn` at the handwritten routing. The
  generated unions stay available as `*Variants`.
- Numbers stay floats in the models. The encoder writes whole numbers without `.0`. Integers above 2^53 lose
  precision, which matches the TypeScript reference.
- The method-to-params map and version negotiation move to the transport work
  ([transport issue](https://github.com/jpalvarezl/agent-framework/issues/11)); the package only has the JSON-RPC envelope.
- The upstream test cases are no longer checked in (see **Fixtures** above). The package's round-trip test reads all
  149 wire round-trip fixtures from `AHP_ROUND_TRIPS_DIR` and skips without it; the package `AGENTS.md` has the
  commands. 143 pass. Six are strict expected failures: unknown variants nested in other unions
  (`customization-unknown-type-preserved`, `session-origin-unknown-kind-preserved`,
  `automation-target-unknown-kind-preserved`), unknown snapshot states (`snapshot-unknown-state`,
  `snapshot-unknown-state-lookalike`), and the undefined `PartialSessionSummary` (`partial-summary-all-null`).
  [Issue 24](https://github.com/jpalvarezl/agent-framework/issues/24) tracks them. Reducer fixtures stay with the
  [reducer](https://github.com/jpalvarezl/agent-framework/issues/10) and
  [fixture](https://github.com/jpalvarezl/agent-framework/issues/12) issues.
