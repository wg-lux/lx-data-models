"""Shared media workflow wire vocabulary and request validation.

The clinical workflow reducer in endoreg-db's Rust core owns transitions.
Endoreg-db checks the shared state and event tokens against the native vocabulary.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final, Self

from pydantic import Field, model_validator

from lx_dtypes.models.model import FrozenContractModel


class PrivacyStage(StrEnum):
    IMPORT_PENDING = "import_pending"
    IMPORTING = "importing"
    QUARANTINED = "quarantined"
    AWAITING_VALIDATION = "awaiting_validation"
    VALIDATED = "validated"
    RAW_PURGED = "raw_purged"
    FAILED = "failed"
    LOST = "lost"
    WITHDRAWN = "withdrawn"


class AnnotationStage(StrEnum):
    NOT_AVAILABLE = "not_available"
    IN_PROGRESS = "in_progress"
    VALIDATED = "validated"


class ReleaseStage(StrEnum):
    NOT_RELEASED = "not_released"
    EXPORT_READY = "export_ready"
    EXPORTED = "exported"
    DATASET_INGESTED = "dataset_ingested"


class WorkflowEvent(StrEnum):
    IMPORT_STARTED = "import_started"
    QUARANTINED = "quarantined"
    QUARANTINE_RELEASED = "quarantine_released"
    ARTIFACT_PUBLISHED = "artifact_published"
    CORRECTION_REQUESTED = "correction_requested"
    ANONYMIZATION_VALIDATED = "anonymization_validated"
    IDENTITY_PRESERVING_REVALIDATION = "identity_preserving_revalidation"
    RAW_PURGED = "raw_purged"
    PROCESSING_FAILED = "processing_failed"
    INTEGRITY_LOST = "integrity_lost"
    RETRY_REQUESTED = "retry_requested"
    RECONCILE_RETRY = "reconcile_retry"
    RECONCILE_FAIL = "reconcile_fail"
    CONSENT_WITHDRAWN = "consent_withdrawn"
    ANNOTATION_COMPLETED = "annotation_completed"
    ANNOTATION_REOPENED = "annotation_reopened"
    EXPORT_APPROVED = "export_approved"
    EXPORT_REVOKED = "export_revoked"
    EXPORTED = "exported"
    DATASET_INGESTED = "dataset_ingested"


class MediaKind(StrEnum):
    VIDEO = "video"
    REPORT = "report"


class ExportApproval(StrEnum):
    NONE = "none"
    CURRENT = "current"
    # Approval exists but is bound to another processed-artifact generation.
    STALE = "stale"


class TransitionRejection(StrEnum):
    EVENT_NOT_PERMITTED_IN_STATE = "event_not_permitted_in_state"
    RECORD_INACTIVE = "record_inactive"
    VALIDATION_IS_FINAL = "validation_is_final"
    IDENTITY_NOT_VERIFIED = "identity_not_verified"
    PRIVACY_TRACK_INCOMPLETE = "privacy_track_incomplete"
    ANNOTATION_TRACK_INCOMPLETE = "annotation_track_incomplete"
    ALREADY_RELEASED = "already_released"


class EventOrigin(StrEnum):
    """Who may post an event; system events are never accepted from an API client."""

    USER = "user"
    SYSTEM = "system"


_ORIGIN_USER = EventOrigin.USER
_ORIGIN_SYSTEM = EventOrigin.SYSTEM

# Token classification only; guards and roles stay in the reducer and authz.
EVENT_ORIGINS: Final[Mapping[WorkflowEvent, EventOrigin]] = MappingProxyType(
    {
        WorkflowEvent.IMPORT_STARTED: _ORIGIN_SYSTEM,
        WorkflowEvent.QUARANTINED: _ORIGIN_SYSTEM,
        WorkflowEvent.QUARANTINE_RELEASED: _ORIGIN_USER,
        WorkflowEvent.ARTIFACT_PUBLISHED: _ORIGIN_SYSTEM,
        WorkflowEvent.CORRECTION_REQUESTED: _ORIGIN_USER,
        WorkflowEvent.ANONYMIZATION_VALIDATED: _ORIGIN_USER,
        WorkflowEvent.IDENTITY_PRESERVING_REVALIDATION: _ORIGIN_USER,
        WorkflowEvent.RAW_PURGED: _ORIGIN_SYSTEM,
        WorkflowEvent.PROCESSING_FAILED: _ORIGIN_SYSTEM,
        WorkflowEvent.INTEGRITY_LOST: _ORIGIN_SYSTEM,
        WorkflowEvent.RETRY_REQUESTED: _ORIGIN_USER,
        WorkflowEvent.RECONCILE_RETRY: _ORIGIN_USER,
        WorkflowEvent.RECONCILE_FAIL: _ORIGIN_USER,
        WorkflowEvent.CONSENT_WITHDRAWN: _ORIGIN_USER,
        WorkflowEvent.ANNOTATION_COMPLETED: _ORIGIN_USER,
        WorkflowEvent.ANNOTATION_REOPENED: _ORIGIN_USER,
        WorkflowEvent.EXPORT_APPROVED: _ORIGIN_USER,
        WorkflowEvent.EXPORT_REVOKED: _ORIGIN_USER,
        WorkflowEvent.EXPORTED: _ORIGIN_SYSTEM,
        WorkflowEvent.DATASET_INGESTED: _ORIGIN_SYSTEM,
    }
)


class WorklistStage(StrEnum):
    VALIDATE = "validate"
    ANNOTATE = "annotate"
    APPROVE_EXPORT = "approve_export"


class MediaWorkflowState(FrozenContractModel):
    """Persisted state of one media item; ``version`` is the compare-and-swap token."""

    privacy: PrivacyStage
    annotation: AnnotationStage
    release: ReleaseStage
    version: int = Field(ge=0)


class MediaWorkflowTransitionRequest(FrozenContractModel):
    """Transition command; the actor comes from the authenticated session, never the body."""

    event: WorkflowEvent
    expected_version: int = Field(ge=0)
    idempotency_key: str = Field(min_length=8, max_length=128)

    @model_validator(mode="after")
    def only_user_events(self) -> Self:
        if EVENT_ORIGINS[self.event] is not EventOrigin.USER:
            raise ValueError("System events cannot be posted by a client")
        if self.event is WorkflowEvent.IDENTITY_PRESERVING_REVALIDATION:
            raise ValueError("Use the dedicated video revalidation endpoint")
        return self
