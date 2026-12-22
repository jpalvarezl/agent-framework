---
status: proposed
date: 2026-12-22
deciders: ["@jpalvarezl"]
---

# Scope the first Agent Host Protocol support to Python

## Context and Problem Statement

The [Agent Host Protocol (AHP)](https://github.com/microsoft/agent-host-protocol) lets multiple clients watch and
interact with the same agent session. What should the first Microsoft Agent Framework (MAF) integration support
so users can both expose a MAF agent to AHP clients and connect to an AHP host from Python?

## Decision Drivers

- Prove interoperability with existing clients and provide a Python client for developers.
- Keep the SDK separate from the MAF core and limit the first implementation to what the demos need.
- Exercise protocol authentication without exposing the sample host to the network.

## Considered Options

- **Host only:** Gets existing clients talking to MAF with less initial work, but leaves Python developers without a
  MAF-provided AHP client.
- **Python host and client in a separate package:** Covers both use cases while keeping protocol code out of the core.
  Adds client and interoperability work to the first implementation.
- **Broader first release:** Adding more languages, workflows, and durable hosting would cover more scenarios but
  delay the first end-to-end demos.

## Decision Outcome

Choose **Python host and client in a separate package**. Start with a clearly separated, MAF-branded AHP SDK package
inside MAF. If the SDK is later contributed to the AHP project, it may be renamed then.

- **Protocol:** Target [draft AHP 1.2.0](https://github.com/microsoft/agent-host-protocol/blob/main/CHANGELOG.md#120--unreleased).
  Treat 1.2.0 as additive to 1.1.0 for the initial scope, following the [AHP 1.x compatibility rules](https://microsoft.github.io/agent-host-protocol/draft/specification/versioning.html#compatibility-guarantee).
  The host selects the highest compatible 1.x version offered during `initialize`; it does not require an exact
  1.2.0 offer. [VS Code's client code](https://github.com/microsoft/vscode/blob/f02500e890907487b987b54d8d5e2622c8864c5b/src/vs/platform/agentHost/common/agentHostProtocolCompatibility.ts)
  shows why: its default offer can use an older 1.x baseline. Verify the GitHub Copilot app's offer in the demo
  rather than assuming it matches VS Code.
- **Sessions:** Support the [root, session, and chat channels](https://microsoft.github.io/agent-host-protocol/draft/guide/getting-started.html)
  for MAF agents only, with one chat per session and state kept in memory. Multiple clients can watch the same
  session, and a disconnected client can [reconnect using replay or a fresh snapshot](https://microsoft.github.io/agent-host-protocol/draft/specification/lifecycle.html#reconnection)
  while the host is still running. Workflows, restart recovery, multiple chats, forks, and optional channels are
  out of scope.
- **Demos:** Connect [VS Code and the GitHub Copilot app](https://blog.github.com/engineering/engineering-principles/building-the-agent-host-protocol-for-sessions-that-continue-across-devices/)
  and the Python AHP client to the sample Python host. In each, run a MAF agent turn. Also demonstrate that a second
  client can watch the same session and resynchronize after disconnecting.
- **Demo security:** Bind the sample host to `127.0.0.1` and exercise AHP's
  [`authenticate` flow](https://microsoft.github.io/agent-host-protocol/draft/specification/authentication.html)
  for protected agent and resource operations. The flow runs after the socket connects; it does not authenticate
  the initial connection. Keep model access separate: follow the
  [MAF Foundry example using `AzureCliCredential`](https://learn.microsoft.com/en-us/agent-framework/overview/)
  or use another supported model provider.

Use the official AHP specification and Microsoft examples as primary implementation references. Community code may
inform patterns, but do not copy it wholesale; any reuse must comply with its license and attribution requirements.
Follow-up ADRs will cover Python wire types (such as Pydantic versus `TypedDict`), code generation, whether to vendor
test fixtures, and the reconnect replay buffer size.
