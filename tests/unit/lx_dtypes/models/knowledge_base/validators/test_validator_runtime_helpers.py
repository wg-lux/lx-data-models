from __future__ import annotations

from types import ModuleType
from typing import Any, cast

import pytest

from lx_dtypes.models.knowledge_base import report_template
from lx_dtypes.models.knowledge_base.classification.Classification import (
    Classification,
)
from lx_dtypes.models.knowledge_base.classification_choice.ClassificationChoice import (
    ClassificationChoice,
)
from lx_dtypes.models.knowledge_base.classification_choice_descriptor.ClassificationChoiceDescriptor import (
    ClassificationChoiceDescriptor,
)
from lx_dtypes.models.knowledge_base.fhir import (
    findings as fhir,
)
from lx_dtypes.models.knowledge_base.finding._Finding import Finding
from lx_dtypes.models.knowledge_base.intervention.Intervention import Intervention
from lx_dtypes.models.knowledge_base.report_template import (
    ReportedFindings as reported,
)
from lx_dtypes.models.knowledge_base.report_template import (
    ValidatorRuntime as legacy_runtime,
)
from lx_dtypes.models.knowledge_base.unit.Unit import Unit
from lx_dtypes.models.knowledge_base.validators import (
    FindingTerminologyValidation as terminology,
)
from lx_dtypes.models.knowledge_base.validators import (
    ValidatorRuntime as runtime,
)
from lx_dtypes.models.knowledge_base.validators import (
    ValidatorRuntimeDataDict as results,
)
from lx_dtypes.models.knowledge_base.validators.ClassificationValidator import (
    ClassificationValidator,
)
from lx_dtypes.models.knowledge_base.validators.FindingsValidator import (
    FindingsValidator,
    FindingsValidatorConditionClause,
)
from lx_dtypes.models.knowledge_base.validators.InterventionValidator import (
    InterventionValidator,
)
from lx_dtypes.models.knowledge_base.validators.UnitValidator import (
    UnitValidator,
)
from lx_dtypes.models.knowledge_base.validators.ValidatorRequirementReference import (
    ValidatorRequirementReference,
)
from lx_dtypes.models.knowledge_base.validators.ValueTypes import (
    ValidationScalar,
)


def _normalize_clause_or_fail(
    clause: FindingsValidatorConditionClause,
) -> runtime._NormalizedConditionClause:
    normalized = runtime._normalize_condition_clause(clause)
    assert normalized is not None, (
        "test clause should always normalize to a condition clause"
    )
    return normalized


def test_runtime_normalizers_cover_mapping_and_sequence_shapes() -> None:
    classifications, units = reported._normalize_classifications(
        [
            {
                "classification": "size_mm",
                "value": "12",
                "unit": "mm",
            },
            {
                "name": "morphology",
                "values": ["sessile", "flat"],
            },
            "bleeding",
        ]
    )

    interventions = reported._normalize_interventions(
        [{"intervention": "resection"}, {"name": "biopsy"}, "argon"]
    )
    findings = reported._normalize_reported_findings(
        [
            {
                "name": "colon_polyp",
                "classifications": [
                    {"classification": "size_mm", "value": 12, "unit": "mm"}
                ],
                "interventions": [{"intervention": "resection"}],
            },
            {"finding": None},
        ]
    )

    assert classifications["size_mm"] == ["12"]
    assert classifications["morphology"] == ["sessile", "flat"]
    assert classifications["bleeding"] == [True]
    assert units["size_mm"] == ["mm"]
    assert interventions == ["resection", "biopsy", "argon"]
    assert len(findings) == 1
    assert findings[0]["finding"] == "colon_polyp"
    assert findings[0]["classification_units"]["size_mm"] == ["mm"]


