import json
from datetime import date
from uuid import UUID

import pytest
from pydantic import ValidationError

from lx_dtypes.models.contracts.media_recovery import (
    MediaRecoveryApplyRequest,
    MediaRecoveryDecisionsRequest,
    MediaRecoveryFactsPayload,
    MediaRecoveryPlan,
    MediaRecoveryQuarantinePurgeRequest,
    MediaRecoveryRunDetail,
    MediaRecoveryStartRequest,
    RecoveryDisplayLabelPayload,
    VideoRevalidationRequest,
)

DIGEST = "0123456789abcdef" * 4
ITEM_ID = UUID("590e7dee-a41b-43f3-b924-8e14db9f1fb6")


def test_native_plan_round_trips_as_typed_evidence() -> None:
    wire = {
        "plan_digest": DIGEST,
        "findings": [
            {
                "finding": "inventory_orphan_transient",
                "evidence": {"inventory_id": 41},
                "options": [
                    {
                        "action": "quarantine",
                        "consequences": [
                            "file_moved_to_quarantine",
                            "manual_purge_required",
                        ],
                    }
                ],
            }
        ],
    }

    plan = MediaRecoveryPlan.model_validate_json(json.dumps(wire))

    assert plan.findings[0].evidence.inventory_id == 41
    assert plan.model_dump(mode="json", exclude_none=True) == wire


@pytest.mark.parametrize("forbidden_field", ["path", "patient_name", "sha256"])
def test_plan_evidence_rejects_sensitive_extension_fields(forbidden_field: str) -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        MediaRecoveryPlan.model_validate(
            {
                "plan_digest": DIGEST,
                "findings": [
                    {
                        "finding": "inventory_unsafe_unknown",
                        "evidence": {forbidden_field: "must-not-leak"},
                        "options": [{"action": "blocked"}],
                    }
                ],
            }
        )


@pytest.mark.parametrize("bad_selection", [[False], [0], ["1"], [1, 1]])
def test_run_selection_rejects_bad_video_ids(bad_selection: object) -> None:
    with pytest.raises(ValidationError):
        MediaRecoveryStartRequest.model_validate({"video_ids": bad_selection})


def test_explicit_scope_and_run_status_wire_format() -> None:
    request = MediaRecoveryStartRequest.model_validate({"all_centers_in_scope": True})
    assert request.all_centers_in_scope
    with pytest.raises(ValidationError, match="Select video identifiers"):
        MediaRecoveryStartRequest.model_validate({})
    with pytest.raises(ValidationError, match="Select video identifiers"):
        MediaRecoveryStartRequest.model_validate(
            {"all_centers_in_scope": True, "video_ids": [1]}
        )
    run = MediaRecoveryRunDetail.model_validate_json(
        json.dumps(
            {
                "id": str(ITEM_ID),
                "status": "planning_queued",
                "state_version": 0,
                "created_at": "2026-12-02T09:00:00+01:00",
                "updated_at": "2026-12-02T09:00:00+01:00",
            }
        )
    )
    assert run.plan_digest is None
    assert run.items == ()
    assert run.id == ITEM_ID


def test_decisions_require_unique_uuid_items_and_known_actions() -> None:
    entry = {"item_id": str(ITEM_ID), "action": "quarantine"}
    request = MediaRecoveryDecisionsRequest.model_validate(
        {"state_version": 2, "decisions": [entry]}
    )
    assert request.decisions[0].item_id == ITEM_ID
    with pytest.raises(ValidationError, match="only one decision"):
        MediaRecoveryDecisionsRequest.model_validate(
            {"state_version": 2, "decisions": [entry, entry]}
        )
    with pytest.raises(ValidationError):
        MediaRecoveryDecisionsRequest.model_validate(
            {
                "state_version": 2,
                "decisions": [{"item_id": str(ITEM_ID), "action": "unrecognized"}],
            }
        )


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (MediaRecoveryApplyRequest, {"plan_digest": DIGEST}),
        (
            MediaRecoveryDecisionsRequest,
            {"decisions": [{"item_id": str(ITEM_ID), "action": "quarantine"}]},
        ),
    ],
)
def test_recovery_mutations_require_the_reviewed_state_version(
    model: type[MediaRecoveryApplyRequest | MediaRecoveryDecisionsRequest],
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="state_version"):
        model.model_validate(payload)
    assert model.model_validate({**payload, "state_version": 0}).state_version == 0
    for version in (-1, True, "2", 1.5, None):
        with pytest.raises(ValidationError, match="state_version"):
            model.model_validate({**payload, "state_version": version})


