from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from copy import deepcopy
from typing import Any, Literal, NotRequired, Protocol, TypedDict, cast

from pydantic import ConfigDict, Field, TypeAdapter, model_validator
from pydantic_core import to_jsonable_python

from lx_dtypes.models.model import DtypesModel, FrozenContractModel

from .core_concepts import (
    ClassificationChoiceCore,
    ClassificationChoiceDescriptorCore,
    ClassificationCore,
    CoreConceptBase,
    CoreConceptCollection,
    FindingCore,
    IndicationCore,
    InterventionCore,
    UnitCore,
)
from .json_types import JsonObject
from .knowledge_base import KnowledgeBaseIdentity
from .reporting_types import ReportVerbosity

KNOWLEDGE_BASE_GRAPH_CONTRACT_VERSION: Literal["knowledge_base_graph_v1"] = (
    "knowledge_base_graph_v1"
)

type GraphNodeKind = Literal[
    "classification",
    "classification_type",
    "classification_choice",
    "classification_choice_descriptor",
    "examination",
    "examination_type",
    "finding",
    "finding_type",
    "indication",
    "indication_type",
    "intervention",
    "intervention_type",
    "unit",
    "unit_type",
    "information_source",
    "information_source_type",
    "citation",
    "report_template",
]
type GraphRelationship = Literal[
    "has_choice",
    "has_descriptor",
    "uses_unit",
    "has_finding",
    "has_indication",
    "has_classification",
    "supports_intervention",
    "caused_by_intervention",
    "is_type",
    "for_examination",
]


class KnowledgeBaseGraphNodeRef(FrozenContractModel):
    kind: GraphNodeKind
    name: str = Field(min_length=1)


class KnowledgeBaseGraphEdge(FrozenContractModel):
    source: KnowledgeBaseGraphNodeRef
    relationship: GraphRelationship
    target: KnowledgeBaseGraphNodeRef


class _ClassificationReference(TypedDict):
    classification: str


class _FindingReference(TypedDict):
    finding: str
    # Published packages omit the key for findings without a requirement.
    classifications: NotRequired[list[_ClassificationReference]]


_section_findings = TypeAdapter(list[_FindingReference])


