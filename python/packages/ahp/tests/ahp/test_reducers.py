# Copyright (c) Microsoft. All rights reserved.

import pytest

from agent_framework_ahp import decode, decode_as, encode, reduce_chat, reduce_root, reduce_session
from agent_framework_ahp.wire import ChatState, RootState, SessionState, StateAction


@pytest.fixture
def session_state() -> SessionState:
    return decode(
        SessionState,
        {
            "provider": "demo",
            "title": "Session",
            "status": 8,
            "lifecycle": "creating",
            "activeClients": [],
            "chats": [],
        },
    )


@pytest.fixture
def chat_state() -> ChatState:
    return decode(
        ChatState,
        {
            "resource": "ahp-chat:/conversation",
            "title": "Conversation",
            "status": 97,
            "modifiedAt": "2026-03-01T10:00:00.000Z",
            "turns": [],
        },
    )


@pytest.fixture
def started_chat(chat_state: ChatState) -> ChatState:
    return reduce_chat(
        chat_state,
        decode_as(
            StateAction,
            {
                "type": "chat/turnStarted",
                "turnId": "current",
                "startedAt": "2026-03-01T12:00:00.125+02:00",
                "message": {"text": "Question", "origin": {"kind": "user"}, "customHint": "keep"},
            },
        ),
    )


def test_root_replaces_agent_catalog() -> None:
    previous = {"provider": "old", "displayName": "Old", "description": "", "models": []}
    agent = {"provider": "demo", "displayName": "Demo", "description": "Demo agent", "models": []}
    state = decode(RootState, {"agents": [previous], "activeSessions": 2})
    action = decode_as(StateAction, {"type": "root/agentsChanged", "agents": [agent]})

    assert encode(reduce_root(state, action)) == {"agents": [agent], "activeSessions": 2}
    assert encode(state) == {"agents": [previous], "activeSessions": 2}


def test_session_lifecycle_preserves_status(session_state: SessionState) -> None:
    ready = reduce_session(session_state, decode_as(StateAction, {"type": "session/ready"}))
    error = {"errorType": "startup", "message": "Provider unavailable"}
    failed = reduce_session(session_state, decode_as(StateAction, {"type": "session/creationFailed", "error": error}))

    assert ready.lifecycle.root == "ready"
    assert ready.status.root == 8
    assert failed.lifecycle.root == "failed"
    assert encode(failed)["creationError"] == error
    assert session_state.lifecycle.root == "creating"
    assert "creationError" not in encode(session_state)


def test_chat_added_replaces_existing_summary_in_place(session_state: SessionState) -> None:
    def summary(name: str, title: str) -> dict[str, object]:
        return {"resource": f"ahp-chat:/{name}", "title": title, "status": 1, "modifiedAt": "2026-03-01T10:00:00Z"}

    chats = [summary("a", "A"), summary("b", "B"), summary("c", "C")]
    state = decode(SessionState, {**encode(session_state), "chats": chats})
    before = encode(state)

    updated = reduce_session(
        state, decode_as(StateAction, {"type": "session/chatAdded", "summary": summary("b", "B renamed")})
    )

    assert encode(updated)["chats"] == [chats[0], summary("b", "B renamed"), chats[2]]
    assert encode(state) == before


def test_default_chat_can_be_selected_cleared_or_removed(session_state: SessionState) -> None:
    resource = "ahp-chat:/conversation"
    summary = {"resource": resource, "title": "First", "status": 1, "modifiedAt": "2026-03-01T10:00:00Z"}
    with_chat = reduce_session(session_state, decode_as(StateAction, {"type": "session/chatAdded", "summary": summary}))
    selected = reduce_session(
        with_chat, decode_as(StateAction, {"type": "session/defaultChatChanged", "defaultChat": resource})
    )
    cleared = reduce_session(selected, decode_as(StateAction, {"type": "session/defaultChatChanged"}))
    removed = reduce_session(selected, decode_as(StateAction, {"type": "session/chatRemoved", "chat": resource}))

    assert encode(selected)["defaultChat"] == resource
    assert encode(cleared)["chats"] == [summary]
    assert "defaultChat" not in encode(cleared)
    assert removed.chats == []
    assert "defaultChat" not in encode(removed)
    assert decode(SessionState, encode(cleared)).defaultChat is None
    assert decode(SessionState, encode(removed)).defaultChat is None
    assert session_state.chats == []


