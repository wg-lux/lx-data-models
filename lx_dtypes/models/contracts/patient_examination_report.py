from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Annotated, Literal, NotRequired, TypedDict, cast

from pydantic import ConfigDict, Field, field_validator, model_validator

from lx_dtypes.models.contracts.dtypes_record_persistence import InterventionNames
from lx_dtypes.models.model import DtypesModel

from .json_types import JsonNull, JsonValue
from .knowledge_base import KnowledgeBaseIdentity

type ReportJsonValue = JsonValue | JsonNull
type ReportJsonObject = dict[str, ReportJsonValue]
type ReportStatus = Literal["draft", "final"]
type SegmentFrameSelectionAction = Literal["set", "clear", "random", "step"]


class PatientReportIdentityData(TypedDict):
    first_name: str
    last_name: str
    dob: date


class PatientExaminationReportSubmissionData(TypedDict):
    patient_examination_id: int
    template_name: str
    knowledge_base_module: str
    knowledge_base_version: str
    template_version: str
    template_hash: str
    title: str
    status: ReportStatus
    rendered_text: str
    editor_payload: ReportJsonObject
    patient_data: ReportJsonObject
    indications: list[ReportJsonObject]
    patient_interventions: NotRequired[list[str]]
    findings: list[ReportJsonObject]
    history_limit: int
    report_id: NotRequired[int]
    expected_version: NotRequired[int]
    source_document_ids: NotRequired[list[int]]


class PreferredReportFrameData(TypedDict):
    video_id: int
    frame_number: int
    timestamp: float


class PatientExaminationReportMakeReportData(TypedDict):
    patient_examination_id: int
    knowledge_base_module: str
    knowledge_base_version: str
    patient: PatientReportIdentityData
    max_frames: int
    preferred_frame: NotRequired[PreferredReportFrameData]
    selected_frames: NotRequired[list[PreferredReportFrameData]]
    report_id: NotRequired[int]


class ReportPersistedArtifactsData(TypedDict):
    full_report_id: int | None
    pdf_id: int | None
    pdf_view_url: str | None
    pdf_download_url: str | None
    patient_timeline_url: str | None


class ReportSegmentFrameSelectionData(TypedDict, total=False):
    segment_id: int
    video_id: int
    frame_number: int
    frame_id: int | None
    relative_path: str | None
    finding_id: int | None
    patient_finding_id: int | None
    updated_at: str
    selection_source: str


type ReportSegmentSelectionMap = dict[str, ReportSegmentFrameSelectionData]


class SegmentFramePreviewData(TypedDict):
    frame_id: int
    frame_number: int
    timestamp: float | None
    relative_path: str
    file_exists: bool
    stream_url: str


class SegmentFrameControlsData(TypedDict):
    random_frame_number: int
    step_backward_5_frame_number: int
    step_forward_5_frame_number: int


class SegmentAttachedFindingData(TypedDict):
    patient_finding_id: int
    finding_id: int | None
    finding_name: str | None


class SegmentSelectionMetaData(TypedDict):
    updated_at: str | None
    selection_source: str | None


class SegmentFrameSelectorItemData(TypedDict):
    segment_id: int
    video_id: int
    label_id: int | None
    label_name: str | None
    start_frame_number: int
    end_frame_number: int
    segment_duration_seconds: float | None
    selected_frame_number: int | None
    selected_frame: SegmentFramePreviewData | None
    controls: SegmentFrameControlsData
    attached_finding: SegmentAttachedFindingData | None
    attached_findings: NotRequired[list[SegmentAttachedFindingData]]
    selection_meta: SegmentSelectionMetaData


class SegmentFrameSelectorResponseData(TypedDict):
    patient_examination_id: int
    report_id: int
    report_status: str
    report_template_name: str
    auto_created_report: bool
    storage_key: str
    count: int
    results: list[SegmentFrameSelectorItemData]


class ReportExportFrameDetailData(TypedDict):
    segment_id: int | None
    video_id: int
    frame_id: int
    frame_number: int
    timestamp: NotRequired[float]
    label_name: str | None
    finding_name: str | None
    stream_url: str
    caption: str


class PatientFindingClassificationHistoryData(TypedDict):
    id: int
    classification_id: int | None
    classification_choice_id: int | None
    classification_name: str | None
    classification_choice_name: str | None
    subcategories: ReportJsonObject
    numerical_descriptors: ReportJsonObject


