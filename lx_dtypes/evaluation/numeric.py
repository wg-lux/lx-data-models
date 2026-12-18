"""Resolve and evaluate YAML-authored numeric classification rules."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import yaml

from lx_dtypes import _rust_core
from lx_dtypes.models.contracts.numeric_classification import (
    NumericClassificationResult,
    NumericClassificationRules,
    NumericMeasurement,
)
from lx_dtypes.models.interface.KnowledgeBase import KnowledgeBase
from lx_dtypes.models.interface.KnowledgeBaseResolver import load_knowledge_base

from .contracts import parse_contract


def read_rules(path: Path) -> NumericClassificationRules:
    """Parse a strict sidecar, including duplicate-key rejection."""
    raw = path.read_text(encoding="utf-8")
    node = yaml.compose(raw, Loader=yaml.SafeLoader)

    def check(node: yaml.Node) -> None:
        if isinstance(node, yaml.MappingNode):
            keys: set[str] = set()
            for key, value in node.value:
                if (
                    not isinstance(key, yaml.ScalarNode)
                    or key.tag != "tag:yaml.org,2002:str"
                ):
                    raise ValueError("rule mapping keys must be strings")
                if key.value in keys:
                    raise ValueError(f"duplicate rule mapping key: {key.value}")
                keys.add(key.value)
                check(value)
        elif isinstance(node, yaml.SequenceNode):
            for child in node.value:
                check(child)

    if node is not None:
        check(node)
    return parse_contract(NumericClassificationRules, yaml.safe_load(raw))


def load_numeric_classification(
    module: str, *, version: str
) -> NumericClassificationRules:
    """Resolve the exact artifact first; never infer a version from a path."""
    kb: KnowledgeBase = load_knowledge_base(module, version=version)
    kb.export_core_concepts()
    if kb.config.source_file is None:
        raise ValueError("resolved knowledge base has no source config")
    rules = read_rules(kb.config.source_file.parent / "numeric_rules.yml")
    if rules.knowledge_base != kb.config.knowledge_base_identity:
        raise ValueError("numeric rules identity differs from resolved knowledge base")
    classification = kb.get_classification(name=rules.classification)
    if set(classification.classification_choices) != {r.choice for r in rules.rules}:
        raise ValueError("numeric rules must cover exactly the classification choices")
    if rules.unit not in kb.unit:
        raise ValueError("numeric rules reference an unknown unit")
    return rules


def validate_measurement_source(
    measurement: NumericMeasurement, kb: KnowledgeBase
) -> None:
    """Verify that the source descriptor and unit belong to the stated KB."""
    _validate_source(parse_contract(NumericMeasurement, measurement), kb)


def _validate_source(measurement: NumericMeasurement, kb: KnowledgeBase) -> None:
    if measurement.source_knowledge_base != kb.config.knowledge_base_identity:
        raise ValueError(
            "measurement source identity differs from source knowledge base"
        )
    descriptor = kb.get_classification_choice_descriptor(name=measurement.descriptor)
    if not descriptor.is_numeric or descriptor.unit != measurement.unit:
        raise ValueError(
            "measurement must reference a numeric descriptor with the same unit"
        )
    if not descriptor.numeric_min <= measurement.value <= descriptor.numeric_max:
        raise ValueError("measurement is outside its source descriptor bounds")


def _check_binding(
    measurement: NumericMeasurement,
    rules: NumericClassificationRules,
    source_kb: KnowledgeBase | None,
) -> None:
    if (
        measurement.unit != rules.unit
        or measurement.descriptor != rules.input_descriptor
    ):
        raise ValueError("measurement unit or descriptor differs from numeric rules")
    if source_kb is not None:
        _validate_source(measurement, source_kb)
    elif measurement.source_knowledge_base != rules.knowledge_base:
        raise ValueError("measurement source identity differs from numeric rules")


def _result(
    measurement: NumericMeasurement,
    rules: NumericClassificationRules,
    index: int,
    digest: str,
) -> NumericClassificationResult:
    return NumericClassificationResult(
        measurement=measurement,
        knowledge_base=rules.knowledge_base,
        classification=rules.classification,
        choice=rules.rules[index].choice,
        rules_sha256=digest,
    )


def _digest(rules: NumericClassificationRules) -> str:
    return _rust_core.rules_digest(rules.model_dump_json().encode("utf-8"))


def classify_measurement(
    measurement: NumericMeasurement,
    rules: NumericClassificationRules,
    *,
    source_kb: KnowledgeBase | None = None,
) -> NumericClassificationResult:
    """Apply a validated rule set; no rounding, conversion or source mutation."""
    measurement = parse_contract(NumericMeasurement, measurement)
    rules = parse_contract(NumericClassificationRules, rules)
    _check_binding(measurement, rules, source_kb)
    index = _rust_core.classify(
        measurement.value, rules.resolution == "whole_number", rules._rule_fields()
    )
    return _result(measurement, rules, index, _digest(rules))


class NumericClassifier:
    """Reuse a validated rule snapshot and its provenance across batches."""

    __slots__ = ("_digest", "_partition", "_rules")

    def __init__(self, rules: NumericClassificationRules) -> None:
        self._rules = parse_contract(NumericClassificationRules, rules)
        self._partition = _rust_core.NumericPartition(
            [rule._interval_fields() for rule in self._rules.rules],
            self._rules.resolution == "whole_number",
        )
        self._digest = _digest(self._rules)

    def classify_many(
        self,
        measurements: Sequence[NumericMeasurement],
        *,
        source_kb: KnowledgeBase | None = None,
    ) -> list[NumericClassificationResult]:
        """Revalidate every measurement and return results in input order."""
        checked: list[NumericMeasurement] = []
        for item in measurements:
            measurement = parse_contract(NumericMeasurement, item)
            _check_binding(measurement, self._rules, source_kb)
            checked.append(measurement)
        indices = self._partition.classify_many([item.value for item in checked])
        return [
            _result(item, self._rules, index, self._digest)
            for item, index in zip(checked, indices, strict=True)
        ]


def classify_measurements(
    measurements: Sequence[NumericMeasurement],
    rules: NumericClassificationRules,
    *,
    source_kb: KnowledgeBase | None = None,
) -> list[NumericClassificationResult]:
    """Classify a batch atomically. Use NumericClassifier to reuse rules across batches."""
    return NumericClassifier(rules).classify_many(measurements, source_kb=source_kb)


__all__ = [
    "NumericClassifier",
    "classify_measurement",
    "classify_measurements",
    "load_numeric_classification",
    "validate_measurement_source",
]
