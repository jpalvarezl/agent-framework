# Copyright (c) Microsoft. All rights reserved.

"""A JSON-RPC 2.0 peer that runs on any :class:`MessageConnection`.

The peer is shared by AHP hosts and clients. It encodes one JSON-RPC message per transport message, assigns request
ids and matches responses to them, dispatches incoming requests and notifications, and cleans up when the connection
closes. It does not know AHP methods; callers register handlers by method name.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from types import TracebackType
from typing import Any, cast

from pydantic import ValidationError

from ._codec import decode_jsonrpc_message, encode, encode_json
from ._errors import AhpConnectionClosedError, AhpMessageTooLargeError, AhpRpcError
from ._jsonrpc import (
    JsonRpcError,
    JsonRpcErrorResponse,
    JsonRpcId,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcSuccessResponse,
)
from ._transport import CLOSE_NORMAL, DEFAULT_MAX_MESSAGE_SIZE, MessageConnection

logger = logging.getLogger(__name__)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

RequestHandler = Callable[[Any], Awaitable[Any]]
"""Handles a request's ``params`` and returns its JSON-serializable ``result`` or a wire model."""

NotificationHandler = Callable[[Any], Awaitable[None]]
"""Handles a notification's ``params``."""


class JsonRpcPeer:
    """Send and receive JSON-RPC messages over a :class:`MessageConnection`.

    Incoming messages are handled one at a time, in the order received: a request or notification handler finishes
    before the next message is read. Handlers must therefore not wait for a response from the other side. Responses
    to this peer's requests are matched by id; pass ``on_result`` to :meth:`request` to apply a result, such as a
    snapshot, before any later notification is handled.

    Incoming messages are answered as JSON-RPC 2.0 requires: text that is not JSON gets ``-32700``, an invalid request
    gets ``-32600``, and an unknown method gets ``-32601``. Notifications never get a reply, and unknown notifications
    are ignored. Responses with unknown ids and malformed responses are logged and dropped.

    Examples:
        .. code-block:: python

            async with JsonRpcPeer(connection, request_handlers={"ping": handle_ping}) as peer:
                result = await peer.request("initialize", params)
    """

    def __init__(
        self,
        connection: MessageConnection,
        *,
        request_handlers: Mapping[str, RequestHandler] | None = None,
        notification_handlers: Mapping[str, NotificationHandler] | None = None,
        max_message_size: int = DEFAULT_MAX_MESSAGE_SIZE,
    ) -> None:
        """Create a peer. Call :meth:`run`, or use the peer as an async context manager, to start receiving.

        Args:
            connection: The connection to use. The peer closes it when the peer closes.

        Keyword Args:
            request_handlers: Handlers for incoming requests by method name. A handler raises :class:`AhpRpcError`
                to send an error response, or ``pydantic.ValidationError`` to send ``-32602`` (invalid params).
                Any other exception sends ``-32603`` (internal error).
            notification_handlers: Handlers for incoming notifications by method name. Exceptions are logged.
            max_message_size: The maximum size, in UTF-8 bytes, of an outgoing message. This does not limit
                incoming messages; the WebSocket adapters enforce that.

        Raises:
            ValueError: ``max_message_size`` is not positive.
        """
        if max_message_size <= 0:
            raise ValueError("max_message_size must be positive.")
        self._connection = connection
        self._request_handlers = dict(request_handlers or {})
        self._notification_handlers = dict(notification_handlers or {})
        self._max_message_size = max_message_size
        self._next_id = 1
        self._pending: dict[JsonRpcId, tuple[asyncio.Future[Any], Callable[[Any], Awaitable[None]] | None]] = {}
        self._send_lock = asyncio.Lock()
        self._closed = asyncio.Event()
        self._close_error: AhpConnectionClosedError | None = None
        self._run_task: asyncio.Task[None] | None = None

    @property
    def closed(self) -> bool:
        """Whether the connection has closed."""
        return self._closed.is_set()

    @property
    def close_error(self) -> AhpConnectionClosedError | None:
        """Why the connection closed, or ``None`` while it is open."""
        return self._close_error

    async def wait_closed(self) -> AhpConnectionClosedError:
        """Wait until the connection closes and return why it closed."""
        await self._closed.wait()
        return cast(AhpConnectionClosedError, self._close_error)

    async def __aenter__(self) -> JsonRpcPeer:
        """Start receiving messages in a background task."""
        if self._run_task is not None:
            raise RuntimeError("The peer is already running.")
        self._run_task = asyncio.create_task(self.run())
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the connection and stop receiving, cancelling any handler or ``on_result`` callback still running."""
        try:
            await self.close()
        finally:
            task = self._run_task
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    current = asyncio.current_task()
                    if current is not None and current.cancelling():
                        raise

    async def run(self) -> None:
        """Receive and handle messages until the connection closes.

        When the connection closes, every pending request fails with :class:`AhpConnectionClosedError`. Returns
        normally after a close; cancellation propagates.
        """
        try:
            while True:
                text = await self._connection.receive_text()
                await self._handle_text(text)
        except AhpConnectionClosedError as exc:
            self._mark_closed(exc)
        except BaseException:
            self._mark_closed(AhpConnectionClosedError("The AHP connection stopped receiving."))
            await self._connection.close()
            raise

    async def close(self, code: int = CLOSE_NORMAL, reason: str = "") -> None:
        """Close the connection and fail pending requests. Closing a closed peer does nothing."""
        await self._connection.close(code, reason)
        self._mark_closed(AhpConnectionClosedError(code=code))

    async def request(
        self,
        method: str,
        params: Any = None,
        *,
        on_result: Callable[[Any], Awaitable[None]] | None = None,
    ) -> Any:
        """Send a request and wait for its result.

        Args:
            method: The method name.
            params: A wire model, a dict, or ``None`` to omit ``params``.

        Keyword Args:
            on_result: Called with the result by the receive loop before it handles the next message. Use it when
                later notifications build on the result.

        Returns:
            The unparsed JSON ``result``. Decode it with ``decode`` or ``decode_as``.

        Raises:
            AhpRpcError: The peer answered with an error response.
            AhpConnectionClosedError: The connection closed before the response arrived.
            AhpMessageTooLargeError: The request is larger than ``max_message_size``; it was not sent.
        """
        self._raise_if_closed()
        request_id = self._next_id
        self._next_id += 1
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (future, on_result)
        try:
            await self._send(JsonRpcRequest(jsonrpc="2.0", id=request_id, method=method, **_params(params)))
            return await future
        finally:
            self._pending.pop(request_id, None)
            # When the send itself fails, nothing awaits the future; settle it so asyncio does not log it.
            if not future.done():
                future.cancel()
            elif not future.cancelled():
                future.exception()

    async def notify(self, method: str, params: Any = None) -> None:
        """Send a notification. Notifications get no response.

        Raises:
            AhpConnectionClosedError: The connection is closed.
            AhpMessageTooLargeError: The notification is larger than ``max_message_size``; it was not sent.
        """
        self._raise_if_closed()
        await self._send(JsonRpcNotification(jsonrpc="2.0", method=method, **_params(params)))

    def _raise_if_closed(self) -> None:
        if self._close_error is not None:
            raise self._close_error

    def _mark_closed(self, error: AhpConnectionClosedError) -> None:
        if self._closed.is_set():
            return
        self._close_error = error
        self._closed.set()
        pending, self._pending = self._pending, {}
        for future, _ in pending.values():
            if not future.done():
                future.set_exception(AhpConnectionClosedError(str(error), code=error.code))

    async def _send(self, message: Any) -> None:
        text = encode_json(message)
        size = len(text.encode("utf-8"))
        if size > self._max_message_size:
            raise AhpMessageTooLargeError(size, self._max_message_size)
        async with self._send_lock:
            try:
                await self._connection.send_text(text)
            except AhpConnectionClosedError as exc:
                # The receive loop may be busy in a handler; record the close here so other requests fail too.
                self._mark_closed(exc)
                raise

    async def _send_error(self, request_id: JsonRpcId | None, code: int, message: str, data: Any = None) -> None:
        error = (
            JsonRpcError(code=code, message=message)
            if data is None
            else JsonRpcError(code=code, message=message, data=data)
        )
        try:
            await self._send(JsonRpcErrorResponse(jsonrpc="2.0", id=request_id, error=error))
        except AhpConnectionClosedError:
            logger.debug("Could not send an error response because the connection closed.")
        except (ValueError, TypeError) as exc:
            # The error could not be encoded or is too large: drop its data, then fall back to a minimal error.
            if data is not None:
                logger.error("Sending error %d without its data: %s", code, exc)
                await self._send_error(request_id, code, message)
            elif (code, message) != (INTERNAL_ERROR, "Internal error"):
                logger.error("Sending an internal error instead of error %d: %s", code, exc)
                await self._send_error(request_id, INTERNAL_ERROR, "Internal error")
            else:
                raise

    async def _handle_text(self, text: str) -> None:
        try:
            data = json.loads(text, parse_constant=_reject_json_constant)
        except ValueError:
            logger.warning("Received a message that is not JSON.")
            await self._send_error(None, PARSE_ERROR, "Parse error")
            return

        is_response = isinstance(data, dict) and "method" not in data and ("result" in data or "error" in data)
        try:
            message = decode_jsonrpc_message(data)
        except (ValueError, ValidationError):
            if is_response:
                logger.warning("Dropped a malformed JSON-RPC response.")
                return
            await self._send_error(_readable_id(data), INVALID_REQUEST, "Invalid Request")
            return

        if isinstance(message, JsonRpcRequest):
            await self._handle_request(message)
        elif isinstance(message, JsonRpcNotification):
            await self._handle_notification(message)
        else:
            await self._handle_response(message)

    async def _handle_request(self, request: JsonRpcRequest) -> None:
        handler = self._request_handlers.get(request.method)
        if handler is None:
            await self._send_error(request.id, METHOD_NOT_FOUND, "Method not found")
            return
        try:
            result = await handler(request.params)
            response = JsonRpcSuccessResponse(jsonrpc="2.0", id=request.id, result=encode(result))
        except AhpRpcError as exc:
            await self._send_error(request.id, exc.code, exc.message, exc.data)
            return
        except ValidationError:
            logger.warning("Invalid params for request %r.", request.method)
            await self._send_error(request.id, INVALID_PARAMS, "Invalid params")
            return
        except Exception:
            logger.exception("The handler for request %r failed.", request.method)
            await self._send_error(request.id, INTERNAL_ERROR, "Internal error")
            return

        try:
            await self._send(response)
        except AhpMessageTooLargeError as exc:
            logger.error("The response to %r was not sent: %s", request.method, exc)
            await self._send_error(
                request.id, INTERNAL_ERROR, "The response exceeds the maximum message size.", {"size": exc.size}
            )
        except (ValueError, TypeError):
            logger.exception("The response to %r could not be encoded.", request.method)
            await self._send_error(request.id, INTERNAL_ERROR, "Internal error")
        except AhpConnectionClosedError:
            logger.debug("Could not send the response to %r because the connection closed.", request.method)

    async def _handle_notification(self, notification: JsonRpcNotification) -> None:
        handler = self._notification_handlers.get(notification.method)
        if handler is None:
            logger.debug("Ignored unknown notification %r.", notification.method)
            return
        try:
            await handler(notification.params)
        except ValidationError:
            # Validation errors include the input, which can hold user content; do not log it.
            logger.warning("Invalid params for notification %r.", notification.method)
        except Exception:
            logger.exception("The handler for notification %r failed.", notification.method)

    async def _handle_response(self, response: JsonRpcSuccessResponse | JsonRpcErrorResponse) -> None:
        # request() removes the entry, so a close while on_result runs still fails the request.
        entry = self._pending.get(response.id) if response.id is not None else None
        if entry is None:
            logger.warning("Dropped a JSON-RPC response with unknown id %r.", response.id)
            return
        future, on_result = entry
        if future.done():
            return
        if isinstance(response, JsonRpcErrorResponse):
            future.set_exception(AhpRpcError(response.error.code, response.error.message, data=response.error.data))
            return
        if on_result is not None:
            try:
                await on_result(response.result)
            except Exception as exc:
                if not future.done():
                    future.set_exception(exc)
                return
        # The caller may have cancelled the request while on_result ran.
        if not future.done():
            future.set_result(response.result)


def _reject_json_constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON.")


def _params(params: Any) -> dict[str, Any]:
    return {} if params is None else {"params": encode(params)}


def _readable_id(data: Any) -> JsonRpcId | None:
    if not isinstance(data, dict):
        return None
    request_id = cast(dict[str, Any], data).get("id")
    return request_id if isinstance(request_id, (int, str)) and not isinstance(request_id, bool) else None
