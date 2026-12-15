//! Bind clock anchors to exact, identified video segment endpoints.

#[cfg(feature = "python")]
pub(crate) mod python;

use num_bigint::BigInt;
use std::{collections::HashSet, fmt, hash::Hash};

use super::time::{ensure_nonzero_denominator, ZeroDenominator};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ClockKind {
    Pts,
    Electrosurgery,
    Examination,
}

pub struct TimeBase {
    pub numerator: BigInt,
    pub denominator: BigInt,
}

pub struct ClockAnchor<Id = String> {
    pub id: Id,
    pub kind: ClockKind,
    pub time_base: Option<TimeBase>,
}

pub struct VideoEndpoints {
    pub time_base: TimeBase,
    pub first_timestamp: BigInt,
    pub last_timestamp: BigInt,
}

#[derive(Debug, PartialEq, Eq)]
pub enum EvidenceError {
    MissingRecording,
    TimeBaseMismatch,
    UnsupportedTimestamp,
    ReferenceSetMismatch,
    InconsistentClock,
    InvalidTimeBase(ZeroDenominator),
}

impl fmt::Display for EvidenceError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(match self {
            Self::MissingRecording => "Recording clock references require verified coordinates",
            Self::TimeBaseMismatch => "PTS time base disagrees with the referenced video",
            Self::UnsupportedTimestamp => "PTS must identify an exact referenced segment endpoint",
            Self::ReferenceSetMismatch => "Video references must match exactly the PTS clock IDs",
            Self::InconsistentClock => "One clock identity must have one kind and time base",
            Self::InvalidTimeBase(error) => return error.fmt(formatter),
        })
    }
}

impl std::error::Error for EvidenceError {}

fn same_time_base(left: TimeBase, right: TimeBase) -> Result<bool, EvidenceError> {
    ensure_nonzero_denominator(&left.numerator, &left.denominator)
        .map_err(EvidenceError::InvalidTimeBase)?;
    ensure_nonzero_denominator(&right.numerator, &right.denominator)
        .map_err(EvidenceError::InvalidTimeBase)?;
    Ok(left.numerator * right.denominator == right.numerator * left.denominator)
}

/// Require exact time-base equivalence and an exact endpoint, without rounding.
pub fn validate_pts_reference(
    timestamp: &BigInt,
    time_base: TimeBase,
    coordinates: Option<VideoEndpoints>,
) -> Result<(), EvidenceError> {
    let coordinates = coordinates.ok_or(EvidenceError::MissingRecording)?;
    if !same_time_base(time_base, coordinates.time_base)? {
        return Err(EvidenceError::TimeBaseMismatch);
    }
    if timestamp != &coordinates.first_timestamp && timestamp != &coordinates.last_timestamp {
        return Err(EvidenceError::UnsupportedTimestamp);
    }
    Ok(())
}

/// Check the reference set before checking repeated-clock time-base consistency.
pub fn validate_offset_clocks<Id: Eq + Hash>(
    reference: ClockAnchor<Id>,
    target: ClockAnchor<Id>,
    video_clock_ids: HashSet<Id>,
) -> Result<(), EvidenceError> {
    let pts_ids: HashSet<&Id> = [&reference, &target]
        .into_iter()
        .filter(|anchor| anchor.kind == ClockKind::Pts)
        .map(|anchor| &anchor.id)
        .collect();
    if pts_ids.len() != video_clock_ids.len()
        || pts_ids.iter().any(|id| !video_clock_ids.contains(*id))
    {
        return Err(EvidenceError::ReferenceSetMismatch);
    }
    if reference.id != target.id {
        return Ok(());
    }
    if reference.kind != target.kind {
        return Err(EvidenceError::InconsistentClock);
    }
    if reference.kind != ClockKind::Examination {
        let (Some(left), Some(right)) = (reference.time_base, target.time_base) else {
            return Err(EvidenceError::InconsistentClock);
        };
        if !same_time_base(left, right)? {
            return Err(EvidenceError::InconsistentClock);
        }
    }
    Ok(())
}
