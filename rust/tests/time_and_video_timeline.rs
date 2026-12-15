use std::collections::HashSet;

use lx_dtypes_core::models::contracts::time::{
    examination_seconds, fraction, offset_seconds, tick_seconds,
};
use lx_dtypes_core::models::contracts::time_reference::{
    validate_offset_clocks, validate_pts_reference, ClockAnchor, ClockKind, EvidenceError,
    TimeBase, VideoEndpoints,
};
use lx_dtypes_core::models::contracts::video_segment_timeline::{
    validate_order, validate_recording_mapping, Timeline,
};
use num_bigint::BigInt;
use num_rational::BigRational;

fn integer(value: i64) -> BigInt {
    value.into()
}

fn base(numerator: i64, denominator: i64) -> TimeBase {
    TimeBase {
        numerator: integer(numerator),
        denominator: integer(denominator),
    }
}

fn pts(id: &str, numerator: i64, denominator: i64) -> ClockAnchor {
    ClockAnchor {
        id: id.to_owned(),
        kind: ClockKind::Pts,
        time_base: Some(base(numerator, denominator)),
    }
}

#[test]
fn segment_invariants_are_exact_even_for_very_large_ticks() {
    let huge = BigInt::from(1) << 500;
    let next = &huge + 1;
    assert_eq!(
        validate_order(Timeline::Generation, &huge, &next, &huge, &next),
        Ok(())
    );
    assert_eq!(
        validate_order(Timeline::Generation, &huge, &next, &huge, &huge),
        Err("Generation timestamps must strictly increase with frame number")
    );
    assert_eq!(
        validate_order(Timeline::Generation, &next, &huge, &next, &huge),
        Err("Segment last frame must not precede its first frame")
    );
    assert_eq!(
        validate_order(Timeline::Recording, &huge, &huge, &next, &next),
        Ok(())
    );
    assert_eq!(
        validate_order(Timeline::Recording, &huge, &huge, &huge, &next),
        Err("Recording timestamps must strictly increase with frame index")
    );
    assert!(validate_recording_mapping(true, true).is_ok());
    assert!(validate_recording_mapping(false, false).is_ok());
    assert_eq!(
        validate_recording_mapping(false, true),
        Err("Recording coordinates are required exactly for verified ancestry")
    );
}

#[test]
fn native_clock_arithmetic_has_no_float_rounding_or_integer_overflow() {
    let huge = BigInt::from(1) << 500;
    let almost = &huge - 1;
    let target = tick_seconds(&huge, &integer(2), integer(18)).unwrap();
    let reference = tick_seconds(&almost, &integer(1), integer(9)).unwrap();
    assert_eq!(
        offset_seconds(target, reference),
        BigRational::new(integer(1), integer(9))
    );
    assert_eq!(
        examination_seconds(-1, 86_399, 999_999),
        BigRational::new(integer(-1), integer(1_000_000))
    );
    assert_eq!(
        tick_seconds(&integer(-10), &integer(3), integer(12)).unwrap(),
        BigRational::new(integer(-5), integer(2))
    );
    assert_eq!(
        fraction(integer(5), integer(0)).unwrap_err().to_string(),
        "Fraction(5, 0)"
    );
}

#[test]
fn pts_evidence_requires_exact_clock_associations_and_segment_endpoints() {
    let huge = BigInt::from(1) << 500;
    let segment = || VideoEndpoints {
        time_base: base(4, 8),
        first_timestamp: &huge - 1,
        last_timestamp: &huge + 1,
    };
    assert!(validate_pts_reference(&(&huge + 1), base(1, 2), Some(segment())).is_ok());
    assert_eq!(
        validate_pts_reference(&huge, base(1, 2), Some(segment())),
        Err(EvidenceError::UnsupportedTimestamp)
    );
    assert_eq!(
        validate_pts_reference(&huge, base(1, 3), Some(segment())),
        Err(EvidenceError::TimeBaseMismatch)
    );
    assert_eq!(
        validate_pts_reference(&huge, base(1, 2), None),
        Err(EvidenceError::MissingRecording)
    );

    let clock_ids = || HashSet::from(["video".to_owned()]);
    assert!(validate_offset_clocks(pts("video", 1, 2), pts("video", 2, 4), clock_ids()).is_ok());
    assert_eq!(
        validate_offset_clocks(pts("video", 1, 2), pts("video", 1, 3), clock_ids()),
        Err(EvidenceError::InconsistentClock)
    );
    assert_eq!(
        validate_offset_clocks(pts("video", 1, 2), pts("video", 1, 3), HashSet::new()),
        Err(EvidenceError::ReferenceSetMismatch)
    );
}
