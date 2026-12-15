"""Execute report-template validators and their condition dependencies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Literal

from lx_dtypes import _rust_core
from lx_dtypes.language import DEFAULT_LANGUAGE
from lx_dtypes.language import (
    validate_language as _validate_language,
)
from lx_dtypes.models.contracts.process_evidence import (
    Coding,
    ProcessProfile,
    ProcessRule,
    Releases,
)
from lx_dtypes.models.knowledge_base.report_template.ReportedFindings import (
    _as_str_list,
    _normalize_identifier,
    _normalize_reported_findings,
    _RuntimeFindingOccurrence,
)
from lx_dtypes.models.knowledge_base.report_template.ReportTemplate import (
    ReportTemplate,
)
from lx_dtypes.models.knowledge_base.validators.ClassificationValidator import (
    ClassificationValidator,
    ClassificationValidatorCondition,
)
from lx_dtypes.models.knowledge_base.validators.ClassificationValidatorDataDict import (
    ClassificationValidatorHintDataDict,
)
from lx_dtypes.models.knowledge_base.validators.ExaminationValidator import (
    ExaminationValidator,
)
from lx_dtypes.models.knowledge_base.validators.FindingsValidator import (
    FindingsValidator,
    FindingsValidatorCondition,
    FindingsValidatorConditionClause,
)
from lx_dtypes.models.knowledge_base.validators.InterventionValidator import (
    InterventionValidator,
    InterventionValidatorCondition,
)
from lx_dtypes.models.knowledge_base.validators.InterventionValidatorDataDict import (
    InterventionValidatorHintDataDict,
)
from lx_dtypes.models.knowledge_base.validators.RuntimeIssues import (
    RuntimeValidationLanguage,
    _build_issue,
    _runtime_display_names,
    _runtime_message,
    _with_display_names,
)
from lx_dtypes.models.knowledge_base.validators.UnitValidator import (
    UnitValidator,
    UnitValidatorCondition,
)
from lx_dtypes.models.knowledge_base.validators.UnitValidatorDataDict import (
    UnitValidatorHintDataDict,
)
from lx_dtypes.models.knowledge_base.validators.ValidatorRequirementReference import (
    ValidatorRequirementReference,
)
from lx_dtypes.models.knowledge_base.validators.ValidatorRuntimeDataDict import (
    ClassificationValidatorExecutionDataDict,
    ExaminationValidatorDependencyStatusDataDict,
    ExaminationValidatorExecutionDataDict,
    FindingsValidatorExecutionDataDict,
    InterventionValidatorExecutionDataDict,
    ReportTemplateRuntimeValidationResultDataDict,
    RuntimeValidationIssueDataDict,
    UnitValidatorExecutionDataDict,
)
from lx_dtypes.models.knowledge_base.validators.ValueTypes import (
    ValidationIssueDetails,
    ValidationScalar,
)

from ..classification.Classification import Classification
from ..classification_choice.ClassificationChoice import ClassificationChoice
from ..classification_choice_descriptor.ClassificationChoiceDescriptor import (
    ClassificationChoiceDescriptor,
)
from ..intervention.Intervention import Intervention
from ..unit.Unit import Unit


@dataclass(frozen=True)
class _NormalizedConditionClause:
    classification: str
    comparator: str
    expected_values: tuple[ValidationScalar, ...]


def _normalize_condition_clause(
    clause: FindingsValidatorConditionClause,
) -> _NormalizedConditionClause | None:
    expected_values = clause.expected_values
    if not clause.classification or not expected_values:
        return None
    return _NormalizedConditionClause(
        classification=clause.classification,
        comparator=clause.comparator,
        expected_values=expected_values,
    )


def _evaluate_clause(
    clause: _NormalizedConditionClause,
    classifications: Mapping[str, list[ValidationScalar]],
) -> bool | None:
    return _rust_core.evaluate_clause(
        (clause.classification, clause.comparator, clause.expected_values),
        classifications,
    )


def _wire_requirements(
    requirements: Sequence[ValidatorRequirementReference],
) -> list[_rust_core.Requirement]:
    return [
        (item.kind, item.name, item.names, item.classification) for item in requirements
    ]


def _missing_requirement_references(
    requirements: Sequence[ValidatorRequirementReference],
    *,
    occurrence: _RuntimeFindingOccurrence,
    all_occurrences: Sequence[_RuntimeFindingOccurrence],
) -> list[str]:
    return _rust_core.missing_report_requirements(
        _wire_requirements(requirements), occurrence, all_occurrences
    )


_RuntimeValidator = (
    FindingsValidator | ClassificationValidator | InterventionValidator | UnitValidator
)
_RuntimeCondition = (
    FindingsValidatorCondition
    | ClassificationValidatorCondition
    | InterventionValidatorCondition
    | UnitValidatorCondition
)


def _wire_condition(condition: _RuntimeCondition | None) -> _rust_core.Condition | None:
    if condition is None:
        return None

    def clauses(
        items: Sequence[FindingsValidatorConditionClause],
    ) -> list[_rust_core.Clause]:
        return [
            (item.classification, item.comparator, item.expected_values)
            for item in items
        ]

    return (
        clauses(condition.any or ()),
        clauses(condition.all or ()),
        _wire_requirements(condition.then_requires),
    )


_PRESENT_ISSUE_CODES = {
    "finding": "finding_present_but_should_be_missing",
    "classification": "classification_present_but_should_be_missing",
    "intervention": "intervention_present_but_should_be_missing",
    "unit": "unit_present_but_should_be_missing",
}
_ABSENT_ISSUE_CODES = {
    "finding": "finding_not_present",
    "intervention": "intervention_not_present",
    "unit": "unit_not_present",
}


def _evaluate_occurrences(
    validator: _RuntimeValidator,
    target: _rust_core.Target,
    ledger: _rust_core.RuntimeLedger,
    *,
    language: RuntimeValidationLanguage,
    display_names: Mapping[str, str],
    per_occurrence: bool = False,
) -> tuple[int, int, list[str], list[RuntimeValidationIssueDataDict]]:
    kind, classification, target_name, hint = target
    validator_kind: Literal[
        "findings_validator",
        "classification_validator",
        "intervention_validator",
        "unit_validator",
    ]
    if kind == "finding":
        validator_kind = "findings_validator"
    elif kind == "classification":
        validator_kind = "classification_validator"
    elif kind == "intervention":
        validator_kind = "intervention_validator"
    else:
        validator_kind = "unit_validator"

    matched, triggered, violations = ledger.evaluate(
        validator.finding,
        validator.operator,
        target,
        getattr(validator, "precedence", None) == "optional",
        per_occurrence,
        _wire_condition(validator.query.condition)
        if validator.operator == "condition"
        else None,
    )
    message = partial(_runtime_message, display_names=display_names)
    issues: list[RuntimeValidationIssueDataDict] = []
    missing_classifications: set[str] = set()
    labels = {
        "name": validator.name,
        "target_finding": validator.finding,
        "target_classification": classification or "",
        "intervention": target_name or "",
        "unit": target_name or "",
    }

    for event, index, references, missing in violations:
        details: ValidationIssueDetails | None = None
        level: Literal["warning", "error"] = "error"
        args = labels
        if event == "finding_absent":
            code = key = "finding_not_present_for_classification_validator"
        elif event == "target_absent":
            if kind == "classification":
                assert hint is not None
                code = key = (
                    "classification_value_not_present"
                    if hint[0]
                    else "classification_not_present"
                )
                if index is not None:
                    details = {"occurrence_index": index}
            else:
                code = key = _ABSENT_ISSUE_CODES[kind]
        elif event == "target_present":
            code = key = _PRESENT_ISSUE_CODES[kind]
            if kind == "finding":
                details = {"matched_occurrences": matched}
        elif event == "invalid_condition":
            key = "invalid_conditional_validator_definition"
            code = (
                key
                if kind == "finding"
                else f"invalid_conditional_{validator_kind}_definition"
            )
        elif event == "unsupported_operator":
            code = f"unsupported_{validator_kind}_operator"
            key = "unsupported_operator"
            args = {"operator": validator.operator}
        elif event == "condition_data_missing":
            assert index is not None
            code = key = "missing_data_requirement"
            level = "warning"
            args = {**labels, "requirements": ", ".join(missing)}
            details = {
                "occurrence_index": index,
                "missing_condition_classifications": missing,
            }
        else:
            assert event == "requirements_missing" and index is not None
            details = {"occurrence_index": index, "missing_requirements": references}
            if kind == "finding":
                missing.extend(
                    token.split(":", 1)[1]
                    for token in references
                    if token.startswith("classification:")
                )
                missing_classifications.update(missing)
                code = (
                    "missing_required_classification"
                    if missing
                    else "missing_required_reference"
                )
                key = code
                other = [
                    token
                    for token in references
                    if not token.startswith("classification:")
                ]
                args = {**labels, "requirements": ", ".join([*missing, *other])}
                details["missing_classifications"] = missing
            elif kind == "classification":
                assert classification is not None
                code = (
                    "missing_required_reference"
                    if references
                    else "missing_required_classification"
                )
                key = "conditional_classification_requirement"
                args = {
                    **labels,
                    "classification": classification,
                    "additional": message(
                        "additional_requirements",
                        language,
                        requirements=", ".join(references),
                    )
                    if references
                    else "",
                }
                details["missing_classification"] = classification
            else:
                code = key = f"missing_required_{kind}"

        issues.append(
            _build_issue(
                code=code,
                message=_runtime_message(
                    key, language, display_names=display_names, **args
                ),
                validator_name=validator.name,
                validator_kind=validator_kind,
                level=level,
                details=details,
            )
        )

    return matched, triggered, sorted(missing_classifications), issues


def _classification_data_type_hint(
    *,
    classification: Classification | None,
    classification_choices: Mapping[str, ClassificationChoice],
    classification_choice_descriptors: Mapping[str, ClassificationChoiceDescriptor],
) -> tuple[
    Literal["binary", "non_categorical", "ordered", "unknown"],
    list[str],
    list[str],
    bool,
]:
    if classification is None:
        return "unknown", [], [], False

    choice_names = _as_str_list(classification.classification_choices)
    descriptor_types: set[str] = set()
    allows_multiple = False

    for choice_name in choice_names:
        choice = classification_choices.get(choice_name)
        if choice is None:
            continue
        descriptor_names = _as_str_list(choice.classification_choice_descriptors)
        for descriptor_name in descriptor_names:
            descriptor = classification_choice_descriptors.get(descriptor_name)
            if descriptor is None:
                continue
            descriptor_type = _normalize_identifier(
                descriptor.classification_choice_descriptor_type
            )
            if descriptor_type:
                descriptor_types.add(descriptor_type)
            allows_multiple = allows_multiple or bool(descriptor.selection_multiple)

    if "boolean" in descriptor_types or len(choice_names) == 2:
        return "binary", choice_names, sorted(descriptor_types), allows_multiple
    if descriptor_types.intersection({"numeric", "text"}):
        return (
            "non_categorical",
            choice_names,
            sorted(descriptor_types),
            allows_multiple,
        )
    if choice_names:
        return "ordered", choice_names, sorted(descriptor_types), allows_multiple
    return "non_categorical", choice_names, sorted(descriptor_types), allows_multiple


def _build_classification_hint(
    *,
    validator: ClassificationValidator,
    classifications: Mapping[str, Classification],
    classification_choices: Mapping[str, ClassificationChoice],
    classification_choice_descriptors: Mapping[str, ClassificationChoiceDescriptor],
) -> ClassificationValidatorHintDataDict:
    classification = classifications.get(validator.classification)
    (
        data_type_hint,
        choice_names,
        descriptor_types,
        allows_multiple,
    ) = _classification_data_type_hint(
        classification=classification,
        classification_choices=classification_choices,
        classification_choice_descriptors=classification_choice_descriptors,
    )

    hint = ClassificationValidatorHintDataDict(
        classification_name=validator.classification,
        precedence=validator.precedence,
        data_type_hint=data_type_hint,
    )
    if choice_names:
        hint["choice_names"] = choice_names
        descriptor_free = _descriptor_free_choice_names(
            classification_choices, choice_names
        )
        if descriptor_free:
            hint["descriptor_free_choice_names"] = descriptor_free
    if descriptor_types:
        hint["descriptor_types"] = descriptor_types
    if allows_multiple:
        hint["allows_multiple"] = True
    return hint


def _descriptor_free_choice_names(
    classification_choices: Mapping[str, ClassificationChoice],
    choice_names: list[str],
) -> list[str]:
    """Choices that are complete when selected because they declare no input."""
    return [
        name
        for name in choice_names
        if (choice := classification_choices.get(name)) is not None
        and not _as_str_list(choice.classification_choice_descriptors)
    ]


def _build_intervention_hint(
    *,
    validator: InterventionValidator,
    interventions: Mapping[str, Intervention],
) -> InterventionValidatorHintDataDict:
    intervention = interventions.get(validator.intervention)
    hint = InterventionValidatorHintDataDict(
        intervention_name=validator.intervention,
        precedence=validator.precedence,
    )
    if intervention is not None:
        intervention_types = _as_str_list(intervention.intervention_types)
        if intervention_types:
            hint["intervention_types"] = intervention_types
    return hint


def _build_unit_hint(
    *,
    validator: UnitValidator,
    units: Mapping[str, Unit],
) -> UnitValidatorHintDataDict:
    unit = units.get(validator.unit)
    hint = UnitValidatorHintDataDict(
        unit_name=validator.unit,
        precedence=validator.precedence,
    )
    if unit is not None:
        if unit.abbreviation:
            hint["abbreviation"] = unit.abbreviation
        unit_types = _as_str_list(unit.unit_types)
        if unit_types:
            hint["unit_types"] = unit_types
    return hint


def evaluate_findings_validator_runtime(
    validator: FindingsValidator,
    *,
    reported_findings: Sequence[Mapping[str, object]] | None = None,
    language: RuntimeValidationLanguage = DEFAULT_LANGUAGE,
    display_names: Mapping[str, str] | None = None,
    _indexed_ledger: _rust_core.RuntimeLedger | None = None,
) -> FindingsValidatorExecutionDataDict:
    """Evaluate a findings validator against reported findings.

    Args:
        validator: Validator to evaluate.
        reported_findings: Captured finding occurrences, each with a
            ``"finding"`` name and its classifications.
        language: Language for issue messages.
        display_names: Overrides for names shown in messages.

    Returns:
        The execution result. Issues are advisory; the host decides whether
        to block persistence.
    """
    _validate_language(language)
    display_names = {
        **_runtime_display_names(language, [validator]),
        **(display_names or {}),
    }
    matched, triggered, dedup_missing, issues = _evaluate_occurrences(
        validator,
        ("finding", None, None, None),
        _indexed_ledger
        or _rust_core.RuntimeLedger(_normalize_reported_findings(reported_findings)),
        language=language,
        display_names=display_names,
    )
    return _with_display_names(
        FindingsValidatorExecutionDataDict(
            name=validator.name,
            ok=not issues,
            operator=validator.operator,
            finding=validator.finding,
            matched_occurrences=matched,
            triggered_occurrences=triggered,
            missing_required_classifications=dedup_missing,
            issues=issues,
        ),
        display_names,
    )


def evaluate_classification_validator_runtime(
    validator: ClassificationValidator,
    *,
    required_per_occurrence: bool = False,
    classifications: Mapping[str, Classification],
    classification_choices: Mapping[str, ClassificationChoice],
    classification_choice_descriptors: Mapping[str, ClassificationChoiceDescriptor],
    reported_findings: Sequence[Mapping[str, object]] | None = None,
    language: RuntimeValidationLanguage = DEFAULT_LANGUAGE,
    display_names: Mapping[str, str] | None = None,
    _indexed_ledger: _rust_core.RuntimeLedger | None = None,
) -> ClassificationValidatorExecutionDataDict:
    """Evaluate a classification validator against reported findings.

    The classification, choice, and descriptor mappings are used to decide
    whether a captured value is complete, for example whether a descriptor
    value is required for the selected choice.

    Args:
        validator: Validator to evaluate.
        required_per_occurrence: For existence checks, require a value on each
            occurrence and report the index of each incomplete occurrence.
        classifications: Classification records by name.
        classification_choices: Choice records by name.
        classification_choice_descriptors: Descriptor records by name.
        reported_findings: Captured finding occurrences.
        language: Language for issue messages.
        display_names: Overrides for names shown in messages.

    Returns:
        The execution result, including a value hint for the classification.
    """
    _validate_language(language)
    display_names = {
        **_runtime_display_names(
            language,
            [validator],
            classifications.values(),
            classification_choices.values(),
            classification_choice_descriptors.values(),
        ),
        **(display_names or {}),
    }
    hint = _build_classification_hint(
        validator=validator,
        classifications=classifications,
        classification_choices=classification_choices,
        classification_choice_descriptors=classification_choice_descriptors,
    )
    matched, triggered, _, issues = _evaluate_occurrences(
        validator,
        (
            "classification",
            validator.classification,
            None,
            (
                set(hint.get("descriptor_types", [])),
                set(hint.get("descriptor_free_choice_names", [])),
                set(hint.get("choice_names", [])),
            ),
        ),
        _indexed_ledger
        or _rust_core.RuntimeLedger(_normalize_reported_findings(reported_findings)),
        language=language,
        display_names=display_names,
        per_occurrence=required_per_occurrence,
    )
    return _with_display_names(
        ClassificationValidatorExecutionDataDict(
            name=validator.name,
            ok=not issues,
            operator=validator.operator,
            finding=validator.finding,
            classification=validator.classification,
            precedence=validator.precedence,
            matched_occurrences=matched,
            triggered_occurrences=triggered,
            hint=hint,
            issues=issues,
        ),
        display_names,
    )


def evaluate_intervention_validator_runtime(
    validator: InterventionValidator,
    *,
    interventions: Mapping[str, Intervention],
    reported_findings: Sequence[Mapping[str, object]] | None = None,
    language: RuntimeValidationLanguage = DEFAULT_LANGUAGE,
    display_names: Mapping[str, str] | None = None,
    _indexed_ledger: _rust_core.RuntimeLedger | None = None,
) -> InterventionValidatorExecutionDataDict:
    """Evaluate an intervention validator against reported findings.

    Args:
        validator: Validator to evaluate.
        interventions: Intervention records by name.
        reported_findings: Captured finding occurrences.
        language: Language for issue messages.
        display_names: Overrides for names shown in messages.

    Returns:
        The execution result.
    """
    _validate_language(language)
    display_names = {
        **_runtime_display_names(language, [validator], interventions.values()),
        **(display_names or {}),
    }
    hint = _build_intervention_hint(validator=validator, interventions=interventions)
    matched, triggered, _, issues = _evaluate_occurrences(
        validator,
        ("intervention", None, validator.intervention, None),
        _indexed_ledger
        or _rust_core.RuntimeLedger(_normalize_reported_findings(reported_findings)),
        language=language,
        display_names=display_names,
    )
    return _with_display_names(
        InterventionValidatorExecutionDataDict(
            name=validator.name,
            ok=not issues,
            operator=validator.operator,
            finding=validator.finding,
            intervention=validator.intervention,
            precedence=validator.precedence,
            matched_occurrences=matched,
            triggered_occurrences=triggered,
            hint=hint,
            issues=issues,
        ),
        display_names,
    )


def evaluate_unit_validator_runtime(
    validator: UnitValidator,
    *,
    units: Mapping[str, Unit],
    reported_findings: Sequence[Mapping[str, object]] | None = None,
    language: RuntimeValidationLanguage = DEFAULT_LANGUAGE,
    display_names: Mapping[str, str] | None = None,
    _indexed_ledger: _rust_core.RuntimeLedger | None = None,
) -> UnitValidatorExecutionDataDict:
    """Evaluate a unit validator against reported findings.

    Args:
        validator: Validator to evaluate.
        units: Unit records by name.
        reported_findings: Captured finding occurrences.
        language: Language for issue messages.
        display_names: Overrides for names shown in messages.

    Returns:
        The execution result.
    """
    _validate_language(language)
    display_names = {
        **_runtime_display_names(language, [validator], units.values()),
        **(display_names or {}),
    }
    hint = _build_unit_hint(validator=validator, units=units)
    matched, triggered, _, issues = _evaluate_occurrences(
        validator,
        ("unit", validator.classification, validator.unit, None),
        _indexed_ledger
        or _rust_core.RuntimeLedger(_normalize_reported_findings(reported_findings)),
        language=language,
        display_names=display_names,
    )
    return _with_display_names(
        UnitValidatorExecutionDataDict(
            name=validator.name,
            ok=not issues,
            operator=validator.operator,
            finding=validator.finding,
            classification=validator.classification,
            unit=validator.unit,
            precedence=validator.precedence,
            matched_occurrences=matched,
            triggered_occurrences=triggered,
            hint=hint,
            issues=issues,
        ),
        display_names,
    )


def evaluate_report_template_validators_runtime(
    template: ReportTemplate,
    *,
    classification_validators: Mapping[str, ClassificationValidator],
    classification_validator_names: Sequence[str] | None = None,
    per_occurrence_classification_validators: frozenset[str] = frozenset(),
    intervention_validators: Mapping[str, InterventionValidator],
    unit_validators: Mapping[str, UnitValidator],
    findings_validators: Mapping[str, FindingsValidator],
    examination_validators: Mapping[str, ExaminationValidator],
    classifications: Mapping[str, Classification],
    classification_choices: Mapping[str, ClassificationChoice],
    classification_choice_descriptors: Mapping[str, ClassificationChoiceDescriptor],
    interventions: Mapping[str, Intervention],
    units: Mapping[str, Unit],
    reported_findings: Sequence[Mapping[str, object]] | None = None,
    language: RuntimeValidationLanguage = DEFAULT_LANGUAGE,
    display_names: Mapping[str, str] | None = None,
) -> ReportTemplateRuntimeValidationResultDataDict:
    """Evaluate every validator a report template declares.

    Each validator listed in ``template.validators`` is looked up in the
    matching mapping and evaluated once against ``reported_findings``;
    examination validators reuse the results of their dependencies.

    Args:
        template: Template whose validators are evaluated.
        classification_validator_names: Optional subset of classification
            validators to evaluate instead of the template's list.
        per_occurrence_classification_validators: Generated requirements that
            must pass for every occurrence of a reported finding.
        reported_findings: Captured finding occurrences.
        language: Language for issue messages.
        display_names: Overrides for names shown in messages.

        The remaining keyword arguments provide the validator and terminology
        records of the knowledge base, keyed by name.

    Returns:
        The combined result for the template.
    """
    _validate_language(language)
    display_names = {
        **_runtime_display_names(
            language,
            [template],
            classification_validators.values(),
            findings_validators.values(),
            intervention_validators.values(),
            unit_validators.values(),
            examination_validators.values(),
            classifications.values(),
            classification_choices.values(),
            classification_choice_descriptors.values(),
            interventions.values(),
            units.values(),
        ),
        **(display_names or {}),
    }
    message = partial(_runtime_message, display_names=display_names)
    normalized_findings = _normalize_reported_findings(reported_findings)
    indexed_ledger = _rust_core.RuntimeLedger(normalized_findings)

    classification_cache: dict[str, ClassificationValidatorExecutionDataDict] = {}
    intervention_cache: dict[str, InterventionValidatorExecutionDataDict] = {}
    findings_cache: dict[str, FindingsValidatorExecutionDataDict] = {}
    unit_cache: dict[str, UnitValidatorExecutionDataDict] = {}

    def evaluate_classification_validator_by_name(
        validator_name: str,
    ) -> ClassificationValidatorExecutionDataDict:
        cached = classification_cache.get(validator_name)
        if cached is not None:
            return cached

        validator = classification_validators.get(validator_name)
        if validator is None:
            result = ClassificationValidatorExecutionDataDict(
                name=validator_name,
                ok=False,
                operator="unknown",
                finding="unknown",
                classification="unknown",
                precedence="required",
                matched_occurrences=0,
                triggered_occurrences=0,
                hint=ClassificationValidatorHintDataDict(
                    classification_name="unknown",
                    precedence="required",
                    data_type_hint="unknown",
                ),
                issues=[
                    _build_issue(
                        code="unknown_classification_validator_reference",
                        message=message(
                            "unknown_classification_validator_reference",
                            language,
                            validator_name=validator_name,
                        ),
                        validator_name=validator_name,
                        validator_kind="classification_validator",
                    )
                ],
            )
            classification_cache[validator_name] = result
            return result

        result = evaluate_classification_validator_runtime(
            validator,
            required_per_occurrence=validator_name
            in per_occurrence_classification_validators,
            classifications=classifications,
            classification_choices=classification_choices,
            classification_choice_descriptors=classification_choice_descriptors,
            _indexed_ledger=indexed_ledger,
            language=language,
            display_names=display_names,
        )
        classification_cache[validator_name] = result
        return result

    def evaluate_finding_validator_by_name(
        validator_name: str,
    ) -> FindingsValidatorExecutionDataDict:
        cached = findings_cache.get(validator_name)
        if cached is not None:
            return cached

        validator = findings_validators.get(validator_name)
        if validator is None:
            result = FindingsValidatorExecutionDataDict(
                name=validator_name,
                ok=False,
                operator="unknown",
                finding="unknown",
                matched_occurrences=0,
                triggered_occurrences=0,
                missing_required_classifications=[],
                issues=[
                    _build_issue(
                        code="unknown_findings_validator_reference",
                        message=message(
                            "unknown_findings_validator_reference",
                            language,
                            validator_name=validator_name,
                        ),
                        validator_name=validator_name,
                        validator_kind="findings_validator",
                    )
                ],
            )
            findings_cache[validator_name] = result
            return result

        result = evaluate_findings_validator_runtime(
            validator,
            _indexed_ledger=indexed_ledger,
            language=language,
            display_names=display_names,
        )
        findings_cache[validator_name] = result
        return result

    def evaluate_intervention_validator_by_name(
        validator_name: str,
    ) -> InterventionValidatorExecutionDataDict:
        cached = intervention_cache.get(validator_name)
        if cached is not None:
            return cached

        validator = intervention_validators.get(validator_name)
        if validator is None:
            result = InterventionValidatorExecutionDataDict(
                name=validator_name,
                ok=False,
                operator="unknown",
                finding="unknown",
                intervention="unknown",
                precedence="required",
                matched_occurrences=0,
                triggered_occurrences=0,
                hint=InterventionValidatorHintDataDict(
                    intervention_name="unknown",
                    precedence="required",
                ),
                issues=[
                    _build_issue(
                        code="unknown_intervention_validator_reference",
                        message=message(
                            "unknown_intervention_validator_reference",
                            language,
                            validator_name=validator_name,
                        ),
                        validator_name=validator_name,
                        validator_kind="intervention_validator",
                    )
                ],
            )
            intervention_cache[validator_name] = result
            return result

        result = evaluate_intervention_validator_runtime(
            validator,
            interventions=interventions,
            _indexed_ledger=indexed_ledger,
            language=language,
            display_names=display_names,
        )
        intervention_cache[validator_name] = result
        return result

    def evaluate_unit_validator_by_name(
        validator_name: str,
    ) -> UnitValidatorExecutionDataDict:
        cached = unit_cache.get(validator_name)
        if cached is not None:
            return cached

        validator = unit_validators.get(validator_name)
        if validator is None:
            result = UnitValidatorExecutionDataDict(
                name=validator_name,
                ok=False,
                operator="unknown",
                finding="unknown",
                classification="unknown",
                unit="unknown",
                precedence="required",
                matched_occurrences=0,
                triggered_occurrences=0,
                hint=UnitValidatorHintDataDict(
                    unit_name="unknown",
                    precedence="required",
                ),
                issues=[
                    _build_issue(
                        code="unknown_unit_validator_reference",
                        message=message(
                            "unknown_unit_validator_reference",
                            language,
                            validator_name=validator_name,
                        ),
                        validator_name=validator_name,
                        validator_kind="unit_validator",
                    )
                ],
            )
            unit_cache[validator_name] = result
            return result

        result = evaluate_unit_validator_runtime(
            validator,
            units=units,
            _indexed_ledger=indexed_ledger,
            language=language,
            display_names=display_names,
        )
        unit_cache[validator_name] = result
        return result

    def render_examination_result(
        name: str, result: _rust_core.ExaminationResult
    ) -> ExaminationValidatorExecutionDataDict:
        findings, examinations, events = result
        issues: list[RuntimeValidationIssueDataDict] = []
        for event, validator_name, values in events:
            details: ValidationIssueDetails | None = None
            args = {"validator_name": validator_name}
            if event == "finding_issues":
                issues.extend(findings_cache[validator_name]["issues"])
                continue
            if event == "unknown":
                code = "unknown_examination_validator_reference"
            elif event == "cycle":
                code = "circular_examination_validator_dependency"
                args["cycle"] = " -> ".join(values)
                details = {"cycle": values}
            else:
                code = (
                    "failed_finding_validator_dependency"
                    if event == "failed_finding"
                    else "failed_examination_validator_dependency"
                )
                args["dep_name"] = values[0]
                details = {"dependency": values[0]}
            issues.append(
                _build_issue(
                    code=code,
                    message=_runtime_message(
                        code, language, display_names=display_names, **args
                    ),
                    validator_name=validator_name,
                    validator_kind="examination_validator",
                    details=details,
                )
            )
        return ExaminationValidatorExecutionDataDict(
            name=name,
            ok=not events,
            finding_validator_status=[
                ExaminationValidatorDependencyStatusDataDict(name=dependency, ok=ok)
                for dependency, ok in findings
            ],
            examination_validator_status=[
                ExaminationValidatorDependencyStatusDataDict(name=dependency, ok=ok)
                for dependency, ok in examinations
            ],
            issues=issues,
        )

    findings_results = [
        evaluate_finding_validator_by_name(name)
        for name in _as_str_list(template.validators.findings_validators)
    ]
    intervention_results = [
        evaluate_intervention_validator_by_name(name)
        for name in _as_str_list(template.validators.intervention_validators)
    ]
    unit_results = [
        evaluate_unit_validator_by_name(name)
        for name in _as_str_list(template.validators.unit_validators)
    ]
    classification_results = [
        evaluate_classification_validator_by_name(name)
        for name in _as_str_list(
            classification_validator_names
            if classification_validator_names is not None
            else template.validators.classification_validators
        )
    ]
    exam_names = _as_str_list(template.validators.examination_validators)
    exam_evaluations = _rust_core.evaluate_examination_dependencies(
        exam_names,
        {
            name: (
                _as_str_list(validator.finding_validators),
                _as_str_list(validator.examination_validators),
            )
            for name, validator in examination_validators.items()
        },
        lambda name: evaluate_finding_validator_by_name(name)["ok"],
    )
    exam_results = [
        render_examination_result(name, evaluation)
        for name, evaluation in zip(exam_names, exam_evaluations, strict=True)
    ]

    issues: list[RuntimeValidationIssueDataDict] = []
    for classification_result in classification_results:
        issues.extend(classification_result["issues"])
    for intervention_result in intervention_results:
        issues.extend(intervention_result["issues"])
    for finding_result in findings_results:
        issues.extend(finding_result["issues"])
    for unit_result in unit_results:
        issues.extend(unit_result["issues"])
    for exam_result in exam_results:
        issues.extend(exam_result["issues"])

    ok = (
        all(result["ok"] for result in classification_results)
        and all(result["ok"] for result in intervention_results)
        and all(result["ok"] for result in findings_results)
        and all(result["ok"] for result in exam_results)
        and all(result["ok"] for result in unit_results)
    )

    for entries in (
        classification_results,
        intervention_results,
        findings_results,
        unit_results,
        exam_results,
    ):
        for entry in entries:
            _with_display_names(entry, display_names)
    result_names = {template.name: display_names.get(template.name, template.name)}
    for entries in (
        classification_results,
        intervention_results,
        findings_results,
        unit_results,
        exam_results,
    ):
        for entry in entries:
            result_names.update(entry.get("display_names", {}))
    return ReportTemplateRuntimeValidationResultDataDict(
        display_names=result_names,
        template_name=template.name,
        ok=ok,
        evaluated_findings_count=len(normalized_findings),
        classification_validators=classification_results,
        intervention_validators=intervention_results,
        findings_validators=findings_results,
        examination_validators=exam_results,
        unit_validators=unit_results,
        issues=issues,
    )


def evaluate_process_rule(
    profile: ProcessProfile, rule: ProcessRule, payload: object, releases: Releases
) -> dict[str, tuple[str, ...] | None]:
    """Per matching occurrence, report missing concepts or None for unresolved evidence."""
    evidence = profile.validate_evidence(payload, releases)
    if (rule.profile, rule.version) != (
        profile.system,
        profile.version,
    ) or rule.kind not in profile.parents:
        raise ValueError("Rule profile or kind mismatch")
    condition = rule.condition
    condition.to_condition()
    key = condition.classification.strip()
    targets = tuple(name.strip() for name in condition.then_requires if name.strip())
    if not set(targets) <= (profile.measurements.keys() | profile.value_sets.keys()):
        raise ValueError("Unknown requirement")
    expected = tuple(condition.values) if condition.values else (condition.value,)
    if key in profile.measurements:
        if rule.unit not in profile.measurements[key].units or any(
            type(value) not in (int, float) for value in expected
        ):
            raise ValueError(
                "Measurement rules require numeric values and an allowed unit"
            )
    else:
        codes = [item.code for item in profile.value_sets.get(key, [])]
        if (
            rule.unit
            or condition.comparator not in {"eq", "ne", "in", "not_in"}
            or any(
                not isinstance(value, str) or codes.count(value) != 1
                for value in expected
            )
        ):
            raise ValueError("Unknown or ambiguous code in rule")
    results: dict[str, tuple[str, ...] | None] = {}
    for node in evidence.nodes:
        if node.kind != rule.kind:
            continue
        actual = node.attributes.get(key)
        if actual is None or (
            not isinstance(actual, Coding) and actual.unit != rule.unit
        ):
            results[node.id] = None
            continue
        if isinstance(actual, Coding):
            # The numeric evaluator normalizes "01" and "1" to the same value.
            matched = (actual.code in expected) == (
                condition.comparator in {"eq", "in"}
            )
        else:
            matched = _rust_core.evaluate_clause(
                (key, condition.comparator, expected), {key: [actual.value]}
            )
        results[node.id] = (
            None
            if matched is None
            else tuple(
                target
                for target in targets
                if matched and target not in node.attributes
            )
        )
    return results


__all__ = [
    "ClassificationValidatorExecutionDataDict",
    "ExaminationValidatorDependencyStatusDataDict",
    "ExaminationValidatorExecutionDataDict",
    "FindingsValidatorExecutionDataDict",
    "InterventionValidatorExecutionDataDict",
    "ReportTemplateRuntimeValidationResultDataDict",
    "RuntimeValidationIssueDataDict",
    "RuntimeValidationLanguage",
    "UnitValidatorExecutionDataDict",
    "evaluate_classification_validator_runtime",
    "evaluate_findings_validator_runtime",
    "evaluate_intervention_validator_runtime",
    "evaluate_process_rule",
    "evaluate_report_template_validators_runtime",
    "evaluate_unit_validator_runtime",
]
