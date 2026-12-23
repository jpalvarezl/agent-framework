# Copyright (c) Microsoft. All rights reserved.

import asyncio
import json
from typing import Any

import pytest

from agent_framework_ahp import (
    SUPPORTED_PROTOCOL_VERSIONS,
    AhpConnectionClosedError,
    AhpMessageTooLargeError,
    AhpRpcError,
    JsonRpcPeer,
    create_memory_connection_pair,
    decode,
    negotiate_protocol_version,
    unsupported_protocol_version_error,
)
from agent_framework_ahp.wire import InitializeParams


async def _receive_json(connection: Any) -> Any:
    return json.loads(await asyncio.wait_for(connection.receive_text(), 5))


async def _ping(params: Any) -> dict[str, Any]:
    return {}


async def test_request_results_are_matched_by_id_when_answered_out_of_order() -> None:
    local, remote = create_memory_connection_pair()
    async with JsonRpcPeer(local) as peer:
        first = asyncio.create_task(peer.request("first", {"n": 1}))
        second = asyncio.create_task(peer.request("second"))
        requests = [await _receive_json(remote), await _receive_json(remote)]
        assert [request["method"] for request in requests] == ["first", "second"]
        assert requests[0]["params"] == {"n": 1}
        assert "params" not in requests[1]
        assert requests[0]["id"] != requests[1]["id"]

        for request in reversed(requests):
            await remote.send_text(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": request["method"]}))

        assert await first == "first"
        assert await second == "second"


async def test_error_response_raises_rpc_error() -> None:
    local, remote = create_memory_connection_pair()
    async with JsonRpcPeer(local) as peer:
        pending = asyncio.create_task(peer.request("initialize"))
        request = await _receive_json(remote)
        await remote.send_text(
            json.dumps({
                "jsonrpc": "2.0",
                "id": request["id"],
                "error": {"code": -32005, "message": "no", "data": {"supportedVersions": ["1.2.0"]}},
            })
        )
        with pytest.raises(AhpRpcError) as error:
            await pending
        assert error.value.code == -32005
        assert error.value.data == {"supportedVersions": ["1.2.0"]}


async def test_notifications_get_no_reply() -> None:
    local, remote = create_memory_connection_pair()
    received: list[Any] = []

    async def on_update(params: Any) -> None:
        received.append(params)

    async def failing(params: Any) -> None:
        raise RuntimeError("boom")

    async with JsonRpcPeer(
        local,
        request_handlers={"ping": _ping},
        notification_handlers={"update": on_update, "failing": failing},
    ):
        await remote.send_text('{"jsonrpc":"2.0","method":"update","params":{"n":1}}')
        await remote.send_text('{"jsonrpc":"2.0","method":"unknown"}')
        await remote.send_text('{"jsonrpc":"2.0","method":"failing"}')
        await remote.send_text('{"jsonrpc":"2.0","id":7,"method":"ping"}')

        # The first reply is the ping response, so none of the notifications got one.
        assert await _receive_json(remote) == {"jsonrpc": "2.0", "id": 7, "result": {}}
        assert received == [{"n": 1}]


@pytest.mark.parametrize(
    ("text", "expected_id", "expected_code"),
    [
        ("not json", None, -32700),
        ('{"jsonrpc":"2.0","id":3,"method":5}', 3, -32600),
        ('{"jsonrpc":"1.0","id":"a","method":"ping"}', "a", -32600),
        ('[{"jsonrpc":"2.0","id":1,"method":"ping"}]', None, -32600),
        ('"text"', None, -32600),
        ('{"jsonrpc":"2.0","id":4,"method":"missing"}', 4, -32601),
        ('{"jsonrpc":"2.0","id":5,"method":"rpc_error"}', 5, -32005),
        ('{"jsonrpc":"2.0","id":6,"method":"initialize","params":{}}', 6, -32602),
        ('{"jsonrpc":"2.0","id":8,"method":"crash"}', 8, -32603),
        ('{"jsonrpc":"2.0","id":9,"method":"ping","params":{"n":NaN}}', None, -32700),
        ('{"jsonrpc":"2.0","id":10,"method":"ping","params":{"n":-Infinity}}', None, -32700),
    ],
)
async def test_invalid_incoming_messages_get_jsonrpc_errors(text: str, expected_id: Any, expected_code: int) -> None:
    async def rpc_error(params: Any) -> None:
        raise unsupported_protocol_version_error()

    async def initialize(params: Any) -> None:
        decode(InitializeParams, params)

    async def crash(params: Any) -> None:
        raise RuntimeError("secret detail")

    local, remote = create_memory_connection_pair()
    async with JsonRpcPeer(local, request_handlers={"rpc_error": rpc_error, "initialize": initialize, "crash": crash}):
        await remote.send_text(text)
        response = await _receive_json(remote)

    assert response["id"] == expected_id
    assert response["error"]["code"] == expected_code
    assert "secret detail" not in json.dumps(response)
    if expected_code == -32005:
        assert response["error"]["data"] == {"supportedVersions": list(SUPPORTED_PROTOCOL_VERSIONS)}


async def test_unknown_and_malformed_responses_are_dropped() -> None:
    local, remote = create_memory_connection_pair()
    async with JsonRpcPeer(local, request_handlers={"ping": _ping}):
        await remote.send_text('{"jsonrpc":"2.0","id":999,"result":{}}')
        await remote.send_text('{"jsonrpc":"2.0","id":1,"result":{},"error":{"code":1,"message":"x"}}')
        await remote.send_text('{"jsonrpc":"2.0","id":2,"method":"ping"}')
        assert await _receive_json(remote) == {"jsonrpc": "2.0", "id": 2, "result": {}}


async def test_on_result_runs_before_the_next_notification() -> None:
    local, remote = create_memory_connection_pair()
    events: list[str] = []

    async def on_action(params: Any) -> None:
        events.append("notification")

    async def apply_snapshot(result: Any) -> None:
        await asyncio.sleep(0.01)
        events.append("snapshot")

    async with JsonRpcPeer(
        local, request_handlers={"ping": _ping}, notification_handlers={"action": on_action}
    ) as peer:
        pending = asyncio.create_task(peer.request("subscribe", on_result=apply_snapshot))
        request = await _receive_json(remote)
        await remote.send_text(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {"state": 1}}))
        await remote.send_text('{"jsonrpc":"2.0","method":"action"}')
        assert await pending == {"state": 1}
        await remote.send_text('{"jsonrpc":"2.0","id":"sync","method":"ping"}')
        await _receive_json(remote)

    assert events == ["snapshot", "notification"]


