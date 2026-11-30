//! Python entrypoints for the video segment coordinate invariants.

#![allow(clippy::useless_conversion)] // PyO3 0.22 emits identity conversions.

use num_bigint::BigInt;
use pyo3::{exceptions::PyValueError, prelude::*};

use super::Timeline;

#[pyfunction]
fn validate_segment_timeline_order(
    recording: bool,
    first_frame: BigInt,
    last_frame: BigInt,
    first_timestamp: BigInt,
    last_timestamp: BigInt,
) -> PyResult<()> {
    super::validate_order(
        if recording {
            Timeline::Recording
        } else {
            Timeline::Generation
        },
        &first_frame,
        &last_frame,
        &first_timestamp,
        &last_timestamp,
    )
    .map_err(PyValueError::new_err)
}

#[pyfunction]
fn validate_segment_recording_mapping(verified: bool, has_recording: bool) -> PyResult<()> {
    super::validate_recording_mapping(verified, has_recording).map_err(PyValueError::new_err)
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(validate_segment_timeline_order, module)?)?;
    module.add_function(wrap_pyfunction!(
        validate_segment_recording_mapping,
        module
    )?)
}
