from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any, NoReturn

from django.db.models import Model, prefetch_related_objects

from lx_dtypes.django.api.route_registry import ReadRoutes
from lx_dtypes.models.contracts.terminology_catalog import (
    IndicationCatalogDTO,
    LocalizedCatalogItem,
)
from lx_dtypes.terminology.terminology_loader import load_module_kb

from . import findings_routes
from .request_types import BaseRequest


def _relation_items(relation: Any | None) -> list[Any]:
    all_ = getattr(relation, "all", None)
    if not callable(all_):
        return []
    items = all_()
    if not isinstance(items, Iterable):
        return []
    return list(items)


def _serialize_relation_items(relation: Any | None) -> list[dict[str, Any]]:
    return [
        {
            "id": item.id,
            "name": item.name,
            "name_de": getattr(item, "name_de", ""),
            "name_en": getattr(item, "name_en", ""),
            "description": getattr(item, "description", None),
        }
        for item in _relation_items(relation)
    ]


def _serialize_indication(indication: Any) -> dict[str, Any]:
    indication_types_relation = getattr(indication, "indication_types", None)
    classifications_relation = getattr(indication, "classifications", None)
    classifications = _serialize_relation_items(classifications_relation)
    interventions_relation = getattr(
        indication, "expected_interventions", getattr(indication, "interventions", None)
    )
    interventions = _serialize_relation_items(interventions_relation)
    return IndicationCatalogDTO.model_validate(
        {
            "id": indication.id,
            "name": indication.name,
            "name_de": getattr(indication, "name_de", ""),
            "name_en": getattr(indication, "name_en", ""),
            "description": indication.description,
            "indication_types": _serialize_relation_items(indication_types_relation),
            "classifications": classifications,
            "interventions": interventions,
        }
    ).model_dump(mode="json")


def _indication_graph(
    indication: Any, lookup: dict[str, dict[str, dict[str, Any]]]
) -> dict[str, Any]:
    row = _serialize_indication(indication)
    norm = findings_routes._norm_name
    entry = lookup["indication"].get(norm(indication.name), {})
    allowed = {norm(name) for name in entry.get("classifications", [])}
    classes = {
        norm(item.name): item
        for item in _relation_items(getattr(indication, "classifications", None))
    }
    row["classifications"] = [
        c for c in row["classifications"] if norm(c["name"]) in allowed
    ]
    for classification in row["classifications"]:
        key = norm(classification["name"])
        choices = {
            norm(name)
            for name in lookup["classification"][key]["classification_choices"]
        }
        classification["choices"] = [
            item
            for item in _serialize_relation_items(classes[key].choices)
            if norm(item["name"]) in choices
        ]
    row["intervention_names"] = entry.get("interventions", [])
    interventions = {norm(name) for name in row["intervention_names"]}
    row["interventions"] = [
        item for item in row["interventions"] if norm(item["name"]) in interventions
    ]
    return row


