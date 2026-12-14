from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Protocol, cast

from lx_dtypes import _rust_core

from .ReportConceptCoverage import (
    REPORT_CONCEPT_COVERAGE_CONTRACT_VERSION,
    ReportConceptApplicability,
    ReportConceptCoverage,
    ReportConceptCoverageIdentity,
    ReportConceptCoverageItem,
    ReportConceptCoverageProvenance,
    ReportConceptValidationStatus,
)
from .ReportTemplateCoverage import (
    ReportTemplateCoverageConcept,
    ReportTemplateCoverageFindingSelector,
)

if TYPE_CHECKING:
    from lx_dtypes.models.ledger.p_examination.Pydantic import PExamination


class _KnowledgeBaseConfig(Protocol):
    def model_dump(self, *, mode: str) -> Mapping[str, Any]: ...


class _CoverageKnowledgeBase(Protocol):
    @property
    def config(self) -> _KnowledgeBaseConfig: ...

    def model_dump(self, *, mode: str) -> Mapping[str, Any]: ...


RESOLVER_NAME = "lx_dtypes.report_concept_coverage"
RESOLVER_VERSION = "1.0.0"
_VOLATILE_KEYS = frozenset({"created_at", "updated_at", "uuid", "tags"})


def _without_volatile_metadata(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _without_volatile_metadata(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
            if key not in _VOLATILE_KEYS
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_without_volatile_metadata(item) for item in value]
    return value


def _digest(value: Any) -> str:
    encoded = json.dumps(
        _without_volatile_metadata(value),
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _require_text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"Report concept coverage requires an explicit non-empty {field}; "
            "lexical names are not accepted as clinical identifiers."
        )
    return value


def _mapping(value: Any, *, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(  # noqa: TRY004 - malformed contract value
            f"Report concept coverage expected {field} to be an object."
        )
    return cast(Mapping[str, Any], value)


def _path_value(payload: Any, path: Sequence[str]) -> tuple[bool, Any]:
    return _rust_core.coverage_path_value(payload, path)


def _indexed_mappings(value: object) -> Iterator[tuple[int, Mapping[object, object]]]:
    return iter(_rust_core.coverage_indexed_mappings(value))


def _selector_fields(
    selector: ReportTemplateCoverageFindingSelector,
) -> _rust_core.CoverageSelector:
    return (
        selector.finding_name,
        selector.classification_name,
        selector.classification_choice,
    )


def _selected_finding_values(
    payload: Mapping[str, object],
    selector: ReportTemplateCoverageFindingSelector,
    value_path: Sequence[str] | None,
) -> list[tuple[tuple[str, ...], bool, object]]:
    return [
        (tuple(path), exists, value)
        for path, exists, value in _rust_core.coverage_selected_values(
            payload, _selector_fields(selector), value_path or ()
        )
    ]


def _validator_results(validation: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    results: dict[str, Mapping[str, Any]] = {}
    for key in (
        "classification_validators",
        "intervention_validators",
        "findings_validators",
        "examination_validators",
        "unit_validators",
    ):
        raw_results = validation.get(key, ())
        if not isinstance(raw_results, Sequence) or isinstance(
            raw_results, (str, bytes)
        ):
            raise ValueError(  # noqa: TRY004 - malformed contract value
                f"Validator response does not expose {key} as a list."
            )
        for raw_result in raw_results:
            result = _mapping(raw_result, field=f"{key} entries")
            name = _require_text(result.get("name"), field=f"{key} validator name")
            if name in results:
                raise ValueError(
                    f"Validator response contains duplicate validator '{name}'."
                )
            if not isinstance(result.get("ok"), bool):
                raise ValueError(  # noqa: TRY004 - malformed contract value
                    f"Validator '{name}' requires a boolean ok result."
                )
            results[name] = result
    return results


def _coerce_coverage_concepts(
    template_export: Mapping[str, Any],
) -> tuple[ReportTemplateCoverageConcept, ...]:
    raw_version = _require_text(
        template_export.get("coverage_version"), field="coverage_version"
    )
    if raw_version != REPORT_CONCEPT_COVERAGE_CONTRACT_VERSION:
        raise ValueError(
            "Report template coverage_version does not match the runtime coverage contract."
        )
    raw_concepts = template_export.get("coverage_concepts")
    if not isinstance(raw_concepts, Sequence) or isinstance(raw_concepts, (str, bytes)):
        raise ValueError(  # noqa: TRY004 - malformed contract value
            "Report template export lacks explicit coverage_concepts; stable concept IDs "
            "and applicability rules must be authored in the template."
        )
    if not raw_concepts:
        raise ValueError("Report template coverage_concepts must not be empty.")
    return tuple(
        ReportTemplateCoverageConcept.model_validate(raw_concept)
        for raw_concept in raw_concepts
    )


def _constraint_fields(
    concept: ReportTemplateCoverageConcept,
) -> _rust_core.CoverageConstraint:
    return (
        concept.value_constraint,
        concept.allowed_values or (),
        concept.numeric_min,
        concept.numeric_max,
    )


def _values_validation_status(
    values: Sequence[tuple[bool, object]],
    concept: ReportTemplateCoverageConcept,
) -> ReportConceptValidationStatus:
    return _rust_core.coverage_values_status(values, _constraint_fields(concept))


def _concept_status_and_evidence(
    payload: Mapping[str, object],
    concept: ReportTemplateCoverageConcept,
    validators: Mapping[str, Mapping[str, object]],
) -> tuple[ReportConceptValidationStatus, tuple[tuple[str, ...], ...]]:
    validator_states = (
        None if result is None else result["ok"] is True
        for name in concept.validator_names
        for result in (validators.get(name),)
    )
    status, paths = _rust_core.coverage_concept_status(
        payload,
        (
            concept.applicability_status == "not_applicable",
            list(validator_states),
            concept.evidence_path,
            concept.concept_value_path or (),
            _selector_fields(concept.finding_selector)
            if concept.finding_selector
            else None,
            _constraint_fields(concept),
        ),
    )
    return status, tuple(tuple(path) for path in paths)


def build_report_concept_coverage(
    *,
    kb: _CoverageKnowledgeBase,
    requested_template_name: str,
    template_export: Mapping[str, Any],
    p_examination: PExamination,
    validation: Mapping[str, Any],
) -> ReportConceptCoverage:
    """Build deterministic coverage from one loaded KB and validated PExamination."""
    config = _mapping(kb.config.model_dump(mode="json"), field="KB config")
    module_name = _require_text(config.get("name"), field="module name")
    module_version = _require_text(config.get("version"), field="module version")
    template_name = _require_text(template_export.get("name"), field="template name")
    if template_name != _require_text(
        requested_template_name, field="requested template name"
    ):
        raise ValueError(
            "Report template export identity does not match the requested template."
        )
    template_version = _require_text(
        template_export.get("version"), field="template version"
    )
    if validation.get("template_name", template_name) != template_name:
        raise ValueError("Validator results belong to a different report template.")
    if (
        template_export.get("examination", p_examination.examination)
        != p_examination.examination
    ):
        raise ValueError("Report template does not match the examination.")
    concepts = _coerce_coverage_concepts(template_export)
    payload = cast(Mapping[str, Any], p_examination.model_dump(mode="json"))
    validators = _validator_results(validation)
    coverage_items: list[ReportConceptCoverageItem] = []

    for concept in concepts:
        validation_status, evidence_paths = _concept_status_and_evidence(
            payload, concept, validators
        )

        coverage_items.append(
            ReportConceptCoverageItem(
                concept_id=concept.concept_id,
                label=concept.label,
                applicability=ReportConceptApplicability(
                    status=concept.applicability_status,
                    rule=concept.applicability_rule,
                    reason=concept.applicability_reason,
                ),
                validation_status=validation_status,
                evidence_path=evidence_paths[0]
                if evidence_paths
                else tuple(concept.evidence_path),
                evidence_paths=evidence_paths,
                guideline_citations=tuple(concept.guideline_citations),
            )
        )

    return ReportConceptCoverage(
        identity=ReportConceptCoverageIdentity(
            module_name=module_name,
            module_version=module_version,
            module_digest=_digest(kb.model_dump(mode="json")),
            template_name=template_name,
            template_version=template_version,
            template_digest=_digest(template_export),
        ),
        provenance=ReportConceptCoverageProvenance(
            resolver=RESOLVER_NAME,
            resolver_version=RESOLVER_VERSION,
            evidence_digest=_digest({"payload": payload, "validation": validation}),
        ),
        concepts=tuple(coverage_items),
    )


__all__ = ["build_report_concept_coverage"]
