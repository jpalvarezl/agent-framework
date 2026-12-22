---
status: proposed
date: 2026-12-23
deciders: ["@jpalvarezl"]
---

# Share a transport-independent core for Python Agent Host Protocol connections

## Context and Problem Statement

The [scope ADR](0063-python-agent-host-protocol-scope.md) calls for a Python Agent Host Protocol (AHP) host and
client, and the [bindings ADR](0064-python-agent-host-protocol-bindings.md) puts shared wire models in
`agent-framework-ahp`. Both sides now need to move those messages over a connection.
[AHP-04](https://github.com/jpalvarezl/agent-framework/issues/6) asks which WebSocket libraries to use and what the
shared layer owns versus host and client code.

AHP [does not mandate a transport](https://microsoft.github.io/agent-host-protocol/draft/specification/transport.html).
Any transport must deliver complete messages in order, reliably, in both directions. WebSocket is the common choice
and the one VS Code uses. Over WebSocket, the server is the WebSocket server and each **text** frame carries exactly
one complete JSON-RPC message.

## Decision Drivers

- Meet the AHP transport rules above, and clean up when a connection closes.
- Interoperate with VS Code, which can connect directly to `ws://127.0.0.1:<port>`
  ([client transport](https://github.com/microsoft/vscode/blob/1f08f96634cf50b6cb6377b259a990298902bbb5/src/vs/platform/agentHost/browser/webSocketClientTransport.ts)).
  The GitHub Copilot app's connection behavior is not verified yet.
- Follow [ADR 0027](0027-hosting-channels.md): apps keep their own web framework, routes, middleware, and auth.
- Test protocol behavior without opening sockets, and keep required dependencies small.

## Considered Options

| Option | Good | Neutral | Bad |
|---|---|---|---|
| **A. Transport-independent core, ASGI (Starlette) host adapter, `websockets` client** | Host mounts in FastAPI or Starlette apps, matching ADR 0027. Core is tested in memory. Each side uses a widely used library. | Two socket libraries, one per side. | The app or sample chooses the ASGI server and its limits. |
| **B. `websockets` for both host and client** | One library; its server is small and complete. | Same core split is still possible. | Host runs its own server and cannot share an app's routes or middleware. |
| **C. `aiohttp` for both** | One library with server and client. | Already used by some MAF packages. | Ties the host to the aiohttp web framework instead of ASGI apps. |
| **D. No shared core; host and client each own their JSON-RPC handling** | Fewer layers to start. | — | Request matching, errors, and cleanup would be written twice and could drift. |

## Decision Outcome

**Propose option A.** This is a proposal for review; record approval before implementation.

**Shared core (in `agent-framework-ahp`).** A small connection interface (send text, receive text, close) and a
JSON-RPC peer built on it. The peer:

- Encodes and decodes with the [bindings ADR](0064-python-agent-host-protocol-bindings.md) codec, one complete
  JSON-RPC message per send.
- Assigns request ids and matches responses to requests.
- Handles all incoming messages (responses, requests, and notifications) one at a time, in the order received.
  A response's result, such as a snapshot, is applied before any later notification is handled, because later
  actions build on it.
- Replies to a frame that is not JSON with `-32700`, to an invalid request with `-32600`, and to an unknown method
  with `-32601`, as [JSON-RPC 2.0](https://www.jsonrpc.org/specification#error_object) requires. It never replies to
  notifications; it ignores unknown notifications and logs and drops responses with unknown ids. It may close the
  connection after repeated malformed frames, as VS Code's client does.
- On close, fails every pending request with a connection-closed error, stops its tasks, and reports the close once.

The core imports no socket library. An in-memory connection lets tests run both sides without a network.

**Host adapter.** An ASGI WebSocket endpoint built on [Starlette](https://starlette.dev/websockets/) that apps
mount in their own FastAPI or Starlette app, as ADR 0027 recommends. It accepts the upgrade, sends text frames only,
and closes with [RFC 6455](https://datatracker.ietf.org/doc/html/rfc6455#section-7.4.1) code 1003 on a binary frame.
When a socket closes, the host releases that connection's subscriptions. Session state and the reconnect replay
buffer stay in the host, so a client can [reconnect](https://microsoft.github.io/agent-host-protocol/draft/specification/lifecycle.html#reconnection)
while the host process runs. The sample serves the endpoint with Uvicorn.

**Client.** A [`websockets`](https://websockets.readthedocs.io/en/stable/reference/asyncio/client.html) asyncio
connection wrapped in the same interface. Like the host, it closes with code 1003 on a binary frame. The transport
reports a lost connection; it does not reconnect on its own. The AHP client decides whether to open a new socket
and send `reconnect`.

**Shared by host and client, not the transport.** Version negotiation is protocol logic: the host picks the highest
compatible 1.x version offered in `initialize`, or returns `UnsupportedProtocolVersion` (`-32005`) with
`data.supportedVersions` when none matches ([lifecycle](https://microsoft.github.io/agent-host-protocol/draft/specification/lifecycle.html#connection-handshake)).
VS Code's default offer comes from its released version list, which can be older than 1.2.0
([compatibility code](https://github.com/microsoft/vscode/blob/f02500e890907487b987b54d8d5e2622c8864c5b/src/vs/platform/agentHost/common/agentHostProtocolCompatibility.ts)),
so the host must not require 1.2.0.

**Limits and liveness.** Set an explicit maximum message size on both sides instead of relying on library defaults,
which differ (for example, `websockets` defaults to 1 MiB). On the host, the ASGI server enforces the incoming limit
(Uvicorn's `ws_max_size`), so the sample configures it. [Windowed delivery](https://microsoft.github.io/agent-host-protocol/draft/specification/windowed-delivery.html)
only splits subscription data; requests and responses must not be split. A single response, such as an `initialize`
or `reconnect` snapshot, can therefore exceed the peer's limit, and the client would fail the same way on every
reconnect. The host checks the size of outgoing messages and reports an error rather than sending one the peer will
reject. The host answers AHP [`ping`](https://microsoft.github.io/agent-host-protocol/draft/reference/common.html#ping)
even before `initialize`; WebSocket ping and pong frames from the libraries detect dead peers.

**Sample security (confirmed).** Bind the sample host to `127.0.0.1` by default and exercise AHP's
[`authenticate` flow](https://microsoft.github.io/agent-host-protocol/draft/specification/authentication.html).
That flow protects agent use after the socket opens; it does not gate the socket itself. The AHP transport page
says hosts that need to gate the connection should do so during the WebSocket upgrade; the sample deliberately has
no upgrade-time gate. Do not put tokens in URLs or query strings. VS Code's local endpoint can send a connection
token as a `tkn` query parameter
([endpoint notes](https://github.com/microsoft/vscode/blob/1f08f96634cf50b6cb6377b259a990298902bbb5/src/vs/platform/agentHost/LOCAL_ENDPOINT.md#connecting));
this ADR does not adopt that.

### Consequences

- Good: Protocol behavior is tested once, without sockets, and shared by host and client.
- Good: The host fits apps that already use FastAPI or Starlette.
- Bad: Hosts that do not use ASGI need their own adapter around the core.
- Bad: Two WebSocket libraries to track for updates.

## Validation

Run in-memory tests for request matching, message order (a snapshot response before the notifications that follow
it), JSON-RPC errors, and cleanup of pending requests on close. Over a real local socket, check text-only framing,
one message per frame, binary rejection, the size limit, and that closing releases subscriptions. Connect VS Code to
the sample host at `ws://127.0.0.1:<port>`, negotiate a 1.x version, and check that an offer with no compatible
version gets `-32005`. Record the GitHub Copilot app's behavior when the demo runs.

## Open Questions

1. **Message size limit.** What maximum should the host and client use, and should it be configurable? When a
   snapshot response would exceed it, should the host fail the request or trim what it sends?
2. **Browser origins.** Binding to `127.0.0.1` does not stop a web page in a local browser from opening a socket.
   Should the sample host reject unexpected `Origin` headers? The value VS Code sends is not verified.
3. **Socket-level gate.** Should the SDK offer an optional upgrade-time check for hosts that need one beyond the
   sample? VS Code's client uses the browser `WebSocket` API, which cannot set custom headers, so a header check
   would block it; options a browser can satisfy include an `Origin` allow-list, a `Sec-WebSocket-Protocol` value,
   or a cookie.
4. **Packaging.** Should Starlette and `websockets` be optional extras (for example, `agent-framework-ahp[host]`
   and `[client]`) or separate packages? See the [integration ADR](https://github.com/jpalvarezl/agent-framework/issues/8).
5. **GitHub Copilot app.** Which address, versions, and auth does it use when connecting?