def test_chat_streams_text_and_finalizes_without_mutating_previous_state(
    chat_state: ChatState, started_chat: ChatState
) -> None:
    before = encode(started_chat)
    reply = decode_as(
        StateAction,
        {"type": "chat/responsePart", "turnId": "current", "part": {"kind": "markdown", "id": "p1", "content": "One"}},
    )
    with_part = reduce_chat(started_chat, reply)
    streaming = reduce_chat(
        with_part,
        decode_as(StateAction, {"type": "chat/delta", "turnId": "current", "partId": "p1", "content": " two"}),
    )
    completed = reduce_chat(
        streaming, decode_as(StateAction, {"type": "chat/turnComplete", "turnId": "current", "duration": 1500})
    )

    assert chat_state.activeTurn is None
    assert started_chat.status.root == 72  # Archived and in progress, no longer read.
    assert encode(started_chat) == before
    assert encode(with_part)["activeTurn"]["responseParts"] == [{"kind": "markdown", "id": "p1", "content": "One"}]
    assert encode(reply)["part"]["content"] == "One"
    assert encode(completed)["turns"] == [
        {
            "id": "current",
            "startedAt": "2026-03-01T12:00:00.125+02:00",
            "duration": 1500,
            "message": {"text": "Question", "origin": {"kind": "user"}, "customHint": "keep"},
            "responseParts": [{"kind": "markdown", "id": "p1", "content": "One two"}],
            "state": "complete",
        }
    ]
    assert completed.status.root == 65
    assert completed.modifiedAt == "2026-03-01T10:00:01.625Z"
    assert "activeTurn" not in encode(completed)
    assert streaming.activeTurn is not None
    assert streaming.turns == []


@pytest.mark.parametrize(
    ("queued_id", "expected_queue", "expected_steering"),
    [
        ("q-1", ["q-2"], "s-1"),
        ("s-1", ["q-1", "q-2"], None),
        ("missing", ["q-1", "q-2"], "s-1"),
        (None, ["q-1", "q-2"], "s-1"),
    ],
)
def test_turn_started_consumes_only_the_matching_pending_message(
    chat_state: ChatState, queued_id: str | None, expected_queue: list[str], expected_steering: str | None
) -> None:
    def pending(entry_id: str) -> dict[str, object]:
        return {"id": entry_id, "message": {"text": entry_id, "origin": {"kind": "user"}}}

    state = decode(
        ChatState,
        {**encode(chat_state), "queuedMessages": [pending("q-1"), pending("q-2")], "steeringMessage": pending("s-1")},
    )
    before = encode(state)
    action = {
        "type": "chat/turnStarted",
        "turnId": "next",
        "startedAt": "2026-03-01T10:00:00.000Z",
        "message": {"text": "Next", "origin": {"kind": "user"}},
        **({"queuedMessageId": queued_id} if queued_id is not None else {}),
    }

    encoded = encode(reduce_chat(state, decode_as(StateAction, action)))

    assert [entry["id"] for entry in encoded["queuedMessages"]] == expected_queue
    if expected_steering is None:
        assert "steeringMessage" not in encoded
    else:
        assert encoded["steeringMessage"]["id"] == expected_steering
    assert encode(state) == before
    assert encode(decode(ChatState, encoded)) == encoded


def test_turn_started_omits_queue_after_consuming_last_entry(chat_state: ChatState) -> None:
    entry = {"id": "q-1", "message": {"text": "Only", "origin": {"kind": "user"}}}
    state = decode(ChatState, {**encode(chat_state), "queuedMessages": [entry]})
    action = {
        "type": "chat/turnStarted",
        "turnId": "next",
        "startedAt": "2026-03-01T10:00:00.000Z",
        "message": entry["message"],
        "queuedMessageId": "q-1",
    }

    encoded = encode(reduce_chat(state, decode_as(StateAction, action)))

    assert "queuedMessages" not in encoded
    assert encode(state)["queuedMessages"] == [entry]
    assert decode(ChatState, encoded).queuedMessages is None