def test_fhir_observation_export_import_validates_against_yaml_terminology() -> None:
    reported_findings = [
        {
            "finding": "colon_polyp",
            "classifications": [
                {"classification": "size_mm", "value": 12, "unit": "mm"},
                {"classification": "morphology", "value": "sessile"},
            ],
        }
    ]
    findings = {
        "colon_polyp": Finding(
            name="colon_polyp",
            classifications=["size_mm", "morphology"],
        )
    }
    classifications = {
        "size_mm": Classification(name="size_mm"),
        "morphology": Classification(
            name="morphology",
            classification_choices=["sessile", "flat"],
        ),
    }
    choices = {
        "sessile": ClassificationChoice(name="sessile"),
        "flat": ClassificationChoice(name="flat"),
    }
    units = {"mm": Unit(name="mm", abbreviation="mm")}

    exported = fhir.export_terminology_validated_fhir_observations(
        reported_findings,
        findings=findings,
        classifications=classifications,
        classification_choices=choices,
        units=units,
    )

    assert exported["ok"] is True
    assert exported["issues"] == []
    observation = exported["observations"][0]
    assert observation["resourceType"] == "Observation"
    observation_code = cast(dict[str, Any], observation["code"])
    observation_coding = cast(list[dict[str, Any]], observation_code["coding"])
    observation_components = cast(list[dict[str, Any]], observation["component"])
    assert observation_coding[0]["display"] == "colon_polyp"
    assert observation_components[0]["valueQuantity"] == {
        "value": 12,
        "unit": "mm",
        "system": "http://unitsofmeasure.org",
        "code": "mm",
    }

    imported = fhir.import_terminology_validated_fhir_observations(
        exported["observations"],
        findings=findings,
        classifications=classifications,
        classification_choices=choices,
        units=units,
    )

    assert imported["ok"] is True
    assert imported["reported_findings"][0]["finding"] == "colon_polyp"
    imported_classifications = cast(
        list[dict[str, object]],
        imported["reported_findings"][0]["classifications"],
    )
    assert {"classification": "size_mm", "value": 12, "unit": "mm"} in (
        imported_classifications
    )
    assert {"classification": "morphology", "value": "sessile"} in (
        imported_classifications
    )


def test_fhir_observation_export_reports_yaml_terminology_mismatch() -> None:
    result = fhir.export_terminology_validated_fhir_observations(
        [
            {
                "finding": "colon_polyp",
                "classifications": [
                    {"classification": "morphology", "value": "unknown_shape"},
                ],
            }
        ],
        findings={
            "colon_polyp": Finding(
                name="colon_polyp",
                classifications=["morphology"],
            )
        },
        classifications={
            "morphology": Classification(
                name="morphology",
                classification_choices=["sessile"],
            )
        },
        classification_choices={"sessile": ClassificationChoice(name="sessile")},
        units={},
    )

    assert result["ok"] is False
    assert result["issues"][0]["code"] == "classification_choice_not_allowed"


def test_runtime_clause_evaluation_covers_all_comparators() -> None:
    values: dict[str, list[ValidationScalar]] = {
        "size_mm": [12, "15"],
        "morphology": ["sessile"],
        "location": ["left_colon"],
    }

    assert runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="morphology",
                comparator="eq",
                value="sessile",
            )
        ),
        values,
    )
    assert not runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="morphology",
                comparator="eq",
                value="pedunculated",
            )
        ),
        values,
    )
    assert runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="morphology",
                comparator="ne",
                value="pedunculated",
            )
        ),
        values,
    )
    assert not runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="morphology",
                comparator="ne",
                value="sessile",
            )
        ),
        values,
    )
    assert runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="size_mm",
                comparator="gt",
                value=10,
            )
        ),
        values,
    )
    assert runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="size_mm",
                comparator="gt",
                value=12,
            )
        ),
        values,
    )
    assert runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="size_mm",
                comparator="gte",
                value=12,
            )
        ),
        values,
    )
    assert runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="size_mm",
                comparator="gte",
                value=13,
            )
        ),
        values,
    )
    assert runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="size_mm",
                comparator="lt",
                value=20,
            )
        ),
        values,
    )
    assert not runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="size_mm",
                comparator="lt",
                value=12,
            )
        ),
        values,
    )
    assert runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="size_mm",
                comparator="lte",
                value=12,
            )
        ),
        values,
    )
    assert not runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="size_mm",
                comparator="lte",
                value=11,
            )
        ),
        values,
    )
    assert runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="location",
                comparator="in",
                values=["left_colon", "rectum"],
            )
        ),
        values,
    )
    assert not runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="location",
                comparator="in",
                values=["transverse"],
            )
        ),
        values,
    )
    assert runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="location",
                comparator="not_in",
                values=["right_colon"],
            )
        ),
        values,
    )
    assert not runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="location",
                comparator="not_in",
                values=["left_colon"],
            )
        ),
        values,
    )
    assert not runtime._evaluate_clause(
        _normalize_clause_or_fail(
            FindingsValidatorConditionClause(
                classification="missing",
                comparator="eq",
                value="x",
            )
        ),
        values,
    )


