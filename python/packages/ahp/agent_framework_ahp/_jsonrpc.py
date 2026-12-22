# Copyright (c) Microsoft. All rights reserved.

"""JSON-RPC 2.0 envelope for AHP messages.

The upstream schemas do not define the envelope. These models follow the
`JSON-RPC 2.0 specification <https://www.jsonrpc.org/specification>`_. ``params`` and ``result`` stay unparsed JSON;
the method-to-params map belongs to the transport.
"""

from __future__ import annotations

from typing import Any, ClassVar, Literal, TypeAlias

from ._base import WireModel

JsonRpcId: TypeAlias = int | str
"""A JSON-RPC request id."""


class JsonRpcRequest(WireModel):
    """A JSON-RPC request that expects a response."""

    jsonrpc: Literal["2.0"]
    id: JsonRpcId
    method: str
    params: dict[str, Any] | list[Any] | None = None


class JsonRpcNotification(WireModel):
    """A JSON-RPC notification, which has no ``id`` and gets no response."""

    jsonrpc: Literal["2.0"]
    method: str
    params: dict[str, Any] | list[Any] | None = None


class JsonRpcError(WireModel):
    """The ``error`` object of a JSON-RPC error response."""

    code: int
    message: str
    data: Any = None


class JsonRpcSuccessResponse(WireModel):
    """A JSON-RPC response that carries a ``result``."""

    jsonrpc: Literal["2.0"]
    id: JsonRpcId
    result: Any


class JsonRpcErrorResponse(WireModel):
    """A JSON-RPC response that carries an ``error``. ``id`` is ``null`` when the request id could not be read."""

    __wire_nullable__: ClassVar[frozenset[str]] = frozenset({"id"})

    jsonrpc: Literal["2.0"]
    id: JsonRpcId | None
    error: JsonRpcError


JsonRpcMessage: TypeAlias = JsonRpcRequest | JsonRpcNotification | JsonRpcSuccessResponse | JsonRpcErrorResponse
"""Any JSON-RPC message."""
