"""Versioned numeric interpretation without changing the source observation."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator

from lx_dtypes import _rust_core
from lx_dtypes.models.model import FrozenContractModel

from .knowledge_base import KnowledgeBaseIdentity

FiniteNumber = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Name = Annotated[str, Field(min_length=1)]


class _StrictModel(FrozenContractModel):
    model_config = ConfigDict(str_strip_whitespace=True, validate_default=True)


class NumericMeasurement(_StrictModel):
    """A source value with its original identity, unit and descriptor binding."""

    observation_id: Name
    source_knowledge_base: KnowledgeBaseIdentity
    descriptor: Name
    value: FiniteNumber
    unit: Name


class NumericClassificationRule(_StrictModel):
    choice: Name
    lower: FiniteNumber
    upper: FiniteNumber | None
    lower_inclusive: bool
    upper_inclusive: bool

    def _interval_fields(self) -> tuple[float, float | None, bool, bool]:
        return self.lower, self.upper, self.lower_inclusive, self.upper_inclusive

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        _rust_core.validate_interval(*self._interval_fields())
        return self

    def contains(self, value: float) -> bool:
        above = value >= self.lower if self.lower_inclusive else value > self.lower
        below = self.upper is None or (
            value <= self.upper if self.upper_inclusive else value < self.upper
        )
        return above and below


class NumericClassificationRules(_StrictModel):
    """An ordered, gap-free partition from a finite lower bound to infinity."""

    schema_version: Literal[1]
    knowledge_base: KnowledgeBaseIdentity
    classification: Name
    input_descriptor: Name
    unit: Name
    resolution: Literal["continuous", "whole_number"]
    source: Name
    rules: tuple[NumericClassificationRule, ...] = Field(min_length=1)

    @field_validator("rules", mode="before")
    @classmethod
    def accept_yaml_sequence(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value

    def _rule_fields(self) -> list[tuple[str, float, float | None, bool, bool]]:
        return [(rule.choice, *rule._interval_fields()) for rule in self.rules]

    @model_validator(mode="after")
    def validate_partition(self) -> Self:
        _rust_core.validate_partition(self._rule_fields())
        return self


class NumericClassificationResult(_StrictModel):
    """Derived interpretation; source KB identity is deliberately preserved."""

    measurement: NumericMeasurement
    knowledge_base: KnowledgeBaseIdentity
    classification: Name
    choice: Name
    rules_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


__all__ = [
    "NumericClassificationResult",
    "NumericClassificationRule",
    "NumericClassificationRules",
    "NumericMeasurement",
]
