# Copyright (c) Microsoft. All rights reserved.

"""JSON-RPC 2.0 envelope for AHP messages.

The upstream schemas do not define the envelope. These models follow the
`JSON-RPC 2.0 specification <https://www.jsonrpc.org/specification>`_. ``params`` and ``result`` stay unparsed JSON;
the method-to-params map belongs to the transport.
"""

from __future__ import annotations

from typing import Annotated, Any, ClassVar, Literal, TypeAlias, cast

from pydantic import PlainValidator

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


def route_jsonrpc_message(
    data: Any,
) -> JsonRpcRequest | JsonRpcNotification | JsonRpcSuccessResponse | JsonRpcErrorResponse:
    """Validate a JSON-RPC message, picking the variant from the keys present.

    Raises:
        ValueError: ``data`` is not a JSON-RPC message.
        pydantic.ValidationError: The message does not match the selected variant.
    """
    if isinstance(data, (JsonRpcRequest, JsonRpcNotification, JsonRpcSuccessResponse, JsonRpcErrorResponse)):
        return data
    if not isinstance(data, dict):
        raise ValueError("A JSON-RPC message must be an object.")
    message = cast(dict[str, Any], data)
    if "method" in message:
        variant = JsonRpcRequest if "id" in message else JsonRpcNotification
        return variant.model_validate(message, strict=True)
    if "error" in message and "result" in message:
        raise ValueError("A JSON-RPC response cannot have both 'result' and 'error'.")
    if "error" in message:
        return JsonRpcErrorResponse.model_validate(message, strict=True)
    if "result" in message:
        return JsonRpcSuccessResponse.model_validate(message, strict=True)
    raise ValueError("A JSON-RPC message needs 'method', 'result', or 'error'.")


JsonRpcMessage: TypeAlias = Annotated[
    JsonRpcRequest | JsonRpcNotification | JsonRpcSuccessResponse | JsonRpcErrorResponse,
    PlainValidator(route_jsonrpc_message),
]
"""Any JSON-RPC message. Validation picks the variant from the keys present, as JSON-RPC 2.0 defines them."""
