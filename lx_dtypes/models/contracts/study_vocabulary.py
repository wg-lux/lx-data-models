"""Portable bilingual choices and per-study edits keyed by stable identifiers."""

from functools import cache
from importlib.resources import files
from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from lx_dtypes.language import DEFAULT_LANGUAGE, LanguageCode, validate_language
from lx_dtypes.models.model import StrictContractModel

from .reference_catalog import (
    GenderAliasReference,
    ReferenceCatalogPayload,
    TagReference,
    normalize_gender_spelling,
)

GenderIdentifier = Annotated[
    str, Field(min_length=1, max_length=255, pattern=r"^[a-z][a-z0-9_-]*$")
]
_GENDER_ID = TypeAdapter(GenderIdentifier)
_RESERVED = {"na", "none", "null", "undefined", "n/a", "-"}

Text = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^\S(?:.*\S)?$")]
Identifier = Annotated[str, Field(min_length=1, max_length=255)]


class StudyOption(StrictContractModel):
    value: Identifier
    de: Text
    en: Text
    aliases: list[Text] = Field(default_factory=list, max_length=100)
    selectable: bool = True


class StudyOptionOverride(StrictContractModel):
    value: Identifier
    de: Text | None = Field(default=None, exclude_if=lambda v: v is None)
    en: Text | None = Field(default=None, exclude_if=lambda v: v is None)
    aliases: list[Text] | None = Field(
        default=None, max_length=100, exclude_if=lambda v: v is None
    )
    selectable: bool | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def explicit_changes(self) -> Self:
        if self.model_fields_set == {"value"} or any(
            getattr(self, key) is None for key in self.model_fields_set
        ):
            raise ValueError("Specify a non-null change for each vocabulary value")
        return self


type StudyVocabularyOverrides = dict[
    str, Annotated[list[StudyOptionOverride], Field(min_length=1, max_length=500)]
]


def _key(group: str, value: str) -> str:
    if group == "gender":
        return normalize_gender_spelling(value)
    return value.casefold() if group == "validation_tag" else value


class StudyVocabulary(StrictContractModel):
    schema_version: Literal["1.0"]
    required: dict[str, list[str]]
    groups: dict[str, list[StudyOption]]

    @model_validator(mode="after")
    def unique_choices(self) -> Self:
        for name, required in self.required.items():
            active = {
                item.value for item in self.groups.get(name, []) if item.selectable
            }
            if not active.issuperset(required):
                raise ValueError(f"Required {name} choices must remain selectable")
        for name, options in self.groups.items():
            tokens: set[str] = set()
            if not any(item.selectable for item in options):
                raise ValueError(f"No selectable values in {name}")
            for item in options:
                if item.value != item.value.strip() and not (
                    name == "delimiter" and item.value == "\t"
                ):
                    raise ValueError(f"Whitespace in {name} identifier")
                if name == "gender":
                    _GENDER_ID.validate_python(item.value)
                if name == "validation_tag":
                    TagReference(name=item.value)
                    if " ".join(item.value.split()) != item.value:
                        raise ValueError("Validation tag must use normalized spaces")
                for term in (item.value, *item.aliases):
                    token = _key(name, term)
                    if name == "gender" and token in _RESERVED:
                        raise ValueError("Reserved gender value")
                    if token in tokens:
                        raise ValueError(f"Ambiguous {name} identifier or alias")
                    tokens.add(token)
        return self

    def _find(self, group: str, value: str) -> StudyOption | None:
        token = _key(group, value)
        return next(
            (
                option
                for option in self.groups[group]
                if any(
                    _key(group, term) == token
                    for term in (option.value, *option.aliases)
                )
            ),
            None,
        )

    def resolve(self, group: str, value: str) -> str | None:
        item = self._find(group, value)
        return item.value if item and item.selectable else None

    def label(
        self, group: str, value: str, language: LanguageCode = DEFAULT_LANGUAGE
    ) -> str:
        validate_language(language)
        option = self._find(group, value)
        if option is None:
            return value
        return option.de if language == "de" else option.en


