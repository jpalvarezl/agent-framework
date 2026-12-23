# Copyright (c) Microsoft. All rights reserved.

"""Replay the pinned upstream AHP reducer fixtures from an external checkout."""

import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import pytest
from pydantic import ValidationError

from agent_framework_ahp import decode, decode_as, encode, reduce_chat, reduce_root, reduce_session
from agent_framework_ahp.wire import ChatState, RootState, SessionState, StateAction

# TODO: Decide where these manual tests should live and whether to run them in CI.
# https://github.com/jpalvarezl/agent-framework/issues/12
FIXTURES_ENV = "AHP_REDUCER_FIXTURES_DIR"
EXPECTED_FIXTURE_COUNT = 372
# File names and parsed contents at microsoft/agent-host-protocol 47e5e83367002182b13cbd5acb6587790edda77a (MIT).
EXPECTED_CORPUS_SHA256 = "2aa26d03ce57d0b751dc810a624b21a4ceb475ad9e480f3e27c4b62470942242"

SUPPORTED_ACTIONS = {
    "root": {"root/agentsChanged", "root/nonExistentAction"},
    "session": {
        "session/chatAdded",
        "session/chatRemoved",
        "session/creationFailed",
        "session/defaultChatChanged",
        "session/nonExistentAction",
        "session/ready",
    },
    "chat": {
        "chat/delta",
        "chat/error",
        "chat/responsePart",
        "chat/turnCancelled",
        "chat/turnComplete",
        "chat/turnStarted",
    },
}
EXPECTED_CODEC_FAILURES = {
    "103-delta-skips-parts-without-id.json": "the wire codec cannot decode an unknown response-part kind",
}

# The upstream fixtures use null for unset optional fields at these paths; the wire codec requires omission.
# Keep all other values intact, including nulls in open-ended payloads and list entries.
UNSET_FIELDS = {
    (): {"activeTurn", "defaultChat", "queuedMessages", "steeringMessage"},
    ("activeTurn",): {"usage"},
    ("turns", "[]"): {"usage"},
    ("activeTurn", "responseParts", "[]", "toolCall"): {"intention"},
    ("turns", "[]", "responseParts", "[]", "toolCall"): {"_meta", "contributor", "intention"},
}

FIXTURES_DIR = os.environ.get(FIXTURES_ENV)
pytestmark = pytest.mark.skipif(not FIXTURES_DIR, reason=f"set {FIXTURES_ENV} to run the official AHP reducer fixtures")
StateT = TypeVar("StateT", RootState, SessionState, ChatState)


def _load_fixtures() -> list[tuple[str, dict[str, Any]]]:
    if not FIXTURES_DIR:
        return []
    return [
        (path.name, json.loads(path.read_text(encoding="utf-8"))) for path in sorted(Path(FIXTURES_DIR).glob("*.json"))
    ]


def _defer_reason(fixture: dict[str, Any]) -> str | None:
    channel = fixture["reducer"]
    if channel not in SUPPORTED_ACTIONS:
        return f"unsupported reducer: {channel}"
    unsupported_actions = {action["type"] for action in fixture["actions"]} - SUPPORTED_ACTIONS[channel]
    if unsupported_actions:
        return f"unsupported actions: {', '.join(sorted(unsupported_actions))}"
    return None


def _case_marks(file_name: str, fixture: dict[str, Any]) -> list[pytest.MarkDecorator]:
    if reason := _defer_reason(fixture):
        return [pytest.mark.skip(reason=reason)]
    if reason := EXPECTED_CODEC_FAILURES.get(file_name):
        return [pytest.mark.xfail(reason=reason, raises=ValidationError, strict=True)]
    return []


def _omit_unset_fields(value: Any, path: tuple[str, ...] = ()) -> Any:
    if isinstance(value, dict):
        unset_fields = UNSET_FIELDS.get(path, set())
        return {
            key: _omit_unset_fields(child, (*path, key))
            for key, child in value.items()
            if child is not None or key not in unset_fields
        }
    if isinstance(value, list):
        return [_omit_unset_fields(child, (*path, "[]")) for child in value]
    return value


FIXTURES = _load_fixtures()
CASES = [
    pytest.param(fixture, id=file_name.removesuffix(".json"), marks=_case_marks(file_name, fixture))
    for file_name, fixture in FIXTURES
]


def test_fixture_corpus_matches_the_pin() -> None:
    assert len(FIXTURES) == EXPECTED_FIXTURE_COUNT, f"{FIXTURES_ENV} does not point at the pinned reducer corpus"
    digest = hashlib.sha256()
    for file_name, fixture in FIXTURES:
        digest.update(f"{file_name}\n{json.dumps(fixture, sort_keys=True)}\n".encode())
    assert digest.hexdigest() == EXPECTED_CORPUS_SHA256, "the reducer fixtures differ from the pinned commit"


def _replay(state_type: type[StateT], reducer: Callable[[StateT, StateAction], StateT], fixture: dict[str, Any]) -> Any:
    state = decode(state_type, _omit_unset_fields(fixture["initial"]))
    for action in fixture["actions"]:
        state = reducer(state, decode_as(StateAction, action))
    return encode(state)


@pytest.mark.parametrize("fixture", CASES)
def test_reducer_fixture(fixture: dict[str, Any]) -> None:
    match fixture["reducer"]:
        case "root":
            actual = _replay(RootState, reduce_root, fixture)
        case "session":
            actual = _replay(SessionState, reduce_session, fixture)
        case "chat":
            actual = _replay(ChatState, reduce_chat, fixture)
        case channel:
            pytest.fail(f"unexpected reducer: {channel}")
    assert actual == _omit_unset_fields(fixture["expected"])
