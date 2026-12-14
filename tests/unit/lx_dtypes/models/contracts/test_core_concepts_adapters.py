from __future__ import annotations

from collections.abc import Callable
from functools import partial
from math import isfinite
from typing import Any, cast

import pytest
from pydantic import ValidationError

from lx_dtypes.knowledge_bases import list_packaged_knowledge_bases
from lx_dtypes.models.contracts import (
    ClassificationChoiceDescriptorCore,
    CoreConceptCollection,
    FindingCore,
    core_concept_to_storage,
    kb_to_core_concepts_payload,
    record_to_core_concept,
)
from lx_dtypes.models.contracts.adapters import CoreConceptName
from lx_dtypes.models.interface.DataLoader import DataLoader
from lx_dtypes.models.knowledge_base.citation.Citation import Citation
from lx_dtypes.models.knowledge_base.classification.Classification import Classification
from lx_dtypes.models.knowledge_base.classification.ClassificationType import (
    ClassificationType,
)
from lx_dtypes.models.knowledge_base.classification_choice.ClassificationChoice import (
    ClassificationChoice,
)
from lx_dtypes.models.knowledge_base.classification_choice_descriptor.ClassificationChoiceDescriptor import (
    ClassificationChoiceDescriptor,
)
from lx_dtypes.models.knowledge_base.examination.Examination import Examination
from lx_dtypes.models.knowledge_base.examination.ExaminationType import ExaminationType
from lx_dtypes.models.knowledge_base.finding._Finding import Finding
from lx_dtypes.models.knowledge_base.finding._FindingType import FindingType
from lx_dtypes.models.knowledge_base.indication.Indication import Indication
from lx_dtypes.models.knowledge_base.indication.IndicationType import IndicationType
from lx_dtypes.models.knowledge_base.information_source.InformationSource import (
    InformationSource,
)
from lx_dtypes.models.knowledge_base.information_source.InformationSourceType import (
    InformationSourceType,
)
from lx_dtypes.models.knowledge_base.intervention.Intervention import Intervention
from lx_dtypes.models.knowledge_base.intervention.InterventionType import (
    InterventionType,
)
from lx_dtypes.models.knowledge_base.unit.Unit import Unit
from lx_dtypes.models.knowledge_base.unit.UnitType import UnitType
from lx_dtypes.names import (
    ClassificationChoiceDescriptorTypes,
    NumericDistributionChoices,
)
from tests.fixtures.lx_dtypes.models.interface import assert_retained_release_warnings
from tests.paths import PACKAGE_ROOT

_LIST_FIELDS: dict[CoreConceptName, list[str]] = {
    "classification": ["classification_choices", "classification_types"],
    "classification_choice": ["classification_choice_descriptors"],
    "classification_choice_descriptor": ["selection_options"],
    "classification_type": [],
    "examination": ["findings", "examination_types", "indications"],
    "examination_type": [],
    "finding": [
        "finding_types",
        "classifications",
        "interventions",
        "caused_by_interventions",
    ],
    "finding_type": [],
    "indication": ["indication_types", "classifications", "interventions"],
    "indication_type": [],
    "intervention": ["intervention_types"],
    "intervention_type": [],
    "unit": ["unit_types"],
    "unit_type": [],
    "information_source": ["information_source_types"],
    "information_source_type": [],
    "citation": ["keywords"],
}