class _GenderAliasCatalog(StrictContractModel):
    model: Literal["reference_catalog"]
    name: Literal["gender_alias"]
    name_de: str
    payload: ReferenceCatalogPayload


# Packaged baseline: one file per domain, merged in this order. A group belongs
# to exactly one fragment, together with its required defaults.
STUDY_VOCABULARY_DIRECTORY: tuple[str, ...] = ("vocabularies", "study")
STUDY_VOCABULARY_FRAGMENTS: tuple[str, ...] = (
    "patient_documents.yml",
    "cohort_rules.yml",
    "statistical_analysis.yml",
    "table_import_options.yml",
)


@cache
def _baseline() -> StudyVocabulary:
    from lx_dtypes.knowledge_bases import get_packaged_knowledge_base
    from lx_dtypes.utils.study_setup_yaml import parse_setup_yaml

    directory = files("lx_dtypes").joinpath("data", *STUDY_VOCABULARY_DIRECTORY)
    required: dict[str, list[str]] = {}
    groups: dict[str, list[StudyOption]] = {}
    for name in STUDY_VOCABULARY_FRAGMENTS:
        raw = directory.joinpath(name).read_text("utf-8")
        fragment = StudyVocabulary.model_validate(parse_setup_yaml(raw))
        if duplicate := sorted(groups.keys() & fragment.groups.keys()):
            raise ValueError(f"Vocabulary groups declared twice: {duplicate}")
        required |= fragment.required
        groups |= fragment.groups
    base = StudyVocabulary(schema_version="1.0", required=required, groups=groups)
    # The 2.0.0 catalogue retains the identifiers but omits the spelling records.
    package = get_packaged_knowledge_base("endoreg_reference", "1.1.0")
    aliases = package.verified_resource_directory().joinpath("gender_alias.yml")
    (catalog,) = TypeAdapter(list[_GenderAliasCatalog]).validate_python(
        parse_setup_yaml(aliases.read_text("utf-8"))
    )
    genders = {item.value: item for item in base.groups["gender"]}
    for record in catalog.payload.records:
        if (
            not isinstance(record, GenderAliasReference)
            or record.gender.name not in genders
        ):
            raise ValueError("Unresolved gender alias in reference catalogue")
        genders[record.gender.name].aliases.append(record.name)
    return StudyVocabulary.model_validate(base.model_dump())


def _apply(
    base: StudyVocabulary, overrides: StudyVocabularyOverrides
) -> StudyVocabulary:
    groups = base.groups.copy()
    for name, edits in overrides.items():
        if name not in groups:
            raise ValueError(f"Unknown vocabulary group {name}")
        options = {item.value: item for item in groups[name]}
        if len({edit.value for edit in edits}) != len(edits):
            raise ValueError(f"Duplicate {name} override")
        registered = {
            _key(name, term): row
            for vocabulary in (base, _baseline())
            for row in vocabulary.groups[name]
            for term in (row.value, *row.aliases)
        }
        for edit in edits:
            original = options.get(edit.value)
            if original is None and name not in {"gender", "validation_tag"}:
                raise ValueError(f"Unknown {name} option")
            baseline = _baseline()._find(name, edit.value)
            if baseline and not baseline.selectable and edit.selectable:
                raise ValueError(f"Cannot enable a display-only {name}")
            for spelling in (edit.value, *(edit.aliases or [])):
                owner = registered.get(_key(name, spelling))
                if owner and owner.value != edit.value:
                    raise ValueError(f"Cannot reassign a registered {name} spelling")
            source = original.model_dump() if original else {}
            options[edit.value] = StudyOption.model_validate(source | edit.model_dump())
        groups[name] = list(options.values())
    return StudyVocabulary(
        schema_version=base.schema_version, required=base.required, groups=groups
    )


