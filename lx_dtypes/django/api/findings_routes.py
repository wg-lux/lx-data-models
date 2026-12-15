from __future__ import annotations

from collections.abc import Callable, Iterable
from functools import lru_cache
from typing import (
    TYPE_CHECKING,
    Any,
    NoReturn,
    TypedDict,
    cast,
)
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Model, QuerySet, prefetch_related_objects
from django.utils import timezone
from pydantic import BaseModel, Field

from lx_dtypes.django.api.route_registry import ReadWriteRoutes
from lx_dtypes.models.contracts.dtypes_record_persistence import (
    DtypesRecordIndicationClassificationDescriptorPayload,
    DtypesRecordPersistencePayload,
)
from lx_dtypes.models.contracts.patient_finding_classification_runtime import (
    PatientFindingClassificationNumericalDescriptorPayload,
)
from lx_dtypes.models.ledger.p_examination.Pydantic import PExamination
from lx_dtypes.terminology.terminology_loader import (
    active_kb_identity,
    load_module_kb,
)

from .request_types import BaseRequest

_HOST_NUMERIC_DESCRIPTOR_TAG = "source:host_numeric_descriptor"

if TYPE_CHECKING:
    Schema = BaseModel
else:
    from ninja import Schema


class _CatalogPage(TypedDict):
    count: int
    offset: int
    results: list[dict[str, Any]]


class PatientFindingClassificationInput(Schema):
    classification: int
    choice: int


class PatientFindingCreateRequest(Schema):
    patient_examination: int
    finding: int
    instance_id: UUID | None = None
    classifications: list[PatientFindingClassificationInput] = Field(
        default_factory=list
    )


class PatientFindingUpdateRequest(Schema):
    finding: int | None = None
    is_active: bool | None = None
    classifications: list[PatientFindingClassificationInput] | None = None


class PatientFindingClassificationsRequest(Schema):
    classifications: list[PatientFindingClassificationInput] = Field(
        default_factory=list
    )
    replace: bool = True


def clear_findings_route_caches() -> None:
    _kb_core_concepts_by_identity.cache_clear()
    _kb_lookup_by_identity.cache_clear()
    examination_interventions.cache_clear()


def _runtime_descriptor_payloads_from_mapping(
    value: object, *, parent_choice_ref: str
) -> list[dict[str, object]]:
    if not isinstance(value, dict):
        return []

    payloads: list[dict[str, object]] = []
    for descriptor_name, descriptor_value in value.items():
        normalized_name = str(descriptor_name or "").strip()
        if not normalized_name:
            continue
        structured = isinstance(descriptor_value, dict)
        if structured:
            descriptor_value = (
                PatientFindingClassificationNumericalDescriptorPayload.model_validate(
                    descriptor_value
                ).value
            )
        if not isinstance(descriptor_value, (str, int, float, bool, list)):
            continue
        payloads.append(
            {
                "classification_choice_descriptor": normalized_name,
                "descriptor_value": descriptor_value,
                "patient_finding_classification_choice": parent_choice_ref,
                **({"tags": _HOST_NUMERIC_DESCRIPTOR_TAG} if structured else {}),
            }
        )
    return payloads


def _as_str_list_from_relation(relation: object) -> list[str]:
    if relation is None:
        return []
    if hasattr(relation, "all"):
        return [str(getattr(item, "pk", item)) for item in relation.all()]  # type: ignore[misc]
    if isinstance(relation, list):
        return [str(item) for item in relation]
    return [str(relation)]


class PatientExaminationKnowledgeBaseIdentityError(RuntimeError):
    """Raised when an examination-bound route has no complete persisted identity."""


def _resolve_exam_kb_identity(patient_examination: Any) -> tuple[str, str]:
    module_name = str(
        getattr(patient_examination, "knowledge_base_module", "") or ""
    ).strip()
    version = str(
        getattr(patient_examination, "knowledge_base_version", "") or ""
    ).strip()
    if bool(module_name) != bool(version):
        raise PatientExaminationKnowledgeBaseIdentityError(
            "PatientExamination knowledge-base identity is incomplete."
        )
    if module_name and version:
        return module_name, version
    raise PatientExaminationKnowledgeBaseIdentityError(
        "PatientExamination requires an explicit knowledge-base identity."
    )


def _resolve_catalog_kb_identity(
    module_name: str | None,
    module_version: str | None,
    orm_models: Callable[[], dict[str, Any]],
    patient_examination_id: int | None,
    api_error: Callable[[int, str, str], NoReturn],
    examination_id: int | None = None,
) -> tuple[str, str]:
    name = str(module_name or "").strip()
    version = str(module_version or "").strip()
    if bool(name) != bool(version):
        api_error(
            409,
            "knowledge-base-identity-required",
            "module_version is required when module_name is supplied."
            if name
            else "module_name is required when module_version is supplied.",
        )
    if patient_examination_id is None:
        return (name, version) if name else active_kb_identity()

    patient_examination = (
        orm_models()["PatientExamination"]
        .objects.filter(id=patient_examination_id)
        .first()
    )
    if not patient_examination:
        api_error(
            404,
            "not-found",
            f"PatientExamination '{patient_examination_id}' not found.",
        )
    pinned = _resolve_exam_kb_identity(patient_examination)
    if name and pinned != (name, version):
        api_error(
            409,
            "knowledge-base-identity-conflict",
            "Requested knowledge-base identity does not match the "
            f"PatientExamination '{patient_examination_id}' identity.",
        )
    if (
        examination_id is not None
        and patient_examination.examination_id != examination_id
    ):
        api_error(
            404,
            "not-found",
            f"Patient examination '{patient_examination_id}' does not belong to examination '{examination_id}'.",
        )
    return pinned


def _norm_name(value: str | None) -> str:
    return str(value or "").strip().lower().replace("-", "_").replace(" ", "_")


@lru_cache(maxsize=8)
def _kb_core_concepts_by_identity(
    module_name: str,
    version: str,
) -> dict[str, Any]:
    """Cache only exact identities, never the currently active selection.

    Same-identity edits must call clear_findings_route_caches().
    """
    kb = load_module_kb(module_name, version=version)
    return dict(kb.export_core_concepts())


