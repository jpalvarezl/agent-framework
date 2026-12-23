# Copyright (c) Microsoft. All rights reserved.

"""Connect to an AHP host over WebSocket with the ``websockets`` library.

Requires the ``client`` extra: ``pip install agent-framework-ahp[client]``. The connection reports a lost connection;
it does not reconnect.
"""

from __future__ import annotations

from types import TracebackType

from ._errors import AhpConnectionClosedError
from ._transport import CLOSE_NORMAL, CLOSE_UNSUPPORTED_DATA, DEFAULT_MAX_MESSAGE_SIZE

try:
    from websockets.asyncio.client import ClientConnection, connect
    from websockets.exceptions import ConnectionClosed
except ImportError as exc:  # pragma: no cover - depends on installed extras
    raise ImportError(
        "agent_framework_ahp.websockets requires websockets. Install it with: pip install agent-framework-ahp[client]"
    ) from exc

__all__ = ["WebSocketsConnection", "connect_websocket"]


class WebSocketsConnection:
    """A :class:`MessageConnection` over a ``websockets`` client connection.

    Each message is one text frame. A binary frame closes the connection with code 1003. Incoming messages larger
    than the connection's ``max_size`` close it with code 1009.
    """

    def __init__(self, websocket: ClientConnection) -> None:
        """Wrap an open client connection.

        Args:
            websocket: The connection. This object closes it when it closes.
        """
        self._websocket = websocket

    @property
    def close_code(self) -> int | None:
        """The WebSocket close code, once the connection has closed."""
        return self._websocket.close_code

    async def send_text(self, text: str) -> None:
        """Send one text frame."""
        try:
            await self._websocket.send(text)
        except ConnectionClosed as exc:
            raise AhpConnectionClosedError(code=_close_code(exc)) from exc

    async def receive_text(self) -> str:
        """Receive one text frame."""
        try:
            message = await self._websocket.recv()
        except ConnectionClosed as exc:
            raise AhpConnectionClosedError(code=_close_code(exc)) from exc
        if isinstance(message, bytes):
            await self.close(CLOSE_UNSUPPORTED_DATA, "AHP messages must be text frames.")
            raise AhpConnectionClosedError("Received a binary frame.", code=CLOSE_UNSUPPORTED_DATA)
        return message

    async def close(self, code: int = CLOSE_NORMAL, reason: str = "") -> None:
        """Close the WebSocket. Closing a closed connection does nothing."""
        await self._websocket.close(code, reason)

    async def __aenter__(self) -> WebSocketsConnection:
        """Return this connection."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the connection."""
        await self.close()


async def connect_websocket(uri: str, *, max_message_size: int = DEFAULT_MAX_MESSAGE_SIZE) -> WebSocketsConnection:
    """Open a WebSocket connection to an AHP host.

    Args:
        uri: The host's WebSocket URI, for example ``ws://127.0.0.1:8080/ahp``. Do not put tokens in the URI.

    Keyword Args:
        max_message_size: The maximum size, in bytes, of an incoming message. Larger messages close the
            connection with code 1009.

    Returns:
        The open connection. Close it, or use it as an async context manager.

    Examples:
        .. code-block:: python

            from agent_framework_ahp import JsonRpcPeer
            from agent_framework_ahp.websockets import connect_websocket

            async with await connect_websocket("ws://127.0.0.1:8080/ahp") as connection:
                async with JsonRpcPeer(connection) as peer:
                    await peer.request("ping")
    """
    websocket = await connect(uri, max_size=max_message_size)
    return WebSocketsConnection(websocket)


def _close_code(exc: ConnectionClosed) -> int | None:
    frame = exc.rcvd or exc.sent
    return frame.code if frame is not None else None
