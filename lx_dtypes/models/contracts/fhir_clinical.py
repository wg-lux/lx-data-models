from __future__ import annotations

import builtins
from datetime import datetime
from typing import Annotated, Literal, Self, TypeVar

from pydantic import (
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    model_validator,
)

from lx_dtypes import _rust_core
from lx_dtypes.models.model import DtypesModel

FhirId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9.-]+$")]


class FhirModel(DtypesModel):
    """Small, lossless FHIR R4 contract base for fixture-driven validation."""

    model_config = ConfigDict(
        extra="allow", allow_inf_nan=False, hide_input_in_errors=True
    )

    @model_validator(mode="after")
    def reject_unknown_modifiers(self) -> Self:
        extra = self.model_extra or {}
        if "modifierExtension" in extra or "implicitRules" in extra:
            raise ValueError(
                "FHIR modifiers and implicitRules require explicit profile support"
            )
        return self


class FhirCoding(FhirModel):
    system: str = Field(min_length=1)
    code: str = Field(min_length=1)
    display: str | None = None


class FhirCodeableConcept(FhirModel):
    coding: list[FhirCoding] = Field(min_length=1)
    text: str | None = None


class FhirReference(FhirModel):
    reference: str = Field(min_length=1)
    display: str | None = None


class FhirQuantity(FhirModel):
    value: Annotated[int, Field(strict=True)] | Annotated[float, Field(strict=True)]
    unit: str | None = None
    system: str | None = None
    code: str | None = None


class FhirObservationComponent(FhirModel):
    code: FhirCodeableConcept
    valueQuantity: FhirQuantity | None = None
    valueString: str | None = None
    valueBoolean: StrictBool | None = None
    valueInteger: Annotated[StrictInt, Field(ge=-(2**31), le=2**31 - 1)] | None = None
    valueDecimal: Annotated[float, Field(strict=True)] | None = None
    valueCodeableConcept: FhirCodeableConcept | None = None

    @model_validator(mode="after")
    def validate_single_value(self) -> Self:
        _validate_observation_values(self, component=True, has_components=False)
        return self


class FhirPatient(FhirModel):
    resourceType: Literal["Patient"]
    id: FhirId


class FhirObservation(FhirModel):
    resourceType: Literal["Observation"]
    id: FhirId
    status: Literal[
        "registered",
        "preliminary",
        "final",
        "amended",
        "corrected",
        "cancelled",
        "entered-in-error",
        "unknown",
    ]
    code: FhirCodeableConcept
    subject: FhirReference
    effectiveDateTime: datetime | None = None
    valueQuantity: FhirQuantity | None = None
    valueString: str | None = None
    valueBoolean: StrictBool | None = None
    valueInteger: Annotated[StrictInt, Field(ge=-(2**31), le=2**31 - 1)] | None = None
    valueDecimal: Annotated[float, Field(strict=True)] | None = None
    valueCodeableConcept: FhirCodeableConcept | None = None
    component: list[FhirObservationComponent] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_result_value(self) -> Self:
        _validate_observation_values(
            self, component=False, has_components=bool(self.component)
        )
        return self


def _validate_observation_values(
    model: FhirObservation | FhirObservationComponent,
    *,
    component: bool,
    has_components: bool,
) -> None:
    extra = model.model_extra or {}
    _rust_core.fhir_validate_observation_values(
        component,
        has_components,
        list(extra),
        extra.get("dataAbsentReason") is not None,
        [
            model.valueQuantity is not None,
            model.valueString is not None,
            model.valueBoolean is not None,
            model.valueInteger is not None,
            model.valueDecimal is not None,
            model.valueCodeableConcept is not None,
        ],
    )


class FhirCondition(FhirModel):
    resourceType: Literal["Condition"]
    id: FhirId
    clinicalStatus: FhirCodeableConcept
    code: FhirCodeableConcept
    subject: FhirReference
    recordedDate: datetime | None = None


class FhirDiagnosticReport(FhirModel):
    resourceType: Literal["DiagnosticReport"]
    id: FhirId
    status: Literal[
        "registered",
        "partial",
        "preliminary",
        "final",
        "amended",
        "corrected",
        "appended",
        "cancelled",
        "entered-in-error",
        "unknown",
    ]
    category: list[FhirCodeableConcept] = Field(default_factory=list)
    code: FhirCodeableConcept
    subject: FhirReference
    effectiveDateTime: datetime | None = None
    result: list[FhirReference] = Field(min_length=1)