def _sample_storage_by_concept() -> dict[CoreConceptName, dict[str, Any]]:
    return {
        "classification": {
            "name": "classification_a",
            "classification_choices": "choice_1,choice_2",
            "classification_types": "type_1",
            "tags": "tag_a,tag_b",
        },
        "classification_choice": {
            "name": "choice_a",
            "classification_choice_descriptors": "descriptor_1,descriptor_2",
            "tags": "tag_a,tag_b",
        },
        "classification_choice_descriptor": {
            "name": "descriptor_a",
            "classification_choice_descriptor_type": "numeric",
            "unit": "mm",
            "numeric_distribution": "uniform",
            "selection_options": "opt_1,opt_2",
            "tags": "tag_a,tag_b",
        },
        "classification_type": {
            "name": "classification_type_a",
            "tags": "tag_a,tag_b",
        },
        "examination": {
            "name": "exam_a",
            "findings": "finding_1,finding_2",
            "examination_types": "exam_type_1",
            "indications": "indication_1",
            "tags": "tag_a,tag_b",
        },
        "examination_type": {
            "name": "examination_type_a",
            "tags": "tag_a,tag_b",
        },
        "finding": {
            "name": "finding_a",
            "finding_types": "finding_type_1",
            "classifications": "classification_1,classification_2",
            "interventions": "intervention_1",
            "caused_by_interventions": "intervention_2",
            "tags": "tag_a,tag_b",
        },
        "finding_type": {
            "name": "finding_type_a",
            "tags": "tag_a,tag_b",
        },
        "indication": {
            "name": "indication_a",
            "indication_types": "indication_type_1",
            "classifications": "classification_1",
            "interventions": "intervention_1,intervention_2",
            "tags": "tag_a,tag_b",
        },
        "indication_type": {
            "name": "indication_type_a",
            "tags": "tag_a,tag_b",
        },
        "intervention": {
            "name": "intervention_a",
            "intervention_types": "intervention_type_1",
            "tags": "tag_a,tag_b",
        },
        "intervention_type": {
            "name": "intervention_type_a",
            "tags": "tag_a,tag_b",
        },
        "unit": {
            "name": "unit_a",
            "abbreviation": "mm",
            "unit_types": "unit_type_1",
            "tags": "tag_a,tag_b",
        },
        "unit_type": {
            "name": "unit_type_a",
            "tags": "tag_a,tag_b",
        },
        "information_source": {
            "name": "source_a",
            "information_source_types": "source_type_1",
            "tags": "tag_a,tag_b",
        },
        "information_source_type": {
            "name": "source_type_a",
            "tags": "tag_a,tag_b",
        },
        "citation": {
            "name": "citation_a",
            "citation_key": "citation_key_a",
            "title": "Citation title",
            "authors": ["author_a", "author_b"],
            "keywords": "kw_a,kw_b",
            "identifiers": {"pmid": "123"},
            "tags": "tag_a,tag_b",
        },
    }


def _sample_model_factories() -> dict[CoreConceptName, Callable[[], Any]]:
    return {
        "classification": lambda: Classification(
            name="classification_model",
            classification_choices=["choice_1", "choice_2"],
            classification_types=["type_1"],
            tags=["tag_a", "tag_b"],
        ),
        "classification_choice": lambda: ClassificationChoice(
            name="choice_model",
            classification_choice_descriptors=["descriptor_1", "descriptor_2"],
            tags=["tag_a", "tag_b"],
        ),
        "classification_choice_descriptor": lambda: ClassificationChoiceDescriptor(
            name="descriptor_model",
            classification_choice_descriptor_type=(
                ClassificationChoiceDescriptorTypes.NUMERIC
            ),
            unit="mm",
            numeric_distribution=NumericDistributionChoices.UNIFORM,
            selection_options=["opt_1", "opt_2"],
            tags=["tag_a", "tag_b"],
        ),
        "classification_type": lambda: ClassificationType(
            name="classification_type_model",
            tags=["tag_a", "tag_b"],
        ),
        "examination": lambda: Examination(
            name="exam_model",
            findings=["finding_1", "finding_2"],
            examination_types=["exam_type_1"],
            indications=["indication_1"],
            tags=["tag_a", "tag_b"],
        ),
        "examination_type": lambda: ExaminationType(
            name="examination_type_model",
            tags=["tag_a", "tag_b"],
        ),
        "finding": lambda: Finding(
            name="finding_model",
            finding_types=["finding_type_1"],
            classifications=["classification_1", "classification_2"],
            interventions=["intervention_1"],
            caused_by_interventions=["intervention_2"],
            tags=["tag_a", "tag_b"],
        ),
        "finding_type": lambda: FindingType(
            name="finding_type_model",
            tags=["tag_a", "tag_b"],
        ),
        "indication": lambda: Indication(
            name="indication_model",
            indication_types=["indication_type_1"],
            classifications=["classification_1"],
            interventions=["intervention_1", "intervention_2"],
            tags=["tag_a", "tag_b"],
        ),
        "indication_type": lambda: IndicationType(
            name="indication_type_model",
            tags=["tag_a", "tag_b"],
        ),
        "intervention": lambda: Intervention(
            name="intervention_model",
            intervention_types=["intervention_type_1"],
            tags=["tag_a", "tag_b"],
        ),
        "intervention_type": lambda: InterventionType(
            name="intervention_type_model",
            tags=["tag_a", "tag_b"],
        ),
        "unit": lambda: Unit(
            name="unit_model",
            abbreviation="mm",
            unit_types=["unit_type_1"],
            tags=["tag_a", "tag_b"],
        ),
        "unit_type": lambda: UnitType(
            name="unit_type_model",
            tags=["tag_a", "tag_b"],
        ),
        "information_source": lambda: InformationSource(
            name="source_model",
            information_source_types=["source_type_1"],
            tags=["tag_a", "tag_b"],
        ),
        "information_source_type": lambda: InformationSourceType(
            name="source_type_model",
            tags=["tag_a", "tag_b"],
        ),
        "citation": lambda: Citation(
            name="citation_model",
            citation_key="citation_key_model",
            title="Citation title",
            authors=["author_a", "author_b"],
            keywords=["kw_a", "kw_b"],
            identifiers={"pmid": "123"},
            tags=["tag_a", "tag_b"],
        ),
    }


