# Copyright (c) Microsoft. All rights reserved.

import asyncio
import contextlib
import json
import socket
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from typing import Any, cast

import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect

from agent_framework_ahp import (
    AhpConnectionClosedError,
    AhpRpcError,
    JsonRpcPeer,
    MessageConnection,
    negotiate_protocol_version,
    unsupported_protocol_version_error,
)
from agent_framework_ahp.starlette import StarletteWebSocketConnection, create_websocket_endpoint
from agent_framework_ahp.websockets import connect_websocket


class LoopbackHost:
    """Runs a Starlette app on 127.0.0.1 and records what each connection handler saw."""

    def __init__(self) -> None:
        self.closed: asyncio.Queue[AhpConnectionClosedError] = asyncio.Queue()
        self.uri = ""

    async def serve(self, connection: MessageConnection) -> None:
        async def initialize(params: Any) -> dict[str, Any]:
            version = negotiate_protocol_version(params["protocolVersions"])
            if version is None:
                raise unsupported_protocol_version_error()
            return {"protocolVersion": version}

        async def ping(params: Any) -> dict[str, Any]:
            return {}

        async def notify_twice(params: Any) -> dict[str, Any]:
            await peer.notify("first", {"n": 1})
            await peer.notify("second", {"n": 2})
            return {}

        peer = JsonRpcPeer(
            connection,
            request_handlers={"initialize": initialize, "ping": ping, "notifyTwice": notify_twice},
            max_message_size=64 * 1024,
        )
        await peer.run()
        self.closed.put_nowait(await peer.wait_closed())


@contextlib.asynccontextmanager
async def _serve(endpoint: Callable[[WebSocket], Awaitable[None]]) -> AsyncGenerator[str]:
    app = Starlette(routes=[WebSocketRoute("/ahp", endpoint)])
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", ws="websockets-sansio", lifespan="off"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started:  # noqa: ASYNC110 - uvicorn exposes only a started flag
        await asyncio.sleep(0.01)
    try:
        yield f"ws://127.0.0.1:{port}/ahp"
    finally:
        server.should_exit = True
        await task


@pytest.fixture
async def host() -> AsyncIterator[LoopbackHost]:
    loopback = LoopbackHost()
    async with _serve(create_websocket_endpoint(loopback.serve, max_message_size=64 * 1024)) as loopback.uri:
        yield loopback


async def test_each_text_frame_carries_one_complete_message(host: LoopbackHost) -> None:
    async with connect(host.uri) as websocket:
        await websocket.send('{"jsonrpc":"2.0","method":"unknown"}')
        await websocket.send('{"jsonrpc":"2.0","id":1,"method":"notifyTwice"}')
        frames = [await asyncio.wait_for(websocket.recv(), 5) for _ in range(3)]

    assert all(isinstance(frame, str) for frame in frames)
    messages = [json.loads(frame) for frame in frames]
    # One message per frame, in order, and no reply to the client's notification.
    assert messages == [
        {"jsonrpc": "2.0", "method": "first", "params": {"n": 1}},
        {"jsonrpc": "2.0", "method": "second", "params": {"n": 2}},
        {"jsonrpc": "2.0", "id": 1, "result": {}},
    ]


async def test_client_and_host_peers_negotiate_over_a_socket(host: LoopbackHost) -> None:
    async with await connect_websocket(host.uri) as connection, JsonRpcPeer(connection) as peer:
        results = await asyncio.gather(
            peer.request("initialize", {"protocolVersions": ["1.0.0", "1.2.0"]}),
            peer.request("ping"),
        )
        assert results == [{"protocolVersion": "1.2.0"}, {}]
        with pytest.raises(AhpRpcError) as error:
            await peer.request("initialize", {"protocolVersions": ["0.9.0"]})
        assert error.value.code == -32005
        assert error.value.data == {"supportedVersions": ["1.2.0", "1.1.0", "1.0.0"]}


async def test_client_disconnect_closes_the_host_peer(host: LoopbackHost) -> None:
    connection = await connect_websocket(host.uri)
    async with JsonRpcPeer(connection) as peer:
        await peer.request("ping")
    closed = await asyncio.wait_for(host.closed.get(), 5)
    assert closed.code == 1000


async def test_host_closes_on_binary_frame(host: LoopbackHost) -> None:
    async with connect(host.uri) as websocket:
        await websocket.send(b"\x00binary")
        await asyncio.wait_for(websocket.wait_closed(), 5)
        assert websocket.close_code == 1003
    closed = await asyncio.wait_for(host.closed.get(), 5)
    assert closed.code == 1003


async def test_host_closes_on_oversized_message(host: LoopbackHost) -> None:
    async with connect(host.uri, max_size=None) as websocket:
        await websocket.send(json.dumps({"jsonrpc": "2.0", "method": "x", "params": {"p": "x" * 70_000}}))
        await asyncio.wait_for(websocket.wait_closed(), 5)
        assert websocket.close_code == 1009


async def test_client_rejects_binary_and_oversized_frames() -> None:
    async def send_binary(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.send_bytes(b"\x00")
        await asyncio.sleep(1)

    async def send_large(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.send_text("x" * 2_000)
        await asyncio.sleep(1)

    for endpoint, expected_code in ((send_binary, 1003), (send_large, 1009)):
        async with _serve(endpoint) as uri, await connect_websocket(uri, max_message_size=1024) as connection:
            peer = JsonRpcPeer(connection)
            await asyncio.wait_for(peer.run(), 5)
            assert (await peer.wait_closed()).code == expected_code


async def test_host_disconnect_fails_pending_client_requests() -> None:
    async def close_soon(connection: MessageConnection) -> None:
        await connection.receive_text()
        await connection.close(1001, "going away")

    async with (
        _serve(create_websocket_endpoint(close_soon)) as uri,
        await connect_websocket(uri) as connection,
        JsonRpcPeer(connection) as peer,
    ):
        with pytest.raises(AhpConnectionClosedError):
            await asyncio.wait_for(peer.request("ping"), 5)
        assert (await peer.wait_closed()).code == 1001


class _DisconnectOnCloseWebSocket:
    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        raise WebSocketDisconnect(1006)


async def test_host_connection_close_ignores_a_lost_socket() -> None:
    connection = StarletteWebSocketConnection(cast(WebSocket, _DisconnectOnCloseWebSocket()))
    await connection.close()
    with pytest.raises(AhpConnectionClosedError):
        await connection.receive_text()
