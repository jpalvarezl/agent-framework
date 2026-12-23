# Copyright (c) Microsoft. All rights reserved.

"""Pure state transitions for the initial AHP host and client scope."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from .wire import (
    ActiveTurn,
    ChatDeltaAction,
    ChatErrorAction,
    ChatResponsePartAction,
    ChatState,
    ChatTurnCancelledAction,
    ChatTurnCompleteAction,
    ChatTurnStartedAction,
    ErrorResponsePart,
    MarkdownResponsePart,
    MaterializedTurn,
    ResponsePart,
    RootAgentsChangedAction,
    RootState,
    SessionChatAddedAction,
    SessionChatRemovedAction,
    SessionCreationFailedAction,
    SessionDefaultChatChangedAction,
    SessionLifecycle,
    SessionReadyAction,
    SessionState,
    SessionStatus,
    StateAction,
    StringOrMarkdown,
    ToolCallCancellationReason,
    ToolCallCancelledState,
    ToolCallCompletedState,
    ToolCallResponsePart,
    ToolCallState,
    ToolCallStreamingState,
    TurnState,
)

_IDLE = 1
_ERROR = 2
_IN_PROGRESS = 8
_INPUT_NEEDED = 24
_IS_READ = 32
_ACTIVITY_MASK = _IDLE | _ERROR | _INPUT_NEEDED


def reduce_root(state: RootState, action: StateAction) -> RootState:
    """Apply an agent catalog update to decoded root state; ignore unsupported actions.

    The result may share unchanged values with the input state and action. Treat them as read-only.
    """
    if isinstance(action, RootAgentsChangedAction):
        return state.model_copy(update={"agents": action.agents})
    return state


def reduce_session(state: SessionState, action: StateAction) -> SessionState:
    """Apply lifecycle and default-chat routing updates to decoded session state.

    Unsupported actions are ignored. The result may share unchanged values with the input state and action.
    """
    if isinstance(action, SessionReadyAction):
        return state.model_copy(update={"lifecycle": SessionLifecycle("ready")})
    if isinstance(action, SessionCreationFailedAction):
        return state.model_copy(update={"lifecycle": SessionLifecycle("failed"), "creationError": action.error})
    if isinstance(action, SessionChatAddedAction):
        chats = list(state.chats)
        for index, chat in enumerate(chats):
            if chat.resource == action.summary.resource:
                chats[index] = action.summary
                break
        else:
            chats.append(action.summary)
        return state.model_copy(update={"chats": chats})
    if isinstance(action, SessionChatRemovedAction):
        chats = [chat for chat in state.chats if chat.resource != action.chat]
        if len(chats) == len(state.chats):
            return state
        if state.defaultChat != action.chat:
            return state.model_copy(update={"chats": chats})
        # AHP omits cleared optional fields; the pinned fixtures' explicit null means "absent".
        updated = state.model_copy(update={"chats": chats, "defaultChat": None})
        updated.model_fields_set.discard("defaultChat")
        return updated
    if isinstance(action, SessionDefaultChatChangedAction):
        if state.defaultChat == action.defaultChat:
            return state
        updated = state.model_copy(update={"defaultChat": action.defaultChat})
        if action.defaultChat is None:
            updated.model_fields_set.discard("defaultChat")
        return updated
    return state


def _start_turn(state: ChatState, action: ChatTurnStartedAction) -> ChatState:
    started = state.model_copy(
        update={
            "activeTurn": ActiveTurn(
                id=action.turnId, startedAt=action.startedAt, message=action.message, responseParts=[]
            ),
            "status": SessionStatus((state.status.root & ~(_ACTIVITY_MASK | _IS_READ)) | _IN_PROGRESS),
            "modifiedAt": action.startedAt,
        }
    )
    if action.queuedMessageId is not None:
        if state.queuedMessages:
            remaining = [entry for entry in state.queuedMessages if entry.id != action.queuedMessageId]
            if len(remaining) != len(state.queuedMessages):
                started.queuedMessages = remaining or None
                if not remaining:
                    started.model_fields_set.discard("queuedMessages")
        if state.steeringMessage is not None and state.steeringMessage.id == action.queuedMessageId:
            started.steeringMessage = None
            started.model_fields_set.discard("steeringMessage")
    return started


def _finish_turn(
    state: ChatState, turn: ActiveTurn, action: ChatTurnCompleteAction | ChatTurnCancelledAction | ChatErrorAction
) -> ChatState:
    outcome: Literal["complete", "cancelled", "error"]
    duration = max(0, action.duration)
    parts = [_skip_unfinished_tool_call(part) for part in turn.responseParts]
    if isinstance(action, ChatErrorAction):
        outcome = "error"
        parts.append(ResponsePart(action.part))
    elif isinstance(action, ChatTurnCancelledAction):
        outcome = "cancelled"
    else:
        outcome = "complete"

    completed = MaterializedTurn(
        id=turn.id,
        startedAt=turn.startedAt,
        duration=duration,
        message=turn.message,
        responseParts=parts,
        state=TurnState(outcome),
    )
    if turn.usage is not None:
        completed.usage = turn.usage

    status = _ERROR if outcome == "error" else _IDLE
    updated = state.model_copy(
        update={
            "activeTurn": None,
            "turns": [*state.turns, completed],
            "status": SessionStatus((state.status.root & ~_ACTIVITY_MASK) | status),
            "modifiedAt": _turn_end_timestamp(turn.startedAt, duration),
        }
    )
    updated.model_fields_set.discard("activeTurn")
    return updated


def _skip_unfinished_tool_call(part: ResponsePart) -> ResponsePart:
    """A finished turn cannot leave a tool call in progress, so cancel any that are unfinished as skipped."""
    if not isinstance(part.root, ToolCallResponsePart):
        return part
    call = part.root.toolCall.root
    if isinstance(call, (ToolCallCompletedState, ToolCallCancelledState)):
        return part
    fields: dict[str, Any] = {
        "toolCallId": call.toolCallId,
        "toolName": call.toolName,
        "displayName": call.displayName,
        "intention": call.intention,
        "contributor": call.contributor,
        "field_meta": call.field_meta,
        "invocationMessage": call.invocationMessage or StringOrMarkdown(""),
    }
    if not isinstance(call, ToolCallStreamingState):
        fields["toolInput"] = call.toolInput
    cancelled = ToolCallCancelledState(
        status="cancelled",
        reason=ToolCallCancellationReason("skipped"),
        **{name: value for name, value in fields.items() if value is not None},
    )
    return ResponsePart(part.root.model_copy(update={"toolCall": ToolCallState(cancelled)}))


def _turn_end_timestamp(started_at: str, duration: float) -> str:
    # ISO 8601 permits 24:00:00 for the end of a day, but datetime only accepts 00:00:00.
    midnight = re.sub(r"(?<=T)24(?=:00:00(?:[.,]0+)?(?:Z|[+-][0-9]{2}(?::?[0-9]{2})?)?$)", "00", started_at)
    start = datetime.fromisoformat(midnight)
    if start.tzinfo is None:
        # A timestamp without an offset must not depend on the replaying machine's time zone.
        start = start.replace(tzinfo=UTC)
    elapsed = timedelta(days=int(midnight != started_at), milliseconds=duration)
    return (start.astimezone(UTC) + elapsed).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def reduce_chat(state: ChatState, action: StateAction) -> ChatState:
    """Apply a turn start, streamed response, or terminal action to decoded chat state.

    Unsupported actions and updates to a nonmatching turn or text part are ignored.
    The result may share unchanged values with the input state and action.
    """
    if isinstance(action, ChatTurnStartedAction):
        return _start_turn(state, action)
    turn = state.activeTurn
    if (
        not isinstance(
            action,
            (ChatResponsePartAction, ChatDeltaAction, ChatTurnCompleteAction, ChatTurnCancelledAction, ChatErrorAction),
        )
        or turn is None
        or turn.id != action.turnId
    ):
        return state

    if isinstance(action, ChatResponsePartAction):
        if isinstance(action.part.root, ErrorResponsePart):
            return state
        parts = [*turn.responseParts, action.part]
    elif isinstance(action, ChatDeltaAction):
        for index, part in enumerate(turn.responseParts):
            text = part.root
            if isinstance(text, MarkdownResponsePart) and text.id == action.partId:
                parts = list(turn.responseParts)
                parts[index] = ResponsePart(text.model_copy(update={"content": text.content + action.content}))
                break
        else:
            return state
    else:
        return _finish_turn(state, turn, action)
    return state.model_copy(update={"activeTurn": turn.model_copy(update={"responseParts": parts})})
