"""Technical examples only. No clinical recommendations or approved mappings."""

import json

import pytest
from pydantic import ValidationError

from lx_dtypes.models.contracts.dtypes_record_persistence import (
    dump_dtypes_record_persistence_payload,
)
from lx_dtypes.models.contracts.process_evidence import (
    UCUM,
    Coding,
    ConceptMap,
    ProcessEvidence,
    ProcessProfile,
    ProcessRule,
    Quantity,
)
from lx_dtypes.models.contracts.report_rules import editor_contract
from lx_dtypes.models.knowledge_base.validators.ValidatorRuntime import (
    evaluate_process_rule,
)
from lx_dtypes.models.ledger.p_examination.Pydantic import PExamination

SYSTEM = "urn:test:observations"
UNIT = Coding(system=UCUM, version="1", code="mm")
OTHER = Coding(system=UCUM, version="1", code="cm")
SIDE = Coding(system="urn:test:side", version="2", code="L")
RELEASES = {(UCUM, "1"): {"mm", "cm"}, (SIDE.system, "2"): {"L"}}


def profile() -> ProcessProfile:
    return ProcessProfile.model_validate(
        {
            "schema_version": "process_profile_v1",
            "system": SYSTEM,
            "version": "1",
            "owner": "test",
            "parents": {
                "study": [None],
                "series": ["study"],
                "specimen": [None],
                "block": ["specimen"],
                "slide": ["block"],
            },
            "bindings": {"laterality.left": [SIDE]},
            "value_sets": {"laterality": [SIDE]},
            "measurements": {
                "extent": {"measurement_type": "length", "units": [UNIT, OTHER]}
            },
        }
    )


def evidence() -> ProcessEvidence:
    return ProcessEvidence.model_validate(
        {
            "schema_version": "process_evidence_v1",
            "profile": SYSTEM,
            "version": "1",
            "nodes": [
                {
                    "id": "a",
                    "kind": "study",
                    "external_ids": {"urn:dicom:uid": "2.25.123"},
                },
                {
                    "id": "b",
                    "kind": "series",
                    "parent": "a",
                    "attributes": {
                        "extent": {
                            "measurement_type": "length",
                            "value": 5,
                            "unit": UNIT,
                            "reference_low": 0,
                            "reference_high": 8,
                        }
                    },
                },
                {"id": "c", "kind": "specimen"},
                {"id": "d", "parent": "c", "kind": "block"},
                {
                    "id": "e",
                    "parent": "d",
                    "kind": "slide",
                    "attributes": {"laterality": SIDE},
                },
            ],
        }
    )


def test_serialization_and_persistence() -> None:
    data = profile().validate_evidence(evidence().model_dump(mode="json"), RELEASES)
    exam = PExamination(patient="p", examination="study", process_evidence=data)
    assert exam.serialized_model.model_dump()["process_evidence"] == data.model_dump()
    record = dump_dtypes_record_persistence_payload(exam)
    assert PExamination.model_validate(record).process_evidence == data
    assert (
        "process_evidence"
        not in PExamination(patient="p", examination="study").model_dump()
    )
    with pytest.raises(ValidationError):
        dump_dtypes_record_persistence_payload(
            {**record, "process_evidence": {"schema_version": "unknown"}}
        )


@pytest.mark.parametrize("parent", ["absent", "b", "e"])
def test_invalid_hierarchy(parent: str) -> None:
    data = evidence()
    data.nodes[1].parent = parent
    with pytest.raises(ValueError):
        profile().validate_evidence(data.model_dump(), RELEASES)


