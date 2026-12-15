"""Read-only media suggestions and explicit label-to-finding mappings."""

from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from lx_dtypes.models.model import DtypesModel, StrictContractModel

from .dtypes_record_persistence import DtypesRecordFindingPayload
from .knowledge_base import KnowledgeBaseIdentity


class LabelFindingMapping(StrictContractModel):
    label: str = Field(min_length=1)
    modalities: list[Literal["segment", "frame"]]
    finding_name: str = Field(min_length=1)
    intervention_name: str | None = Field(default=None, min_length=1)
    classification: str | None = Field(default=None, min_length=1)
    choices: list[str] = Field(default_factory=list[str])

    def matches(self, finding: DtypesRecordFindingPayload) -> bool:
        """A documented choice takes precedence over an intervention fallback."""
        if finding.finding != self.finding_name:
            return False
        if self.classification:
            selected = {
                item.classification_choice
                for group in finding.patient_finding_classifications
                for item in group.patient_finding_classification_choices
                if item.classification == self.classification
            }
            if selected:
                return len(selected) == 1 and selected.issubset(self.choices)
        if self.intervention_name:
            return any(
                item.intervention == self.intervention_name
                for group in finding.patient_finding_interventions
                for item in group.patient_finding_interventions
            )
        return self.classification is None


class AnnotationFindingMappings(KnowledgeBaseIdentity):
    schema_version: Literal[
        "coloreg_annotation_mapping_v1", "coloreg_annotation_mapping_v2"
    ]
    labelset_names: list[str]
    mappings: list[LabelFindingMapping]
    labelset_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_rules(self) -> Self:
        versioned = self.schema_version == "coloreg_annotation_mapping_v2"
        if versioned != (self.labelset_version is not None):
            raise ValueError("Only v2 mappings require a labelset version")
        if versioned and (not self.labelset_names or not self.mappings):
            raise ValueError("A v2 mapping requires label sets and rules")
        for rule in self.mappings:
            if bool(rule.classification) != bool(rule.choices) or (
                rule.classification and not versioned
            ):
                raise ValueError("Classification and choices require a paired v2 rule")
            if not rule.modalities or len(set(rule.modalities)) != len(rule.modalities):
                raise ValueError("Expected distinct annotation modalities")
        return self

    def segment_labels(self, finding: DtypesRecordFindingPayload) -> list[str]:
        """Review hints for one finding, never temporal or training annotations."""
        return sorted(
            {
                rule.label
                for rule in self.mappings
                if "segment" in rule.modalities and rule.matches(finding)
            }
        )


class FindingSuggestion(DtypesModel):
    id: int = Field(gt=0)
    name: str
    title: str
    source: Literal["report", "prediction"]
    presence: Literal["present", "absent", "uncertain"]
    evidence: list[str]
    instance: UUID
    approved: bool = False


class FindingSuggestions(DtypesModel):
    examination: int | None
    candidates: list[FindingSuggestion] = Field(default_factory=list[FindingSuggestion])
    reason: str = ""
