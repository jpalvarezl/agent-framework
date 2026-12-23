# Copyright (c) Microsoft. All rights reserved.

"""Base classes shared by the generated and handwritten AHP wire models."""

from __future__ import annotations

import types
from typing import Any, ClassVar, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, RootModel, model_validator


def _accepts_null(annotation: Any) -> bool:
    """Return whether the schema type itself allows ``null``, ignoring the ``| None`` added for optional fields."""
    if annotation is Any:
        return True
    if get_origin(annotation) in (Union, types.UnionType):
        return any(arg is not type(None) and _accepts_null(arg) for arg in get_args(annotation))
    if isinstance(annotation, type) and issubclass(annotation, RootModel):
        root_annotation = annotation.model_fields["root"].annotation
        return type(None) in get_args(root_annotation) or _accepts_null(root_annotation)
    return False


class WireModel(BaseModel):
    """Base class for AHP wire objects.

    Validation is strict and rejects an explicit ``null`` for a field whose schema does not allow it. AHP omits a
    field instead of sending ``null``. Unknown keys are accepted and dropped on re-encode.
    """

    model_config = ConfigDict(strict=True, extra="ignore", populate_by_name=True, validate_by_alias=True)

    # Wire keys that accept ``null`` beyond what the field types say (for example, a JSON-RPC error ``id``).
    __wire_nullable__: ClassVar[frozenset[str]] = frozenset()
    __non_nullable_keys: ClassVar[frozenset[str] | None] = None

    @classmethod
    def _non_nullable_input_keys(cls) -> frozenset[str]:
        """Input keys, by wire name and by Python field name, whose value must not be ``null``."""
        cached = cls.__dict__.get("_WireModel__non_nullable_keys")
        if cached is None:
            keys: set[str] = set()
            for name, field in cls.model_fields.items():
                wire_key = field.alias or name
                if wire_key not in cls.__wire_nullable__ and not _accepts_null(field.annotation):
                    keys.update((wire_key, name))
            cached = frozenset(keys)
            cls.__non_nullable_keys = cached
        return cached

    @model_validator(mode="before")
    @classmethod
    def _reject_explicit_null(cls, data: Any) -> Any:
        if isinstance(data, dict):
            non_nullable = cls._non_nullable_input_keys()
            for key, value in data.items():  # type: ignore[reportUnknownVariableType]
                if value is None and key in non_nullable:
                    raise ValueError(f"'{key}' must be omitted instead of null.")
        return data  # type: ignore[reportUnknownVariableType]


class PreservingWireModel(WireModel):
    """Base class for AHP objects that upstream marks ``@preserveUnknownMembers``.

    These objects are edited and replaced as a whole, so unknown keys are kept and re-encoded.
    """

    model_config = ConfigDict(extra="allow")
