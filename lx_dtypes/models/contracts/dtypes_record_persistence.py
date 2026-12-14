from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Annotated, cast
from uuid import UUID, uuid4

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from lx_dtypes.models.contracts.process_evidence import ProcessEvidence
from lx_dtypes.models.descriptor_value import DescriptorValue
from lx_dtypes.models.model import DtypesModel

from .json_types import JsonValue
from .knowledge_base import validate_optional_knowledge_base_identity


class _DtypesRecordLedgerPayload(DtypesModel):
    """JSON-visible fields shared by every persisted ledger node."""

    model_config = ConfigDict(
        str_strip_whitespace=True, validate_default=True, allow_inf_nan=False
    )

    created_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    uuid: str | UUID = Field(default_factory=lambda: str(uuid4()))
    tags: str | list[str] = Field(default_factory=list)
    external_ids: dict[str, str] = Field(default_factory=dict)


class DtypesRecordClassificationChoiceDescriptorPayload(_DtypesRecordLedgerPayload):
    descriptor_value: DescriptorValue
    classification_choice_descriptor: str
    patient_finding_classification_choice: str


class DtypesRecordClassificationChoicePayload(_DtypesRecordLedgerPayload):
    classification: str
    classification_choice: str
    patient_finding_classifications: str
    patient_finding_classification_choice_descriptors: list[
        DtypesRecordClassificationChoiceDescriptorPayload
    ] = Field(default_factory=list)


class DtypesRecordClassificationGroupPayload(_DtypesRecordLedgerPayload):
    patient_finding: str
    patient_finding_classification_choices: list[
        DtypesRecordClassificationChoicePayload
    ] = Field(default_factory=list)


class DtypesRecordInterventionPayload(_DtypesRecordLedgerPayload):
    patient_finding_interventions: str
    intervention: str


class DtypesRecordInterventionGroupPayload(_DtypesRecordLedgerPayload):
    patient_finding: str
    patient_finding_interventions: list[DtypesRecordInterventionPayload] = Field(
        default_factory=list
    )


class DtypesRecordFindingPayload(_DtypesRecordLedgerPayload):
    finding: str
    patient_examination: str
    patient_finding_classifications: list[DtypesRecordClassificationGroupPayload] = (
        Field(default_factory=list)
    )
    patient_finding_interventions: list[DtypesRecordInterventionGroupPayload] = Field(
        default_factory=list
    )


class DtypesRecordIndicationClassificationDescriptorPayload(_DtypesRecordLedgerPayload):
    descriptor_value: DescriptorValue
    classification_choice_descriptor: str
    patient_indication_classification: str


class DtypesRecordIndicationClassificationPayload(_DtypesRecordLedgerPayload):
    classification: str
    classification_choice: str
    patient_indication: str
    patient_indication_classification_descriptors: list[
        DtypesRecordIndicationClassificationDescriptorPayload
    ] = Field(default_factory=list)


class DtypesRecordIndicationPayload(_DtypesRecordLedgerPayload):
    indication: str
    patient_examination: str
    patient_indication_classifications: list[
        DtypesRecordIndicationClassificationPayload
    ] = Field(default_factory=list)


def _unique_interventions(names: list[str]) -> list[str]:
    if len(set(names)) != len(names):
        raise ValueError("Duplicate examination intervention")
    return names


InterventionNames = Annotated[
    list[
        Annotated[
            str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)
        ]
    ],
    AfterValidator(_unique_interventions),
]


class DtypesRecordPersistencePayload(_DtypesRecordLedgerPayload):
    """Complete, strict JSON contract persisted by an LXDM host application."""

    patient: str
    examiners: str | list[str] = Field(default_factory=list)
    date: AwareDatetime | None = None
    examination: str
    knowledge_base_module: str | None = None
    process_evidence: ProcessEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    knowledge_base_version: str | None = None
    patient_findings: list[DtypesRecordFindingPayload] = Field(default_factory=list)
    patient_interventions: InterventionNames = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    patient_indications: list[DtypesRecordIndicationPayload] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def validate_patient_examination(self) -> DtypesRecordPersistencePayload:
        validate_optional_knowledge_base_identity(
            self.knowledge_base_module,
            self.knowledge_base_version,
        )
        for finding in self.patient_findings:
            if finding.patient_examination != self.examination:
                raise ValueError(
                    "Patient findings must reference the same patient_examination as the "
                    "persistence payload."
                )
        for indication in self.patient_indications:
            if indication.patient_examination != self.examination:
                raise ValueError(
                    "Patient indications must reference the same patient_examination as the "
                    "persistence payload."
                )
        return self


def parse_dtypes_record_persistence_payload(
    payload: Mapping[str, JsonValue] | BaseModel,
) -> DtypesRecordPersistencePayload:
    """Validate persisted JSON or a typed ledger object at the host boundary."""

    if isinstance(payload, BaseModel):
        candidate = payload.model_dump(mode="python", exclude_none=True)
    else:
        candidate = dict(payload)
    return DtypesRecordPersistencePayload.model_validate(candidate)


def dump_dtypes_record_persistence_payload(
    payload: Mapping[str, JsonValue] | BaseModel,
) -> dict[str, JsonValue]:
    """Return the canonical JSON representation suitable for a JSONField."""

    validated = parse_dtypes_record_persistence_payload(payload)
    return cast(
        dict[str, JsonValue],
        validated.model_dump(mode="json", exclude_none=True),
    )


__all__ = [
    "DescriptorValue",
    "DtypesRecordClassificationChoiceDescriptorPayload",
    "DtypesRecordClassificationChoicePayload",
    "DtypesRecordClassificationGroupPayload",
    "DtypesRecordFindingPayload",
    "DtypesRecordIndicationClassificationDescriptorPayload",
    "DtypesRecordIndicationClassificationPayload",
    "DtypesRecordIndicationPayload",
    "DtypesRecordInterventionGroupPayload",
    "DtypesRecordInterventionPayload",
    "DtypesRecordPersistencePayload",
    "InterventionNames",
    "dump_dtypes_record_persistence_payload",
    "parse_dtypes_record_persistence_payload",
]