ClinicalFhirResource = Annotated[
    FhirPatient | FhirObservation | FhirCondition | FhirDiagnosticReport,
    Field(discriminator="resourceType"),
]
ClinicalResourceT = TypeVar(
    "ClinicalResourceT",
    FhirPatient,
    FhirObservation,
    FhirCondition,
    FhirDiagnosticReport,
)


class FhirBundleRequest(FhirModel):
    method: Literal["GET", "HEAD", "POST", "PUT", "DELETE", "PATCH"]
    url: str = Field(min_length=1)


class FhirClinicalBundleEntry(FhirModel):
    fullUrl: str | None = None
    resource: ClinicalFhirResource
    request: FhirBundleRequest | None = None


class ResolvedDiagnosticReport(DtypesModel):
    patient: FhirPatient
    report: FhirDiagnosticReport
    observations: list[FhirObservation]


class FhirClinicalBundle(FhirModel):
    resourceType: Literal["Bundle"]
    type: Literal["collection", "transaction", "batch", "searchset"]
    entry: list[FhirClinicalBundleEntry] = Field(min_length=1)

    def resource_index(self) -> dict[str, ClinicalFhirResource]:
        aliases: list[list[str]] = []
        for entry in self.entry:
            resource = entry.resource
            keys = [f"{resource.resourceType}/{resource.id}"]
            if entry.fullUrl:
                keys.append(entry.fullUrl)
            aliases.append(list(set(keys)))
        return {
            key: self.entry[position].resource
            for key, position in _rust_core.fhir_reference_index(aliases)
        }

    def resolve_reference(
        self,
        reference: FhirReference,
        expected_type: builtins.type[ClinicalResourceT],
    ) -> ClinicalResourceT:
        return self._resolve_reference(self.resource_index(), reference, expected_type)

    @staticmethod
    def _resolve_reference(
        index: dict[str, ClinicalFhirResource],
        reference: FhirReference,
        expected_type: builtins.type[ClinicalResourceT],
    ) -> ClinicalResourceT:
        resource = index.get(reference.reference)
        if resource is None:
            raise ValueError("Unresolved FHIR reference")
        if not isinstance(resource, expected_type):
            raise ValueError(  # noqa: TRY004 - invalid clinical reference target
                f"FHIR reference target has wrong type; expected {expected_type.__name__}"
            )
        return resource

    def validate_clinical_links(self) -> None:
        self._validate_clinical_links(self.resource_index())

    def _validate_clinical_links(self, index: dict[str, ClinicalFhirResource]) -> None:
        resources = {id(entry.resource): entry.resource for entry in self.entry}
        resources.update((id(resource), resource) for resource in index.values())
        _rust_core.fhir_validate_clinical_links(
            [id(entry.resource) for entry in self.entry],
            {reference: id(resource) for reference, resource in index.items()},
            {
                identity: _clinical_link_fields(resource)
                for identity, resource in resources.items()
            },
        )

    def resolved_reports(self) -> list[ResolvedDiagnosticReport]:
        index = self.resource_index()
        self._validate_clinical_links(index)
        resolved: list[ResolvedDiagnosticReport] = []
        for entry in self.entry:
            report = entry.resource
            if not isinstance(report, FhirDiagnosticReport):
                continue
            patient = self._resolve_reference(index, report.subject, FhirPatient)
            observations = [
                self._resolve_reference(index, reference, FhirObservation)
                for reference in report.result
            ]
            resolved.append(
                ResolvedDiagnosticReport(
                    patient=patient,
                    report=report,
                    observations=observations,
                )
            )
        return resolved


def _clinical_link_fields(
    resource: ClinicalFhirResource,
) -> tuple[str, str | None, list[str]]:
    if isinstance(resource, FhirObservation):
        return "Observation", resource.subject.reference, []
    if isinstance(resource, FhirCondition):
        return "Condition", resource.subject.reference, []
    if isinstance(resource, FhirDiagnosticReport):
        return (
            "DiagnosticReport",
            resource.subject.reference,
            [result.reference for result in resource.result],
        )
    return ("Patient" if isinstance(resource, FhirPatient) else "Other"), None, []


__all__ = [
    "ClinicalFhirResource",
    "FhirClinicalBundle",
    "FhirClinicalBundleEntry",
    "FhirCodeableConcept",
    "FhirCoding",
    "FhirCondition",
    "FhirDiagnosticReport",
    "FhirObservation",
    "FhirObservationComponent",
    "FhirPatient",
    "FhirQuantity",
    "FhirReference",
    "ResolvedDiagnosticReport",
]
