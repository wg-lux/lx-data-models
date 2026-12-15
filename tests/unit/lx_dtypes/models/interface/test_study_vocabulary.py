"""Contract checks for editable controls and their stored values."""

from typing import get_args

import pytest
from pydantic import TypeAdapter, ValidationError

from lx_dtypes.knowledge_bases import get_packaged_knowledge_base
from lx_dtypes.models.contracts.application_settings import AnnotationProfession
from lx_dtypes.models.contracts.cohort_definition import CohortDefinition
from lx_dtypes.models.contracts.document_type import DocumentType
from lx_dtypes.models.contracts.reference_catalog import GenderAliasReference
from lx_dtypes.models.contracts.study_analysis import (
    StudyAnalysisDefinition,
    StudyCategorical,
    StudyInference,
    StudyPredicate,
    StudyRule,
)
from lx_dtypes.models.contracts.study_metadata import (
    StudyConceptReference,
    StudyMetadata,
)
from lx_dtypes.models.contracts.study_vocabulary import (
    STUDY_VOCABULARY_DIRECTORY,
    STUDY_VOCABULARY_FRAGMENTS,
    StudyVocabulary,
)
from lx_dtypes.models.contracts.table_import import TableSource
from lx_dtypes.models.interface.data_roots import package_data_root
from lx_dtypes.models.interface.KnowledgeBaseResolver import load_knowledge_base
from lx_dtypes.models.interface.study_vocabulary import (
    load_study_vocabulary,
    parse_study_vocabulary_overrides,
)
from lx_dtypes.models.meta.SensitiveMeta import SensitiveMeta
from lx_dtypes.utils.study_setup_yaml import parse_setup_yaml


def test_patient_choices_preserve_archived_gender_spellings() -> None:
    release = get_packaged_knowledge_base("endoreg_reference", "1.1.0")
    archived = load_knowledge_base(
        release.module_name,
        version=release.version,
        input_dirs=[release.installed_data_root()],
    )
    vocabulary = load_study_vocabulary()
    for alias in archived.reference_catalog["gender_alias"].payload.records:
        assert isinstance(alias, GenderAliasReference)
        assert vocabulary.resolve("gender", alias.name) == alias.gender.name


def test_catalogue_genders_and_document_types() -> None:
    vocabulary = load_study_vocabulary()
    reference = load_knowledge_base(
        "endoreg_host", version="1.0.0", input_dirs=[package_data_root()]
    )
    genders = {
        record.name for record in reference.reference_catalog["gender"].payload.records
    }
    for option in vocabulary.groups["gender"]:
        assert option.value in genders
        assert (
            SensitiveMeta.model_validate({"gender": option.value}).gender
            == option.value
        )
    assert vocabulary.resolve("gender", " DIVERS ") == "other"
    assert vocabulary.resolve("gender", "unbekannt") == "unknown"
    assert vocabulary.resolve("gender", "unregistered") is None
    assert vocabulary.label("gender", "m") == "Männlich"
    assert vocabulary.label("document_type", "histology_draft") == "Histologie-Entwurf"
    assert vocabulary.label("document_type", "referral") == "Überweisung"
    assert vocabulary.resolve("document_type", "referral") is None
    assert {item.value for item in vocabulary.groups["document_type"]} == set(
        DocumentType
    )
    assert {item.value for item in vocabulary.groups["profession"]} == set(
        AnnotationProfession
    )
    assert vocabulary.label("date_format", "%d.%m.%Y") == "TT.MM.JJJJ"
    assert vocabulary.label("date_format", "%d.%m.%y") == "TT.MM.JJ"


def test_options_and_defaults_fit_storage_contracts() -> None:
    vocabulary = load_study_vocabulary()
    for name, field in (
        ("role", StudyPredicate.model_fields["role"]),
        ("operator", StudyPredicate.model_fields["operator"]),
        ("rule_mode", StudyRule.model_fields["mode"]),
        ("inference_method", StudyInference.model_fields["method"]),
        ("categorical_method", StudyCategorical.model_fields["method"]),
        ("design", StudyCategorical.model_fields["design"]),
        ("missing", StudyCategorical.model_fields["missing"]),
        ("missing", StudyInference.model_fields["missing"]),
        ("analysis_status", StudyAnalysisDefinition.model_fields["status"]),
        ("delimiter", TableSource.model_fields["delimiter"]),
        ("encoding", TableSource.model_fields["encoding"]),
        ("concept_kind", StudyConceptReference.model_fields["kind"]),
    ):
        for option in vocabulary.groups[name]:
            assert (
                TypeAdapter(field.rebuild_annotation()).validate_python(option.value)
                == option.value
            )
        if isinstance(field.default, str):
            assert field.default in vocabulary.required[name]
        if name == "operator":
            assert {item.value for item in vocabulary.groups[name]} == set(
                get_args(field.annotation)
            )


