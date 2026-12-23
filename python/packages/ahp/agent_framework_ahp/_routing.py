# Copyright (c) Microsoft. All rights reserved.

"""Handwritten routing for the AHP unions the generator cannot dispatch.

``StateAction`` and ``ChatAction`` are routed by their ``type`` key. An unrecognized ``type`` decodes to
:class:`UnknownAction`, which re-encodes every key unchanged; reducers must not apply it to state. ``Turn`` is routed by
``isDeferred``. A recognized discriminator with an invalid payload raises a validation error instead of falling back.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Annotated, Any, Literal, cast, get_args, get_origin

from pydantic import BaseModel, ConfigDict, PlainValidator, RootModel

if TYPE_CHECKING:
    from .wire import DeferredTurn, MaterializedTurn


class UnknownAction(BaseModel):
    """A state action whose ``type`` this package does not recognize, kept verbatim for re-encoding."""

    model_config = ConfigDict(strict=True, extra="allow")

    type: str


def _type_tags(variant: type[BaseModel]) -> tuple[str, ...]:
    if issubclass(variant, RootModel):
        return tuple(tag for inner in get_args(variant.model_fields["root"].annotation) for tag in _type_tags(inner))
    tag_annotation = variant.model_fields["type"].annotation
    if get_origin(tag_annotation) is not Literal:
        raise TypeError(f"{variant.__name__} has no literal 'type'.")
    return get_args(tag_annotation)


@functools.cache
def _variants_by_type(union_name: str) -> dict[str, type[BaseModel]]:
    from . import wire

    union = getattr(wire, f"{union_name}Variants")
    variants: dict[str, type[BaseModel]] = {}
    for variant in get_args(union.model_fields["root"].annotation):
        for tag in _type_tags(variant):
            variants[tag] = variant
    return variants


@functools.cache
def _concrete_variants(union_name: str) -> frozenset[type[BaseModel]]:
    concrete: set[type[BaseModel]] = set()
    for variant in _variants_by_type(union_name).values():
        if issubclass(variant, RootModel):
            concrete.update(get_args(variant.model_fields["root"].annotation))
        else:
            concrete.add(variant)
    return frozenset(concrete)


def _route_action(union_name: str, value: Any) -> BaseModel:
    variants = _variants_by_type(union_name)
    if isinstance(value, BaseModel):
        action: BaseModel = value
        if isinstance(action, UnknownAction) and action.type in variants:
            raise ValueError(f"'{action.type}' is a known {union_name} type and cannot be an UnknownAction.")
        # A decoded union wrapper such as ``ChatToolCallConfirmedAction`` carries the concrete action in ``root``.
        if type(action) in variants.values() and isinstance(action, RootModel):
            action = cast(BaseModel, action.root)  # pyright: ignore[reportUnknownMemberType]
        if isinstance(action, UnknownAction) or type(action) in _concrete_variants(union_name):
            return action
        raise ValueError(f"{type(action).__name__} is not a {union_name}.")
    if not isinstance(value, dict):
        raise ValueError(f"{union_name} must be an object.")
    tag = value.get("type")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    if not isinstance(tag, str):
        raise ValueError(f"{union_name} requires a string 'type'.")
    variant = variants.get(tag)
    if variant is None:
        return UnknownAction.model_validate(value, strict=True)
    validated = variant.model_validate(value, strict=True)
    # Some variants are themselves unions sharing one ``type`` (for example ``ChatToolCallConfirmedAction``).
    return validated.root if isinstance(validated, RootModel) else validated  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def _route_turn(value: Any) -> MaterializedTurn | DeferredTurn:
    from .wire import DeferredTurn, MaterializedTurn

    if isinstance(value, (MaterializedTurn, DeferredTurn)):
        return value
    if not isinstance(value, dict):
        raise ValueError("Turn must be an object.")
    if value.get("isDeferred") is True:  # pyright: ignore[reportUnknownMemberType]
        return DeferredTurn.model_validate(value, strict=True)
    return MaterializedTurn.model_validate(value, strict=True)


StateAction = Annotated[Any, PlainValidator(functools.partial(_route_action, "StateAction"))]
"""Any state action: a generated ``*Action`` model or an :class:`UnknownAction`."""

ChatAction = Annotated[Any, PlainValidator(functools.partial(_route_action, "ChatAction"))]
"""Any chat action: a generated ``Chat*Action`` model or an :class:`UnknownAction`."""

Turn = Annotated[Any, PlainValidator(_route_turn)]
"""A ``MaterializedTurn`` or a ``DeferredTurn``."""