def test_normalize_condition_clause_returns_none_for_blank_classification() -> None:
    clause = FindingsValidatorConditionClause(
        classification="",
        comparator="eq",
        value="x",
    )
    assert runtime._normalize_condition_clause(clause) is None


def test_missing_requirement_references_cover_all_reference_kinds() -> None:
    occurrence = reported._RuntimeFindingOccurrence(
        finding="colon_polyp",
        classifications={"size_mm": [12], "retrieval": ["snare"]},
        classification_units={"size_mm": ["mm"]},
        interventions=["resection"],
    )

    requirements = [
        ValidatorRequirementReference(kind="classification", name="morphology"),
        ValidatorRequirementReference(
            kind="classification_choice",
            name="net",
            names=["net", "basket"],
        ),
        ValidatorRequirementReference(kind="finding", name="ulcer"),
        ValidatorRequirementReference(kind="intervention", name="biopsy"),
        ValidatorRequirementReference(
            kind="unit",
            name="cm",
            classification="size_mm",
        ),
    ]

    assert runtime._missing_requirement_references(
        requirements,
        occurrence=occurrence,
        all_occurrences=[occurrence],
    ) == [
        "classification:morphology",
        "classification_choice:net|basket",
        "finding:ulcer",
        "intervention:biopsy",
        "unit:cm",
    ]


def test_missing_requirement_references_accepts_any_classification_choice() -> None:
    occurrence = reported._RuntimeFindingOccurrence(
        finding="colon_polyp",
        classifications={"retrieval": ["snare"]},
        classification_units={},
        interventions=[],
    )

    assert (
        runtime._missing_requirement_references(
            [
                ValidatorRequirementReference(
                    kind="classification_choice",
                    name="net",
                    names=["net", "snare"],
                )
            ],
            occurrence=occurrence,
            all_occurrences=[occurrence],
        )
        == []
    )


def test_classification_data_type_hint_covers_binary_and_non_categorical() -> None:
    boolean_descriptor = ClassificationChoiceDescriptor.model_validate(
        {
            "name": "present_descriptor",
            "classification_choice_descriptor_type": "boolean",
            "selection_multiple": False,
        }
    )
    numeric_descriptor = ClassificationChoiceDescriptor.model_validate(
        {
            "name": "size_descriptor",
            "classification_choice_descriptor_type": "numeric",
            "selection_multiple": False,
        }
    )
    binary_choice = ClassificationChoice.model_validate(
        {
            "name": "present_choice",
            "classification_choice_descriptors": ["present_descriptor"],
        }
    )
    numeric_choice = ClassificationChoice.model_validate(
        {
            "name": "size_choice",
            "classification_choice_descriptors": ["size_descriptor"],
        }
    )

    binary_classification = Classification.model_validate(
        {
            "name": "binary_classification",
            "classification_choices": ["present_choice", "absent_choice"],
        }
    )
    numeric_classification = Classification.model_validate(
        {
            "name": "numeric_classification",
            "classification_choices": ["size_choice"],
        }
    )

    assert (
        runtime._classification_data_type_hint(
            classification=binary_classification,
            classification_choices={"present_choice": binary_choice},
            classification_choice_descriptors={
                "present_descriptor": boolean_descriptor
            },
        )[0]
        == "binary"
    )
    assert (
        runtime._classification_data_type_hint(
            classification=numeric_classification,
            classification_choices={"size_choice": numeric_choice},
            classification_choice_descriptors={"size_descriptor": numeric_descriptor},
        )[0]
        == "non_categorical"
    )
    assert (
        runtime._classification_data_type_hint(
            classification=None,
            classification_choices={},
            classification_choice_descriptors={},
        )[0]
        == "unknown"
    )