async def test_cancelling_a_request_while_on_result_runs_keeps_the_connection_open() -> None:
    local, remote = create_memory_connection_pair()
    started = asyncio.Event()

    async def slow_snapshot(result: Any) -> None:
        started.set()
        await asyncio.sleep(0.05)

    async with JsonRpcPeer(local, request_handlers={"ping": _ping}) as peer:
        pending = asyncio.create_task(peer.request("subscribe", on_result=slow_snapshot))
        request = await _receive_json(remote)
        await remote.send_text(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {}}))
        await asyncio.wait_for(started.wait(), 5)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending

        await remote.send_text('{"jsonrpc":"2.0","id":"after","method":"ping"}')
        assert await _receive_json(remote) == {"jsonrpc": "2.0", "id": "after", "result": {}}
        assert not peer.closed


async def test_unencodable_handler_output_sends_internal_error() -> None:
    async def unencodable(params: Any) -> object:
        return object()

    async def unencodable_error(params: Any) -> None:
        raise AhpRpcError(-32001, "custom", data=object())

    local, remote = create_memory_connection_pair()
    async with JsonRpcPeer(
        local, request_handlers={"result": unencodable, "error": unencodable_error, "ping": _ping}
    ) as peer:
        await remote.send_text('{"jsonrpc":"2.0","id":1,"method":"result"}')
        assert (await _receive_json(remote))["error"]["code"] == -32603
        await remote.send_text('{"jsonrpc":"2.0","id":2,"method":"error"}')
        assert await _receive_json(remote) == {
            "jsonrpc": "2.0",
            "id": 2,
            "error": {"code": -32001, "message": "custom"},
        }
        await remote.send_text('{"jsonrpc":"2.0","id":3,"method":"ping"}')
        assert (await _receive_json(remote))["result"] == {}
        assert not peer.closed


