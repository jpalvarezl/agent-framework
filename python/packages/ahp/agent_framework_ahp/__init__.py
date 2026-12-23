# Copyright (c) Microsoft. All rights reserved.

"""Agent Host Protocol (AHP) wire models, codec, and state reducers shared by hosts and clients.

The wire models live in :mod:`agent_framework_ahp.wire`. This package does not depend on the Agent Framework agent
runtime.
"""

from __future__ import annotations

import importlib.metadata

from ._base import PreservingWireModel, WireModel
from ._codec import decode, decode_as, decode_jsonrpc_message, encode, encode_json
from ._jsonrpc import (
    JsonRpcError,
    JsonRpcErrorResponse,
    JsonRpcId,
    JsonRpcMessage,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcSuccessResponse,
)
from ._reducers import reduce_chat, reduce_root, reduce_session
from ._routing import UnknownAction

AHP_PROTOCOL_VERSION = "1.2.0"
"""The AHP protocol version of the pinned schemas. This is not a handshake requirement."""

AHP_SOURCE_REVISION = "47e5e83367002182b13cbd5acb6587790edda77a"
"""The microsoft/agent-host-protocol commit the wire models were generated from."""

try:
    __version__ = importlib.metadata.version(__name__)
except importlib.metadata.PackageNotFoundError:
    __version__ = "0.0.0"

__all__ = [
    "AHP_PROTOCOL_VERSION",
    "AHP_SOURCE_REVISION",
    "JsonRpcError",
    "JsonRpcErrorResponse",
    "JsonRpcId",
    "JsonRpcMessage",
    "JsonRpcNotification",
    "JsonRpcRequest",
    "JsonRpcSuccessResponse",
    "PreservingWireModel",
    "UnknownAction",
    "WireModel",
    "__version__",
    "decode",
    "decode_as",
    "decode_jsonrpc_message",
    "encode",
    "encode_json",
    "reduce_chat",
    "reduce_root",
    "reduce_session",
]
