//! Exact ordering invariants for video segment coordinates.

#[cfg(feature = "python")]
pub(crate) mod python;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Timeline {
    Generation,
    Recording,
}

/// The timestamp order must match the order of the included endpoint frames.
pub fn validate_order<T: Ord>(
    timeline: Timeline,
    first_frame: &T,
    last_frame: &T,
    first_timestamp: &T,
    last_timestamp: &T,
) -> Result<(), &'static str> {
    let frame_order = first_frame.cmp(last_frame);
    if frame_order.is_gt() {
        return Err(match timeline {
            Timeline::Generation => "Segment last frame must not precede its first frame",
            Timeline::Recording => "Recording frame order must not reverse within a segment",
        });
    }
    if first_timestamp.cmp(last_timestamp) != frame_order {
        return Err(match timeline {
            Timeline::Generation => {
                "Generation timestamps must strictly increase with frame number"
            }
            Timeline::Recording => "Recording timestamps must strictly increase with frame index",
        });
    }
    Ok(())
}

/// Recording coordinates exist exactly when the decoder ancestry is verified.
pub fn validate_recording_mapping(verified: bool, has_recording: bool) -> Result<(), &'static str> {
    if verified == has_recording {
        Ok(())
    } else {
        Err("Recording coordinates are required exactly for verified ancestry")
    }
}
