# Copyright (c) Microsoft. All rights reserved.

"""Run the official AHP round-trip fixtures through the codec.

The fixtures are not stored in this repository. Set ``AHP_ROUND_TRIPS_DIR`` to the ``types/test-cases/round-trips``
directory of microsoft/agent-host-protocol at the pinned commit (see the package ``AGENTS.md``). Without it, these
tests are skipped. With it, a wrong or incomplete directory fails ``test_fixture_corpus_matches_the_pin``.

Each fixture's ``input`` is decoded as its ``type`` and re-encoded; the result must equal ``acceptableOutputs[0]``
exactly, including key presence and integer versus decimal numbers.
"""

import json
import os
from pathlib import Path
from typing import Any

import pytest

from agent_framework_ahp import decode_as, decode_jsonrpc_message, encode_json, wire

FIXTURES_ENV = "AHP_ROUND_TRIPS_DIR"
EXPECTED_FIXTURE_COUNT = 149

_GAPS_ISSUE = "https://github.com/jpalvarezl/agent-framework/issues/24"
EXPECTED_FAILURES = {
    "customization-unknown-type-preserved": "an unknown Customization variant is not kept",
    "session-origin-unknown-kind-preserved": "an unknown SessionOrigin kind is not kept",
    "automation-target-unknown-kind-preserved": "an unknown AutomationTarget kind is not kept",
    "snapshot-unknown-state": "an unknown snapshot state loses its contents",
    "snapshot-unknown-state-lookalike": "an unknown snapshot state loses its contents",
    "partial-summary-all-null": "the schemas do not define PartialSessionSummary",
}

FIXTURES_DIR = os.environ.get(FIXTURES_ENV)

pytestmark = pytest.mark.skipif(not FIXTURES_DIR, reason=f"set {FIXTURES_ENV} to run the official AHP fixtures")


def _load_cases() -> list[Any]:
    if not FIXTURES_DIR:
        return []
    cases: list[Any] = []
    for path in sorted(Path(FIXTURES_DIR).glob("*.json")):
        fixture = json.loads(path.read_text(encoding="utf-8"))
        reason = EXPECTED_FAILURES.get(fixture["name"])
        marks = [pytest.mark.xfail(reason=f"{reason} ({_GAPS_ISSUE})", strict=True)] if reason else []
        cases.append(pytest.param(fixture, id=path.stem, marks=marks))
    return cases


CASES = _load_cases()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def test_fixture_corpus_matches_the_pin() -> None:
    assert len(CASES) == EXPECTED_FIXTURE_COUNT, f"{FIXTURES_ENV} does not point at the pinned round-trip corpus"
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