@pytest.mark.parametrize("mixed", [False, True])
def test_findings_runtime_reports_missing_generic_references(mixed: bool) -> None:
    validator = FindingsValidator.model_validate(
        {
            "name": "polyp_requires_context",
            "finding": "colon_polyp",
            "operator": "condition",
            "query": {
                "finding": "colon_polyp",
                "operator": "condition",
                "condition": {
                    "all": [
                        {
                            "classification": "size_mm",
                            "comparator": "gte",
                            "value": 10,
                        }
                    ],
                    "then_requires": [
                        {"kind": "finding", "name": "bleeding"},
                        *([{"classification": "lst"}] if mixed else []),
                        {"kind": "intervention", "name": "resection"},
                        {
                            "kind": "unit",
                            "name": "cm",
                            "classification": "size_mm",
                        },
                    ],
                },
            },
        }
    )

    result = runtime.evaluate_findings_validator_runtime(
        validator,
        reported_findings=[
            {
                "finding": "colon_polyp",
                "classifications": [{"classification": "size_mm", "value": 12}],
            }
        ],
    )

    assert result["ok"] is False
    assert result["triggered_occurrences"] == 1
    if mixed:
        assert result["issues"][0]["code"] == "missing_required_classification"
        for label in ("lst", "finding:bleeding", "intervention:resection", "unit:cm"):
            assert label in result["issues"][0]["message"]
        return
    assert result["issues"][0]["code"] == "missing_required_reference"
    assert result["issues"][0]["message"].startswith("Erforderliche Angaben fehlen:")
    assert "intervention:resection" in result["issues"][0]["message"]
    assert result["issues"][0]["details"]["missing_requirements"] == [
        "finding:bleeding",
        "intervention:resection",
        "unit:cm",
    ]


def test_intervention_validator_runtime_covers_condition_missing_and_unsupported() -> (
    None
):
    validator = InterventionValidator.model_validate(
        {
            "name": "needs_resection_if_large",
            "finding": "colon_polyp",
            "intervention": "resection",
            "operator": "condition",
            "query": {
                "finding": "colon_polyp",
                "intervention": "resection",
                "operator": "condition",
                "condition": {
                    "all": [
                        {
                            "classification": "size_mm",
                            "comparator": "gt",
                            "value": 10,
                        }
                    ],
                    "then_requires": [{"kind": "finding", "name": "bleeding"}],
                },
            },
        }
    )

    missing_result = runtime.evaluate_intervention_validator_runtime(
        validator,
        interventions={"resection": Intervention(name="resection")},
        reported_findings=[
            {
                "finding": "colon_polyp",
                "classifications": [{"classification": "size_mm", "value": 12}],
                "interventions": [],
            }
        ],
    )
    unsupported_result = runtime.evaluate_intervention_validator_runtime(
        cast(
            InterventionValidator,
            type(
                "_UnsupportedInterventionValidator",
                (),
                {
                    "name": "bad_intervention",
                    "name_de": "",
                    "name_en": "",
                    "finding": "colon_polyp",
                    "intervention": "resection",
                    "operator": "invalid",
                    "precedence": "required",
                    "query": type(
                        "_UnsupportedInterventionQuery", (), {"condition": None}
                    )(),
                },
            )(),
        ),
        interventions={},
        reported_findings=[],
    )

    assert missing_result["ok"] is False
    assert missing_result["issues"][0]["code"] == "missing_required_intervention"
    assert missing_result["issues"][0]["details"]["missing_requirements"] == [
        "finding:bleeding"
    ]
    assert unsupported_result["issues"][0]["code"] == (
        "unsupported_intervention_validator_operator"
    )