async def test_close_fails_pending_requests_and_reports_once() -> None:
    local, remote = create_memory_connection_pair()
    peer = JsonRpcPeer(local)
    run = asyncio.create_task(peer.run())
    pending = asyncio.create_task(peer.request("slow"))
    await _receive_json(remote)

    await remote.close(4000, "bye")
    await asyncio.wait_for(run, 5)

    with pytest.raises(AhpConnectionClosedError):
        await pending
    assert peer.closed
    error = await peer.wait_closed()
    assert error.code == 4000
    await peer.close()
    assert await peer.wait_closed() is error
    with pytest.raises(AhpConnectionClosedError):
        await peer.request("after")
    with pytest.raises(AhpConnectionClosedError):
        await peer.notify("after")


async def test_outgoing_messages_over_the_limit_are_not_sent() -> None:
    async def big(params: Any) -> str:
        return "x" * 500

    local, remote = create_memory_connection_pair()
    async with JsonRpcPeer(local, request_handlers={"big": big}, max_message_size=200) as peer:
        with pytest.raises(AhpMessageTooLargeError):
            await peer.request("method", {"payload": "x" * 500})
        with pytest.raises(AhpMessageTooLargeError):
            await peer.notify("method", {"payload": "x" * 500})

        await remote.send_text('{"jsonrpc":"2.0","id":1,"method":"big"}')
        response = await _receive_json(remote)

    assert response["id"] == 1
    assert response["error"]["code"] == -32603
    assert response["error"]["message"] == "The response exceeds the maximum message size."


def test_max_message_size_must_be_positive() -> None:
    local, _ = create_memory_connection_pair()
    with pytest.raises(ValueError):
        JsonRpcPeer(local, max_message_size=0)


async def test_error_message_over_the_limit_falls_back_to_internal_error() -> None:
    async def long_error(params: Any) -> None:
        raise AhpRpcError(-32001, "x" * 500)

    local, remote = create_memory_connection_pair()
    async with JsonRpcPeer(local, request_handlers={"long": long_error, "ping": _ping}, max_message_size=200) as peer:
        await remote.send_text('{"jsonrpc":"2.0","id":1,"method":"long"}')
        assert await _receive_json(remote) == {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": -32603, "message": "Internal error"},
        }
        await remote.send_text('{"jsonrpc":"2.0","id":2,"method":"ping"}')
        assert (await _receive_json(remote))["result"] == {}
        assert not peer.closed


async def test_exiting_the_context_cancels_a_stuck_handler() -> None:
    started = asyncio.Event()

    async def stuck(params: Any) -> None:
        started.set()
        await asyncio.Event().wait()

    local, remote = create_memory_connection_pair()

    async def use_peer() -> None:
        async with JsonRpcPeer(local, request_handlers={"stuck": stuck}):
            await remote.send_text('{"jsonrpc":"2.0","id":1,"method":"stuck"}')
            await asyncio.wait_for(started.wait(), 5)

    await asyncio.wait_for(use_peer(), 5)


async def test_cancelling_the_receive_loop_during_on_result_fails_the_request() -> None:
    started = asyncio.Event()

    async def stuck_snapshot(result: Any) -> None:
        started.set()
        await asyncio.Event().wait()

    local, remote = create_memory_connection_pair()
    peer = JsonRpcPeer(local)
    run = asyncio.create_task(peer.run())
    pending = asyncio.create_task(peer.request("subscribe", on_result=stuck_snapshot))
    request = await _receive_json(remote)
    await remote.send_text(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {}}))
    await asyncio.wait_for(started.wait(), 5)

    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    with pytest.raises(AhpConnectionClosedError):
        await asyncio.wait_for(pending, 5)


async def test_memory_connection_delivers_messages_queued_before_close() -> None:
    first, second = create_memory_connection_pair()
    await first.send_text("reply")
    await first.close()

    assert await second.receive_text() == "reply"
    with pytest.raises(AhpConnectionClosedError):
        await second.receive_text()
    with pytest.raises(AhpConnectionClosedError):
        await second.receive_text()


async def test_memory_connection_closing_side_stops_receiving_at_once() -> None:
    first, second = create_memory_connection_pair()
    await second.send_text("unread")
    await first.close()

    with pytest.raises(AhpConnectionClosedError):
        await first.receive_text()


async def test_memory_connection_waiting_receive_stops_when_its_side_closes() -> None:
    first, second = create_memory_connection_pair()
    waiting = asyncio.create_task(first.receive_text())
    await asyncio.sleep(0)
    await second.send_text("late")
    await first.close()

    with pytest.raises(AhpConnectionClosedError):
        await asyncio.wait_for(waiting, 5)


