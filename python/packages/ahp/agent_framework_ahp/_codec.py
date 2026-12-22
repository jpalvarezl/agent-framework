# Copyright (c) Microsoft. All rights reserved.

"""Decode and encode AHP wire values.

Decoding validates strictly. Encoding writes only the fields that were set (so omitted fields stay omitted),
uses wire names, and writes whole numbers without a trailing ``.0``.
"""

from __future__ import annotations

import functools
import json
import math
from typing import Any, TypeVar, cast

from pydantic import BaseModel, TypeAdapter

from ._jsonrpc import (
    JsonRpcErrorResponse,
    JsonRpcMessage,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcSuccessResponse,
)

ModelT = TypeVar("ModelT", bound=BaseModel)


@functools.cache
def _adapter(target: Any) -> TypeAdapter[Any]:
    return TypeAdapter(target)


def decode(target: type[ModelT], data: Any) -> ModelT:
    """Validate parsed JSON as ``target``.

    Args:
        target: The wire model to decode, for example ``ActionEnvelope``.
        data: Parsed JSON, such as the result of ``json.loads``.

    Returns:
        The validated model.

    Raises:
        pydantic.ValidationError: The data does not match the wire shape.
    """
    return target.model_validate(data, strict=True)


def decode_as(target: Any, data: Any) -> Any:
    """Validate parsed JSON as any wire type, including routed unions such as ``StateAction`` or ``Turn``.

    Args:
        target: A wire model or type alias.
        data: Parsed JSON.

    Returns:
        The validated value.

    Raises:
        pydantic.ValidationError: The data does not match the wire shape.
    """
    return _adapter(target).validate_python(data, strict=True)


def decode_jsonrpc_message(data: Any) -> JsonRpcMessage:
    """Decode a JSON-RPC message, picking the variant from the keys present.

    Args:
        data: Parsed JSON for one JSON-RPC message.

    Returns:
        The request, notification, success response, or error response.

    Raises:
        ValueError: ``data`` is not a JSON-RPC message.
        pydantic.ValidationError: The message does not match the selected variant.
    """
    if not isinstance(data, dict):
        raise ValueError("A JSON-RPC message must be an object.")
    message = cast(dict[str, Any], data)
    if "method" in message:
        return decode(JsonRpcRequest if "id" in message else JsonRpcNotification, message)
    if "error" in message and "result" in message:
        raise ValueError("A JSON-RPC response cannot have both 'result' and 'error'.")
    if "error" in message:
        return decode(JsonRpcErrorResponse, message)
    if "result" in message:
        return decode(JsonRpcSuccessResponse, message)
    raise ValueError("A JSON-RPC message needs 'method', 'result', or 'error'.")


def _normalize_numbers(value: Any) -> Any:
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value.is_integer() else value
    if isinstance(value, dict):
        return {key: _normalize_numbers(item) for key, item in cast(dict[str, Any], value).items()}
    if isinstance(value, list):
        return [_normalize_numbers(item) for item in cast(list[Any], value)]
    return value


def encode(value: Any) -> Any:
    """Convert a wire model, or a list or dict of them, to JSON-compatible Python data.

    Args:
        value: A wire model, an ``UnknownAction``, or a container of them.

    Returns:
        Data ready for ``json.dumps``.
    """
    dumped = _adapter(Any).dump_python(value, mode="json", by_alias=True, exclude_unset=True)
    return _normalize_numbers(dumped)


def encode_json(value: Any) -> str:
    """Serialize a wire value to compact JSON text.

    Args:
        value: A wire model, an ``UnknownAction``, or a container of them.

    Returns:
        The JSON text.
    """
    return json.dumps(encode(value), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
