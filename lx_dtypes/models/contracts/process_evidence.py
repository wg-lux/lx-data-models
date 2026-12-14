"""Specialty-independent evidence and version-pinned terminology bindings."""

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from graphlib import TopologicalSorter
from typing import Annotated, Literal, Self

from pydantic import Field, FiniteFloat, StringConstraints, model_validator

from lx_dtypes.models.contracts.report_rules import (
    ReportTemplateBuilderValidatorCondition,
)
from lx_dtypes.models.model import StrictContractModel

type Key = Annotated[str, StringConstraints(min_length=1, pattern=r"^\S+(?: \S+)*$")]
type System = Annotated[
    str, StringConstraints(pattern=r"^[a-zA-Z][a-zA-Z0-9+.\-]*:\S+$")
]
type Releases = Mapping[tuple[str, str], AbstractSet[str]]
UCUM = "http://unitsofmeasure.org"


class Coding(StrictContractModel):
    system: System
    version: Key
    code: Key

    def check(self, releases: Releases) -> None:
        if self.code not in releases.get((self.system, self.version), frozenset()):
            raise ValueError("Unknown code or unavailable terminology release")


class Quantity(StrictContractModel):
    measurement_type: Key
    value: FiniteFloat
    unit: Coding
    reference_low: FiniteFloat | None = None
    reference_high: FiniteFloat | None = None

    @model_validator(mode="after")
    def validate_quantity(self) -> Self:
        if self.unit.system != UCUM:
            raise ValueError("Measurements require UCUM")
        if (
            self.reference_low is not None
            and self.reference_high is not None
            and self.reference_low > self.reference_high
        ):
            raise ValueError("Inverted reference range")
        return self


class EvidenceNode(StrictContractModel):
    id: Key
    kind: Key
    parent: Key | None = None
    external_ids: dict[System, Key] = Field(default_factory=dict)
    attributes: dict[Key, Coding | Quantity] = Field(default_factory=dict)


class ProcessEvidence(StrictContractModel):
    schema_version: Literal["process_evidence_v1"]
    profile: System
    version: Key
    nodes: list[EvidenceNode] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_hierarchy(self) -> Self:
        graph = {node.id: [node.parent] if node.parent else [] for node in self.nodes}
        if len(graph) != len(self.nodes):
            raise ValueError("Duplicate evidence node")
        if any(node.parent and node.parent not in graph for node in self.nodes):
            raise ValueError("Missing evidence parent")
        TopologicalSorter(graph).prepare()
        return self


class MeasurementDefinition(StrictContractModel):
    measurement_type: Key
    units: list[Coding] = Field(min_length=1)