class PatientFindingInterventionHistoryData(TypedDict):
    id: int
    intervention_id: int | None
    intervention_name: str | None
    state: str | None
    date: str | None
    time_start: str | None
    time_end: str | None


class PatientFindingHistoryData(TypedDict):
    patient_finding_id: int
    instance_id: NotRequired[str]
    finding_id: int | None
    finding_name: str | None
    classifications: list[PatientFindingClassificationHistoryData]
    interventions: list[PatientFindingInterventionHistoryData]


class PreviousPatientExaminationHistoryData(TypedDict):
    patient_examination_id: int
    examination_id: int | None
    examination_name: str | None
    date_start: str | None
    date_end: str | None
    findings: list[PatientFindingHistoryData]


class PatientExaminationHistoryContextData(TypedDict):
    patient_id: int
    patient_examination_id: int
    history_depth: int
    previous_examinations: list[PreviousPatientExaminationHistoryData]


class PatientFindingClassificationSyncData(TypedDict, total=False):
    classification_id: int | None
    classification: str | None
    classification_choice_id: int | None
    classification_choice: str | None
    subcategories: ReportJsonObject
    numerical_descriptors: ReportJsonObject


class PatientFindingInterventionSyncData(TypedDict, total=False):
    intervention_id: int | None
    intervention: str | None
    state: str | None
    date: str | None
    time_start: str | None
    time_end: str | None


class SegmentFrameSelectorQueryData(TypedDict, total=False):
    patient_examination_id: int
    report_id: int | None


class SegmentFrameSelectorPatchData(SegmentFrameSelectorQueryData, total=False):
    segment_id: int
    action: SegmentFrameSelectionAction
    frame_number: int | None
    step: int
    finding_id: int | None
    patient_finding_id: int | None
    template_name: str | None