def test_unit_validator_runtime_covers_exists_missing_condition_and_unsupported() -> (
    None
):
    exists_validator = UnitValidator.model_validate(
        {
            "name": "needs_mm",
            "finding": "colon_polyp",
            "classification": "size_mm",
            "unit": "mm",
            "operator": "exists",
        }
    )
    missing_validator = UnitValidator.model_validate(
        {
            "name": "forbid_cm",
            "finding": "colon_polyp",
            "classification": "size_mm",
            "unit": "cm",
            "operator": "missing",
        }
    )
    condition_validator = UnitValidator.model_validate(
        {
            "name": "needs_mm_if_large",
            "finding": "colon_polyp",
            "classification": "size_mm",
            "unit": "mm",
            "operator": "condition",
            "query": {
                "finding": "colon_polyp",
                "classification": "size_mm",
                "unit": "mm",
                "operator": "condition",
                "condition": {
                    "all": [
                        {
                            "classification": "size_mm",
                            "comparator": "gte",
                            "value": 10,
                        }
                    ],
                    "then_requires": [{"kind": "intervention", "name": "resection"}],
                },
            },
        }
    )

    payload = [
        {
            "finding": "colon_polyp",
            "classifications": [
                {"classification": "size_mm", "value": 12, "unit": "mm"}
            ],
            "interventions": [],
        }
    ]

    assert runtime.evaluate_unit_validator_runtime(
        exists_validator,
        units={"mm": Unit(name="mm", abbreviation="mm")},
        reported_findings=payload,
    )["ok"]
    assert runtime.evaluate_unit_validator_runtime(
        missing_validator,
        units={},
        reported_findings=payload,
    )["ok"]

    missing_condition = runtime.evaluate_unit_validator_runtime(
        condition_validator,
        units={"mm": Unit(name="mm", abbreviation="mm")},
        reported_findings=payload,
    )
    unsupported = runtime.evaluate_unit_validator_runtime(
        cast(
            UnitValidator,
            type(
                "_UnsupportedUnitValidator",
                (),
                {
                    "name": "bad_unit",
                    "name_de": "",
                    "name_en": "",
                    "finding": "colon_polyp",
                    "classification": "size_mm",
                    "unit": "mm",
                    "operator": "invalid",
                    "precedence": "required",
                    "query": type("_UnsupportedUnitQuery", (), {"condition": None})(),
                },
            )(),
        ),
        units={},
        reported_findings=[],
    )

    assert missing_condition["ok"] is False
    assert missing_condition["issues"][0]["code"] == "missing_required_unit"
    assert missing_condition["issues"][0]["details"]["missing_requirements"] == [
        "intervention:resection"
    ]
    assert unsupported["issues"][0]["code"] == "unsupported_unit_validator_operator"