class ProcessProfile(StrictContractModel):
    """Host-selected definition. Release membership comes from independent catalogues."""

    schema_version: Literal["process_profile_v1"]
    system: System
    version: Key
    owner: Key
    # Each node kind declares its allowable parent kinds. None denotes a root.
    parents: dict[Key, list[Key | None]] = Field(min_length=1)
    bindings: dict[Key, list[Coding]] = Field(default_factory=dict)
    value_sets: dict[Key, list[Coding]] = Field(default_factory=dict)
    measurements: dict[Key, MeasurementDefinition] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_profile(self) -> Self:
        if self.value_sets.keys() & self.measurements.keys():
            raise ValueError("Duplicate profile concept")
        if not any(None in allowed for allowed in self.parents.values()):
            raise ValueError("Profile requires a root kind")
        for allowed in self.parents.values():
            if not allowed or any(
                kind is not None and kind not in self.parents for kind in allowed
            ):
                raise ValueError("Unknown parent kind")
        for codes in (*self.bindings.values(), *self.value_sets.values()):
            if not codes or len({(c.system, c.version, c.code) for c in codes}) != len(
                codes
            ):
                raise ValueError("Empty or duplicate concept binding")
        return self

    def check_releases(self, releases: Releases) -> None:
        for codes in (*self.bindings.values(), *self.value_sets.values()):
            for code in codes:
                code.check(releases)
        for definition in self.measurements.values():
            for unit in definition.units:
                if unit.system != UCUM:
                    raise ValueError("Expected UCUM unit")
                unit.check(releases)

    def validate_evidence(self, payload: object, releases: Releases) -> ProcessEvidence:
        self.check_releases(releases)
        if isinstance(payload, ProcessEvidence):
            payload = payload.model_dump()
        evidence = ProcessEvidence.model_validate(payload)
        if (evidence.profile, evidence.version) != (self.system, self.version):
            raise ValueError("Evidence profile mismatch")
        kinds = {node.id: node.kind for node in evidence.nodes}
        for node in evidence.nodes:
            parent = kinds[node.parent] if node.parent else None
            if parent not in self.parents.get(node.kind, []):
                raise ValueError("Invalid parent or node kind")
            for concept, value in node.attributes.items():
                if isinstance(value, Coding):
                    if value not in self.value_sets.get(concept, []):
                        raise ValueError("Unbound coded value")
                else:
                    definition = self.measurements.get(concept)
                    if (
                        not definition
                        or value.measurement_type != definition.measurement_type
                        or value.unit not in definition.units
                    ):
                        raise ValueError("Unexpected measurement type or unit")
        return evidence


class MapTarget(StrictContractModel):
    code: Key
    equivalence: Literal["equivalent"]


class MapElement(StrictContractModel):
    code: Key
    target: list[MapTarget] = Field(min_length=1)


class MapGroup(StrictContractModel):
    source: System
    sourceVersion: Key
    target: System
    targetVersion: Key
    element: list[MapElement] = Field(min_length=1)


class ConceptMap(StrictContractModel):
    """Lossless subset of FHIR R4 ConceptMap for equivalent codes only."""

    resourceType: Literal["ConceptMap"]
    status: Literal["draft", "active"]
    group: list[MapGroup] = Field(min_length=1)

    @classmethod
    def from_profile(cls, profile: ProcessProfile, releases: Releases) -> Self:
        profile.check_releases(releases)
        groups: dict[tuple[str, str], dict[str, list[MapTarget]]] = {}
        for concept, codes in profile.bindings.items():
            for code in codes:
                entries = groups.setdefault((code.system, code.version), {})
                entries.setdefault(concept, []).append(
                    MapTarget(code=code.code, equivalence="equivalent")
                )
        return cls(
            resourceType="ConceptMap",
            status="draft",
            group=[
                MapGroup(
                    source=profile.system,
                    sourceVersion=profile.version,
                    target=system,
                    targetVersion=version,
                    element=[
                        MapElement(code=name, target=targets)
                        for name, targets in entries.items()
                    ],
                )
                for (system, version), entries in groups.items()
            ],
        )

    def import_bindings(
        self, profile: ProcessProfile, concepts: AbstractSet[str], releases: Releases
    ) -> ProcessProfile:
        bindings: dict[str, list[Coding]] = {}
        for group in self.group:
            if (group.source, group.sourceVersion) != (profile.system, profile.version):
                raise ValueError("ConceptMap source mismatch")
            for element in group.element:
                if element.code not in concepts:
                    raise ValueError("Unknown source concept")
                bindings.setdefault(element.code, []).extend(
                    Coding(
                        system=group.target,
                        version=group.targetVersion,
                        code=target.code,
                    )
                    for target in element.target
                )
        updated = ProcessProfile.model_validate(
            {**profile.model_dump(), "bindings": bindings}
        )
        updated.check_releases(releases)
        return updated


class ProcessRule(StrictContractModel):
    schema_version: Literal["report_condition_v1"]
    profile: System
    version: Key
    kind: Key
    condition: ReportTemplateBuilderValidatorCondition
    unit: Coding | None = None

    @model_validator(mode="after")
    def check_condition(self) -> Self:
        self.condition.to_condition()
        return self