@pytest.mark.parametrize(
    "patch",
    [
        {"value": True},
        {"value": float("inf")},
        {"reference_low": 2, "reference_high": 1},
        {"unit": SIDE},
    ],
)
def test_bad_quantity(patch: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Quantity.model_validate(
            {"measurement_type": "length", "unit": UNIT, "value": 0, **patch}
        )


def test_concept_map_exchange_requires_independent_releases() -> None:
    source = profile()
    resource = ConceptMap.from_profile(source, RELEASES)
    copy = ConceptMap.model_validate_json(resource.model_dump_json())
    assert copy.import_bindings(source, {"laterality.left"}, RELEASES) == source
    with pytest.raises(ValueError, match="source concept"):
        copy.import_bindings(source, set(), RELEASES)
    with pytest.raises(ValueError, match="release"):
        copy.import_bindings(source, {"laterality.left"}, {(SIDE.system, "3"): {"L"}})
    copy.group[0].element[0].target[0].code = "unknown"
    with pytest.raises(ValueError, match="Unknown code"):
        copy.import_bindings(source, {"laterality.left"}, RELEASES)


def test_rule_respects_profile_occurrence_and_unit() -> None:
    rule = ProcessRule.model_validate(
        {
            "schema_version": json.loads(editor_contract())["version"],
            "profile": SYSTEM,
            "version": "1",
            "kind": "series",
            "condition": {
                "classification": "extent",
                "comparator": "gte",
                "value": 5,
                "then_requires": ["laterality"],
            },
            "unit": UNIT,
        }
    )
    data = evidence()
    assert evaluate_process_rule(profile(), rule, data, RELEASES) == {
        "b": ("laterality",)
    }
    rule.unit = OTHER
    assert evaluate_process_rule(profile(), rule, data, RELEASES) == {"b": None}
    rule.unit = UNIT
    data.nodes[1].attributes["laterality"] = SIDE
    assert evaluate_process_rule(profile(), rule, data, RELEASES) == {"b": ()}
    rule.version = "2"
    with pytest.raises(ValueError, match="mismatch"):
        evaluate_process_rule(profile(), rule, data, RELEASES)


def test_coded_condition_and_unresolved_evidence() -> None:
    rule = ProcessRule.model_validate(
        {
            "schema_version": "report_condition_v1",
            "profile": SYSTEM,
            "version": "1",
            "kind": "slide",
            "condition": {
                "classification": "laterality",
                "comparator": "in",
                "values": ["L"],
                "then_requires": ["extent"],
            },
        }
    )
    data = evidence()
    assert evaluate_process_rule(profile(), rule, data, RELEASES) == {"e": ("extent",)}
    data.nodes[4].attributes.clear()
    assert evaluate_process_rule(profile(), rule, data, RELEASES) == {"e": None}
    rule.condition.values = ["unknown"]
    with pytest.raises(ValueError, match="code"):
        evaluate_process_rule(profile(), rule, data, RELEASES)


def test_numeric_looking_codes_remain_distinct() -> None:
    config = profile()
    one = Coding(system=SIDE.system, version=SIDE.version, code="1")
    padded = Coding(system=SIDE.system, version=SIDE.version, code="01")
    config.value_sets["stage"] = [one, padded]
    releases = {**RELEASES, (SIDE.system, SIDE.version): {"L", "1", "01"}}
    rule = ProcessRule.model_validate(
        {
            "schema_version": "report_condition_v1",
            "profile": SYSTEM,
            "version": "1",
            "kind": "slide",
            "condition": {
                "classification": "stage",
                "comparator": "eq",
                "value": "1",
                "then_requires": ["extent"],
            },
        }
    )
    data = evidence()
    data.nodes[4].attributes["stage"] = padded
    assert evaluate_process_rule(config, rule, data, releases) == {"e": ()}
    data.nodes[4].attributes["stage"] = one
    assert evaluate_process_rule(config, rule, data, releases) == {"e": ("extent",)}


def test_revalidate_changed_evidence_before_use() -> None:
    data = evidence()
    extent = data.nodes[1].attributes["extent"]
    assert isinstance(extent, Quantity)
    extent.value = float("nan")
    with pytest.raises(ValidationError):
        profile().validate_evidence(data, RELEASES)
    data = evidence()
    data.nodes[1].id = "a"
    with pytest.raises(ValidationError, match="Duplicate"):
        profile().validate_evidence(data, RELEASES)
