"""Path-free wire contracts for maintainer media recovery and revalidation."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, ConfigDict, Field, field_validator, model_validator

from lx_dtypes.models.model import FrozenContractModel

type _RecordId = Annotated[int, Field(gt=0, le=2**63 - 1)]
type _Identifier = Annotated[UUID, Field(strict=False)]
type _PlanDigest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type _StateVersion = Annotated[int, Field(ge=0)]
type _Tag = Annotated[str, Field(min_length=1, max_length=100)]
type _PathOctet = Annotated[int, Field(gt=0, le=255)]
type _PathOctets = Annotated[list[_PathOctet], Field(min_length=1, max_length=4096)]

type MediaRecoveryArtifactStatus = Literal["absent", "authenticated", "unsafe"]
type MediaRecoveryInventoryRole = Literal[
    "source", "sidecar", "working", "retained", "quarantine"
]
type MediaRecoveryInventoryObservation = Literal[
    "unknown", "absent", "regular", "symlink", "non_regular"
]
type MediaRecoveryInventoryEvidence = Literal[
    "unverified", "unreferenced_distinct", "authenticated_unreferenced_distinct"
]
type MediaRecoveryIntegrityIssue = Literal[
    "hash_mismatch", "storage_mode_drift", "streamable_probe", "ffmpeg_metadata"
]

type MediaRecoveryRunStatus = Literal[
    "planning_queued",
    "planning",
    "awaiting_decision",
    "apply_queued",
    "applying",
    "completed",
    "completed_with_blocks",
    "failed",
    "cancelled",
]
type MediaRecoveryCheck = Literal[
    "inventory", "identity", "processed_output", "integrity", "deletion"
]
type MediaRecoveryItemStatus = Literal[
    "planned",
    "decided",
    "applying",
    "applied",
    "deferred",
    "blocked",
    "drifted",
    "failed",
]
type MediaRecoveryFinding = Literal[
    "inventory_entry_removed_absent",
    "inventory_orphan_transient",
    "inventory_unreferenced_generation",
    "inventory_unsafe_unknown",
    "erased_identity_revalidation_available",
    "erased_identity_unverified",
    "legacy_exemption_without_validation",
    "erased_identity_no_raw",
    "processed_output_missing",
    "processed_output_missing_no_raw",
    "integrity_hash_mismatch",
    "integrity_storage_mode_drift",
    "integrity_streamable_probe",
    "integrity_ffmpeg_metadata",
    "deletion_blocked",
]
type MediaRecoveryAction = Literal[
    "none_required",
    "blocked",
    "quarantine",
    "route_to_generation_cleanup",
    "keep_and_retain",
    "offer_identity_preserving_revalidation",
    "delete_record",
    "queue_reprocessing_from_raw",
    "mark_lost",
    "repair_integrity",
]
type MediaRecoveryConsequence = Literal[
    "file_moved_to_quarantine",
    "manual_purge_required",
    "generation_cleanup_requested",
    "file_retained",
    "identity_retained",
    "record_and_files_deleted",
    "not_reversible",
    "hub_copy_not_retracted",
    "shared_pseudonym_retained",
    "raw_source_reprocessed",
    "superseded_data_removed",
    "hub_reimport_notice",
    "record_marked_lost",
    "integrity_repair_applied",
]
type MediaRecoveryDeletionBlocker = Literal[
    "status_not_successful",
    "successful_replacement_missing",
    "source_still_referenced",
    "retention_policy_blocks",
    "source_not_persisted",
    "cleanup_status_blocks",
    "not_due",
    "retry_allowed",
    "active_processing_lease",
    "fencing_token_changed",
    "unsupported_media_type",
    "processing_history_missing",
    "target_integrity_failed",
    "video_hls_not_ready",
    "video_hls_generation_mismatch",
    "active_media_operation_lease",
    "source_name_missing",
    "source_missing_unexpected",
    "source_path_unsafe",
    "source_symlink",
    "source_not_regular",
    "source_file_type_unexpected",
    "source_identity_changed",
    "cleanup_receipt_invalid",
    "delete_failed",
]
type MediaRecoveryErrorCode = Literal[
    "invalid_request",
    "not_found",
    "state_conflict",
    "digest_mismatch",
    "access_revoked",
    "dispatch_failed",
    "option_not_offered",
    "decision_required",
]
type MediaRecoveryPurgeBlocker = Literal[
    "file_changed", "not_found", "storage_unavailable"
]


class VideoIdentityState(StrEnum):
    EDITABLE = "editable"
    ERASED_COMMITTED = "erased_committed"
    ERASED_UNAVAILABLE = "erased_unavailable"


class _PrivateFacts(FrozenContractModel):
    model_config = ConfigDict(hide_input_in_errors=True)


class MediaRecoveryArtifactFacts(_PrivateFacts):
    status: MediaRecoveryArtifactStatus
    sha256: _PlanDigest | None = None

    @model_validator(mode="after")
    def require_authenticated_digest(self) -> Self:
        if (self.status == "authenticated") != (self.sha256 is not None):
            raise ValueError("A digest is present only for authenticated content")
        return self


class MediaRecoveryInventoryRoots(_PrivateFacts):
    runtime_root: _PathOctets
    allowed_roots: list[_PathOctets] = Field(max_length=64)
    canonical_roots: list[_PathOctets] = Field(max_length=64)


class MediaRecoveryInventoryFacts(_PrivateFacts):
    inventory_id: _RecordId
    path: _PathOctets
    role: MediaRecoveryInventoryRole
    registered: bool
    removed: bool
    observation: MediaRecoveryInventoryObservation
    root_verified: bool
    primary_source: bool
    evidence: MediaRecoveryInventoryEvidence
    sha256: _PlanDigest | None = None

    @model_validator(mode="after")
    def require_proven_content_digest(self) -> Self:
        if self.evidence != "unverified" and self.sha256 is None:
            raise ValueError("Inventory identity evidence requires a content digest")
        return self


class MediaRecoveryFactsPayload(_PrivateFacts):
    """Private native planner input. Never use as an API response or audit payload."""

    video_id: _RecordId
    raw: MediaRecoveryArtifactFacts
    processed: MediaRecoveryArtifactFacts
    raw_expected_sha256: _PlanDigest | None = None
    processed_expected_sha256: _PlanDigest | None = None
    processed_expected: bool
    reimport_permitted: bool
    identifiers_erased: bool
    identity_verified: bool
    identity_committed: bool
    legacy_exemption: bool
    validated: bool
    previously_validated: bool
    hub_transfer_completed: bool
    shared_pseudonym: bool
    transfer_active: bool
    processing_active: bool
    media_lease_active: bool
    inventory_roots: MediaRecoveryInventoryRoots
    inventory: list[MediaRecoveryInventoryFacts] = Field(max_length=4096)
    integrity_issues: list[MediaRecoveryIntegrityIssue]
    supported_actions: tuple[MediaRecoveryAction, ...] = Field(strict=False)
    deletion_blocker: MediaRecoveryDeletionBlocker | None = None
    checks: tuple[MediaRecoveryCheck, ...] = Field(default=(), strict=False)


class MediaRecoveryStartRequest(FrozenContractModel):
    """Require an explicit video list or all centers in the caller's scope."""

    video_ids: tuple[_RecordId, ...] = Field(default=(), strict=False)
    all_centers_in_scope: bool = False
    checks: tuple[MediaRecoveryCheck, ...] | None = Field(
        default=None, min_length=1, strict=False
    )

    @model_validator(mode="after")
    def require_one_scope(self) -> Self:
        if bool(self.video_ids) == self.all_centers_in_scope:
            raise ValueError("Select video identifiers or all centers in scope")
        if len(set(self.video_ids)) != len(self.video_ids):
            raise ValueError("Video identifiers must be unique")
        if self.checks is not None and len(set(self.checks)) != len(self.checks):
            raise ValueError("Checks must be unique")
        return self


