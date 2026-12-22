# Copyright (c) Microsoft. All rights reserved.

"""Run the upstream AHP round-trip fixtures through the codec.

Each fixture's ``input`` is decoded as its ``type`` and re-encoded; the result must equal ``acceptableOutputs[0]``
exactly, including key presence and integer versus decimal numbers. See ``fixtures/README.md`` for the source.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from agent_framework_ahp import decode_as, decode_jsonrpc_message, encode_json, wire

FIXTURES = Path(__file__).parent / "fixtures" / "round_trips"

_GAPS_ISSUE = "https://github.com/jpalvarezl/agent-framework/issues/24"
EXPECTED_FAILURES = {
    "customization-unknown-type-preserved": "an unknown Customization variant is not kept",
    "session-origin-unknown-kind-preserved": "an unknown SessionOrigin kind is not kept",
    "automation-target-unknown-kind-preserved": "an unknown AutomationTarget kind is not kept",
    "snapshot-unknown-state": "an unknown snapshot state loses its contents",
    "snapshot-unknown-state-lookalike": "an unknown snapshot state loses its contents",
    "partial-summary-all-null": "the schemas do not define PartialSessionSummary",
}


def _load_cases() -> list[Any]:
    cases: list[Any] = []
    for path in sorted(FIXTURES.glob("*.json")):
        fixture = json.loads(path.read_text(encoding="utf-8"))
        reason = EXPECTED_FAILURES.get(fixture["name"])
        marks = [pytest.mark.xfail(reason=f"{reason} ({_GAPS_ISSUE})", strict=True)] if reason else []
        cases.append(pytest.param(fixture, id=path.stem, marks=marks))
    return cases


CASES = _load_cases()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def test_fixture_corpus_is_complete() -> None:
    assert len(CASES) == 149
    names = {case.values[0]["name"] for case in CASES}
    assert set(EXPECTED_FAILURES) <= names


@pytest.mark.parametrize("fixture", CASES)
def test_round_trip(fixture: dict[str, Any]) -> None:
    assert len(fixture["acceptableOutputs"]) == 1

    if fixture["type"] == "JsonRpcMessage":
        decoded = decode_jsonrpc_message(fixture["input"])
    else:
        decoded = decode_as(getattr(wire, fixture["type"]), fixture["input"])

    assert _canonical(json.loads(encode_json(decoded))) == _canonical(fixture["acceptableOutputs"][0])
