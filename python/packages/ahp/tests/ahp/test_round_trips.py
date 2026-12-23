# Copyright (c) Microsoft. All rights reserved.

"""Run the official AHP round-trip fixtures through the codec.

The fixtures are not stored in this repository. Set ``AHP_ROUND_TRIPS_DIR`` to the ``types/test-cases/round-trips``
directory of microsoft/agent-host-protocol at the pinned commit (see the package ``AGENTS.md``). Without it, these
tests are skipped. With it, a wrong or incomplete directory fails ``test_fixture_corpus_matches_the_pin``.

Each fixture's ``input`` is decoded as its ``type`` and re-encoded; the result must equal ``acceptableOutputs[0]``
exactly, including key presence and integer versus decimal numbers.
"""

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from agent_framework_ahp import decode_as, decode_jsonrpc_message, encode_json, wire

FIXTURES_ENV = "AHP_ROUND_TRIPS_DIR"
EXPECTED_FIXTURE_COUNT = 149
# Digest of the round-trip fixtures at microsoft/agent-host-protocol 47e5e83367002182b13cbd5acb6587790edda77a.
EXPECTED_CORPUS_SHA256 = "c07e04cc33c79339fc5050b0442ce7502b8e61b957b610e011d0de116e720e19"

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


def _load_fixtures() -> list[tuple[str, dict[str, Any]]]:
    if not FIXTURES_DIR:
        return []
    return [
        (path.name, json.loads(path.read_text(encoding="utf-8"))) for path in sorted(Path(FIXTURES_DIR).glob("*.json"))
    ]


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def _corpus_digest(fixtures: list[tuple[str, dict[str, Any]]]) -> str:
    """Hash file names and parsed contents, so line-ending conversion by git does not change the result."""
    digest = hashlib.sha256()
    for file_name, fixture in fixtures:
        digest.update(f"{file_name}\n{_canonical(fixture)}\n".encode())
    return digest.hexdigest()


FIXTURES = _load_fixtures()
CASES = [
    pytest.param(
        fixture,
        id=file_name.removesuffix(".json"),
        marks=[pytest.mark.xfail(reason=f"{reason} ({_GAPS_ISSUE})", strict=True)]
        if (reason := EXPECTED_FAILURES.get(fixture["name"]))
        else [],
    )
    for file_name, fixture in FIXTURES
]


def test_fixture_corpus_matches_the_pin() -> None:
    assert len(FIXTURES) == EXPECTED_FIXTURE_COUNT, f"{FIXTURES_ENV} does not point at the pinned round-trip corpus"
    assert _corpus_digest(FIXTURES) == EXPECTED_CORPUS_SHA256, "the fixtures differ from the pinned commit"


@pytest.mark.parametrize("fixture", CASES)
def test_round_trip(fixture: dict[str, Any]) -> None:
    assert len(fixture["acceptableOutputs"]) == 1

    if fixture["type"] == "JsonRpcMessage":
        decoded = decode_jsonrpc_message(fixture["input"])
    else:
        decoded = decode_as(getattr(wire, fixture["type"]), fixture["input"])

    assert _canonical(json.loads(encode_json(decoded))) == _canonical(fixture["acceptableOutputs"][0])
