# Copyright (c) Microsoft. All rights reserved.

"""AHP protocol version negotiation.

Follows the `versioning spec
<https://github.com/microsoft/agent-host-protocol/blob/47e5e83367002182b13cbd5acb6587790edda77a/docs/specification/versioning.md>`_
at the pinned revision: the host selects the highest offered version in a caret-compatible range of a supported
baseline. Unlike the upstream list, this package supports only the 1.x baselines because its wire models come from
the 1.2.0 schemas.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from ._errors import AhpRpcError

SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = ("1.2.0", "1.1.0", "1.0.0")
"""Protocol versions this package can speak, most preferred first. Clients offer this list in ``initialize``."""

UNSUPPORTED_PROTOCOL_VERSION_ERROR_CODE = -32005
"""The AHP ``UnsupportedProtocolVersion`` error code."""

_VERSION_PATTERN = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def _parse_version(version: str) -> tuple[int, int, int]:
    match = _VERSION_PATTERN.fullmatch(version)
    if match is None:
        raise ValueError(f"Invalid protocol version: {version!r}. Expected MAJOR.MINOR.PATCH.")
    return int(match[1]), int(match[2]), int(match[3])


def compare_protocol_versions(left: str, right: str) -> int:
    """Compare two ``MAJOR.MINOR.PATCH`` protocol versions.

    Returns:
        A negative number if ``left`` is older, zero if they are equal, and a positive number if ``left`` is newer.

    Raises:
        ValueError: A version is not a ``MAJOR.MINOR.PATCH`` string without leading zeros, prerelease, or build data.
    """
    left_parts, right_parts = _parse_version(left), _parse_version(right)
    return (left_parts > right_parts) - (left_parts < right_parts)


def _is_caret_compatible(version: tuple[int, int, int], baseline: tuple[int, int, int]) -> bool:
    major, minor, patch = version
    base_major, base_minor, base_patch = baseline
    return (
        major == base_major
        and (major > 0 or minor == base_minor)
        and (major > 0 or minor > 0 or patch == base_patch)
        and version >= baseline
    )


def negotiate_protocol_version(
    offered: Sequence[str],
    supported: Sequence[str] = SUPPORTED_PROTOCOL_VERSIONS,
) -> str | None:
    """Select the protocol version a host speaks on a connection.

    Picks the highest offered version that is caret-compatible with a supported baseline, regardless of offer order,
    and returns the exact offered string.

    Args:
        offered: ``InitializeParams.protocolVersions`` from the client.
        supported: The host's supported baselines.

    Returns:
        The selected version, or ``None`` when no offered version is compatible. The host must then reply with
        :func:`unsupported_protocol_version_error` and close the connection.

    Raises:
        ValueError: An offered or supported version is malformed.
    """
    baselines = [_parse_version(version) for version in supported]
    selected: str | None = None
    selected_parts: tuple[int, int, int] | None = None
    for version in offered:
        parts = _parse_version(version)
        if not any(_is_caret_compatible(parts, baseline) for baseline in baselines):
            continue
        if selected_parts is None or parts > selected_parts:
            selected, selected_parts = version, parts
    return selected


def unsupported_protocol_version_error(supported: Sequence[str] = SUPPORTED_PROTOCOL_VERSIONS) -> AhpRpcError:
    """Create the ``UnsupportedProtocolVersion`` (``-32005``) error for an ``initialize`` request.

    Args:
        supported: The versions to list in ``data.supportedVersions``.

    Returns:
        An error that a request handler raises to send the error response.
    """
    return AhpRpcError(
        UNSUPPORTED_PROTOCOL_VERSION_ERROR_CODE,
        "Unsupported protocol version.",
        data={"supportedVersions": list(supported)},
    )