@pytest.mark.parametrize("concept", list(_LIST_FIELDS.keys()))
def test_core_concept_roundtrip_storage_conversion(concept: CoreConceptName) -> None:
    sample = _sample_storage_by_concept()[concept]

    canonical = record_to_core_concept(concept, sample)
    storage = core_concept_to_storage(concept, canonical)
    canonical_roundtrip = record_to_core_concept(concept, storage)

    for field in _LIST_FIELDS[concept]:
        assert isinstance(storage[field], str)
        assert isinstance(getattr(canonical, field), list)

    assert canonical_roundtrip.model_dump(mode="python") == canonical.model_dump(
        mode="python"
    )


@pytest.mark.parametrize("concept", list(_LIST_FIELDS.keys()))
def test_core_concept_model_and_ddict_parity(concept: CoreConceptName) -> None:
    factory = _sample_model_factories()[concept]
    model_instance = factory()

    canonical_from_model = record_to_core_concept(concept, model_instance)
    canonical_from_ddict = record_to_core_concept(concept, model_instance.ddict)

    assert canonical_from_model.model_dump(
        mode="python"
    ) == canonical_from_ddict.model_dump(mode="python")


def test_kb_to_core_concepts_payload_exports_all_concepts() -> None:
    package_data_dir = PACKAGE_ROOT / "data"
    loader = DataLoader(input_dirs=[package_data_dir])
    loader.load_module_configs()
    kb = loader.load_knowledge_base("report_template_examples")

    payload = kb_to_core_concepts_payload(kb)
    dumped = payload.model_dump(mode="python")

    assert dumped["module_name"] == "report_template_examples"
    for concept in _LIST_FIELDS:
        assert concept in dumped
        assert isinstance(dumped[concept], list)

    assert {item["name"] for item in dumped["classification_type"]}
    assert {item["name"] for item in dumped["examination_type"]}
    assert dumped["knowledge_base_module"] == dumped["module_name"]
    assert dumped["knowledge_base_version"] == "0.1.1"