@pytest.mark.parametrize("digest", ["0" * 63, "0" * 65, "A" * 64, DIGEST + "\n"])
def test_apply_requires_the_exact_digest_encoding(digest: str) -> None:
    with pytest.raises(ValidationError):
        MediaRecoveryApplyRequest.model_validate(
            {"plan_digest": digest, "state_version": 2}
        )


def test_purge_accepts_only_unique_opaque_item_ids() -> None:
    request = MediaRecoveryQuarantinePurgeRequest.model_validate(
        {"entry_ids": [str(ITEM_ID)]}
    )
    assert request.entry_ids == (ITEM_ID,)
    with pytest.raises(ValidationError, match="extra_forbidden"):
        MediaRecoveryQuarantinePurgeRequest.model_validate(
            {"entry_ids": [str(ITEM_ID)], "path": "unowned.mp4"}
        )
    with pytest.raises(ValidationError, match="must be unique"):
        MediaRecoveryQuarantinePurgeRequest.model_validate(
            {"entry_ids": [str(ITEM_ID), str(ITEM_ID)]}
        )


def test_display_label_accepts_only_a_local_basename() -> None:
    assert (
        RecoveryDisplayLabelPayload(original_filename="review.mp4").original_filename
        == "review.mp4"
    )
    for label in ("media/review.mp4", r"media\review.mp4", "review\0.mp4", ".."):
        with pytest.raises(ValidationError, match="must be a filename"):
            RecoveryDisplayLabelPayload(original_filename=label)


@pytest.mark.parametrize("confirmation", [None, False, 1, "true"])
def test_revalidation_requires_explicit_confirmation(confirmation: object) -> None:
    with pytest.raises(ValidationError, match="must confirm"):
        VideoRevalidationRequest.model_validate(
            {"no_more_names_confirmed": confirmation}
        )


def test_revalidation_only_accepts_review_metadata() -> None:
    wire = {
        "no_more_names_confirmed": True,
        "validation_comment": "Review completed",
        "tags": ["review"],
        "examination_date": "2026-12-02",
    }
    request = VideoRevalidationRequest.model_validate(wire)
    assert request.examination_date == date(2026, 12, 2)
    assert request.model_dump(mode="json") == wire
    with pytest.raises(ValidationError, match="extra_forbidden"):
        VideoRevalidationRequest.model_validate({**wire, "patient_first_name": "Name"})
    with pytest.raises(ValidationError, match="ISO calendar date"):
        VideoRevalidationRequest.model_validate(
            {**wire, "examination_date": "20261202"}
        )


def test_private_facts_use_bounded_path_octets_and_authenticated_identity() -> None:
    wire = {
        "video_id": 9,
        "raw": {"status": "authenticated", "sha256": DIGEST},
        "processed": {"status": "absent"},
        **dict.fromkeys(
            (
                "processed_expected",
                "reimport_permitted",
                "identifiers_erased",
                "identity_verified",
                "identity_committed",
                "legacy_exemption",
                "validated",
                "previously_validated",
                "hub_transfer_completed",
                "shared_pseudonym",
                "transfer_active",
                "processing_active",
                "media_lease_active",
            ),
            False,
        ),
        "inventory_roots": {
            "runtime_root": [47, 255],
            "allowed_roots": [[47, 116]],
            "canonical_roots": [[47, 117]],
        },
        "inventory": [],
        "integrity_issues": [],
        "supported_actions": ["mark_lost"],
    }

    facts = MediaRecoveryFactsPayload.model_validate(wire)
    assert facts.inventory_roots.runtime_root == [47, 255]
    assert facts.checks == ()
    assert json.loads(facts.model_dump_json())["checks"] == []
    with pytest.raises(ValidationError, match="authenticated content"):
        MediaRecoveryFactsPayload.model_validate(
            {**wire, "raw": {"status": "unsafe", "sha256": DIGEST}}
        )
    with pytest.raises(ValidationError, match="greater than 0"):
        MediaRecoveryFactsPayload.model_validate(
            {
                **wire,
                "inventory_roots": {
                    **facts.inventory_roots.model_dump(),
                    "runtime_root": [0],
                },
            }
        )