class MediaRecoveryEvidence(FrozenContractModel):
    inventory_id: _RecordId | None = None
    blocker: MediaRecoveryDeletionBlocker | None = None


class MediaRecoveryOption(FrozenContractModel):
    action: MediaRecoveryAction
    consequences: tuple[MediaRecoveryConsequence, ...] = Field(default=(), strict=False)


class MediaRecoveryPlannedFinding(FrozenContractModel):
    finding: MediaRecoveryFinding
    evidence: MediaRecoveryEvidence = Field(default_factory=MediaRecoveryEvidence)
    options: tuple[MediaRecoveryOption, ...] = Field(strict=False)


class MediaRecoveryPlan(FrozenContractModel):
    plan_digest: _PlanDigest
    findings: tuple[MediaRecoveryPlannedFinding, ...] = Field(strict=False)


class MediaRecoveryItem(MediaRecoveryPlannedFinding):
    id: _Identifier
    video_id: _RecordId
    status: MediaRecoveryItemStatus
    decision: MediaRecoveryAction | None = None


class MediaRecoveryRunCounts(FrozenContractModel):
    total: int = Field(ge=0)
    applied: int = Field(ge=0)
    deferred: int = Field(ge=0)
    blocked: int = Field(ge=0)
    drifted: int = Field(ge=0)
    failed: int = Field(ge=0)


