# Copyright (c) Microsoft. All rights reserved.

"""Agent Host Protocol (AHP) wire models, codec, state reducers, and JSON-RPC transport shared by hosts and clients.

The wire models live in :mod:`agent_framework_ahp.wire`. This package does not depend on the Agent Framework agent
runtime.
"""

from __future__ import annotations

import importlib.metadata

from ._base import PreservingWireModel, WireModel
from ._codec import decode, decode_as, decode_jsonrpc_message, encode, encode_json
from ._errors import AhpConnectionClosedError, AhpMessageTooLargeError, AhpRpcError
from ._jsonrpc import (
    JsonRpcError,
    JsonRpcErrorResponse,
    JsonRpcId,
    JsonRpcMessage,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcSuccessResponse,
)
from ._peer import JsonRpcPeer, NotificationHandler, RequestHandler
from ._reducers import reduce_chat, reduce_root, reduce_session
from ._routing import UnknownAction
from ._transport import DEFAULT_MAX_MESSAGE_SIZE, MessageConnection, create_memory_connection_pair
from ._versioning import (
    SUPPORTED_PROTOCOL_VERSIONS,
    UNSUPPORTED_PROTOCOL_VERSION_ERROR_CODE,
    compare_protocol_versions,
    negotiate_protocol_version,
    unsupported_protocol_version_error,
)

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
    "DEFAULT_MAX_MESSAGE_SIZE",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "UNSUPPORTED_PROTOCOL_VERSION_ERROR_CODE",
    "AhpConnectionClosedError",
    "AhpMessageTooLargeError",
    "AhpRpcError",
    "JsonRpcError",
    "JsonRpcErrorResponse",
    "JsonRpcId",
    "JsonRpcMessage",
    "JsonRpcNotification",
    "JsonRpcPeer",
    "JsonRpcRequest",
    "JsonRpcSuccessResponse",
    "MessageConnection",
    "NotificationHandler",
    "PreservingWireModel",
    "RequestHandler",
    "UnknownAction",
    "WireModel",
    "__version__",
    "compare_protocol_versions",
    "create_memory_connection_pair",
    "decode",
    "decode_as",
    "decode_jsonrpc_message",
    "encode",
    "encode_json",
    "negotiate_protocol_version",
    "reduce_chat",
    "reduce_root",
    "reduce_session",
    "unsupported_protocol_version_error",
]