@pytest.mark.parametrize(
    "payload",
    [
        {
            "module_name": "module_a",
            "knowledge_base_module": "module_a",
        },
        {
            "module_name": "module_a",
            "knowledge_base_version": "1.0.0",
        },
        {
            "module_name": "module_a",
            "knowledge_base_module": "module_b",
            "knowledge_base_version": "1.0.0",
        },
    ],
)
def test_core_concept_collection_rejects_ambiguous_identity(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        CoreConceptCollection.model_validate(payload)


def test_core_concept_collection_rejects_dangling_reference() -> None:
    with pytest.raises(ValidationError, match="unknown classification_type"):
        CoreConceptCollection.model_validate(
            {
                "module_name": "test",
                "classification": [
                    {
                        "name": "classification_a",
                        "classification_types": ["missing_type"],
                    }
                ],
            }
        )


@pytest.mark.parametrize(
    "payload,missing_target",
    [
        (
            {
                "module_name": "test",
                "classification_choice_descriptor": [
                    {"name": "diameter", "unit": "missing_unit"}
                ],
            },
            "unknown unit name",
        ),
        (
            {
                "module_name": "test",
                "finding": [
                    {
                        "name": "finding_a",
                        "caused_by_interventions": ["missing_intervention"],
                    }
                ],
            },
            "unknown intervention names",
        ),
    ],
)
def test_core_concept_collection_rejects_all_mapped_dangling_references(
    payload: dict[str, object],
    missing_target: str,
) -> None:
    with pytest.raises(ValidationError, match=missing_target):
        CoreConceptCollection.model_validate(payload)


def test_core_concept_collection_rejects_duplicate_semantic_identity() -> None:
    with pytest.raises(ValidationError, match="finding names must be unique"):
        CoreConceptCollection.model_validate(
            {
                "module_name": "test",
                "finding": [{"name": "finding_a"}, {"name": "finding_a"}],
            }
        )


def test_core_concept_collection_rejects_duplicate_or_empty_references() -> None:
    with pytest.raises(ValidationError, match="must contain unique names"):
        CoreConceptCollection.model_validate(
            {
                "module_name": "test",
                "finding_type": [{"name": "finding_type_a"}],
                "finding": [
                    {
                        "name": "finding_a",
                        "finding_types": ["finding_type_a", "finding_type_a"],
                    }
                ],
            }
        )


@pytest.mark.parametrize(
    "descriptor",
    [
        {"name": "diameter", "numeric_min": float("nan")},
        {"name": "diameter", "numeric_max": float("inf")},
        {
            "name": "diameter",
            "numeric_distribution_params": {"mean": float("-inf")},
        },
        {"name": "diameter", "numeric_min": 2, "numeric_max": 1},
        {
            "name": "choice",
            "selection_multiple_n_min": 2,
            "selection_multiple_n_max": 1,
        },
        {
            "name": "choice",
            "selection_options": ["known"],
            "selection_default_options": {"missing": 1.0},
        },
        {
            "name": "choice",
            "selection_options": ["known"],
            "selection_default_options": {"known": 1.1},
        },
    ],
)
def test_core_concept_collection_rejects_invalid_descriptor_values(
    descriptor: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        CoreConceptCollection.model_validate(
            {
                "module_name": "test",
                "classification_choice_descriptor": [descriptor],
            }
        )


def test_core_concept_collection_rejects_empty_citation_identity() -> None:
    with pytest.raises(ValidationError):
        CoreConceptCollection.model_validate(
            {
                "module_name": "test",
                "citation": [{"name": "citation", "citation_key": " ", "title": " "}],
            }
        )


def test_kb_snapshot_normalizes_unbounded_descriptor_sentinels() -> None:
    descriptor = ClassificationChoiceDescriptor(name="unbounded")

    canonical = cast(
        ClassificationChoiceDescriptorCore,
        record_to_core_concept("classification_choice_descriptor", descriptor),
    )

    assert canonical.numeric_min is None
    assert canonical.numeric_max is None
    assert canonical.unit is None


def test_packaged_snapshot_contains_only_finite_descriptor_numbers() -> None:
    for package in list_packaged_knowledge_bases():
        loader = DataLoader(input_dirs=[package.installed_data_root()])

        load = partial(loader.load_knowledge_base, package.module_name)

        kb = (
            assert_retained_release_warnings(load)
            if (package.module_name, package.version)
            == ("star_upper_gi", "0.1.1.post1")
            else load()
        )
        snapshot = kb_to_core_concepts_payload(kb)
        assert snapshot.knowledge_base_version == package.version
        for descriptor in snapshot.classification_choice_descriptor:
            scalar_values = (
                descriptor.numeric_min,
                descriptor.numeric_max,
                descriptor.default_value_num,
            )
            assert all(value is None or isfinite(value) for value in scalar_values)
            assert all(
                not isinstance(value, float) or isfinite(value)
                for value in descriptor.numeric_distribution_params.values()
            )
            assert all(
                isfinite(value)
                for value in descriptor.selection_default_options.values()
            )


def test_finding_tags_fit_the_projected_vocabulary() -> None:
    tag = "t" * 100
    finding = record_to_core_concept("finding", Finding(name="finding", tags=[tag]))
    assert finding.tags == [tag]
    assert core_concept_to_storage("finding", finding)["tags"] == tag
    assert (
        FindingCore.model_json_schema()["properties"]["tags"]["items"]["maxLength"]
        == 100
    )
    with pytest.raises(ValidationError, match="at most 100 characters"):
        FindingCore(name="finding", tags=["t" * 101])
