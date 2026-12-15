"""Portable time evidence reusing exact video segment timeline references."""

from typing import Literal, Self

from pydantic import ConfigDict, Field, model_validator

from lx_dtypes import _rust_core
from lx_dtypes.models.model import FrozenContractModel

from .time import PtsTimestamp, TimeOffset, Timestamp
from .video_segment_timeline import VideoSegmentTimelineCoordinates

TimestampKind = Literal["pts", "electrosurgery", "examination"]


class TimeVideoReference(FrozenContractModel):
    timeline: Literal["generation", "recording"] = "generation"
    coordinates: VideoSegmentTimelineCoordinates

    def validate_timestamp(self, timestamp: PtsTimestamp) -> None:
        coordinates = (
            self.coordinates.generation
            if self.timeline == "generation"
            else self.coordinates.recording
        )
        endpoint_fields = (
            (
                coordinates.time_base_num,
                coordinates.time_base_den,
                coordinates.first_presentation_timestamp,
                coordinates.last_presentation_timestamp,
            )
            if coordinates is not None
            else None
        )
        _rust_core.validate_pts_clock_reference(
            timestamp.ticks,
            timestamp.time_base_num,
            timestamp.time_base_den,
            endpoint_fields,
        )


def _clock_anchor(
    anchor: Timestamp,
) -> tuple[str, TimestampKind, tuple[int, int] | None]:
    time_base = (
        None
        if anchor.kind == "examination"
        else (anchor.time_base_num, anchor.time_base_den)
    )
    return anchor.clock_id, anchor.kind, time_base


class TimeOffsetEvidence(FrozenContractModel):
    """Clock anchors and video identities; every PTS clock has one reference."""

    model_config = ConfigDict(revalidate_instances="always")

    offset: TimeOffset
    video_references: dict[str, TimeVideoReference] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_video_references(self) -> Self:
        anchors = (self.offset.reference, self.offset.target)
        _rust_core.validate_time_offset_clocks(
            _clock_anchor(anchors[0]),
            _clock_anchor(anchors[1]),
            set(self.video_references),
        )
        for anchor in anchors:
            if isinstance(anchor, PtsTimestamp):
                self.video_references[anchor.clock_id].validate_timestamp(anchor)
        return self


class TimeOffsetExample(FrozenContractModel):
    example_id: str = Field(min_length=1, max_length=255, pattern=r"\S")
    role: Literal["reference", "training", "validation", "test"] = "reference"
    evidence: TimeOffsetEvidence


__all__ = [
    "TimeOffsetEvidence",
    "TimeOffsetExample",
    "TimeVideoReference",
    "TimestampKind",
]