class ReportTemplateGraphProjection(DtypesModel):
    """Frontend-stable envelope for a compiled, published report template."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1)
    name_de: str | None = None
    name_en: str | None = None
    description: str | None = None
    version: str = Field(min_length=1)
    template_hash: str | None = Field(
        default=None,
        pattern=r"^sha256:[0-9a-f]{64}$",
        exclude_if=lambda value: value is None,
    )
    examination: str = Field(min_length=1)
    verbosity_options: list[ReportVerbosity] = Field(
        default_factory=lambda: ["standard"]
    )
    guideline_references: list[JsonObject] = Field(default_factory=list)
    coverage_version: str | None = None
    coverage_concepts: list[JsonObject] = Field(default_factory=list)
    report_sections: list[JsonObject] = Field(default_factory=list)
    validators: JsonObject = Field(default_factory=dict)
    lifecycle_status: str = Field(min_length=1)
    readiness: JsonObject = Field(default_factory=dict)
    issues: list[JsonObject] = Field(default_factory=list)


class KnowledgeBaseGraphSnapshot(DtypesModel):
    model_config = ConfigDict(frozen=True)

    contract_version: Literal["knowledge_base_graph_v1"] = (
        KNOWLEDGE_BASE_GRAPH_CONTRACT_VERSION
    )
    identity: KnowledgeBaseIdentity
    snapshot_id: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    declaring_modules: list[str] = Field(default_factory=list)
    concepts: CoreConceptCollection
    report_templates: list[ReportTemplateGraphProjection] = Field(default_factory=list)
    edges: list[KnowledgeBaseGraphEdge] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_identity_and_edges(self) -> KnowledgeBaseGraphSnapshot:
        if self.concepts.knowledge_base_module != self.identity.knowledge_base_module:
            raise ValueError("concept graph module does not match snapshot identity")
        if self.concepts.knowledge_base_version != self.identity.knowledge_base_version:
            raise ValueError("concept graph version does not match snapshot identity")
        _validate_projection(self.concepts, self.report_templates, self.edges)
        if self.snapshot_id != _content_hash(
            self.model_dump(mode="json", exclude={"snapshot_id"})
        ):
            raise ValueError("graph snapshot content does not match snapshot_id")
        return self


class ExaminationReportingContext(DtypesModel):
    model_config = ConfigDict(frozen=True)

    contract_version: Literal["knowledge_base_graph_v1"] = (
        KNOWLEDGE_BASE_GRAPH_CONTRACT_VERSION
    )
    identity: KnowledgeBaseIdentity
    graph_snapshot_id: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    context_id: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    examination_name: str = Field(min_length=1)
    concepts: CoreConceptCollection
    report_templates: list[ReportTemplateGraphProjection] = Field(default_factory=list)
    edges: list[KnowledgeBaseGraphEdge] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_context(self) -> ExaminationReportingContext:
        if (
            self.concepts.knowledge_base_module != self.identity.knowledge_base_module
            or self.concepts.knowledge_base_version
            != self.identity.knowledge_base_version
        ):
            raise ValueError("reporting context concepts do not match identity")
        examination_names = {item.name for item in self.concepts.examination}
        if examination_names != {self.examination_name}:
            raise ValueError(
                "reporting context must contain exactly its requested examination"
            )
        if any(
            template.examination != self.examination_name
            for template in self.report_templates
        ):
            raise ValueError("reporting context contains a template for another exam")
        _validate_projection(self.concepts, self.report_templates, self.edges)
        if self.context_id != _content_hash(
            self.model_dump(mode="json", exclude={"context_id"})
        ):
            raise ValueError("reporting context content does not match context_id")
        return self


class KnowledgeBaseGraphSource(Protocol):
    """Read-only knowledge-base surface required to build a graph snapshot."""

    @property
    def report_template(self) -> Mapping[str, object]: ...

    def export_core_concepts(self) -> JsonObject: ...

    def export_report_template(self, name: str) -> JsonObject: ...

    def get_report_template_lifecycle_status(self, name: str) -> str: ...


def build_knowledge_base_graph_snapshot(
    kb: KnowledgeBaseGraphSource,
    *,
    identity: KnowledgeBaseIdentity,
) -> KnowledgeBaseGraphSnapshot:
    concepts_payload = deepcopy(kb.export_core_concepts())
    for collection_name in _concept_collection_names():
        records = concepts_payload.get(collection_name, [])
        if not isinstance(records, list):
            continue
        for record in records:
            if isinstance(record, dict):
                # Runtime/database identifiers are not semantic graph identity and
                # may be regenerated when the same immutable YAML is reloaded.
                record.pop("id", None)
                record.pop("uuid", None)
    concepts = CoreConceptCollection.model_validate(concepts_payload)
    for collection_name in _concept_collection_names():
        getattr(concepts, collection_name).sort(key=lambda record: record.name)
    if concepts.knowledge_base_module != identity.knowledge_base_module:
        raise ValueError("loaded core concepts do not match requested module")
    if concepts.knowledge_base_version != identity.knowledge_base_version:
        raise ValueError("loaded core concepts do not match requested version")

    templates = _published_report_templates(
        kb, package_version=identity.knowledge_base_version
    )
    edges = _build_edges(concepts, templates)
    declaring_modules = sorted(
        {
            identity.knowledge_base_module,
            *(
                record.kb_module_name
                for collection_name in _concept_collection_names()
                for record in getattr(concepts, collection_name)
                if record.kb_module_name
            ),
        }
    )
    content: dict[str, object] = {
        "contract_version": KNOWLEDGE_BASE_GRAPH_CONTRACT_VERSION,
        "identity": identity.model_dump(mode="json"),
        "declaring_modules": declaring_modules,
        "concepts": concepts.model_dump(mode="json"),
        "report_templates": [item.model_dump(mode="json") for item in templates],
        "edges": [item.model_dump(mode="json") for item in edges],
    }
    return KnowledgeBaseGraphSnapshot.model_validate(
        {**content, "snapshot_id": _content_hash(content)}
    )


def build_examination_reporting_context(
    snapshot: KnowledgeBaseGraphSnapshot,
    *,
    examination_name: str,
) -> ExaminationReportingContext:
    return KnowledgeBaseGraphResolver(snapshot).reporting_context(examination_name)


class KnowledgeBaseGraphResolver:
    """Host-owned index of one validated, isolated snapshot.

    Reuse for repeated queries; construct a new resolver when the snapshot
    changes. No global cache, network access, or predicted clinical edges.
    """

    def __init__(self, snapshot: KnowledgeBaseGraphSnapshot) -> None:
        self._snapshot = KnowledgeBaseGraphSnapshot.model_validate(
            snapshot.model_dump(mode="python")
        )
        self._records: dict[str, dict[str, CoreConceptBase]] = {
            collection_name: {
                record.name: record
                for record in getattr(self._snapshot.concepts, collection_name)
            }
            for collection_name in _concept_collection_names()
        }
        self._examinations = {
            record.name: record for record in self._snapshot.concepts.examination
        }
        self._edges_by_source: dict[tuple[str, str], list[KnowledgeBaseGraphEdge]] = {}
        for edge in self._snapshot.edges:
            self._edges_by_source.setdefault(
                (edge.source.kind, edge.source.name), []
            ).append(edge)
        self._templates: dict[str, list[ReportTemplateGraphProjection]] = {}
        for template in self._snapshot.report_templates:
            self._templates.setdefault(template.examination, []).append(template)

    def indications_for_examination(
        self, examination_name: str
    ) -> list[IndicationCore]:
        """Return declared indications by name; unknown examinations raise KeyError.

        Results are isolated copies, independent of template section placement.
        """
        examination = self._examinations[examination_name]
        return [
            cast(IndicationCore, self._records["indication"][name]).model_copy(
                deep=True
            )
            for name in sorted(examination.indications)
        ]

    def reporting_context(self, examination_name: str) -> ExaminationReportingContext:
        snapshot = self._snapshot
        source = snapshot.concepts
        examination = self._examinations.get(examination_name)
        if examination is None:
            raise KeyError(examination_name)

        selected: dict[str, set[str]] = {
            name: set() for name in _concept_collection_names()
        }
        selected["examination"].add(examination_name)
        selected["examination_type"].update(examination.examination_types)
        selected["finding"].update(examination.findings)
        selected["indication"].update(examination.indications)

        templates = self._templates.get(examination_name, [])
        for template in templates:
            for section in template.report_sections:
                for reference in _section_findings.validate_python(
                    section.get("findings", [])
                ):
                    selected["finding"].add(reference["finding"])
                    selected["classification"].update(
                        entry["classification"]
                        for entry in reference.get("classifications", ())
                    )

        records = self._records

        for finding_name in sorted(selected["finding"]):
            finding = cast(FindingCore, records["finding"][finding_name])
            selected["finding_type"].update(finding.finding_types)
            selected["classification"].update(finding.classifications)
            selected["intervention"].update(finding.interventions)
            selected["intervention"].update(finding.caused_by_interventions)
        for indication_name in sorted(selected["indication"]):
            indication = cast(IndicationCore, records["indication"][indication_name])
            selected["indication_type"].update(indication.indication_types)
            selected["classification"].update(indication.classifications)
            selected["intervention"].update(indication.interventions)
        for classification_name in sorted(selected["classification"]):
            classification = cast(
                ClassificationCore, records["classification"][classification_name]
            )
            selected["classification_type"].update(classification.classification_types)
            selected["classification_choice"].update(
                classification.classification_choices
            )
        for choice_name in sorted(selected["classification_choice"]):
            choice = cast(
                ClassificationChoiceCore,
                records["classification_choice"][choice_name],
            )
            selected["classification_choice_descriptor"].update(
                choice.classification_choice_descriptors
            )
        for descriptor_name in sorted(selected["classification_choice_descriptor"]):
            descriptor = cast(
                ClassificationChoiceDescriptorCore,
                records["classification_choice_descriptor"][descriptor_name],
            )
            if descriptor.unit is not None:
                selected["unit"].add(descriptor.unit)
        for unit_name in sorted(selected["unit"]):
            unit = cast(UnitCore, records["unit"][unit_name])
            selected["unit_type"].update(unit.unit_types)
        for intervention_name in sorted(selected["intervention"]):
            intervention = cast(
                InterventionCore, records["intervention"][intervention_name]
            )
            selected["intervention_type"].update(intervention.intervention_types)

        # Provenance records do not currently expose reverse concept references, so
        # retain their complete small catalogs in the projection.
        for collection_name in (
            "information_source",
            "information_source_type",
            "citation",
        ):
            selected[collection_name].update(records[collection_name])

        context_concepts = CoreConceptCollection.model_validate(
            {
                "module_name": source.module_name,
                "knowledge_base_module": source.knowledge_base_module,
                "knowledge_base_version": source.knowledge_base_version,
                **{
                    collection_name: [
                        records[collection_name][name].model_dump(mode="json")
                        for name in sorted(selected[collection_name])
                    ]
                    for collection_name in _concept_collection_names()
                },
            }
        )
        included_nodes = {
            (cast(GraphNodeKind, collection_name), record.name)
            for collection_name in _concept_collection_names()
            for record in getattr(context_concepts, collection_name)
        }
        included_nodes.update(("report_template", item.name) for item in templates)
        edges = [
            edge
            for node in sorted(included_nodes)
            for edge in self._edges_by_source.get(node, ())
            if (edge.target.kind, edge.target.name) in included_nodes
        ]
        edges.sort(key=_edge_key)
        content: dict[str, object] = {
            "contract_version": KNOWLEDGE_BASE_GRAPH_CONTRACT_VERSION,
            "identity": snapshot.identity.model_dump(mode="json"),
            "graph_snapshot_id": snapshot.snapshot_id,
            "examination_name": examination_name,
            "concepts": context_concepts.model_dump(mode="json"),
            "report_templates": [item.model_dump(mode="json") for item in templates],
            "edges": [item.model_dump(mode="json") for item in edges],
        }
        return ExaminationReportingContext.model_validate(
            {**content, "context_id": _content_hash(content)}
        )


def _published_report_templates(
    kb: KnowledgeBaseGraphSource, *, package_version: str
) -> list[ReportTemplateGraphProjection]:
    templates: list[ReportTemplateGraphProjection] = []
    for template_name in sorted(kb.report_template):
        if kb.get_report_template_lifecycle_status(template_name) != "published":
            continue
        payload = _strip_runtime_metadata(
            to_jsonable_python(kb.export_report_template(template_name))
        )
        if payload.get("version") is None:
            # Archived templates predate their own version and follow the package.
            payload["version"] = package_version
        projection = ReportTemplateGraphProjection.model_validate(payload)
        content = projection.model_dump(mode="json", exclude={"template_hash"})
        templates.append(
            projection.model_copy(update={"template_hash": _content_hash(content)})
        )
    return templates


def _build_edges(
    concepts: CoreConceptCollection,
    templates: list[ReportTemplateGraphProjection],
) -> list[KnowledgeBaseGraphEdge]:
    edges: list[KnowledgeBaseGraphEdge] = []

    def add(
        source_kind: GraphNodeKind,
        source_name: str,
        relationship: GraphRelationship,
        target_kind: GraphNodeKind,
        target_names: list[str],
    ) -> None:
        edges.extend(
            KnowledgeBaseGraphEdge(
                source=KnowledgeBaseGraphNodeRef(
                    kind=source_kind,
                    name=source_name,
                ),
                relationship=relationship,
                target=KnowledgeBaseGraphNodeRef(kind=target_kind, name=target_name),
            )
            for target_name in target_names
        )

    for classification_record in concepts.classification:
        add(
            "classification",
            classification_record.name,
            "has_choice",
            "classification_choice",
            classification_record.classification_choices,
        )
        add(
            "classification",
            classification_record.name,
            "is_type",
            "classification_type",
            classification_record.classification_types,
        )
    for choice_record in concepts.classification_choice:
        add(
            "classification_choice",
            choice_record.name,
            "has_descriptor",
            "classification_choice_descriptor",
            choice_record.classification_choice_descriptors,
        )
    for descriptor_record in concepts.classification_choice_descriptor:
        if descriptor_record.unit is not None:
            add(
                "classification_choice_descriptor",
                descriptor_record.name,
                "uses_unit",
                "unit",
                [descriptor_record.unit],
            )
    for examination_record in concepts.examination:
        add(
            "examination",
            examination_record.name,
            "has_finding",
            "finding",
            examination_record.findings,
        )
        add(
            "examination",
            examination_record.name,
            "has_indication",
            "indication",
            examination_record.indications,
        )
        add(
            "examination",
            examination_record.name,
            "is_type",
            "examination_type",
            examination_record.examination_types,
        )
    for finding_record in concepts.finding:
        add(
            "finding",
            finding_record.name,
            "is_type",
            "finding_type",
            finding_record.finding_types,
        )
        add(
            "finding",
            finding_record.name,
            "has_classification",
            "classification",
            finding_record.classifications,
        )
        add(
            "finding",
            finding_record.name,
            "supports_intervention",
            "intervention",
            finding_record.interventions,
        )
        add(
            "finding",
            finding_record.name,
            "caused_by_intervention",
            "intervention",
            finding_record.caused_by_interventions,
        )
    for indication_record in concepts.indication:
        add(
            "indication",
            indication_record.name,
            "is_type",
            "indication_type",
            indication_record.indication_types,
        )
        add(
            "indication",
            indication_record.name,
            "has_classification",
            "classification",
            indication_record.classifications,
        )
        add(
            "indication",
            indication_record.name,
            "supports_intervention",
            "intervention",
            indication_record.interventions,
        )
    for intervention_record in concepts.intervention:
        add(
            "intervention",
            intervention_record.name,
            "is_type",
            "intervention_type",
            intervention_record.intervention_types,
        )
    for unit_record in concepts.unit:
        add("unit", unit_record.name, "is_type", "unit_type", unit_record.unit_types)
    for information_source_record in concepts.information_source:
        add(
            "information_source",
            information_source_record.name,
            "is_type",
            "information_source_type",
            information_source_record.information_source_types,
        )
    for template in templates:
        add(
            "report_template",
            template.name,
            "for_examination",
            "examination",
            [template.examination],
        )

    return sorted(
        edges,
        key=lambda edge: (
            edge.source.kind,
            edge.source.name,
            edge.relationship,
            edge.target.kind,
            edge.target.name,
        ),
    )


def _concept_collection_names() -> tuple[str, ...]:
    return tuple(
        field_name
        for field_name in CoreConceptCollection.model_fields
        if field_name
        not in {"module_name", "knowledge_base_module", "knowledge_base_version"}
    )


def _validate_unique_edges(edges: list[KnowledgeBaseGraphEdge]) -> None:
    identities = [
        (
            edge.source.kind,
            edge.source.name,
            edge.relationship,
            edge.target.kind,
            edge.target.name,
        )
        for edge in edges
    ]
    if len(identities) != len(set(identities)):
        raise ValueError("knowledge-base graph edges must be unique")


def _validate_projection(
    concepts: CoreConceptCollection,
    templates: list[ReportTemplateGraphProjection],
    edges: list[KnowledgeBaseGraphEdge],
) -> None:
    _validate_unique_edges(edges)
    names = [template.name for template in templates]
    if len(names) != len(set(names)):
        raise ValueError("graph report template names must be unique")
    examinations = {record.name for record in concepts.examination}
    if any(template.examination not in examinations for template in templates):
        raise ValueError("graph report template references an unknown examination")
    if any(template.lifecycle_status != "published" for template in templates):
        raise ValueError("graph report templates must be published")
    expected = _build_edges(concepts, templates)

    if {_edge_key(edge) for edge in edges} != {_edge_key(edge) for edge in expected}:
        raise ValueError("graph edges do not match declared concept relationships")


def _edge_key(edge: KnowledgeBaseGraphEdge) -> tuple[str, str, str, str, str]:
    return (
        edge.source.kind,
        edge.source.name,
        edge.relationship,
        edge.target.kind,
        edge.target.name,
    )


def _content_hash(payload: dict[str, object]) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def _strip_runtime_metadata(
    value: Any,
    *,
    inside_source: bool = False,
) -> Any:
    if isinstance(value, list):
        return [
            _strip_runtime_metadata(item, inside_source=inside_source) for item in value
        ]
    if isinstance(value, dict):
        return {
            key: _strip_runtime_metadata(
                item,
                inside_source=inside_source or key == "source",
            )
            for key, item in value.items()
            if key not in {"created_at", "id", "source_file", "uuid"}
            and not (inside_source and key == "file")
        }
    return value


__all__ = [
    "KNOWLEDGE_BASE_GRAPH_CONTRACT_VERSION",
    "ExaminationReportingContext",
    "KnowledgeBaseGraphEdge",
    "KnowledgeBaseGraphNodeRef",
    "KnowledgeBaseGraphResolver",
    "KnowledgeBaseGraphSnapshot",
    "KnowledgeBaseGraphSource",
    "ReportTemplateGraphProjection",
    "build_examination_reporting_context",
    "build_knowledge_base_graph_snapshot",
]
