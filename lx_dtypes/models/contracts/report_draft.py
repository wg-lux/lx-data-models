from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, cast

from pydantic import (
    AliasChoices,
    ConfigDict,
    Field,
    TypeAdapter,
    field_validator,
    model_validator,
)

from lx_dtypes.language import DEFAULT_LANGUAGE, LanguageCode
from lx_dtypes.models.model import StrictContractModel

from .dtypes_record_persistence import InterventionNames
from .json_types import JsonObject

_INTERVENTIONS = TypeAdapter(InterventionNames)

REPORT_DRAFT_SCHEMA_VERSION: Literal["1.0"] = "1.0"


class ReportDraftTemplateIdentity(StrictContractModel):
    """Stable template identity stored with an editor draft."""

    model_config = ConfigDict(allow_inf_nan=False, str_strip_whitespace=True)

    module_name: str = Field(
        default="",
        validation_alias=AliasChoices("module_name", "moduleName"),
    )
    knowledge_base_version: str = Field(
        default="",
        validation_alias=AliasChoices(
            "knowledge_base_version",
            "knowledgeBaseVersion",
        ),
    )
    template_version: str = Field(
        default="",
        validation_alias=AliasChoices("template_version", "templateVersion"),
    )
    template_hash: str = Field(
        default="",
        validation_alias=AliasChoices("template_hash", "templateHash"),
    )
    lifecycle_status: str = Field(
        default="",
        validation_alias=AliasChoices("lifecycle_status", "lifecycleStatus"),
    )


class ReportDraftIndication(StrictContractModel):
    """One selected examination indication and optional choice."""

    model_config = ConfigDict(allow_inf_nan=False)

    examination_indication_id: int | None = Field(default=None, gt=0)
    indication_choice_id: int | None = Field(default=None, gt=0)


class ReportDraftSectionState(StrictContractModel):
    """Editable presentation state for one report-template section."""

    model_config = ConfigDict(allow_inf_nan=False)

    note: str = ""
    include_patient_data: bool = False
    include_examination_data: bool = False


class PatientExaminationReportDraft(StrictContractModel):
    """Versioned report-editor state persisted on a patient examination."""

    model_config = ConfigDict(allow_inf_nan=False, str_strip_whitespace=True)

    schema_version: Literal["1.0"] = REPORT_DRAFT_SCHEMA_VERSION
    revision: int = Field(default=0, ge=0)
    module_name: str = ""
    template_name: str = ""
    template_identity: ReportDraftTemplateIdentity | None = None
    indications: list[ReportDraftIndication] = Field(default_factory=list)
    template_section_drafts: dict[str, ReportDraftSectionState] = Field(
        default_factory=dict
    )
    selected_report_language: LanguageCode = DEFAULT_LANGUAGE
    active_report_id: int | None = Field(default=None, gt=0)
    report_text_mode: Literal["generated", "manual"] = "generated"
    rendered_text: str = ""
    report_ai_model: str | None = Field(default=None, min_length=1, max_length=200)
    payload: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_ai_model(self) -> PatientExaminationReportDraft:
        # "generated" denotes template rendering. AI output is editable report text.
        if self.report_ai_model is not None and (
            self.report_text_mode != "manual" or not self.rendered_text
        ):
            raise ValueError("AI attribution requires nonempty editable report text")
        return self

    @field_validator("payload")
    @classmethod
    def validate_interventions(cls, payload: JsonObject) -> JsonObject:
        if "patient_interventions" not in payload:
            return payload
        names = _INTERVENTIONS.validate_python(
            payload["patient_interventions"], strict=True
        )
        return {**payload, "patient_interventions": [*names]}


def dump_patient_examination_report_draft(
    value: Mapping[str, object] | PatientExaminationReportDraft | None,
) -> JsonObject:
    """Validate and serialize a draft to its canonical persisted JSON shape."""

    if value is None or value == {}:
        return {}
    draft = (
        value
        if isinstance(value, PatientExaminationReportDraft)
        else PatientExaminationReportDraft.model_validate(dict(value))
    )
    return cast(JsonObject, draft.model_dump(mode="json", exclude_none=True))


__all__ = [
    "REPORT_DRAFT_SCHEMA_VERSION",
    "PatientExaminationReportDraft",
    "ReportDraftIndication",
    "ReportDraftSectionState",
    "ReportDraftTemplateIdentity",
    "dump_patient_examination_report_draft",
]