def _build_kb_lookup(core: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    return {
        kind: {_norm_name(item.get("name")): item for item in core.get(kind, [])}
        for kind in (
            "examination",
            "finding",
            "classification",
            "classification_choice",
            "indication",
            "intervention",
        )
    }


@lru_cache(maxsize=32)
def examination_interventions(
    examination: str, module_name: str, version: str
) -> dict[str, dict[str, Any]]:
    """Reverse only the pinned examination's edges, preserving causal direction."""
    lookup = _kb_lookup(module_name, version=version)
    exam = lookup["examination"].get(_norm_name(examination), {})
    nodes: dict[str, dict[str, Any]] = {}
    for kind, relation, target in (
        ("finding", "interventions", "findings"),
        ("finding", "caused_by_interventions", "caused_findings"),
        ("indication", "interventions", "indications"),
    ):
        for name in exam.get(kind + "s", []):
            source = lookup[kind][_norm_name(name)]
            for reference in source.get(relation, []):
                intervention = lookup["intervention"][_norm_name(reference)]
                key = intervention["name"]
                if key not in nodes:
                    nodes[key] = {
                        **intervention,
                        "findings": [],
                        "caused_findings": [],
                        "indications": [],
                    }
                nodes[key][target].append(source["name"])
    return nodes


def _kb_core_concepts(module_name: str, version: str | None = None) -> dict[str, Any]:
    if version is not None:
        # Empty versions are passed through, so the provider rejects them.
        return _kb_core_concepts_by_identity(module_name.strip(), version.strip())

    # The central provider owns the policy for an omitted version. Do not
    # inspect config.version and reload, or cache this under a module-only key.
    kb = load_module_kb(module_name)
    return dict(kb.export_core_concepts())


@lru_cache(maxsize=8)
def _kb_lookup_by_identity(
    module_name: str,
    version: str,
) -> dict[str, dict[str, dict[str, Any]]]:
    core = _kb_core_concepts_by_identity(module_name, version)
    return _build_kb_lookup(core)


def _kb_lookup(
    module_name: str, version: str | None = None
) -> dict[str, dict[str, dict[str, Any]]]:
    if version is not None:
        return _kb_lookup_by_identity(module_name.strip(), version.strip())

    return _build_kb_lookup(_kb_core_concepts(module_name))


def _active_patient_findings_queryset(
    orm_models: Callable[[], dict[str, Any]],
) -> QuerySet[Any]:
    patient_finding_model = orm_models()["PatientFinding"]
    return cast(
        QuerySet[Any],
        patient_finding_model.objects.filter(is_active=True).select_related(
            "patient_examination", "finding"
        ),
    )


def _validated_ledger_evidence(
    records: list[object],
    *,
    patient: str,
    examination: str,
    module: str,
    version: str | None,
) -> list[DtypesRecordPersistencePayload]:
    evidence: list[DtypesRecordPersistencePayload] = []
    for record in records:
        if record is None or record == {}:
            continue
        if isinstance(record, DtypesRecordPersistencePayload):
            record = record.model_dump(mode="python")
        parsed = DtypesRecordPersistencePayload.model_validate(record)
        if (
            parsed.patient,
            parsed.examination,
            parsed.knowledge_base_module,
            parsed.knowledge_base_version,
        ) != (patient, examination, module, version):
            raise ValueError(
                "Stored descriptor ledger identity does not match the host examination"
            )
        evidence.append(parsed)
    return evidence


def _stored_descriptor_payloads(
    evidence: list[DtypesRecordPersistencePayload],
) -> dict[tuple[str, str, str, str], list[dict[str, object]]]:
    result: dict[tuple[str, str, str, str], list[dict[str, object]]] = {}
    for parsed in evidence:
        seen: set[tuple[str, str, str, str]] = set()
        for finding in parsed.patient_findings:
            for group in finding.patient_finding_classifications:
                for choice in group.patient_finding_classification_choices:
                    key = (
                        str(finding.uuid),
                        finding.finding,
                        choice.classification,
                        choice.classification_choice,
                    )
                    descriptors = (
                        choice.patient_finding_classification_choice_descriptors
                    )
                    names = [
                        item.classification_choice_descriptor for item in descriptors
                    ]
                    if key in seen or len(names) != len(set(names)):
                        raise ValueError("Duplicate stored descriptor relation or name")
                    seen.add(key)
                    values = [item.model_dump(mode="json") for item in descriptors]
                    previous = {
                        item["classification_choice_descriptor"]: item
                        for item in result.get(key, [])
                    }
                    for item in values:
                        name = item["classification_choice_descriptor"]
                        old = previous.get(name)
                        if old is not None and (
                            type(old["descriptor_value"])
                            is not type(item["descriptor_value"])
                            or old["descriptor_value"] != item["descriptor_value"]
                        ):
                            raise ValueError(
                                "Conflicting stored and supplied descriptor observations"
                            )
                        previous[name] = item
                    result[key] = list(previous.values())
    return result


type IndicationDescriptors = dict[
    tuple[str, str, str],
    dict[str, DtypesRecordIndicationClassificationDescriptorPayload],
]


def _stored_indication_descriptors(
    evidence: list[DtypesRecordPersistencePayload],
) -> IndicationDescriptors:
    indexed: IndicationDescriptors = {}
    for record in evidence:
        for indication in record.patient_indications:
            for selection in indication.patient_indication_classifications:
                selectors = indexed.setdefault(
                    (
                        indication.indication,
                        selection.classification,
                        selection.classification_choice,
                    ),
                    {},
                )
                for (
                    descriptor
                ) in selection.patient_indication_classification_descriptors:
                    name = descriptor.classification_choice_descriptor
                    prior = selectors.get(name)
                    if prior is not None and (
                        type(prior.descriptor_value)
                        is not type(descriptor.descriptor_value)
                        or prior.descriptor_value != descriptor.descriptor_value
                    ):
                        raise ValueError(
                            "Conflicting indication descriptor observations"
                        )
                    selectors[name] = descriptor
    return indexed


def _name_of(item: object) -> str:
    return str(getattr(item, "name", "") or "").strip()


def _relation_names(relation: object) -> set[str]:
    all_items = getattr(relation, "all", None)
    if not callable(all_items):
        return set()
    items = all_items()
    if not isinstance(items, Iterable):
        raise TypeError("Related manager all() must return an iterable.")
    return {name for name in map(_name_of, items) if name}


def _indication_choice_classification(indication: object, choice: object) -> str | None:
    """Name the one classification an indication choice was selected under.

    Hosts may link a choice directly (``classification``) or through a
    many-to-many ``classifications`` relation shared between indications. The
    latter is narrowed to the indication's own classifications. Zero or several
    candidates return None so the caller can reject the row.
    """
    direct = getattr(choice, "classification", None)
    if direct is not None:
        return _name_of(direct) or None
    names = _relation_names(getattr(choice, "classifications", None))
    indication_names = _relation_names(getattr(indication, "classifications", None))
    if indication_names:
        names &= indication_names
    return next(iter(names)) if len(names) == 1 else None


def _host_patient_indications_payload(
    patient_examination: object,
    *,
    patient_examination_id: object,
    examination_name: str,
    descriptors: IndicationDescriptors,
) -> list[dict[str, object]]:
    """Project host ``indications`` rows (indication plus optional choice).

    Hosts without the relation contribute no indications. A row without an
    indication name is rejected rather than dropped, because required
    indication concepts are evaluated from this list.
    """
    rows = getattr(patient_examination, "indications", None)
    if rows is None:
        return []
    payload: list[dict[str, object]] = []
    for row in rows.all():
        indication_name = str(
            getattr(getattr(row, "examination_indication", None), "name", "") or ""
        ).strip()
        if not indication_name:
            raise ValueError(
                f"PatientExamination '{patient_examination_id}' has an indication "
                f"row '{getattr(row, 'pk', None)}' without an indication name."
            )
        indication_ref = f"pe_{patient_examination_id}_indication_{row.pk}"
        classifications: list[dict[str, object]] = []
        choice = getattr(row, "indication_choice", None)
        if choice is not None:
            choice_name = str(getattr(choice, "name", "") or "").strip()
            classification_name = _indication_choice_classification(
                getattr(row, "examination_indication", None), choice
            )
            if not choice_name or classification_name is None:
                raise ValueError(
                    f"PatientExamination '{patient_examination_id}' indication "
                    f"'{indication_name}' has a classification choice that does not "
                    "resolve to exactly one classification."
                )
            choice_ref = f"{indication_ref}_choice"
            observations = descriptors.get(
                (indication_name, classification_name, choice_name), {}
            )
            classifications.append(
                {
                    "uuid": choice_ref,
                    "classification": classification_name,
                    "classification_choice": choice_name,
                    "patient_indication": indication_ref,
                    "patient_indication_classification_descriptors": [
                        {
                            **descriptor.model_dump(mode="json"),
                            "patient_indication_classification": choice_ref,
                        }
                        for descriptor in observations.values()
                    ],
                }
            )
        payload.append(
            {
                "uuid": indication_ref,
                "indication": indication_name,
                "patient_examination": examination_name,
                "patient_indication_classifications": classifications,
            }
        )
    return payload


def build_p_examination_payload_from_host_ledger(
    patient_examination: object,
    *,
    route_module_name: str,
    orm_models: Callable[[], dict[str, Any]],
    active_patient_findings_queryset: Callable[[], Any] | None = None,
    descriptor_source: DtypesRecordPersistencePayload | None = None,
) -> PExamination:
    patient_examination_id = getattr(patient_examination, "id", None)
    if patient_examination_id is None:
        raise ValueError("PatientExamination is missing an id.")

    examination_obj = getattr(patient_examination, "examination_safe", None) or getattr(
        patient_examination, "examination", None
    )
    examination_name = str(getattr(examination_obj, "name", "") or "").strip()
    if not examination_name:
        raise ValueError(
            f"PatientExamination '{patient_examination_id}' is missing examination name."
        )

    patient_value = getattr(patient_examination, "patient_id", None)
    if patient_value is None:
        patient_obj = getattr(patient_examination, "patient", None)
        patient_value = getattr(patient_obj, "pk", None)
    patient_token = str(
        patient_value or f"patient_examination_{patient_examination_id}"
    )

    module_from_ledger = str(
        getattr(patient_examination, "knowledge_base_module", "") or ""
    ).strip()
    version_from_ledger = str(
        getattr(patient_examination, "knowledge_base_version", "") or ""
    ).strip()

    evidence = _validated_ledger_evidence(
        [getattr(patient_examination, "dtypes_record", None), descriptor_source],
        patient=patient_token,
        examination=examination_name,
        module=module_from_ledger or route_module_name,
        version=version_from_ledger or None,
    )
    stored_descriptors = _stored_descriptor_payloads(evidence)

    queryset_provider = (
        active_patient_findings_queryset
        if active_patient_findings_queryset is not None
        else lambda: _active_patient_findings_queryset(orm_models)
    )
    patient_findings_qs = queryset_provider().filter(
        patient_examination_id=patient_examination_id
    )
    patient_findings_payload: list[dict[str, object]] = []
    for patient_finding in patient_findings_qs:
        finding_name = str(getattr(patient_finding.finding, "name", "") or "").strip()
        if not finding_name:
            continue

        classifications_payload: list[dict[str, object]] = []
        active_classifications = (
            patient_finding.classifications.filter(is_active=True)
            .select_related("classification", "classification_choice")
            .all()
        )
        for index, item in enumerate(active_classifications):
            classification_name = str(
                getattr(item.classification, "name", "") or ""
            ).strip()
            choice_name = str(
                getattr(item.classification_choice, "name", "") or ""
            ).strip()
            if not classification_name:
                continue
            if not choice_name:
                choice_name = classification_name

            choice_ref = f"pe_{patient_examination_id}_pf_{patient_finding.id}_choice_{index + 1}"
            descriptors = _runtime_descriptor_payloads_from_mapping(
                getattr(item, "numerical_descriptors", {}),
                parent_choice_ref=choice_ref,
            )
            canonical = stored_descriptors.get(
                (
                    str(patient_finding.instance_id),
                    finding_name,
                    classification_name,
                    choice_name,
                )
            )
            if canonical is not None:
                if descriptor_source is None:
                    # A prior report snapshot can contain a measurement the host
                    # has since edited or cleared. Keep snapshot-only observations
                    # from imports and hosts that have no structured numeric field.
                    host_numeric_names = {
                        entry["classification_choice_descriptor"]
                        for entry in descriptors
                        if entry.get("tags") == _HOST_NUMERIC_DESCRIPTOR_TAG
                    }
                    canonical = [
                        entry
                        for entry in canonical
                        if entry.get("tags") != _HOST_NUMERIC_DESCRIPTOR_TAG
                        and not (
                            entry["classification_choice_descriptor"]
                            in host_numeric_names
                            and type(entry["descriptor_value"]) in (float, int)
                        )
                    ]
                canonical_values = {
                    entry["classification_choice_descriptor"]: entry["descriptor_value"]
                    for entry in canonical
                }
                if any(
                    entry["classification_choice_descriptor"] in canonical_values
                    and (
                        type(
                            canonical_values[entry["classification_choice_descriptor"]]
                        )
                        is not type(entry["descriptor_value"])
                        or canonical_values[entry["classification_choice_descriptor"]]
                        != entry["descriptor_value"]
                    )
                    for entry in descriptors
                ):
                    raise ValueError(
                        "Conflicting host and canonical descriptor observations"
                    )
                canonical_names = set(canonical_values)
                descriptors = [
                    entry
                    for entry in descriptors
                    if entry["classification_choice_descriptor"] not in canonical_names
                ]
                descriptors.extend(
                    {**entry, "patient_finding_classification_choice": choice_ref}
                    for entry in canonical
                )
            classifications_payload.append(
                {
                    "classification": classification_name,
                    "classification_choice": choice_name,
                    "patient_finding_classifications": str(item.id),
                    "patient_finding_classification_choice_descriptors": descriptors,
                }
            )

        interventions_payload: list[dict[str, object]] = []
        active_interventions = (
            patient_finding.interventions.filter(is_active=True)
            .select_related("intervention")
            .all()
        )
        for item in active_interventions:
            intervention_name = str(
                getattr(item.intervention, "name", "") or ""
            ).strip()
            if not intervention_name:
                continue
            interventions_payload.append(
                {
                    "patient_finding_interventions": str(item.id),
                    "intervention": intervention_name,
                }
            )

        # Hosts may record where a finding came from; manual entry stays untagged
        # so existing ledgers keep their content.
        source = getattr(patient_finding, "source", None)
        source_tags = (
            [f"source:{source}"]
            if isinstance(source, str) and source and source != "manual"
            else []
        )
        patient_findings_payload.append(
            {
                "uuid": str(patient_finding.instance_id),
                "finding": finding_name,
                "patient_examination": examination_name,
                **({"tags": source_tags} if source_tags else {}),
                "patient_finding_classifications": [
                    {
                        "patient_finding": str(patient_finding.instance_id),
                        "patient_finding_classification_choices": classifications_payload,
                    }
                ]
                if classifications_payload
                else [],
                "patient_finding_interventions": [
                    {
                        "patient_finding": str(patient_finding.instance_id),
                        "patient_finding_interventions": interventions_payload,
                    }
                ]
                if interventions_payload
                else [],
            }
        )

    examiners = _as_str_list_from_relation(
        getattr(patient_examination, "examiners", None)
    )
    for record in evidence:
        if record.examiners:
            examiners.extend(_as_str_list_from_relation(record.examiners))
    payload = {
        "patient": patient_token,
        "examiners": list(dict.fromkeys(examiners)),
        "examination": examination_name,
        "knowledge_base_module": module_from_ledger or route_module_name,
        "knowledge_base_version": version_from_ledger or None,
        "patient_findings": patient_findings_payload,
        "patient_interventions": evidence[0].patient_interventions if evidence else [],
        "patient_indications": _host_patient_indications_payload(
            patient_examination,
            patient_examination_id=patient_examination_id,
            examination_name=examination_name,
            descriptors=_stored_indication_descriptors(evidence),
        ),
    }
    return PExamination.model_validate(payload)


def _serialize_choice(choice: Any) -> dict[str, Any]:
    return {
        "id": choice.id,
        "name": choice.name,
        "description": choice.description,
        "subcategories": choice.subcategories,
        "numerical_descriptors": choice.numerical_descriptors,
    }


def _serialize_classification(
    classification: Any, *, required: bool = False
) -> dict[str, Any]:
    choices = classification.choices.all()
    classification_types = [
        _norm_name(c_type.name) for c_type in classification.classification_types.all()
    ]
    return {
        "id": classification.id,
        "name": classification.name,
        "description": classification.description,
        "required": required,
        "classification_types": classification_types,
        "choices": [_serialize_choice(choice) for choice in choices],
    }


def _split_classifications(
    classifications: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    location: list[dict[str, Any]] = []
    morphology: list[dict[str, Any]] = []
    for classification in classifications:
        c_types = {
            _norm_name(v) for v in classification.get("classification_types", [])
        }
        if "location" in c_types:
            location.append(classification)
        if "morphology" in c_types:
            morphology.append(classification)
    return {
        "location_classifications": location,
        "morphology_classifications": morphology,
    }


def _prefetch_finding_details(findings: list[Any], *, tags: bool = False) -> None:
    if not findings or not isinstance(findings[0], Model):
        return
    relations = [
        "finding_classifications__choices",
        "finding_classifications__classification_types",
    ]
    if tags:
        relations.append("tag_assignments__tag")
    prefetch_related_objects(findings, *relations)


def _serialize_finding(
    finding: Any,
    *,
    allowed_classification_names: set[str] | None = None,
    required_classification_names: set[str] | None = None,
) -> dict[str, Any]:
    # Chaining prefetch_related here would discard the page's prefetched cache.
    selected_classifications = []
    for classification in finding.finding_classifications.all():
        c_name = _norm_name(classification.name)
        if (
            allowed_classification_names is not None
            and c_name not in allowed_classification_names
        ):
            continue
        selected_classifications.append(
            _serialize_classification(
                classification,
                required=(
                    required_classification_names is not None
                    and c_name in required_classification_names
                ),
            )
        )
    split = _split_classifications(selected_classifications)
    return {
        "id": finding.id,
        "name": finding.name,
        "description": finding.description,
        "classifications": selected_classifications,
        "location_classifications": split["location_classifications"],
        "morphology_classifications": split["morphology_classifications"],
        "FindingClassifications": selected_classifications,
    }


def _serialize_patient_finding_classification(
    item: Any,
) -> dict[str, Any]:
    return {
        "id": item.id,
        "classification": item.classification_id,
        "classification_choice": item.classification_choice_id,
        "classification_name": item.classification.name,
        "classification_choice_name": item.classification_choice.name,
        "subcategories": item.subcategories,
        "numerical_descriptors": item.numerical_descriptors,
        "is_active": item.is_active,
    }


def _serialize_patient_finding(item: Any) -> dict[str, Any]:
    classifications = item.classifications.filter(is_active=True).select_related(
        "classification", "classification_choice"
    )
    return {
        "id": item.id,
        "instance_id": str(item.instance_id),
        "patient_examination": item.patient_examination_id,
        "finding": item.finding_id,
        "is_active": item.is_active,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        "classifications": [
            _serialize_patient_finding_classification(classification)
            for classification in classifications
        ],
    }


def _serialize_reporting_findings(examination: Any, rows: Any) -> list[dict[str, Any]]:
    """Include occurrence-keyed study observations and active intervention details."""
    evidence = _validated_ledger_evidence(
        [examination.dtypes_record],
        patient=str(examination.patient_id),
        examination=examination.examination_safe.name,
        module=examination.knowledge_base_module,
        version=examination.knowledge_base_version or None,
    )
    descriptors = _stored_descriptor_payloads(evidence)
    result = []
    for row in rows:
        item = _serialize_patient_finding(row)
        for classification in item["classifications"]:
            key = (
                str(row.instance_id),
                row.finding.name,
                classification["classification_name"],
                classification["classification_choice_name"],
            )
            classification["stored_descriptors"] = descriptors.get(key, [])
        item["interventions"] = [
            {
                "intervention_id": entry.intervention_id,
                "intervention_name": entry.intervention.name,
                "state": entry.state,
                "date": entry.date,
                "time_start": entry.time_start,
                "time_end": entry.time_end,
            }
            for entry in row.interventions.filter(is_active=True).select_related(
                "intervention"
            )
        ]
        result.append(item)
    return result


def _resolve_exam_kb_finding_names(
    examination: Any, *, module_name: str, version: str | None = None
) -> set[str]:
    lookup = _kb_lookup(module_name, version=version)
    exam_entry = lookup["examination"].get(_norm_name(examination.name))
    if not exam_entry:
        return set()
    finding_names = exam_entry.get("findings", [])
    if not isinstance(finding_names, list):
        return set()
    return {_norm_name(name) for name in finding_names}


def _resolve_kb_finding_classification_names(
    finding: Any, *, module_name: str, version: str | None = None
) -> set[str]:
    lookup = _kb_lookup(module_name, version=version)
    finding_entry = lookup["finding"].get(_norm_name(finding.name))
    if not finding_entry:
        return set()
    classifications = finding_entry.get("classifications", [])
    if not isinstance(classifications, list):
        return set()
    return {_norm_name(name) for name in classifications}


def _resolve_kb_classification_choice_names(
    classification: Any, *, module_name: str, version: str | None = None
) -> set[str]:
    lookup = _kb_lookup(module_name, version=version)
    classification_entry = lookup["classification"].get(_norm_name(classification.name))
    if not classification_entry:
        return set()
    choices = classification_entry.get("classification_choices", [])
    if not isinstance(choices, list):
        return set()
    return {_norm_name(name) for name in choices}


def _validate_finding_for_examination(
    finding: Any,
    patient_examination: Any,
    *,
    module_name: str,
    version: str | None = None,
    api_error: Callable[[int, str, str], NoReturn],
) -> None:
    available_findings = patient_examination.examination_safe.get_available_findings()
    if finding not in available_findings:
        api_error(
            400,
            "invalid-finding",
            f"Finding '{finding.name}' is not allowed for examination '{patient_examination.examination_safe.name}'.",
        )

    kb_allowed_names = _resolve_exam_kb_finding_names(
        patient_examination.examination_safe, module_name=module_name, version=version
    )
    if _norm_name(finding.name) not in kb_allowed_names:
        api_error(
            400,
            "invalid-finding",
            f"Finding '{finding.name}' is not present in dtypes module '{module_name}' for examination '{patient_examination.examination_safe.name}'.",
        )


def _validate_classification_payload(
    *,
    finding: Any,
    classification: Any,
    choice: Any,
    module_name: str,
    version: str | None = None,
    api_error: Callable[[int, str, str], NoReturn],
) -> None:
    if not finding.finding_classifications.filter(id=classification.id).exists():
        api_error(
            400,
            "invalid-choice",
            f"Classification '{classification.name}' is not valid for finding '{finding.name}'.",
        )
    if not classification.choices.filter(id=choice.id).exists():
        api_error(
            400,
            "invalid-choice",
            f"Choice '{choice.name}' is not valid for classification '{classification.name}'.",
        )

    kb_classifications = _resolve_kb_finding_classification_names(
        finding, module_name=module_name, version=version
    )
    if _norm_name(classification.name) not in kb_classifications:
        api_error(
            400,
            "invalid-choice",
            f"Classification '{classification.name}' is not defined in dtypes for finding '{finding.name}'.",
        )

    kb_choices = _resolve_kb_classification_choice_names(
        classification, module_name=module_name, version=version
    )
    if _norm_name(choice.name) not in kb_choices:
        api_error(
            400,
            "invalid-choice",
            f"Choice '{choice.name}' is not defined in dtypes for classification '{classification.name}'.",
        )


def _replace_patient_finding_classifications(
    patient_finding: Any,
    entries: list[PatientFindingClassificationInput],
    *,
    module_name: str,
    version: str | None = None,
    orm_models: Callable[[], dict[str, Any]],
    api_error: Callable[[int, str, str], NoReturn],
) -> None:
    patient_finding.classifications.all().delete()
    finding_classification_model = orm_models()["FindingClassification"]
    finding_classification_choice_model = orm_models()["FindingClassificationChoice"]
    patient_finding_classification_model = orm_models()["PatientFindingClassification"]
    for entry in entries:
        classification = finding_classification_model.objects.filter(
            id=entry.classification
        ).first()
        if not classification:
            api_error(
                400,
                "invalid-choice",
                f"Classification id '{entry.classification}' does not exist.",
            )
        choice = finding_classification_choice_model.objects.filter(
            id=entry.choice
        ).first()
        if not choice:
            api_error(
                400,
                "invalid-choice",
                f"Classification choice id '{entry.choice}' does not exist.",
            )
        assert classification is not None
        assert choice is not None
        _validate_classification_payload(
            finding=patient_finding.finding,
            classification=classification,
            choice=choice,
            module_name=module_name,
            version=version,
            api_error=api_error,
        )
        patient_finding_classification_model.objects.create(
            finding=patient_finding,
            classification=classification,
            classification_choice=choice,
            is_active=True,
        )


def _get_or_create_active_patient_finding_classification(
    patient_finding: Any,
    *,
    classification: Any,
    choice: Any,
    orm_models: Callable[[], dict[str, Any]],
) -> Any:
    existing = patient_finding.classifications.filter(
        classification=classification,
        classification_choice=choice,
        is_active=True,
    ).first()
    if existing is not None:
        return existing
    patient_finding_classification_model = orm_models()["PatientFindingClassification"]
    return patient_finding_classification_model.objects.create(
        finding=patient_finding,
        classification=classification,
        classification_choice=choice,
        is_active=True,
    )


def _catalog_examination(
    examination_id: int,
    module_name: str | None,
    module_version: str | None,
    patient_examination_id: int | None,
    limit: int | None,
    offset: int,
    orm_models: Callable[[], dict[str, Any]],
    api_error: Callable[[int, str, str], NoReturn],
) -> tuple[Any, str, str]:
    if (
        offset < 0
        or (limit is None and offset)
        or (limit is not None and not 1 <= limit <= 200)
    ):
        api_error(422, "invalid-page", "Use limit 1–200 and a nonnegative offset.")
    try:
        module_name, resolved_version = _resolve_catalog_kb_identity(
            module_name=module_name,
            module_version=module_version,
            orm_models=orm_models,
            patient_examination_id=patient_examination_id,
            api_error=api_error,
            examination_id=examination_id,
        )
    except PatientExaminationKnowledgeBaseIdentityError as exc:
        api_error(409, "knowledge-base-identity-required", str(exc))
    examination_model = orm_models()["Examination"]
    examination = examination_model.objects.filter(id=examination_id).first()
    if not examination:
        api_error(404, "not-found", f"Examination '{examination_id}' not found.")

    return examination, module_name, resolved_version


def _catalog_response(
    rows: list[dict[str, Any]], count: int, limit: int | None, offset: int
) -> list[dict[str, Any]] | _CatalogPage:
    if limit is None:
        return rows
    return {"count": count, "offset": offset, "results": rows}


def register_findings_routes(
    api: ReadWriteRoutes,
    *,
    orm_models: Callable[[], dict[str, Any]],
    api_error: Callable[[int, str, str], NoReturn],
    authenticate_request_user: Callable[[BaseRequest], Any | None],
    patient_examination_access_allowed: Callable[[BaseRequest, object], bool],
    patient_finding_access_allowed: Callable[[BaseRequest, object], bool],
    patient_findings_queryset_for_request: Callable[[BaseRequest], Any],
    build_p_examination_payload_from_host_ledger: Callable[..., PExamination]
    | None = None,
    persist_patient_examination_dtypes_record: Callable[
        [object, PExamination], dict[str, Any]
    ]
    | None = None,
) -> None:
    def require_authenticated_actor(request: BaseRequest) -> Any:
        actor = authenticate_request_user(request)
        if actor is None:
            api_error(401, "authentication-required", "Authentication is required.")
        return actor

    def require_patient_finding_access(
        request: BaseRequest, patient_finding: object, patient_finding_id: int
    ) -> None:
        if not patient_finding_access_allowed(request, patient_finding):
            api_error(
                404,
                "not-found",
                f"Patient finding '{patient_finding_id}' not found.",
            )

    def require_exam_kb_identity(patient_examination: object) -> tuple[str, str]:
        try:
            return _resolve_exam_kb_identity(patient_examination)
        except PatientExaminationKnowledgeBaseIdentityError as exc:
            api_error(409, "knowledge-base-identity-required", str(exc))

    def refresh_patient_examination_dtypes_record(patient_examination: object) -> None:
        if (
            build_p_examination_payload_from_host_ledger is None
            or persist_patient_examination_dtypes_record is None
        ):
            return
        module_name_for_record, _ = require_exam_kb_identity(patient_examination)
        payload = build_p_examination_payload_from_host_ledger(
            patient_examination,
            route_module_name=module_name_for_record,
        )
        persist_patient_examination_dtypes_record(patient_examination, payload)

    @api.get("/core-concepts/{module_name}")
    def core_concepts_by_module(
        request: BaseRequest,
        module_name: str,
        module_version: str | None = None,
    ) -> dict[str, Any]:
        """Return the core terminology concepts of a knowledge-base module.

        Without ``module_version`` the active version is used. The response adds
        ``knowledge_base_module`` and ``knowledge_base_version`` so the caller can
        record which version it received. No authentication is required.
        """
        del request
        kb = load_module_kb(module_name, version=module_version)
        # Do not add response metadata to the KB's own exported dictionary.
        payload = dict(kb.export_core_concepts())
        config = getattr(kb, "config", None)
        payload["knowledge_base_module"] = str(
            getattr(config, "name", module_name) or module_name
        ).strip()
        payload["knowledge_base_version"] = (
            str(getattr(config, "version", "") or "").strip() or None
        )
        return payload

    @api.get("/examinations/{examination_id}/findings/")
    def findings_by_examination(
        request: BaseRequest,
        examination_id: int,
        module_name: str | None = None,
        module_version: str | None = None,
        patient_examination_id: int | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]] | _CatalogPage:
        """List the findings available for a host examination.

        Omit ``limit`` for the legacy array. With ``limit`` (1–200), return
        ``count``, ``offset`` and ``results`` in ascending finding ID order.
        Offset counts permitted findings only. Pages omit the duplicate
        ``FindingClassifications`` alias. Invalid page bounds return ``422``.

        Only findings that the knowledge base defines for this examination are
        returned, each with its allowed classifications. The knowledge base is
        chosen as follows: an explicit ``module_name`` and ``module_version`` (both
        required together); otherwise the version pinned on
        ``patient_examination_id``; otherwise the active version. An explicit
        identity must match a given patient examination. No authentication is
        required.

        Errors: ``404`` if the examination or patient examination does not exist
        or they do not belong together, ``409`` if the knowledge-base identity is
        incomplete or conflicts with the patient examination.
        """
        del request
        examination, module_name, resolved_version = _catalog_examination(
            examination_id,
            module_name,
            module_version,
            patient_examination_id,
            limit,
            offset,
            orm_models,
            api_error,
        )
        kb_allowed_finding_names = _resolve_exam_kb_finding_names(
            examination, module_name=module_name, version=resolved_version
        )
        findings = [
            finding
            for finding in examination.get_available_findings()
            if _norm_name(finding.name) in kb_allowed_finding_names
        ]
        count = len(findings)
        if limit is not None:
            findings.sort(key=lambda finding: finding.id)
            findings = findings[offset : offset + limit]

        # Tag assignments are an optional host model capability. Omit the
        # field on older hosts so clients can distinguish an unsupported editor.
        supports_tags = hasattr(orm_models()["Finding"], "tag_assignments")
        _prefetch_finding_details(findings, tags=supports_tags)
        response = []
        for finding in findings:
            kb_allowed_classifications = _resolve_kb_finding_classification_names(
                finding, module_name=module_name, version=resolved_version
            )
            row = _serialize_finding(
                finding,
                allowed_classification_names=kb_allowed_classifications,
                required_classification_names=set(),
            )
            if limit is not None:
                del row["FindingClassifications"]
            if supports_tags:
                row["tag_assignments"] = [
                    {"name": assignment.tag.name, "source": assignment.source}
                    for assignment in finding.tag_assignments.all()
                ]
            response.append(row)
        return _catalog_response(response, count, limit, offset)

    @api.get("/findings/{finding_id}/classifications/")
    def classifications_by_finding(
        request: BaseRequest,
        finding_id: int,
        module_name: str | None = None,
        module_version: str | None = None,
        patient_examination_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """List the classifications allowed for a host finding.

        The knowledge base is chosen as in ``findings_by_examination``. No
        authentication is required.

        Errors: ``404`` if the finding or patient examination does not exist,
        ``409`` if the knowledge-base identity is incomplete or conflicting.
        """
        del request
        try:
            module_name, resolved_version = _resolve_catalog_kb_identity(
                module_name=module_name,
                module_version=module_version,
                orm_models=orm_models,
                patient_examination_id=patient_examination_id,
                api_error=api_error,
            )
        except PatientExaminationKnowledgeBaseIdentityError as exc:
            api_error(409, "knowledge-base-identity-required", str(exc))
        finding_model = orm_models()["Finding"]
        finding = finding_model.objects.filter(id=finding_id).first()
        if not finding:
            api_error(404, "not-found", f"Finding '{finding_id}' not found.")
        assert finding is not None

        kb_allowed_classifications = _resolve_kb_finding_classification_names(
            finding, module_name=module_name, version=resolved_version
        )
        _prefetch_finding_details([finding])
        serialized = _serialize_finding(
            finding,
            allowed_classification_names=kb_allowed_classifications,
            required_classification_names=set(),
        )
        return cast(list[dict[str, Any]], serialized["classifications"])

    @api.get("/classifications/{classification_id}/choices/")
    def choices_by_classification(
        request: BaseRequest,
        classification_id: int,
        module_name: str | None = None,
        module_version: str | None = None,
        patient_examination_id: int | None = None,
    ) -> dict[str, Any]:
        """List the choices allowed for a host classification.

        The response is an object with a ``choices`` list. The knowledge base is
        chosen as in ``findings_by_examination``. No authentication is required.

        Errors: ``404`` if the classification or patient examination does not
        exist, ``409`` if the knowledge-base identity is incomplete or conflicting.
        """
        del request
        try:
            module_name, resolved_version = _resolve_catalog_kb_identity(
                module_name=module_name,
                module_version=module_version,
                orm_models=orm_models,
                patient_examination_id=patient_examination_id,
                api_error=api_error,
            )
        except PatientExaminationKnowledgeBaseIdentityError as exc:
            api_error(409, "knowledge-base-identity-required", str(exc))
        finding_classification_model = orm_models()["FindingClassification"]
        classification = finding_classification_model.objects.filter(
            id=classification_id
        ).first()
        if not classification:
            api_error(
                404, "not-found", f"Classification '{classification_id}' not found."
            )
        assert classification is not None

        kb_allowed_choices = _resolve_kb_classification_choice_names(
            classification, module_name=module_name, version=resolved_version
        )
        all_choices = list(classification.choices.all())
        all_choices = [
            choice
            for choice in all_choices
            if _norm_name(choice.name) in kb_allowed_choices
        ]
        return {"choices": [_serialize_choice(choice) for choice in all_choices]}

    @api.get("/patient-findings/")
    def list_patient_findings(
        request: BaseRequest,
        patient_examination: int | None = None,
        reporting_fields: bool = False,
    ) -> list[dict[str, Any]]:
        """List the active patient findings visible to the caller.

        Results are limited by the host's ``patient_findings_queryset_for_request``
        callback, normally to the caller's center. ``patient_examination`` filters
        the list to one examination. With ``reporting_fields``, each occurrence
        also includes stored descriptor observations and active intervention details.

        Authentication: required.

        Errors: ``401`` without credentials.
        """
        require_authenticated_actor(request)
        queryset = patient_findings_queryset_for_request(request)
        if patient_examination is not None:
            queryset = queryset.filter(patient_examination_id=patient_examination)
        if reporting_fields:
            if patient_examination is None:
                api_error(
                    400,
                    "examination-required",
                    "Reporting fields require a single examination.",
                )
            with transaction.atomic():
                # Clinical writers lock the examination before updating its occurrences and ledger.
                examination = (
                    orm_models()["PatientExamination"]
                    .objects.select_for_update(of=("self",))
                    .filter(pk=patient_examination)
                    .first()
                )
                if examination is None or not patient_examination_access_allowed(
                    request, examination
                ):
                    api_error(404, "not-found", "Patient examination not found.")
                try:
                    return _serialize_reporting_findings(
                        examination, queryset.select_related("finding")
                    )
                except ValueError:
                    api_error(
                        409,
                        "inconsistent-ledger",
                        "Stored reporting observations do not match the examination.",
                    )
        return [_serialize_patient_finding(item) for item in queryset]

    @api.post("/patient-findings/")
    def create_patient_finding(
        request: BaseRequest, payload: PatientFindingCreateRequest
    ) -> dict[str, Any]:
        """Record a finding for a patient examination.

        The finding must be allowed for the examination by both the host and the
        examination's knowledge-base version. Optional classifications are saved
        with it, and the examination's LXDM record is refreshed in the same
        transaction.

        The request is idempotent when ``instance_id`` is set: repeating it with
        the same finding and classifications returns the stored finding.

        Authentication: required, with access to the patient examination.

        Errors: ``401`` without credentials; ``404`` if the examination is missing
        or not accessible, or the finding is missing; ``400`` for a finding or
        choice that is not allowed, or a duplicate active finding; ``409`` if a
        repeated ``instance_id`` request differs from the stored finding, or the
        examination has no pinned knowledge-base version.
        """
        require_authenticated_actor(request)
        patient_examination_model = orm_models()["PatientExamination"]
        finding_model = orm_models()["Finding"]
        patient_finding_model = orm_models()["PatientFinding"]
        patient_examination = patient_examination_model.objects.filter(
            id=payload.patient_examination
        ).first()
        if not patient_examination:
            api_error(
                404,
                "not-found",
                f"PatientExamination '{payload.patient_examination}' not found.",
            )
        assert patient_examination is not None
        if not patient_examination_access_allowed(request, patient_examination):
            api_error(
                404,
                "not-found",
                f"PatientExamination '{payload.patient_examination}' not found.",
            )
        module_name, module_version = require_exam_kb_identity(patient_examination)

        finding = finding_model.objects.filter(id=payload.finding).first()
        if not finding:
            api_error(404, "not-found", f"Finding '{payload.finding}' not found.")
        assert finding is not None

        _validate_finding_for_examination(
            finding=finding,
            patient_examination=patient_examination,
            module_name=module_name,
            version=module_version,
            api_error=api_error,
        )

        try:
            with transaction.atomic():
                patient_examination_model.objects.select_for_update().get(
                    pk=patient_examination.pk
                )
                patient_finding = None
                if payload.instance_id is not None:
                    patient_finding = patient_finding_model.objects.filter(
                        instance_id=payload.instance_id
                    ).first()
                if patient_finding is not None:
                    if (
                        patient_finding.patient_examination_id != patient_examination.pk
                        or patient_finding.finding_id != finding.pk
                        or not patient_finding.is_active
                    ):
                        api_error(
                            409,
                            "finding-identity-conflict",
                            "Finding instance belongs to another context or is inactive.",
                        )
                    current_choices = sorted(
                        patient_finding.classifications.filter(
                            is_active=True
                        ).values_list("classification_id", "classification_choice_id")
                    )
                    requested_choices = sorted(
                        (item.classification, item.choice)
                        for item in payload.classifications
                    )
                    if current_choices != requested_choices:
                        api_error(
                            409,
                            "finding-identity-conflict",
                            "Repeated create differs from the stored finding; use PATCH to update it.",
                        )
                    return _serialize_patient_finding(patient_finding)
                create_fields = (
                    {"instance_id": payload.instance_id}
                    if payload.instance_id is not None
                    else {}
                )
                patient_finding = patient_finding_model.objects.create(
                    patient_examination=patient_examination,
                    finding=finding,
                    **create_fields,
                )
                if payload.classifications:
                    _replace_patient_finding_classifications(
                        patient_finding,
                        payload.classifications,
                        module_name=module_name,
                        version=module_version,
                        orm_models=orm_models,
                        api_error=api_error,
                    )
                refresh_patient_examination_dtypes_record(patient_examination)
                return _serialize_patient_finding(patient_finding)
        except IntegrityError as exc:
            if "unique_active_finding_per_examination" in str(exc):
                api_error(
                    400,
                    "duplicate-finding",
                    f"Finding '{finding.name}' is already active for this patient examination.",
                )
            raise
        except ValidationError as exc:
            message = str(exc)
            normalized_message = message.lower()
            if "erforderliche findings fehlen" in normalized_message:
                code = "required-finding"
            elif (
                "unique_active_finding_per_examination" in normalized_message
                or "already exists" in normalized_message
                or "bereits" in normalized_message
            ):
                code = "duplicate-finding"
            else:
                code = "invalid-finding"
            api_error(400, code, message)

    @api.patch("/patient-findings/{patient_finding_id}/")
    def patch_patient_finding(
        request: BaseRequest,
        patient_finding_id: int,
        payload: PatientFindingUpdateRequest,
    ) -> dict[str, Any]:
        """Update a patient finding.

        Each field is optional. ``finding`` replaces the finding type,
        ``is_active`` deactivates or reactivates it (recording the actor and
        time), and ``classifications`` replaces all classifications. The
        examination's LXDM record is refreshed in the same transaction.

        Authentication: required, with access to the patient finding.

        Errors: ``401`` without credentials, ``404`` if the patient finding is
        missing or not accessible, ``400`` for values not allowed by the knowledge
        base, ``409`` if the examination has no pinned knowledge-base version.
        """
        actor = require_authenticated_actor(request)
        patient_finding = (
            patient_findings_queryset_for_request(request)
            .filter(id=patient_finding_id)
            .first()
        )
        if not patient_finding:
            api_error(
                404, "not-found", f"Patient finding '{patient_finding_id}' not found."
            )
        assert patient_finding is not None
        require_patient_finding_access(request, patient_finding, patient_finding_id)
        module_name, module_version = require_exam_kb_identity(
            patient_finding.patient_examination
        )

        with transaction.atomic():
            if payload.finding is not None:
                finding_model = orm_models()["Finding"]
                finding = finding_model.objects.filter(id=payload.finding).first()
                if not finding:
                    api_error(
                        404, "not-found", f"Finding '{payload.finding}' not found."
                    )
                assert finding is not None
                _validate_finding_for_examination(
                    finding=finding,
                    patient_examination=patient_finding.patient_examination,
                    module_name=module_name,
                    version=module_version,
                    api_error=api_error,
                )
                patient_finding.finding = finding

            if payload.is_active is not None:
                if payload.is_active:
                    patient_finding.is_active = True
                    patient_finding.deactivated_at = None
                    patient_finding.deactivated_by = None
                else:
                    patient_finding.is_active = False
                    patient_finding.deactivated_by = actor
                    patient_finding.deactivated_at = timezone.now()

            patient_finding.save()

            if payload.classifications is not None:
                _replace_patient_finding_classifications(
                    patient_finding,
                    payload.classifications,
                    module_name=module_name,
                    version=module_version,
                    orm_models=orm_models,
                    api_error=api_error,
                )
            refresh_patient_examination_dtypes_record(
                patient_finding.patient_examination
            )

        return _serialize_patient_finding(patient_finding)

    @api.delete("/patient-findings/{patient_finding_id}/")
    def delete_patient_finding(
        request: BaseRequest, patient_finding_id: int
    ) -> dict[str, Any]:
        """Deactivate a patient finding.

        The finding is not deleted: it is marked inactive with the actor and time.
        The examination's LXDM record is refreshed in the same transaction.

        Authentication: required, with access to the patient finding.

        Errors: ``401`` without credentials, ``404`` if the patient finding is
        missing or not accessible.
        """
        actor = require_authenticated_actor(request)

        patient_finding = (
            patient_findings_queryset_for_request(request)
            .filter(id=patient_finding_id)
            .first()
        )
        if not patient_finding:
            api_error(
                404, "not-found", f"Patient finding '{patient_finding_id}' not found."
            )
        assert patient_finding is not None
        require_patient_finding_access(request, patient_finding, patient_finding_id)

        with transaction.atomic():
            patient_finding.is_active = False
            patient_finding.deactivated_by = actor
            patient_finding.deactivated_at = timezone.now()
            patient_finding.save(
                update_fields=["is_active", "deactivated_at", "deactivated_by"]
            )
            refresh_patient_examination_dtypes_record(
                patient_finding.patient_examination
            )
        return {"success": True, "id": patient_finding_id}

    @api.post("/patient-findings/{patient_finding_id}/classifications/")
    def set_patient_finding_classifications(
        request: BaseRequest,
        patient_finding_id: int,
        payload: PatientFindingClassificationsRequest,
    ) -> dict[str, Any]:
        """Set the classifications of a patient finding.

        With ``replace`` (the default) existing classifications are removed first;
        otherwise the given ones are added. Every classification and choice must
        be allowed for the finding by the knowledge base. The examination's LXDM
        record is refreshed in the same transaction.

        Authentication: required, with access to the patient finding.

        Errors: ``401`` without credentials, ``404`` if the patient finding is
        missing or not accessible, ``400`` for unknown or disallowed
        classifications or choices, ``409`` if the examination has no pinned
        knowledge-base version.
        """
        require_authenticated_actor(request)
        patient_finding = (
            patient_findings_queryset_for_request(request)
            .filter(id=patient_finding_id)
            .first()
        )
        if not patient_finding:
            api_error(
                404, "not-found", f"Patient finding '{patient_finding_id}' not found."
            )
        assert patient_finding is not None
        require_patient_finding_access(request, patient_finding, patient_finding_id)
        module_name, module_version = require_exam_kb_identity(
            patient_finding.patient_examination
        )

        with transaction.atomic():
            finding_classification_model = orm_models()["FindingClassification"]
            finding_classification_choice_model = orm_models()[
                "FindingClassificationChoice"
            ]
            if payload.replace:
                patient_finding.classifications.all().delete()
            for entry in payload.classifications:
                classification = finding_classification_model.objects.filter(
                    id=entry.classification
                ).first()
                if not classification:
                    api_error(
                        400,
                        "invalid-choice",
                        f"Classification id '{entry.classification}' does not exist.",
                    )
                choice = finding_classification_choice_model.objects.filter(
                    id=entry.choice
                ).first()
                if not choice:
                    api_error(
                        400,
                        "invalid-choice",
                        f"Classification choice id '{entry.choice}' does not exist.",
                    )
                assert classification is not None
                assert choice is not None
                _validate_classification_payload(
                    finding=patient_finding.finding,
                    classification=classification,
                    choice=choice,
                    module_name=module_name,
                    version=module_version,
                    api_error=api_error,
                )
                _get_or_create_active_patient_finding_classification(
                    patient_finding,
                    classification=classification,
                    choice=choice,
                    orm_models=orm_models,
                )
            refresh_patient_examination_dtypes_record(
                patient_finding.patient_examination
            )

        return _serialize_patient_finding(patient_finding)
