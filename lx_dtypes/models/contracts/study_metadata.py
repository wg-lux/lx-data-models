"""Portable study eligibility metadata; hosts own evaluation and authorization."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import (
    TYPE_CHECKING,
    Annotated,
    Literal,
    NamedTuple,
    NotRequired,
    Protocol,
    Self,
    TypedDict,
    cast,
)

from pydantic import ConfigDict, Field, field_validator, model_validator

from lx_dtypes.models.model import FrozenContractModel, StrictContractModel

from .application_settings import AnnotationProfession
from .deployment_setup import PackageName, PackageVersion
from .finding_extraction import FindingPresence
from .json_types import JsonObject, JsonValue
from .study_analysis import StudyAnalysisDefinition
from .study_label_presentation import (
    StudyLabelPresentation,
    StudyLabelPresentationDataDict,
)
from .study_vocabulary import StudyVocabularyOverrides, load_study_vocabulary

if TYPE_CHECKING:
    from lx_dtypes.models.interface.KnowledgeBase import KnowledgeBase


class StudyMetadataModel(StrictContractModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class ParticipatingCenter(StudyMetadataModel):
    center_key: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=255)


class StudyAgeGroup(StudyMetadataModel):
    name: str = Field(min_length=1, max_length=255)
    minimum_age: int = Field(ge=0, le=150)
    maximum_age: int | None = Field(default=None, ge=0, le=150)

    @model_validator(mode="after")
    def ordered_bounds(self) -> Self:
        if self.maximum_age is not None and self.maximum_age < self.minimum_age:
            raise ValueError("maximum_age must be at least minimum_age")
        return self


class StudyTerminologyRequirement(StudyMetadataModel):
    module: PackageName
    version: PackageVersion


class StudyConceptReference(StudyTerminologyRequirement):
    kind: Literal["examination", "finding"]
    name: str = Field(min_length=1, max_length=255)


class StudyInclusionCriterion(StudyMetadataModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=10000)
    concepts: list[StudyConceptReference] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_concepts(self) -> Self:
        keys = [(c.module, c.version, c.kind, c.name) for c in self.concepts]
        if len(keys) != len(set(keys)):
            raise ValueError("criterion concepts must be unique")
        return self


class StudyTextRuleModel(FrozenContractModel):
    # Matcher patterns keep whitespace exactly as authored.

    module: PackageName
    version: PackageVersion
    finding: str = Field(min_length=1, max_length=255)
    pattern: list[dict[str, JsonValue]] = Field(min_length=1, max_length=100)

    @field_validator("pattern", mode="before")
    @classmethod
    def canonical_pattern_keys(cls, value: object) -> object:
        """Store spaCy keys in upper case so case-converting clients round-trip.

        Browser clients convert keys to camelCase and back to snake_case, which
        turns ``IS_ALPHA`` into ``is_alpha``. Custom ``_`` extension attributes
        carry case-sensitive names and are therefore not supported here.
        """

        def canonical(item: object) -> object:
            if isinstance(item, list):
                return [canonical(entry) for entry in item]
            if isinstance(item, dict):
                keys = [key for key in item if isinstance(key, str)]
                if "_" in keys:
                    raise ValueError("custom extension attributes are not supported")
                upper = [key.upper() for key in keys]
                if len(set(upper)) != len(upper):
                    raise ValueError("pattern keys must be unique ignoring case")
                return {
                    (key.upper() if isinstance(key, str) else key): canonical(entry)
                    for key, entry in item.items()
                }
            return item

        return canonical(value)


class StudyFindingTextRule(StudyTextRuleModel):
    presence: FindingPresence


class StudyClassificationTextRule(StudyTextRuleModel):
    classification: str = Field(min_length=1, max_length=255)
    choice: str = Field(min_length=1, max_length=255)


class StudyMetadata(StudyMetadataModel):
    vocabulary: StudyVocabularyOverrides = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )

    preferred_report_profession: (
        Annotated[AnnotationProfession, Field(strict=False)] | None
    ) = Field(default=None, exclude_if=lambda value: value is None)
    label_presentation: StudyLabelPresentation | None = None
    participating_centers: list[ParticipatingCenter] = Field(
        default_factory=list, max_length=500
    )
    age_groups: list[StudyAgeGroup] = Field(default_factory=list, max_length=100)
    terminology_requirements: list[StudyTerminologyRequirement] = Field(
        default_factory=list, max_length=100
    )
    inclusion_criteria: list[StudyInclusionCriterion] = Field(
        default_factory=list, max_length=100
    )
    analysis_definitions: list[StudyAnalysisDefinition] = Field(
        default_factory=list, max_length=100
    )
    text_extraction: list[StudyFindingTextRule] = Field(
        default_factory=list, max_length=500
    )
    classification_text_extraction: list[StudyClassificationTextRule] = Field(
        default_factory=list, max_length=500
    )

    @field_validator("vocabulary")
    @classmethod
    def validate_vocabulary(
        cls, value: StudyVocabularyOverrides
    ) -> StudyVocabularyOverrides:
        load_study_vocabulary(value)
        return value

    @model_validator(mode="before")
    @classmethod
    def inherit_single_terminology_requirement(cls, value: object) -> object:
        """Fill omitted ``module``/``version`` pairs from a sole requirement.

        Applies only when exactly one requirement is declared and an entry
        omits both fields; with several requirements every entry stays
        explicit. Serialization always emits the filled, canonical form.
        """
        if not isinstance(value, dict):
            return value
        payload = cast(dict[str, object], value)
        requirements = payload.get("terminology_requirements")
        if not isinstance(requirements, list) or len(requirements) != 1:
            return value
        requirement = cast(list[object], requirements)[0]
        if isinstance(requirement, StudyTerminologyRequirement):
            identity: dict[str, object] = requirement.model_dump()
        elif isinstance(requirement, dict):
            source = cast(dict[str, object], requirement)
            identity = {
                key: source[key] for key in ("module", "version") if key in source
            }
        else:
            return value
        if len(identity) != 2:
            return value

        def fill(items: object) -> object:
            if not isinstance(items, list):
                return items
            return [
                {**identity, **cast(dict[str, object], item)}
                if isinstance(item, dict)
                and "module" not in item
                and "version" not in item
                else item
                for item in cast(list[object], items)
            ]

        result = dict(payload)
        for key in (
            "analysis_definitions",
            "text_extraction",
            "classification_text_extraction",
        ):
            if key in result:
                result[key] = fill(result[key])
        criteria = result.get("inclusion_criteria")
        if isinstance(criteria, list):
            result["inclusion_criteria"] = [
                {**criterion, "concepts": fill(criterion["concepts"])}
                if isinstance(criterion, dict) and "concepts" in criterion
                else criterion
                for criterion in cast(list[object], criteria)
            ]
        return result

    @model_validator(mode="after")
    def unique_names_and_declared_dependencies(self) -> Self:
        collections = (
            [c.center_key for c in self.participating_centers],
            [g.name for g in self.age_groups],
            [c.name for c in self.inclusion_criteria],
            [(r.module, r.version) for r in self.terminology_requirements],
            [definition.name for definition in self.analysis_definitions],
        )
        for keys in collections:
            if len(keys) != len(set(keys)):
                raise ValueError("study metadata identities must be unique")
        required = {(r.module, r.version) for r in self.terminology_requirements}
        for definition in self.analysis_definitions:
            if (definition.module, definition.version) not in required:
                raise ValueError(
                    "analysis definitions require a declared exact terminology dependency"
                )
        for criterion in self.inclusion_criteria:
            for concept in criterion.concepts:
                if (concept.module, concept.version) not in required:
                    raise ValueError(
                        "inclusion concepts require a declared exact terminology dependency"
                    )
        # The cohort decides what text extraction may suggest: only findings it
        # names as inclusion concepts or analysis units.
        extractable = {
            (concept.module, concept.version, concept.name)
            for criterion in self.inclusion_criteria
            for concept in criterion.concepts
            if concept.kind == "finding"
        }
        extractable.update(
            (definition.module, definition.version, definition.unit_finding)
            for definition in self.analysis_definitions
        )
        for rule in (*self.text_extraction, *self.classification_text_extraction):
            if (rule.module, rule.version, rule.finding) not in extractable:
                raise ValueError(
                    "text extraction rules require a finding declared by the cohort"
                )
        return self


class _OwnedRecord(Protocol):
    @property
    def kb_module_name(self) -> str: ...


class StudyTerminologyScope(NamedTuple):
    knowledge_base: KnowledgeBase
    owners: frozenset[str]

    def owns(self, record: _OwnedRecord | None) -> bool:
        return record is not None and record.kb_module_name in self.owners


def study_reference_errors(
    metadata: StudyMetadata,
    packages: Mapping[tuple[str, str], StudyTerminologyScope],
) -> Iterator[str]:
    """Resolve references within each pinned package and its dependencies.

    Callers report missing packages separately. A composed KB may also contain
    unrelated records, so restrict each lookup to the supplied module owners.
    """

    def missing(label: str, module: str, version: str, name: str) -> str:
        return (
            f"names {label} {name!r}, which "
            f"{module}@{version} and its dependencies do not define"
        )

    for criterion in metadata.inclusion_criteria:
        for concept in criterion.concepts:
            package = packages.get((concept.module, concept.version))
            if package is None:
                continue
            kb = package.knowledge_base
            records = kb.examination if concept.kind == "examination" else kb.finding
            if not package.owns(records.get(concept.name)):
                yield missing(
                    concept.kind, concept.module, concept.version, concept.name
                )
    for analysis in metadata.analysis_definitions:
        package = packages.get((analysis.module, analysis.version))
        if package is not None and not package.owns(
            package.knowledge_base.finding.get(analysis.unit_finding)
        ):
            yield missing(
                "analysis unit finding",
                analysis.module,
                analysis.version,
                analysis.unit_finding,
            )

    # StudyMetadata already binds every extraction finding to a concept or unit above.
    for rule in metadata.classification_text_extraction:
        package = packages.get((rule.module, rule.version))
        if package is None:
            continue
        kb = package.knowledge_base
        classification = kb.classification.get(rule.classification)
        if classification is None or not package.owns(classification):
            yield missing(
                "classification", rule.module, rule.version, rule.classification
            )
            continue
        choices = classification.classification_choices
        if rule.choice not in ([choices] if isinstance(choices, str) else choices):
            yield f"names choice {rule.choice!r}, which is not a choice of classification {rule.classification!r}"
        elif not package.owns(kb.classification_choice.get(rule.choice)):
            yield missing("choice", rule.module, rule.version, rule.choice)


class ParticipatingCenterDataDict(TypedDict):
    center_key: str
    name: str


class StudyAgeGroupDataDict(TypedDict):
    name: str
    minimum_age: int
    maximum_age: int | None


class StudyTerminologyRequirementDataDict(TypedDict):
    module: str
    version: str


class StudyConceptReferenceDataDict(StudyTerminologyRequirementDataDict):
    kind: Literal["examination", "finding"]
    name: str


class StudyInclusionCriterionDataDict(TypedDict):
    name: str
    description: str
    concepts: list[StudyConceptReferenceDataDict]


class StudyFindingTextRuleDataDict(StudyTerminologyRequirementDataDict):
    finding: str
    presence: FindingPresence
    pattern: list[JsonObject]


class StudyClassificationTextRuleDataDict(StudyTerminologyRequirementDataDict):
    finding: str
    classification: str
    choice: str
    pattern: list[JsonObject]


class StudyMetadataDataDict(TypedDict):
    vocabulary: NotRequired[dict[str, list[JsonObject]]]
    preferred_report_profession: NotRequired[str]
    label_presentation: StudyLabelPresentationDataDict | None
    participating_centers: list[ParticipatingCenterDataDict]
    age_groups: list[StudyAgeGroupDataDict]
    terminology_requirements: list[StudyTerminologyRequirementDataDict]
    inclusion_criteria: list[StudyInclusionCriterionDataDict]
    analysis_definitions: list[JsonObject]
    text_extraction: list[StudyFindingTextRuleDataDict]
    classification_text_extraction: list[StudyClassificationTextRuleDataDict]