async def test_send_failure_records_the_close_while_a_handler_runs() -> None:
    started = asyncio.Event()

    async def stuck(params: Any) -> None:
        started.set()
        await asyncio.Event().wait()

    local, remote = create_memory_connection_pair()
    async with JsonRpcPeer(local, notification_handlers={"stuck": stuck}) as peer:
        pending = asyncio.create_task(peer.request("slow"))
        await _receive_json(remote)
        await remote.send_text('{"jsonrpc":"2.0","method":"stuck"}')
        await asyncio.wait_for(started.wait(), 5)
        await remote.close(4000)

        with pytest.raises(AhpConnectionClosedError):
            await peer.notify("after")
        assert peer.closed
        with pytest.raises(AhpConnectionClosedError):
            await asyncio.wait_for(pending, 5)


async def test_request_whose_send_finds_the_close_leaves_no_unretrieved_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    loop = asyncio.get_running_loop()
    create_future = loop.create_future
    futures: list[asyncio.Future[Any]] = []

    def record_future() -> asyncio.Future[Any]:
        future = create_future()
        futures.append(future)
        return future

    async def stuck(params: Any) -> None:
        started.set()
        await asyncio.Event().wait()

    local, remote = create_memory_connection_pair()
    async with JsonRpcPeer(local, notification_handlers={"stuck": stuck}) as peer:
        await remote.send_text('{"jsonrpc":"2.0","method":"stuck"}')
        await asyncio.wait_for(started.wait(), 5)
        await remote.close(4000)
        monkeypatch.setattr(loop, "create_future", record_future)
        with pytest.raises(AhpConnectionClosedError):
            await peer.request("after")
        monkeypatch.undo()
        assert peer.closed

    assert len(futures) == 1
    # asyncio logs "Future exception was never retrieved" for a future whose exception nobody read.
    assert futures[0].cancelled() or not futures[0]._log_traceback  # pyright: ignore[reportAttributeAccessIssue]


async def test_invalid_notification_params_are_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    async def initialize(params: Any) -> None:
        decode(InitializeParams, params)

    local, remote = create_memory_connection_pair()
    async with JsonRpcPeer(local, request_handlers={"ping": _ping}, notification_handlers={"init": initialize}):
        await remote.send_text('{"jsonrpc":"2.0","method":"init","params":{"secret":"user content"}}')
        await remote.send_text('{"jsonrpc":"2.0","id":1,"method":"ping"}')
        await _receive_json(remote)

    assert "Invalid params for notification 'init'." in caplog.text
    assert "user content" not in caplog.text


class _HangingCloseConnection:
    """The first close waits for a handshake that never finishes; later closes return at once."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self._closing = False

    async def send_text(self, text: str) -> None:
        await self._inner.send_text(text)

    async def receive_text(self) -> str:
        return await self._inner.receive_text()

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if self._closing:
            return
        self._closing = True
        await asyncio.Event().wait()


async def test_cancelled_context_exit_still_stops_the_receive_task() -> None:
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def stuck(params: Any) -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    local, remote = create_memory_connection_pair()

    async def use_peer() -> None:
        async with JsonRpcPeer(_HangingCloseConnection(local), notification_handlers={"stuck": stuck}):
            await remote.send_text('{"jsonrpc":"2.0","method":"stuck"}')
            await asyncio.wait_for(started.wait(), 5)

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(use_peer(), 0.2)
    assert stopped.is_set()


@pytest.mark.parametrize(
    ("offered", "expected"),
    [
        (["1.2.0", "1.1.0", "1.0.0"], "1.2.0"),
        (["1.0.0", "1.2.0", "1.1.0"], "1.2.0"),
        (["1.1.0", "0.9.0"], "1.1.0"),
        (["1.3.4"], "1.3.4"),
        (["0.9.0", "0.8.0"], None),
        (["2.0.0"], None),
        ([], None),
    ],
)
def test_negotiate_protocol_version(offered: list[str], expected: str | None) -> None:
    assert negotiate_protocol_version(offered) == expected


@pytest.mark.parametrize("version", ["1.2", "01.2.0", "1.2.0-beta", "1.2.0+build", " 1.2.0", "v1.2.0"])
def test_negotiate_protocol_version_rejects_malformed_versions(version: str) -> None:
    with pytest.raises(ValueError):
        negotiate_protocol_version([version])