def test_classification_validator_runtime_covers_missing_condition_and_unsupported() -> (
    None
):
    validator = ClassificationValidator.model_validate(
        {
            "name": "needs_lst_if_large",
            "finding": "colon_polyp",
            "classification": "lst",
            "operator": "condition",
            "query": {
                "finding": "colon_polyp",
                "classification": "lst",
                "operator": "condition",
                "condition": {
                    "all": [
                        {
                            "classification": "size_mm",
                            "comparator": "gt",
                            "value": 10,
                        }
                    ],
                    "then_requires": [{"kind": "intervention", "name": "resection"}],
                },
            },
        }
    )

    choice = ClassificationChoice.model_validate(
        {
            "name": "size_choice",
            "classification_choice_descriptors": ["size_descriptor"],
        }
    )
    descriptor = ClassificationChoiceDescriptor.model_validate(
        {
            "name": "size_descriptor",
            "classification_choice_descriptor_type": "numeric",
            "selection_multiple": False,
        }
    )
    classification = Classification.model_validate(
        {
            "name": "lst",
            "classification_choices": ["size_choice"],
        }
    )

    result = runtime.evaluate_classification_validator_runtime(
        validator,
        classifications={"lst": classification},
        classification_choices={"size_choice": choice},
        classification_choice_descriptors={"size_descriptor": descriptor},
        reported_findings=[
            {
                "finding": "colon_polyp",
                "classifications": [{"classification": "size_mm", "value": 12}],
                "interventions": [],
            }
        ],
    )
    unsupported = runtime.evaluate_classification_validator_runtime(
        cast(
            ClassificationValidator,
            type(
                "_UnsupportedClassificationValidator",
                (),
                {
                    "name": "bad_classification",
                    "name_de": "",
                    "name_en": "",
                    "finding": "colon_polyp",
                    "classification": "lst",
                    "operator": "invalid",
                    "precedence": "required",
                    "query": type(
                        "_UnsupportedClassificationQuery",
                        (),
                        {"condition": None},
                    )(),
                },
            )(),
        ),
        classifications={},
        classification_choices={},
        classification_choice_descriptors={},
        reported_findings=[],
    )

    assert result["ok"] is False
    assert result["issues"][0]["code"] == "missing_required_reference"
    assert result["issues"][0]["details"]["missing_requirements"] == [
        "intervention:resection"
    ]
    assert unsupported["issues"][0]["code"] == (
        "unsupported_classification_validator_operator"
    )


@pytest.mark.parametrize(
    "owner, names",
    [
        (
            fhir,
            [
                "FhirTerminologyValidatedFindingResultDataDict",
                "export_reported_findings_to_fhir_observations",
                "export_terminology_validated_fhir_observations",
                "import_fhir_observations_to_reported_findings",
                "import_terminology_validated_fhir_observations",
            ],
        ),
        (terminology, ["validate_reported_findings_against_terminology"]),
        (
            results,
            [
                "ClassificationValidatorExecutionDataDict",
                "ExaminationValidatorDependencyStatusDataDict",
                "ExaminationValidatorExecutionDataDict",
                "FindingsValidatorExecutionDataDict",
                "InterventionValidatorExecutionDataDict",
                "ReportTemplateRuntimeValidationResultDataDict",
                "RuntimeValidationIssueDataDict",
                "UnitValidatorExecutionDataDict",
            ],
        ),
    ],
)
def test_relocated_public_apis_preserve_import_identity(
    owner: ModuleType, names: list[str]
) -> None:
    for name in names:
        assert getattr(legacy_runtime, name) is getattr(owner, name)
        assert getattr(report_template, name) is getattr(owner, name)


def test_classification_with_only_descriptor_free_choices() -> None:
    validator = ClassificationValidator.model_validate(
        {
            "name": "check",
            "finding": "polyp",
            "classification": "shape",
            "operator": "exists",
            "query": {
                "finding": "polyp",
                "classification": "shape",
                "operator": "exists",
            },
        }
    )
    hint = runtime._build_classification_hint(
        validator=validator,
        classifications={
            "shape": Classification.model_validate(
                {"name": "shape", "classification_choices": ["flat"]}
            )
        },
        classification_choices={
            "flat": ClassificationChoice.model_validate(
                {"name": "flat", "classification_choice_descriptors": []}
            )
        },
        classification_choice_descriptors={},
    )
    assert hint.get("descriptor_free_choice_names") == ["flat"]