def test_cohort_round_trip_and_layer_precedence() -> None:
    assert "vocabulary" not in StudyMetadata().model_dump()
    deployment = parse_study_vocabulary_overrides("""
schema_version: '1.0'
groups:
  gender:
    - {value: other, de: Lokal, en: Local}
  document_type:
    - {value: report_final, de: Abschlussbericht}
""")
    edits = {
        "gender": [
            {"value": "other", "de": "Studienwert"},
            {
                "value": "new_gender",
                "de": "Weiteres",
                "en": "Additional",
                "aliases": ["weitere"],
            },
        ],
        "document_type": [{"value": "report_draft", "selectable": False}],
    }
    cohort = CohortDefinition.model_validate(
        {
            "name": "Study",
            "hypothesis": "Example",
            "study_metadata": {"vocabulary": edits},
        }
    )
    restored = CohortDefinition.model_validate_json(cohort.model_dump_json())
    assert restored.study_metadata.model_dump()["vocabulary"] == edits
    combined = load_study_vocabulary(
        restored.study_metadata.vocabulary, deployment=deployment
    )
    assert combined.label("gender", "d") == "Studienwert"
    assert combined.label("gender", "d", "en") == "Local"
    assert combined.label("document_type", "report_final") == "Abschlussbericht"
    assert combined.resolve("document_type", "report_draft") is None
    assert combined.resolve("gender", "WEITERE") == "new_gender"
    assert SensitiveMeta.model_validate({"gender": "new_gender"}).gender == "new_gender"
    assert load_study_vocabulary().label("gender", "d") == "Divers"


@pytest.mark.parametrize(
    "edits",
    [
        {"unknown_group": [{"value": "male", "de": "Mann"}]},
        {"gender": [{"value": "male", "en": ""}]},
        {"gender": [{"value": "male", "en": None}]},
        {"gender": [{"value": "male", "aliases": ["D"]}]},
        {"gender": [{"value": "male", "aliases": ["Foo", "foo"]}]},
        {"gender": [{"value": "male", "de": "A"}, {"value": "male", "de": "B"}]},
        {"gender": [{"value": "missing_translation", "de": "A"}]},
        {"gender": [{"value": "null", "de": "A", "en": "B"}]},
        {"gender": [{"value": "divers", "de": "A", "en": "B"}]},
        {"document_type": [{"value": "pathology_draft", "de": "A", "en": "B"}]},
        {"document_type": [{"value": "referral", "selectable": True}]},
        {"operator": [{"value": "invalid", "de": "A", "en": "B"}]},
        {"validation_tag": [{"value": "t" * 101, "de": "A", "en": "B"}]},
        {"validation_tag": [{"value": "two  spaces", "de": "A", "en": "B"}]},
        {"validation_tag": [{"value": "ausgeschlossen", "de": "A", "en": "B"}]},
    ],
)
def test_bad_study_edits_fail_at_metadata_boundary(edits: object) -> None:
    with pytest.raises(ValidationError):
        StudyMetadata.model_validate({"vocabulary": edits})


def test_defaults_cannot_be_disabled() -> None:
    for name, values in load_study_vocabulary().required.items():
        for value in values:
            with pytest.raises(ValidationError, match="remain selectable"):
                StudyMetadata.model_validate(
                    {"vocabulary": {name: [{"value": value, "selectable": False}]}}
                )