class MediaRecoveryRunSummary(FrozenContractModel):
    id: _Identifier
    status: MediaRecoveryRunStatus
    state_version: _StateVersion
    created_at: AwareDatetime
    updated_at: AwareDatetime
    plan_digest: _PlanDigest | None = None
    actor_id: _RecordId | None = None
    counts: MediaRecoveryRunCounts | None = None


class MediaRecoveryRunDetail(MediaRecoveryRunSummary):
    items: tuple[MediaRecoveryItem, ...] = Field(default=(), strict=False)


class MediaRecoveryRunListResponse(FrozenContractModel):
    runs: tuple[MediaRecoveryRunSummary, ...] = Field(strict=False)


class MediaRecoveryDecision(FrozenContractModel):
    item_id: _Identifier
    action: MediaRecoveryAction


class MediaRecoveryDecisionsRequest(FrozenContractModel):
    state_version: _StateVersion
    decisions: tuple[MediaRecoveryDecision, ...] = Field(min_length=1, strict=False)

    @model_validator(mode="after")
    def require_unique_items(self) -> Self:
        if len({decision.item_id for decision in self.decisions}) != len(
            self.decisions
        ):
            raise ValueError("Each item may receive only one decision")
        return self


class MediaRecoveryApplyRequest(FrozenContractModel):
    state_version: _StateVersion
    plan_digest: _PlanDigest


class MediaRecoveryErrorResponse(FrozenContractModel):
    code: MediaRecoveryErrorCode


class RecoveryDisplayLabelPayload(FrozenContractModel):
    """Local authorized display label fetched separately from recovery evidence."""

    model_config = ConfigDict(hide_input_in_errors=True)

    original_filename: str | None = None

    @field_validator("original_filename")
    @classmethod
    def require_basename(cls, value: str | None) -> str | None:
        if value is not None and (
            not value or value in {".", ".."} or any(char in value for char in "/\\\0")
        ):
            raise ValueError("The display label must be a filename")
        return value


class MediaRecoveryQuarantineItem(FrozenContractModel):
    id: _Identifier
    video_id: _RecordId | None = None
    finding: Literal["inventory_orphan_transient"]
    size_bytes: int = Field(ge=0)
    quarantined_at: AwareDatetime
    actor_id: _RecordId | None = None


class MediaRecoveryQuarantineListResponse(FrozenContractModel):
    items: tuple[MediaRecoveryQuarantineItem, ...] = Field(strict=False)
    total_count: int | None = Field(default=None, ge=0)


class MediaRecoveryQuarantinePurgeRequest(FrozenContractModel):
    entry_ids: tuple[_Identifier, ...] = Field(
        min_length=1, max_length=50, strict=False
    )

    @model_validator(mode="after")
    def require_unique_items(self) -> Self:
        if len(set(self.entry_ids)) != len(self.entry_ids):
            raise ValueError("Quarantine identifiers must be unique")
        return self


class MediaRecoveryQuarantinePurgeBlock(FrozenContractModel):
    item_id: _Identifier
    code: MediaRecoveryPurgeBlocker


class MediaRecoveryQuarantinePurgeResponse(FrozenContractModel):
    purged_ids: tuple[_Identifier, ...] = Field(strict=False)
    blocked: tuple[MediaRecoveryQuarantinePurgeBlock, ...] = Field(strict=False)


class VideoRevalidationRequest(FrozenContractModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    no_more_names_confirmed: Literal[True]
    validation_comment: str | None = Field(default=None, max_length=4000)
    tags: tuple[_Tag, ...] = Field(default=(), max_length=32, strict=False)
    examination_date: date | None = None

    @field_validator("no_more_names_confirmed", mode="before")
    @classmethod
    def require_literal_confirmation(cls, value: object) -> object:
        if value is not True:
            raise ValueError("The reviewer must confirm that no names remain")
        return value

    @field_validator("examination_date", mode="before")
    @classmethod
    def parse_examination_date(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError("Use an ISO calendar date (YYYY-MM-DD)")
        return parsed


class VideoRevalidationResponse(FrozenContractModel):
    status: Literal["validated"] = "validated"
    video_id: _RecordId


class VideoRevalidationConflict(FrozenContractModel):
    error_code: Literal["erased_identity_requires_revalidation"] = (
        "erased_identity_requires_revalidation"
    )
