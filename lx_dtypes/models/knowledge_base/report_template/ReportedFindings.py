"""Shared normalization of reported finding payloads."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TypedDict

from lx_dtypes import _rust_core
from lx_dtypes.models.knowledge_base.validators.ValueTypes import (
    ValidationScalar,
)


class _RuntimeFindingOccurrence(TypedDict):
    finding: str
    classifications: dict[str, list[ValidationScalar]]
    classification_units: dict[str, list[str]]
    interventions: list[str]


def _as_str_list(value: object) -> list[str]:
    return _rust_core.finding_as_str_list(value)


def _normalize_identifier(value: object) -> str:
    return _rust_core.normalize_finding_identifier(value)


def _normalize_interventions(raw: object) -> list[str]:
    return _rust_core.normalize_finding_interventions(raw)


def _normalize_classifications(
    raw: object,
) -> tuple[dict[str, list[ValidationScalar]], dict[str, list[str]]]:
    return _rust_core.normalize_finding_classifications(raw)


def _normalize_reported_findings(
    reported_findings: Sequence[Mapping[str, object]] | None,
) -> list[_RuntimeFindingOccurrence]:
    return _rust_core.normalize_reported_findings(reported_findings)