class PatientReportIdentityPayload(DtypesModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    first_name: str = Field(min_length=1, max_length=150)
    last_name: str = Field(min_length=1, max_length=150)
    dob: date


class PatientExaminationReportSubmissionPayload(DtypesModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    report_id: int | None = Field(default=None, ge=1)
    patient_examination_id: int = Field(ge=1)
    template_name: str = Field(min_length=1)
    knowledge_base_module: str = Field(min_length=1)
    knowledge_base_version: str = Field(min_length=1)
    template_version: str = ""
    template_hash: str = ""
    title: str = ""
    status: ReportStatus = "draft"
    rendered_text: str = ""
    editor_payload: ReportJsonObject = Field(default_factory=dict)
    patient_data: ReportJsonObject = Field(default_factory=dict)
    patient_interventions: InterventionNames = Field(default_factory=list)
    indications: list[ReportJsonObject] = Field(default_factory=list)
    findings: list[ReportJsonObject] = Field(default_factory=list)
    source_document_ids: list[Annotated[int, Field(strict=True, gt=0)]] | None = None
    expected_version: int | None = Field(default=None, ge=1)
    history_limit: int = Field(default=5, ge=1, le=50)

    @model_validator(mode="after")
    def validate_knowledge_base_identity(
        self,
    ) -> PatientExaminationReportSubmissionPayload:
        KnowledgeBaseIdentity(
            knowledge_base_module=self.knowledge_base_module,
            knowledge_base_version=self.knowledge_base_version,
        )
        return self


class PreferredReportFramePayload(DtypesModel):
    model_config = ConfigDict(allow_inf_nan=False)

    video_id: int = Field(ge=1, strict=True)
    frame_number: int = Field(ge=0, strict=True)
    timestamp: float = Field(ge=0)


class ReportFrameCandidatesQuery(DtypesModel):
    patient_examination_id: int = Field(ge=1)
    label: str | None = Field(default=None, min_length=1, max_length=255)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=24, ge=1, le=100)


class ReportFrameCandidate(PreferredReportFramePayload):
    labels: list[str]


class ReportFrameCandidatesResponse(DtypesModel):
    frames: list[ReportFrameCandidate]
    labels: list[str]
    next_offset: int | None


class PatientExaminationReportMakeReportPayload(DtypesModel):
    model_config = ConfigDict(extra="ignore")

    patient_examination_id: int = Field(ge=1)
    report_id: int | None = Field(default=None, ge=1)
    knowledge_base_module: str = Field(min_length=1)
    knowledge_base_version: str = Field(min_length=1)
    patient: PatientReportIdentityPayload
    max_frames: int = Field(default=12, ge=1, le=24)
    preferred_frame: PreferredReportFramePayload | None = None
    selected_frames: list[PreferredReportFramePayload] | None = Field(
        default=None, max_length=24
    )

    @model_validator(mode="after")
    def validate_knowledge_base_identity(
        self,
    ) -> PatientExaminationReportMakeReportPayload:
        if self.selected_frames is not None:
            if self.preferred_frame is not None:
                raise ValueError("Use selected_frames or preferred_frame, not both")
            identities = [
                (frame.video_id, frame.frame_number) for frame in self.selected_frames
            ]
            if len(set(identities)) != len(identities):
                raise ValueError("Selected report frames must be unique")
            if len(self.selected_frames) > self.max_frames:
                raise ValueError("Selected report frames exceed max_frames")
        KnowledgeBaseIdentity(
            knowledge_base_module=self.knowledge_base_module,
            knowledge_base_version=self.knowledge_base_version,
        )
        return self


class ReportPersistedArtifactsPayload(DtypesModel):
    full_report_id: int | None = Field(default=None, ge=1)
    pdf_id: int | None = Field(default=None, ge=1)
    pdf_view_url: str | None = None
    pdf_download_url: str | None = None
    patient_timeline_url: str | None = None


class ReportSegmentFrameSelectionPayload(DtypesModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    segment_id: int | None = Field(default=None, ge=1)
    video_id: int | None = Field(default=None, ge=1)
    frame_number: int | None = Field(default=None, ge=0)
    frame_id: int | None = Field(default=None, ge=1)
    relative_path: str | None = None
    finding_id: int | None = Field(default=None, ge=1)
    patient_finding_id: int | None = Field(default=None, ge=1)
    updated_at: str | None = None
    selection_source: str | None = None

    @field_validator("relative_path", "updated_at", "selection_source", mode="before")
    @classmethod
    def blank_to_none(cls, value: str | float | bool | None) -> str | None:
        if isinstance(value, str):
            return value.strip() or None
        if value is None:
            return None
        return str(value).strip() or None


class SegmentFrameSelectorQueryPayload(DtypesModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    patient_examination_id: int = Field(ge=1)
    report_id: int | None = Field(default=None, ge=1)

    @field_validator("patient_examination_id", "report_id", mode="before")
    @classmethod
    def normalize_optional_id(cls, value: int | str | None) -> int | str | None:
        if value == "":
            return None
        return value


class SegmentFrameSelectorPatchPayload(SegmentFrameSelectorQueryPayload):
    segment_id: int = Field(ge=1)
    action: SegmentFrameSelectionAction = "set"
    frame_number: int | None = Field(default=None, ge=0)
    step: int = 5
    finding_id: int | None = Field(default=None, ge=1)
    patient_finding_id: int | None = Field(default=None, ge=1, strict=True)
    template_name: str | None = None

    @field_validator("action", mode="before")
    @classmethod
    def normalize_action(cls, value: str | int | None) -> str:
        return str(value or "set").strip().lower()

    @field_validator("frame_number", "finding_id", "template_name", mode="before")
    @classmethod
    def normalize_blank_optional(cls, value: int | str | None) -> int | str | None:
        if value == "":
            return None
        if isinstance(value, str) and not value.strip():
            return None
        if value is None:
            return None
        return value


def report_json_safe(
    value: object,
) -> ReportJsonValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return cast(ReportJsonValue, value)
    if isinstance(value, Mapping):
        mapping = cast(Mapping[str, object], value)
        return cast(
            ReportJsonValue,
            {str(key): report_json_safe(item) for key, item in mapping.items()},
        )
    if isinstance(value, (list, tuple)):
        return cast(ReportJsonValue, [report_json_safe(item) for item in value])
    if isinstance(value, (date, datetime)):
        return cast(ReportJsonValue, value.isoformat())
    return cast(ReportJsonValue, str(value))


def report_json_safe_dict(payload: Mapping[str, JsonValue]) -> ReportJsonObject:
    if not isinstance(payload, Mapping):
        return {}
    mapping = cast(Mapping[object, object], payload)
    return cast(
        ReportJsonObject,
        {str(key): report_json_safe(value) for key, value in mapping.items()},
    )


def dump_report_submission_payload(
    payload: PatientExaminationReportSubmissionPayload,
) -> PatientExaminationReportSubmissionData:
    data = payload.model_dump(mode="python", exclude_none=True)
    if "patient_interventions" not in payload.model_fields_set:
        data.pop("patient_interventions")
    return cast(PatientExaminationReportSubmissionData, data)


def dump_make_report_payload(
    payload: PatientExaminationReportMakeReportPayload,
) -> PatientExaminationReportMakeReportData:
    return cast(
        PatientExaminationReportMakeReportData,
        payload.model_dump(mode="python", exclude_none=True),
    )


def dump_persisted_artifacts_payload(
    payload: ReportPersistedArtifactsPayload,
) -> ReportPersistedArtifactsData:
    return cast(ReportPersistedArtifactsData, payload.model_dump(mode="json"))


def dump_segment_frame_selection_payload(
    payload: ReportSegmentFrameSelectionPayload,
) -> ReportSegmentFrameSelectionData:
    return cast(
        ReportSegmentFrameSelectionData,
        payload.model_dump(mode="json", exclude_none=True),
    )


def validate_segment_selection_map(payload: object) -> ReportSegmentSelectionMap:
    if not isinstance(payload, Mapping):
        raise ValueError(  # noqa: TRY004 - malformed contract value
            "segment selection map must be a JSON object"
        )
    result: ReportSegmentSelectionMap = {}
    selection_map = cast(Mapping[object, object], payload)
    for key, value in selection_map.items():
        if not isinstance(value, Mapping):
            raise ValueError(  # noqa: TRY004 - malformed contract value
                f"segment selection entry {key!s} must be a JSON object"
            )
        selection = cast(Mapping[str, JsonValue], value)
        result[str(key)] = dump_segment_frame_selection_payload(
            ReportSegmentFrameSelectionPayload.model_validate(dict(selection))
        )
    return result


def dump_selector_query_payload(
    payload: SegmentFrameSelectorQueryPayload,
) -> SegmentFrameSelectorQueryData:
    return cast(
        SegmentFrameSelectorQueryData,
        payload.model_dump(mode="python", exclude_none=True),
    )


def dump_selector_patch_payload(
    payload: SegmentFrameSelectorPatchPayload,
) -> SegmentFrameSelectorPatchData:
    return cast(
        SegmentFrameSelectorPatchData,
        payload.model_dump(mode="python", exclude_none=True),
    )


__all__ = [
    "PatientExaminationHistoryContextData",
    "PatientExaminationReportMakeReportData",
    "PatientExaminationReportMakeReportPayload",
    "PatientExaminationReportSubmissionData",
    "PatientExaminationReportSubmissionPayload",
    "PatientFindingClassificationHistoryData",
    "PatientFindingClassificationSyncData",
    "PatientFindingHistoryData",
    "PatientFindingInterventionHistoryData",
    "PatientFindingInterventionSyncData",
    "PatientReportIdentityData",
    "PatientReportIdentityPayload",
    "PreferredReportFrameData",
    "PreferredReportFramePayload",
    "PreviousPatientExaminationHistoryData",
    "ReportExportFrameDetailData",
    "ReportFrameCandidate",
    "ReportFrameCandidatesQuery",
    "ReportFrameCandidatesResponse",
    "ReportJsonObject",
    "ReportJsonValue",
    "ReportPersistedArtifactsData",
    "ReportPersistedArtifactsPayload",
    "ReportSegmentFrameSelectionData",
    "ReportSegmentFrameSelectionPayload",
    "ReportSegmentSelectionMap",
    "ReportStatus",
    "SegmentAttachedFindingData",
    "SegmentFrameControlsData",
    "SegmentFramePreviewData",
    "SegmentFrameSelectionAction",
    "SegmentFrameSelectorItemData",
    "SegmentFrameSelectorPatchData",
    "SegmentFrameSelectorPatchPayload",
    "SegmentFrameSelectorQueryData",
    "SegmentFrameSelectorQueryPayload",
    "SegmentFrameSelectorResponseData",
    "SegmentSelectionMetaData",
    "dump_make_report_payload",
    "dump_persisted_artifacts_payload",
    "dump_report_submission_payload",
    "dump_segment_frame_selection_payload",
    "dump_selector_patch_payload",
    "dump_selector_query_payload",
    "report_json_safe",
    "report_json_safe_dict",
    "validate_segment_selection_map",
]