@pytest.mark.parametrize(
    ("action_type", "outcome", "status"),
    [("chat/turnCancelled", "cancelled", 65), ("chat/error", "error", 66)],
)
def test_chat_terminal_action_moves_active_turn_to_history(
    started_chat: ChatState, action_type: str, outcome: str, status: int
) -> None:
    error = {"kind": "error", "error": {"errorType": "provider", "message": "Unavailable"}, "resumable": True}
    action = {
        "type": action_type,
        "turnId": "current",
        "duration": 0,
        **({"part": error} if action_type == "chat/error" else {}),
    }

    result = reduce_chat(started_chat, decode_as(StateAction, action))

    assert result.activeTurn is None
    assert result.status.root == status
    assert encode(result)["turns"][0]["state"] == outcome
    assert encode(result)["turns"][0]["responseParts"] == ([error] if action_type == "chat/error" else [])


def test_chat_finishes_a_turn_started_at_end_of_day(chat_state: ChatState) -> None:
    started = reduce_chat(
        chat_state,
        decode_as(
            StateAction,
            {
                "type": "chat/turnStarted",
                "turnId": "midnight",
                "startedAt": "2026-03-01T24:00:00Z",
                "message": {"text": "Question", "origin": {"kind": "user"}},
            },
        ),
    )

    completed = reduce_chat(
        started, decode_as(StateAction, {"type": "chat/turnComplete", "turnId": "midnight", "duration": 250})
    )

    assert completed.modifiedAt == "2026-03-02T00:00:00.250Z"
    assert completed.activeTurn is None


def test_chat_turn_end_skips_unfinished_tool_calls_and_clamps_duration(started_chat: ChatState) -> None:
    common = {"toolName": "bash", "displayName": "Run"}
    finished = {**common, "toolCallId": "done", "status": "cancelled", "invocationMessage": "Ran", "reason": "denied"}
    parts = [
        {"kind": "toolCall", "toolCall": {**common, "toolCallId": "streaming", "status": "streaming"}},
        {
            "kind": "toolCall",
            "toolCall": {
                **common,
                "toolCallId": "running",
                "status": "running",
                "invocationMessage": "Running",
                "toolInput": "ls",
                "confirmed": "not-needed",
            },
        },
        {"kind": "toolCall", "toolCall": finished},
    ]
    with_tools = started_chat
    for part in parts:
        with_tools = reduce_chat(
            with_tools, decode_as(StateAction, {"type": "chat/responsePart", "turnId": "current", "part": part})
        )
    before = encode(with_tools)

    completed = reduce_chat(
        with_tools, decode_as(StateAction, {"type": "chat/turnComplete", "turnId": "current", "duration": -5})
    )

    turn = encode(completed)["turns"][0]
    assert [part["toolCall"] for part in turn["responseParts"]] == [
        {**common, "toolCallId": "streaming", "status": "cancelled", "invocationMessage": "", "reason": "skipped"},
        {
            **common,
            "toolCallId": "running",
            "status": "cancelled",
            "invocationMessage": "Running",
            "toolInput": "ls",
            "reason": "skipped",
        },
        finished,
    ]
    assert turn["duration"] == 0
    assert completed.modifiedAt == "2026-03-01T10:00:00.125Z"
    assert encode(with_tools) == before
    decode(ChatState, encode(completed))


def test_unsupported_actions_leave_state_unchanged(session_state: SessionState, chat_state: ChatState) -> None:
    root = decode(RootState, {"agents": []})
    assert reduce_root(root, decode_as(StateAction, {"type": "root/futureAction", "data": True})) is root
    assert reduce_session(session_state, decode_as(StateAction, {"type": "session/futureAction"})) is session_state
    assert reduce_chat(chat_state, decode_as(StateAction, {"type": "chat/futureAction"})) is chat_state
    assert reduce_chat(chat_state, decode_as(StateAction, {"type": "session/ready"})) is chat_state
    assert (
        reduce_session(
            session_state, decode_as(StateAction, {"type": "session/titleChanged", "title": "Not supported yet"})
        )
        is session_state
    )


@pytest.mark.parametrize(
    "action",
    [
        {"type": "chat/delta", "turnId": "current", "partId": "missing", "content": "No part"},
        {"type": "chat/turnComplete", "turnId": "other", "duration": 0},
        {
            "type": "chat/responsePart",
            "turnId": "current",
            "part": {"kind": "error", "error": {"errorType": "provider", "message": "Use chat/error instead"}},
        },
    ],
)
def test_inapplicable_chat_updates_are_no_ops(started_chat: ChatState, action: dict[str, object]) -> None:
    assert reduce_chat(started_chat, decode_as(StateAction, action)) is started_chat