def _examination_lookup(
    module_name: str,
    *,
    version: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Load once per response, not once per examination or relation."""
    kb = load_module_kb(module_name, version=version)
    return {
        findings_routes._norm_name(item.get("name")): item
        for item in kb.export_core_concepts().get("examination", [])
    }


def _relation_names(
    examination: Any,
    relation: str,
    lookup: dict[str, dict[str, Any]],
) -> set[str]:
    entry = lookup.get(findings_routes._norm_name(examination.name), {})
    values = entry.get(relation, [])
    if not isinstance(values, list):
        return set()
    return {findings_routes._norm_name(name) for name in values}


def _resolve_kb_finding_names(
    examination: Any,
    *,
    module_name: str,
    version: str | None = None,
    lookup: dict[str, dict[str, Any]] | None = None,
) -> set[str]:
    if lookup is None:
        lookup = _examination_lookup(module_name, version=version)
    return _relation_names(examination, "findings", lookup)


def _resolve_exam_kb_indication_names(
    examination: Any,
    *,
    module_name: str,
    version: str | None = None,
    lookup: dict[str, dict[str, Any]] | None = None,
) -> set[str]:
    if lookup is None:
        lookup = _examination_lookup(module_name, version=version)
    return _relation_names(examination, "indications", lookup)


def _serialize_examination_node_for_indication_tree(
    examination: Any, allowed_finding_names: set[str] | None = None
) -> dict[str, Any]:
    findings = list(examination.get_available_findings())
    if allowed_finding_names is not None:
        findings = [
            finding
            for finding in findings
            if findings_routes._norm_name(finding.name) in allowed_finding_names
        ]
    localized_examination = LocalizedCatalogItem.model_validate(
        {
            "id": examination.id,
            "name": examination.name,
            "name_de": getattr(examination, "name_de", ""),
            "name_en": getattr(examination, "name_en", ""),
            "description": getattr(examination, "description", None),
        }
    ).model_dump(mode="json")
    return {
        **localized_examination,
        "findings": [
            {
                "id": finding.id,
                "name": finding.name,
                "description": getattr(finding, "description", None),
            }
            for finding in findings
        ],
    }


def register_indications_routes(
    api: ReadRoutes,
    *,
    orm_models: Callable[[], dict[str, Any]],
    api_error: Callable[[int, str, str], NoReturn],
) -> None:
    @api.get("/examinations/{examination_id}/indications/")
    def indications_by_examination(
        request: BaseRequest,
        examination_id: int,
        module_name: str | None = None,
        module_version: str | None = None,
        patient_examination_id: int | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]] | findings_routes._CatalogPage:
        """List indications, allowed choices and interventions for a host examination.

        Use limit (1–200) and offset for pages in ascending host ID order.

        Only indications that the knowledge base defines for this examination are
        returned. The knowledge base is chosen as in ``findings_by_examination``.
        No authentication is required.

        Errors: ``404`` if the examination or patient examination does not exist
        or they do not belong together, ``409`` if the knowledge-base identity is
        incomplete or conflicting.
        """
        del request
        examination, module_name, version = findings_routes._catalog_examination(
            examination_id,
            module_name,
            module_version,
            patient_examination_id,
            limit,
            offset,
            orm_models,
            api_error,
        )
        if limit is None:
            kb = load_module_kb(module_name, version=version)
            lookup = findings_routes._build_kb_lookup(dict(kb.export_core_concepts()))
        else:
            lookup = findings_routes._kb_lookup(module_name, version=version)
        allowed = _relation_names(examination, "indications", lookup["examination"])
        indications = [
            item
            for item in _relation_items(examination.indications)
            if findings_routes._norm_name(item.name) in allowed
        ]
        count = len(indications)
        if limit is not None:
            indications.sort(key=lambda item: item.id)
            indications = indications[offset : offset + limit]
        if indications and isinstance(indications[0], Model):
            relations = [
                key
                for key in (
                    "indication_types",
                    "expected_interventions",
                    "interventions",
                    "classifications",
                )
                if hasattr(type(indications[0]), key)
            ]
            if "classifications" in relations:
                relations.append("classifications__choices")
            prefetch_related_objects(indications, *relations)
        rows = [_indication_graph(item, lookup) for item in indications]
        return findings_routes._catalog_response(rows, count, limit, offset)

    @api.get("/examinations/{examination_id}/interventions/")
    def interventions_by_examination(
        request: BaseRequest,
        examination_id: int,
        module_name: str | None = None,
        module_version: str | None = None,
        patient_examination_id: int | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]] | findings_routes._CatalogPage:
        """List interventions by canonical name with separate treatment, causal and indication edges.

        Uses the same knowledge-base identity and optional limit (1–200) and offset
        as findings. No authentication is required. Names are the stable keys for
        examination-level recording. No patient observations are returned.
        """
        del request
        examination, module_name, version = findings_routes._catalog_examination(
            examination_id,
            module_name,
            module_version,
            patient_examination_id,
            limit,
            offset,
            orm_models,
            api_error,
        )
        graph = findings_routes.examination_interventions(
            examination.name, module_name, version
        )
        names = sorted(graph)
        if limit is not None:
            names = names[offset : offset + limit]
        return findings_routes._catalog_response(
            [graph[name] for name in names], len(graph), limit, offset
        )

    @api.get("/indications/tree/")
    def indications_tree(
        request: BaseRequest,
        module_name: str | None = None,
        module_version: str | None = None,
        patient_examination_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return the indications with the examinations they apply to.

        Each indication lists the host examinations where the knowledge base
        allows it, with their available findings. Covers every host
        examination, or only the examination of ``patient_examination_id``
        when given. The knowledge base is chosen as in
        ``findings_by_examination``. No authentication is required.

        Errors: ``404`` if the patient examination does not exist, ``409`` if the
        knowledge-base identity is incomplete or conflicting.
        """
        del request
        try:
            module_name, resolved_version = (
                findings_routes._resolve_catalog_kb_identity(
                    module_name=module_name,
                    module_version=module_version,
                    orm_models=orm_models,
                    patient_examination_id=patient_examination_id,
                    api_error=api_error,
                )
            )
        except findings_routes.PatientExaminationKnowledgeBaseIdentityError as exc:
            api_error(409, "knowledge-base-identity-required", str(exc))

        examination_model = orm_models()["Examination"]
        if patient_examination_id is not None:
            patient_examination_model = orm_models()["PatientExamination"]
            patient_examination = patient_examination_model.objects.filter(
                id=patient_examination_id
            ).first()
            if not patient_examination:
                api_error(
                    404,
                    "not-found",
                    f"PatientExamination '{patient_examination_id}' not found.",
                )
            assert patient_examination is not None
            examinations = [getattr(patient_examination, "examination", None)]
            if examinations[0] is None:
                api_error(
                    404,
                    "not-found",
                    f"PatientExamination '{patient_examination_id}' is invalid.",
                )
        else:
            examinations = list(examination_model.objects.all())

        lookup = _examination_lookup(module_name, version=resolved_version)
        indication_nodes: dict[int, dict[str, Any]] = {}
        for examination in examinations:
            if examination is None:
                continue
            allowed_indication_names = _resolve_exam_kb_indication_names(
                examination,
                module_name=module_name,
                version=resolved_version,
                lookup=lookup,
            )
            allowed_finding_names = _resolve_kb_finding_names(
                examination,
                module_name=module_name,
                version=resolved_version,
                lookup=lookup,
            )
            examination_indications = _relation_items(
                getattr(examination, "indications", None)
            )
            if not examination_indications:
                continue
            for indication in examination_indications:
                if (
                    findings_routes._norm_name(indication.name)
                    not in allowed_indication_names
                ):
                    continue
                node = indication_nodes.get(indication.id)
                if node is None:
                    node = _serialize_indication(indication)
                    node["examinations"] = []
                    indication_nodes[indication.id] = node
                node["examinations"].append(
                    _serialize_examination_node_for_indication_tree(
                        examination,
                        allowed_finding_names=allowed_finding_names,
                    )
                )

        return list(indication_nodes.values())
