import pytest
from pydantic import ValidationError

from lx_dtypes.models.contracts.media_workflow import (
    EVENT_ORIGINS,
    AnnotationStage,
    MediaWorkflowState,
    MediaWorkflowTransitionRequest,
    PrivacyStage,
    ReleaseStage,
    WorkflowEvent,
)


def test_state_uses_wire_field_names() -> None:
    state = MediaWorkflowState(
        privacy=PrivacyStage.RAW_PURGED,
        annotation=AnnotationStage.VALIDATED,
        release=ReleaseStage.EXPORT_READY,
        version=7,
    )
    assert state.version == 7


@pytest.mark.parametrize(
    "payload",
    [
        {
            "event": "exported",
            "expected_version": -1,
            "idempotency_key": "key-12345",
        },
        {
            "event": "exported",
            "expected_version": 1,
            "idempotency_key": "short",
        },
        {
            "event": "unknown",
            "expected_version": 1,
            "idempotency_key": "key-12345",
        },
    ],
)
def test_invalid_transition_requests_are_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        MediaWorkflowTransitionRequest.model_validate(payload)


def test_every_event_has_an_origin() -> None:
    assert set(EVENT_ORIGINS) == set(WorkflowEvent)


def test_identity_revalidation_uses_dedicated_endpoint() -> None:
    event = WorkflowEvent.IDENTITY_PRESERVING_REVALIDATION
    with pytest.raises(ValidationError, match="dedicated video revalidation"):
        MediaWorkflowTransitionRequest(
            event=event, expected_version=1, idempotency_key="key-12345"
        )


@pytest.mark.parametrize(
    "event",
    [
        WorkflowEvent.RAW_PURGED,
        WorkflowEvent.ARTIFACT_PUBLISHED,
        WorkflowEvent.INTEGRITY_LOST,
        WorkflowEvent.EXPORTED,
    ],
)
def test_system_events_are_not_postable(event: WorkflowEvent) -> None:
    with pytest.raises(ValidationError, match="System events"):
        MediaWorkflowTransitionRequest(
            event=event, expected_version=1, idempotency_key="key-12345"
        )


def test_client_cannot_supply_actor() -> None:
    with pytest.raises(ValidationError):
        MediaWorkflowTransitionRequest.model_validate(
            {
                "event": "export_approved",
                "expected_version": 1,
                "idempotency_key": "key-12345",
                "actor": "someone",
            }
        )