@pytest.mark.parametrize(
    "raw",
    [
        "schema_version: '2.0'\ngroups: {}",
        "schema_version: '1.0'\ngroups: {gender: [{value: unknown, selectable: false}]}",
        "schema_version: '1.0'\ngroups: {gender: [{value: unknown, de: A, de: B}]}",
    ],
)
def test_invalid_deployment_fails_closed(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_study_vocabulary_overrides(raw)


def test_deployment_names_cannot_be_reassigned_by_cohort() -> None:
    deployment = parse_study_vocabulary_overrides("""
schema_version: '1.0'
groups:
  gender:
    - {value: local, de: Lokal, en: Local, aliases: [l]}
""")
    edits = StudyMetadata.model_validate(
        {"vocabulary": {"gender": [{"value": "male", "aliases": ["L"]}]}}
    )
    with pytest.raises(ValueError, match="Cannot reassign"):
        load_study_vocabulary(edits.vocabulary, deployment=deployment)
    with pytest.raises(ValidationError):
        StudyMetadata.model_validate(
            {"vocabulary": {"gender": [{"value": "local", "en": "Local edit"}]}}
        )


def test_conflict_decisions_preserve_rejections_and_validate_final_mapping() -> None:
    from lx_dtypes.models.contracts.study_vocabulary import (
        StudyVocabularyDecision,
        resolve_vocabulary,
        vocabulary_conflicts,
    )

    previous = StudyMetadata.model_validate(
        {
            "vocabulary": {
                "gender": [
                    {"value": "custom", "de": "Eigen", "en": "Local", "aliases": ["zz"]}
                ],
                "document_type": [{"value": "report_final", "de": "Abschlussbericht"}],
            }
        }
    ).vocabulary
    incoming = StudyMetadata.model_validate(
        {
            "vocabulary": {
                "gender": [{"value": "other", "aliases": ["divers"]}],
                "document_type": [{"value": "report_draft", "selectable": False}],
                "validation_tag": [{"value": "Extra", "de": "Zusatz", "en": "Extra"}],
            }
        }
    ).vocabulary
    conflicts = vocabulary_conflicts(
        load_study_vocabulary(previous), load_study_vocabulary(incoming)
    )
    assert {row.value: row.reason for row in conflicts} == {
        "custom": "removed",
        "other": "aliases_changed",
        "report_final": "label_changed",
        "report_draft": "disabled",
    }
    assert all(item.selectable for row in conflicts for item in row.targets)
    decisions = [
        StudyVocabularyDecision(group="gender", value="custom", action="reject"),
        StudyVocabularyDecision(group="gender", value="other", action="reedit"),
        StudyVocabularyDecision(
            group="document_type", value="report_final", action="reject"
        ),
        StudyVocabularyDecision(
            group="document_type",
            value="report_draft",
            action="map",
            target="report_final",
        ),
    ]
    effective = load_study_vocabulary(resolve_vocabulary(previous, incoming, decisions))
    assert effective.label("document_type", "report_final") == "Abschlussbericht"
    assert effective.resolve("gender", "zz") == "custom"
    assert effective.resolve("gender", "d") is None
    assert effective.resolve("validation_tag", "Extra") == "Extra"
    assert effective.resolve("document_type", "report_draft") is None
    for invalid in [
        decisions[:1],
        decisions + decisions[:1],
        [*decisions[:-1], decisions[0]],
    ]:
        with pytest.raises(ValueError, match="exactly one"):
            resolve_vocabulary(previous, incoming, invalid)
    for invalid_target in ["other", "report_draft", "referral", "missing"]:
        invalid = decisions[-1].model_copy(update={"target": invalid_target})
        with pytest.raises(ValueError, match="selectable"):
            resolve_vocabulary(previous, incoming, [*decisions[:-1], invalid])


@pytest.mark.parametrize(
    ("action", "target"),
    [("map", None), ("reedit", "other"), ("reject", "x"), ("accept", None)],
)
def test_bad_decision_shape(action: str, target: str | None) -> None:
    from lx_dtypes.models.contracts.study_vocabulary import StudyVocabularyDecision

    with pytest.raises(ValidationError):
        StudyVocabularyDecision.model_validate(
            {"group": "gender", "value": "x", "action": action, "target": target}
        )


def test_baseline_fragments_are_explicit_and_each_group_has_one_owner() -> None:
    directory = package_data_root().joinpath(*STUDY_VOCABULARY_DIRECTORY)
    # A new file is never picked up silently: it must be listed in load order.
    assert sorted(path.name for path in directory.glob("*.y*ml")) == sorted(
        STUDY_VOCABULARY_FRAGMENTS
    )
    owners: dict[str, str] = {}
    for name in STUDY_VOCABULARY_FRAGMENTS:
        fragment = StudyVocabulary.model_validate(
            parse_setup_yaml((directory / name).read_text(encoding="utf-8"))
        )
        assert set(fragment.required) <= set(fragment.groups), name
        for group in fragment.groups:
            assert owners.setdefault(group, name) == name, group
    assert list(owners) == list(load_study_vocabulary().groups)