def load_study_vocabulary(
    overrides: StudyVocabularyOverrides | None = None,
    *,
    deployment: StudyVocabularyOverrides | None = None,
) -> StudyVocabulary:
    """Apply deployment and study edits to an independent copy of the packaged choices."""
    result = _baseline().model_copy(deep=True)
    for layer in (deployment, overrides):
        if layer:
            result = _apply(result, layer)
    return result


type VocabularyConflictReason = Literal[
    "removed", "disabled", "label_changed", "aliases_changed"
]


class StudyVocabularyConflict(StrictContractModel):
    group: Text
    value: Identifier
    de: Text
    en: Text
    reason: VocabularyConflictReason
    targets: list[StudyOption]


class StudyVocabularyDecision(StrictContractModel):
    group: Text
    value: Identifier
    action: Literal["reject", "map", "reedit"]
    target: Identifier | None = None

    @model_validator(mode="after")
    def mapping_has_one_target(self) -> Self:
        if (self.action == "map") != (self.target is not None):
            raise ValueError("Only a mapping decision requires a target")
        return self


def _conflict_reason(
    group: str, old: StudyOption, new: StudyOption | None
) -> VocabularyConflictReason | None:
    if new is None:
        return "removed"
    if not new.selectable:
        return "disabled"
    if (old.de, old.en) != (new.de, new.en):
        return "label_changed"
    if {_key(group, a) for a in old.aliases} != {_key(group, a) for a in new.aliases}:
        return "aliases_changed"
    return None


def vocabulary_conflicts(
    previous: StudyVocabulary, incoming: StudyVocabulary
) -> list[StudyVocabularyConflict]:
    """Describe changes to previously selectable values in stable display order."""
    conflicts: list[StudyVocabularyConflict] = []
    for group, old_options in previous.groups.items():
        new_options = {item.value: item for item in incoming.groups[group]}
        targets = [item for item in new_options.values() if item.selectable]
        for old in old_options:
            if old.selectable and (
                reason := _conflict_reason(group, old, new_options.get(old.value))
            ):
                conflicts.append(
                    StudyVocabularyConflict(
                        group=group,
                        value=old.value,
                        de=old.de,
                        en=old.en,
                        reason=reason,
                        targets=targets,
                    )
                )
    return conflicts


def resolve_vocabulary(
    previous: StudyVocabularyOverrides,
    incoming: StudyVocabularyOverrides,
    decisions: list[StudyVocabularyDecision],
    *,
    deployment: StudyVocabularyOverrides | None = None,
) -> StudyVocabularyOverrides:
    """Return a validated local overlay; the host applies record changes atomically."""
    old = load_study_vocabulary(previous, deployment=deployment)
    new = load_study_vocabulary(incoming, deployment=deployment)
    conflicts = {(row.group, row.value) for row in vocabulary_conflicts(old, new)}
    if (
        len(decisions) != len(conflicts)
        or {(d.group, d.value) for d in decisions} != conflicts
    ):
        raise ValueError("Supply exactly one decision per current vocabulary conflict")
    merged = {name: {row.value: row for row in rows} for name, rows in incoming.items()}
    for decision in decisions:
        key, value = decision.group, decision.value
        if decision.action == "reject":
            local = next(
                (row for row in previous.get(key, []) if row.value == value), None
            )
            group = merged.setdefault(key, {})
            if local is None:
                group.pop(value, None)
            else:
                group[value] = local
    resolved = {name: list(rows.values()) for name, rows in merged.items() if rows}
    effective = load_study_vocabulary(resolved, deployment=deployment)
    for decision in decisions:
        if decision.target is not None:
            for vocabulary in (new, effective):
                if (
                    vocabulary.resolve(decision.group, decision.target)
                    != decision.target
                ):
                    raise ValueError(
                        "Mappings require a selectable incoming identifier in the same group"
                    )
    return resolved
