# agent-framework-ahp

Python wire models, codec, and state reducers for the [Agent Host Protocol (AHP)](https://microsoft.github.io/agent-host-protocol/draft/specification/overview.html).
AHP hosts and clients share this package. It does not depend on the Agent Framework agent runtime.

> This package is alpha. Reducers cover the root agent catalog, session readiness and default-chat routing, and
> basic streamed chat turns. Transport and agent integration are not part of it yet.

```bash
pip install agent-framework-ahp --pre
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

## Source

The models in `agent_framework_ahp.wire` are generated from the
[AHP JSON Schemas at 47e5e83](https://github.com/microsoft/agent-host-protocol/tree/47e5e83367002182b13cbd5acb6587790edda77a/schema)
(protocol 1.2.0). See [AGENTS.md](AGENTS.md) for how to regenerate them.
