# Copyright (c) Microsoft. All rights reserved.

"""The message connection interface that the JSON-RPC peer runs on, and an in-memory implementation."""

from __future__ import annotations

import asyncio
from typing import Protocol, runtime_checkable

from ._errors import AhpConnectionClosedError

DEFAULT_MAX_MESSAGE_SIZE = 16 * 1024 * 1024
"""The default maximum size, in UTF-8 bytes, of one JSON-RPC message in either direction."""

CLOSE_NORMAL = 1000
CLOSE_UNSUPPORTED_DATA = 1003
CLOSE_MESSAGE_TOO_BIG = 1009


@runtime_checkable
class MessageConnection(Protocol):
    """A reliable, ordered, bidirectional connection that carries one complete text message per send.

    Over WebSocket, each message is one text frame.
    """

    async def send_text(self, text: str) -> None:
        """Send one complete message.

        Raises:
            AhpConnectionClosedError: The connection is closed.
        """
        ...

    async def receive_text(self) -> str:
        """Wait for the next complete message.

        Raises:
            AhpConnectionClosedError: The connection closed, either side closed it or the peer broke a framing rule.
        """
        ...

    async def close(self, code: int = CLOSE_NORMAL, reason: str = "") -> None:
        """Close the connection. Closing an already closed connection does nothing."""
        ...


class _MemoryConnection:
    def __init__(self) -> None:
        self._inbox: asyncio.Queue[str | None] = asyncio.Queue()
        self._remote: _MemoryConnection | None = None
        self._closed = False
        self._drained = False
        self.close_code: int | None = None

    @classmethod
    def create_pair(cls) -> tuple[_MemoryConnection, _MemoryConnection]:
        first, second = cls(), cls()
        first._remote, second._remote = second, first
        return first, second

    async def send_text(self, text: str) -> None:
        if self._closed or self._remote is None or self._remote._closed:
            raise AhpConnectionClosedError(code=self.close_code)
        self._remote._inbox.put_nowait(text)

    async def receive_text(self) -> str:
        # Messages queued before the close are still delivered, up to the close marker.
        if self._drained:
            raise AhpConnectionClosedError(code=self.close_code)
        text = await self._inbox.get()
        # This side may have closed while the receive was waiting.
        if text is None or self._drained:
            self._drained = True
            raise AhpConnectionClosedError(code=self.close_code)
        return text

    async def close(self, code: int = CLOSE_NORMAL, reason: str = "") -> None:
        # The closing side stops receiving now; the other side still gets messages queued before the close.
        self._drained = True
        for side in (self, self._remote):
            if side is not None and not side._closed:
                side._closed = True
                side.close_code = code
                side._inbox.put_nowait(None)


def create_memory_connection_pair() -> tuple[MessageConnection, MessageConnection]:
    """Create two connected in-memory connections, for running a host and a client in one process without sockets.

    Messages sent on one side are received, in order, on the other. Closing either side closes both.
    """
    return _MemoryConnection.create_pair()
