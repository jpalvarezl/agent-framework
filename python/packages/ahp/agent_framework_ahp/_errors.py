# Copyright (c) Microsoft. All rights reserved.

"""Errors raised by the AHP JSON-RPC peer and transports."""

from __future__ import annotations

from typing import Any


class AhpRpcError(Exception):
    """A JSON-RPC error.

    Request handlers raise it to send an error response with this code, message, and data.
    :meth:`JsonRpcPeer.request` raises it when the peer answers with an error response.
    """

    def __init__(self, code: int, message: str, *, data: Any = None) -> None:
        """Create a JSON-RPC error.

        Args:
            code: The JSON-RPC or AHP error code.
            message: A short description of the error.

        Keyword Args:
            data: Optional JSON-serializable details, sent as ``error.data``.
        """
        super().__init__(f"{message} (code {code})")
        self.code = code
        self.message = message
        self.data = data


class AhpConnectionClosedError(Exception):
    """The connection closed, so the message could not be sent or the response will not arrive."""

    def __init__(self, message: str = "The AHP connection is closed.", *, code: int | None = None) -> None:
        """Create the error.

        Args:
            message: A description of why the connection closed.

        Keyword Args:
            code: The WebSocket close code, when known.
        """
        super().__init__(message)
        self.code = code


class AhpMessageTooLargeError(ValueError):
    """An outgoing message is larger than the configured maximum message size."""

    def __init__(self, size: int, limit: int) -> None:
        """Create the error.

        Args:
            size: The encoded message size in bytes.
            limit: The maximum message size in bytes.
        """
        super().__init__(f"The message is {size} bytes, which exceeds the {limit}-byte limit.")
        self.size = size
        self.limit = limit
