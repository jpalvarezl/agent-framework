# agent-framework-ahp

Python wire models, codec, state reducers, and JSON-RPC over WebSocket for the [Agent Host Protocol (AHP)](https://microsoft.github.io/agent-host-protocol/draft/specification/overview.html).
AHP hosts and clients share this package. It does not depend on the Agent Framework agent runtime.

> This package is alpha. Reducers cover the root agent catalog, session readiness and default-chat routing, and
> basic streamed chat turns. The shared JSON-RPC transport is included. Host state and agent integration are not
> part of it yet.

```bash
pip install agent-framework-ahp --pre
# WebSocket host adapter (Starlette) and client (websockets):
pip install "agent-framework-ahp[host,client]" --pre
```

## Usage

```python
import json

from agent_framework_ahp import decode, encode_json
from agent_framework_ahp.wire import ActionEnvelope, UnknownAction

envelope = decode(
    ActionEnvelope,
    json.loads('{"channel": "ahp-session:/s1", "action": {"type": "session/titleChanged", "title": "x"}, "serverSeq": 7}'),
)
assert not isinstance(envelope.action, UnknownAction)
print(encode_json(envelope))
# {"channel":"ahp-session:/s1","action":{"type":"session/titleChanged","title":"x"},"serverSeq":7}
```

- `decode(Model, data)` validates parsed JSON strictly. An explicit `null` is rejected unless the schema allows it.
- `encode(value)` and `encode_json(value)` write only the fields that were set, use wire names, and write whole
  numbers without `.0`.
- `decode_jsonrpc_message(data)` decodes a JSON-RPC 2.0 request, notification, success response, or error response.
- `StateAction` and `ChatAction` values with an unrecognized `type` decode to `UnknownAction` and re-encode unchanged.
- `reduce_root`, `reduce_session`, and `reduce_chat` take the corresponding decoded state and an action (for example
  `envelope.action`). They return the next state without modifying the inputs. Unsupported actions return the
  original state; treat state and action values as read-only because the result may share unchanged values.

## JSON-RPC transport

`JsonRpcPeer` runs JSON-RPC 2.0 over any `MessageConnection` (send text, receive text, close). It assigns request
ids, matches responses, dispatches requests and notifications to handlers by method name, never replies to
notifications, and fails pending requests when the connection closes. It handles incoming messages one at a time in
order, so a handler must not wait for a response from the other side.

```python
from agent_framework_ahp import JsonRpcPeer
from agent_framework_ahp.websockets import connect_websocket

async with await connect_websocket("ws://127.0.0.1:8080/ahp") as connection, JsonRpcPeer(connection) as peer:
    result = await peer.request("initialize", params)
```

- `agent_framework_ahp.starlette.create_websocket_endpoint(handler)` mounts a host endpoint in a Starlette or FastAPI
  app (`[host]` extra). `agent_framework_ahp.websockets.connect_websocket(uri)` opens a client connection
  (`[client]` extra). Both send text frames only, one message per frame, and close with 1003 on a binary frame.
- `max_message_size` defaults to 16 MiB. Outgoing messages over the limit are not sent; incoming ones close the
  connection with 1009. Set the ASGI server's limit (Uvicorn's `ws_max_size`) to at least the same value.
- `negotiate_protocol_version(offered)` picks the highest offered 1.x version. When it returns `None`, raise
  `unsupported_protocol_version_error()` (`-32005`) from the `initialize` handler and close the connection.
- `create_memory_connection_pair()` connects two peers in memory, for tests.

## Source

The models in `agent_framework_ahp.wire` are generated from the
[AHP JSON Schemas at 47e5e83](https://github.com/microsoft/agent-host-protocol/tree/47e5e83367002182b13cbd5acb6587790edda77a/schema)
(protocol 1.2.0). See [AGENTS.md](AGENTS.md) for how to regenerate them.
