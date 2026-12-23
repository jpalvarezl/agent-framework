# Copyright (c) Microsoft. All rights reserved.

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from agent_framework_ahp import (
    AHP_SOURCE_REVISION,
    JsonRpcErrorResponse,
    JsonRpcMessage,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcSuccessResponse,
    UnknownAction,
    decode,
    decode_as,
    decode_jsonrpc_message,
    encode,
    encode_json,
)
from agent_framework_ahp.wire import (
    ActionEnvelope,
    ChatState,
    ChatToolCallApprovedAction,
    ChatToolCallConfirmedAction,
    ChatToolCallDeniedAction,
    DeferredTurn,
    MaterializedTurn,
    RootAgentsChangedAction,
    SessionSummary,
    SessionTitleChangedAction,
    StateAction,
)

SESSION_SUMMARY: dict[str, Any] = {
    "resource": "ahp-session:/s1",
    "provider": "demo",
    "title": "Hello",
    "status": 1,
    "createdAt": "2024-01-01T00:00:00.001Z",
    "modifiedAt": "2024-01-01T00:00:00.002Z",
}


def round_trip(target: Any, data: Any) -> Any:
    return json.loads(encode_json(decode_as(target, data)))


def test_package_imports_without_agent_runtime() -> None:
    code = (
        "import sys, agent_framework_ahp, agent_framework_ahp.wire; "
        "print(sorted(m for m in sys.modules if m.split('.')[0] == 'agent_framework'))"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"


def test_generated_module_records_the_source_revision() -> None:
    generated = Path(__file__).parents[2] / "agent_framework_ahp" / "wire" / "_generated.py"
    header = generated.read_text(encoding="utf-8")[:1000]
    assert f"tree/{AHP_SOURCE_REVISION}/schema" in header
    assert "datamodel-code-generator 0.112.0" in header


def test_action_envelope_round_trips_with_whole_numbers_and_omitted_fields() -> None:
    data = {
        "channel": "ahp-session:/s1",
        "action": {"type": "session/titleChanged", "title": "x"},
        "serverSeq": 2148131814,
    }

    envelope = decode(ActionEnvelope, data)

    assert isinstance(envelope.action, SessionTitleChangedAction)
    assert encode_json(envelope) == (
        '{"channel":"ahp-session:/s1","action":{"type":"session/titleChanged","title":"x"},"serverSeq":2148131814}'
    )


def test_encode_writes_whole_floats_without_fraction_and_keeps_decimals() -> None:
    envelope = decode(
        ActionEnvelope,
        {"channel": "c", "action": {"type": "session/titleChanged", "title": "x"}, "serverSeq": 7.0},
    )
    assert encode(envelope)["serverSeq"] == 7
    assert isinstance(encode(envelope)["serverSeq"], int)

    turn = decode_as(
        MaterializedTurn,
        {
            "id": "t",
            "message": {"text": "m", "origin": {"kind": "user"}},
            "state": "complete",
            "responseParts": [],
            "duration": 1.5,
        },
    )
    assert encode(turn)["duration"] == 1.5


def test_explicit_null_is_rejected_where_the_schema_omits_fields() -> None:
    with pytest.raises(ValidationError, match="must be omitted instead of null"):
        decode(SessionSummary, {**SESSION_SUMMARY, "project": None})


@pytest.mark.parametrize("key", ["_meta", "field_meta"])
def test_explicit_null_is_rejected_by_wire_name_and_field_name(key: str) -> None:
    with pytest.raises(ValidationError, match="must be omitted instead of null"):
        decode_as(
            StateAction,
            {
                "type": "chat/toolCallConfirmed",
                "turnId": "t",
                "toolCallId": "c",
                "approved": False,
                "reason": "denied",
                key: None,
            },
        )


def test_strict_validation_rejects_coercible_values() -> None:
    with pytest.raises(ValidationError):
        decode(SessionSummary, {**SESSION_SUMMARY, "status": "1"})


def test_unknown_keys_are_dropped_from_ordinary_types() -> None:
    assert round_trip(SessionSummary, {**SESSION_SUMMARY, "future": {"nested": True}}) == SESSION_SUMMARY


def test_unknown_keys_are_kept_on_preserving_types() -> None:
    icon = {"src": "https://example.com/i.png", "theme": "light", "future": [1, 2]}
    data = {
        "type": "root/agentsChanged",
        "agents": [{"provider": "p", "displayName": "P", "description": "d", "models": [], "icons": [icon]}],
    }

    action = decode_as(StateAction, data)

    assert isinstance(action, RootAgentsChangedAction)
    assert round_trip(StateAction, data)["agents"][0]["icons"] == [icon]


def test_unknown_state_action_is_preserved_verbatim() -> None:
    data = {"type": "future/newAction", "foo": 42, "nested": {"a": [1.0, None]}}

    action = decode_as(StateAction, data)

    assert isinstance(action, UnknownAction)
    assert action.type == "future/newAction"
    assert round_trip(StateAction, data) == {"type": "future/newAction", "foo": 42, "nested": {"a": [1, None]}}


def test_unknown_action_inside_envelope_is_preserved() -> None:
    data = {"channel": "c", "action": {"type": "future/newAction", "foo": 1}, "serverSeq": 1}

    assert isinstance(decode(ActionEnvelope, data).action, UnknownAction)
    assert round_trip(ActionEnvelope, data) == data


def test_known_action_type_with_invalid_payload_does_not_fall_back() -> None:
    with pytest.raises(ValidationError):
        decode_as(StateAction, {"type": "session/titleChanged", "title": 5})
    with pytest.raises(ValidationError):
        decode_as(StateAction, {"type": 5})


def test_unknown_action_cannot_shadow_a_known_type() -> None:
    with pytest.raises(ValidationError):
        decode_as(StateAction, UnknownAction(type="session/titleChanged"))


def test_action_instances_are_accepted() -> None:
    action = SessionTitleChangedAction(type="session/titleChanged", title="x")
    envelope = ActionEnvelope(channel="c", action=action, serverSeq=1)  # type: ignore[arg-type]

    assert envelope.action is action
    with pytest.raises(ValidationError):
        decode_as(StateAction, decode(SessionSummary, SESSION_SUMMARY))


def test_actions_sharing_a_type_route_to_the_matching_variant() -> None:
    base = {"type": "chat/toolCallConfirmed", "turnId": "t", "toolCallId": "c"}

    approved = decode_as(StateAction, {**base, "approved": True, "confirmed": "user-action"})
    denied = decode_as(StateAction, {**base, "approved": False, "reason": "denied"})

    assert isinstance(approved, ChatToolCallApprovedAction)
    assert isinstance(denied, ChatToolCallDeniedAction)


def test_union_wrapper_action_instances_are_unwrapped() -> None:
    wrapper = decode(
        ChatToolCallConfirmedAction,
        {"type": "chat/toolCallConfirmed", "turnId": "t", "toolCallId": "c", "approved": False, "reason": "denied"},
    )

    envelope = ActionEnvelope(channel="c", action=wrapper, serverSeq=1)  # type: ignore[arg-type]

    assert isinstance(envelope.action, ChatToolCallDeniedAction)
    assert encode(envelope)["action"]["approved"] is False


def test_turns_route_by_is_deferred() -> None:
    deferred = {
        "id": "t1",
        "message": {"text": "a", "origin": {"kind": "user"}},
        "state": "cancelled",
        "isDeferred": True,
    }
    materialized = {
        "id": "t2",
        "message": {"text": "b", "origin": {"kind": "user"}},
        "state": "complete",
        "responseParts": [],
    }
    data = {
        "resource": "ahp-chat:/c1",
        "title": "T",
        "status": 1,
        "modifiedAt": "2026-01-01T00:00:00Z",
        "turns": [deferred, materialized],
    }

    chat = decode(ChatState, data)

    assert [type(turn) for turn in chat.turns] == [DeferredTurn, MaterializedTurn]
    assert round_trip(ChatState, data) == data


@pytest.mark.parametrize(
    ("message", "expected_type"),
    [
        ({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, JsonRpcRequest),
        ({"jsonrpc": "2.0", "method": "action", "params": {"a": 1}}, JsonRpcNotification),
        ({"jsonrpc": "2.0", "id": "x", "result": None}, JsonRpcSuccessResponse),
        ({"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "x"}}, JsonRpcErrorResponse),
        ({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse"}}, JsonRpcErrorResponse),
    ],
)
def test_jsonrpc_messages_round_trip(message: dict[str, Any], expected_type: type) -> None:
    decoded = decode_jsonrpc_message(message)

    assert type(decoded) is expected_type
    assert encode(decoded) == message


@pytest.mark.parametrize(
    "message",
    [
        {"jsonrpc": "2.0", "id": 1, "method": "m", "params": None},
        {"jsonrpc": "1.0", "id": 1, "method": "m"},
        {"jsonrpc": "2.0", "id": True, "method": "m"},
    ],
)
def test_invalid_jsonrpc_messages_are_rejected(message: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        decode_jsonrpc_message(message)
    with pytest.raises(ValidationError):
        decode_as(JsonRpcMessage, message)


def test_jsonrpc_message_alias_routes_like_decode_jsonrpc_message() -> None:
    request = {"jsonrpc": "2.0", "id": 1, "method": "m"}

    assert isinstance(decode_as(JsonRpcMessage, request), JsonRpcRequest)
    with pytest.raises(ValidationError):
        decode_as(JsonRpcMessage, {"jsonrpc": "2.0", "id": 1, "result": 1, "error": {"code": 1, "message": "x"}})


@pytest.mark.parametrize(
    "message",
    [[], {"jsonrpc": "2.0", "id": 1}, {"jsonrpc": "2.0", "id": 1, "result": 1, "error": {"code": 1, "message": "x"}}],
)
def test_non_jsonrpc_values_are_rejected(message: Any) -> None:
    with pytest.raises(ValueError, match="JSON-RPC"):
        decode_jsonrpc_message(message)
