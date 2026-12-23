# Copyright (c) Microsoft. All rights reserved.

"""Serve AHP over WebSocket from a Starlette or FastAPI app.

Requires the ``host`` extra: ``pip install agent-framework-ahp[host]``. The app keeps its own routes, middleware, and
ASGI server; the ASGI server enforces its own incoming size limit (for Uvicorn, ``ws_max_size``), so set it to at
least ``max_message_size``.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from ._errors import AhpConnectionClosedError
from ._transport import (
    CLOSE_MESSAGE_TOO_BIG,
    CLOSE_NORMAL,
    CLOSE_UNSUPPORTED_DATA,
    DEFAULT_MAX_MESSAGE_SIZE,
    MessageConnection,
)

try:
    from starlette.websockets import WebSocket, WebSocketDisconnect
except ImportError as exc:  # pragma: no cover - depends on installed extras
    raise ImportError(
        "agent_framework_ahp.starlette requires Starlette. Install it with: pip install agent-framework-ahp[host]"
    ) from exc

logger = logging.getLogger(__name__)

__all__ = ["StarletteWebSocketConnection", "create_websocket_endpoint"]


class StarletteWebSocketConnection:
    """A :class:`MessageConnection` over an accepted Starlette WebSocket.

    Each message is one text frame. A binary frame closes the connection with code 1003, and an incoming message
    larger than ``max_message_size`` closes it with code 1009.
    """

    def __init__(self, websocket: WebSocket, *, max_message_size: int = DEFAULT_MAX_MESSAGE_SIZE) -> None:
        """Wrap an accepted WebSocket.

        Args:
            websocket: The WebSocket, after ``accept()``. The connection closes it when the connection closes.

        Keyword Args:
            max_message_size: The maximum size, in UTF-8 bytes, of an incoming message.
        """
        self._websocket = websocket
        self._max_message_size = max_message_size
        self._closed = False
        self.close_code: int | None = None

    async def send_text(self, text: str) -> None:
        """Send one text frame."""
        if self._closed:
            raise AhpConnectionClosedError(code=self.close_code)
        try:
            await self._websocket.send_text(text)
        except (WebSocketDisconnect, RuntimeError, OSError) as exc:
            self._closed = True
            raise AhpConnectionClosedError(code=getattr(exc, "code", None)) from exc

    async def receive_text(self) -> str:
        """Receive one text frame."""
        if self._closed:
            raise AhpConnectionClosedError(code=self.close_code)
        try:
            message = await self._websocket.receive()
        except RuntimeError as exc:
            self._closed = True
            raise AhpConnectionClosedError(code=self.close_code) from exc
        if message["type"] == "websocket.disconnect":
            self._closed = True
            self.close_code = message.get("code", CLOSE_NORMAL)
            raise AhpConnectionClosedError(code=self.close_code)
        text = message.get("text")
        if text is None:
            await self.close(CLOSE_UNSUPPORTED_DATA, "AHP messages must be text frames.")
            raise AhpConnectionClosedError("Received a binary frame.", code=CLOSE_UNSUPPORTED_DATA)
        if len(text.encode("utf-8")) > self._max_message_size:
            await self.close(CLOSE_MESSAGE_TOO_BIG, "Message too big.")
            raise AhpConnectionClosedError("Received a message that is too big.", code=CLOSE_MESSAGE_TOO_BIG)
        return text

    async def close(self, code: int = CLOSE_NORMAL, reason: str = "") -> None:
        """Close the WebSocket. Closing a closed connection does nothing."""
        if self._closed:
            return
        self._closed = True
        self.close_code = code
        try:
            await self._websocket.close(code, reason)
        except (WebSocketDisconnect, RuntimeError, OSError):
            logger.debug("The WebSocket was already closed.")


def create_websocket_endpoint(
    handler: Callable[[MessageConnection], Awaitable[None]],
    *,
    max_message_size: int = DEFAULT_MAX_MESSAGE_SIZE,
) -> Callable[[WebSocket], Awaitable[None]]:
    """Create a Starlette WebSocket endpoint that hands each connection to ``handler``.

    The endpoint accepts the upgrade, calls ``handler`` once per connection, and closes the socket when ``handler``
    returns or raises. Release per-connection state, such as subscriptions, in ``handler`` before it returns.

    Args:
        handler: Runs one connection, typically by running a :class:`JsonRpcPeer` on it until it closes.

    Keyword Args:
        max_message_size: The maximum size, in UTF-8 bytes, of an incoming message.

    Returns:
        An endpoint for ``starlette.routing.WebSocketRoute`` or FastAPI's ``add_api_websocket_route``.

    Examples:
        .. code-block:: python

            from starlette.applications import Starlette
            from starlette.routing import WebSocketRoute

            from agent_framework_ahp import JsonRpcPeer
            from agent_framework_ahp.starlette import create_websocket_endpoint


            async def serve(connection):
                await JsonRpcPeer(connection, request_handlers=handlers).run()


            app = Starlette(routes=[WebSocketRoute("/ahp", create_websocket_endpoint(serve))])
    """

    async def endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        connection = StarletteWebSocketConnection(websocket, max_message_size=max_message_size)
        try:
            await handler(connection)
        finally:
            await connection.close()

    return endpoint
