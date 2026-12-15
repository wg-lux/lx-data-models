//! Python entrypoints for time evidence binding.

#![allow(clippy::useless_conversion)] // PyO3 0.22 emits identity conversions.

use num_bigint::BigInt;
use pyo3::{exceptions::PyValueError, prelude::*, types::PySet};
use std::collections::HashSet;

use crate::models::contracts::time::python::zero_division;

use super::{ClockAnchor, ClockKind, EvidenceError, TimeBase, VideoEndpoints};

type RatioFields = (BigInt, BigInt);
type EndpointFields = (BigInt, BigInt, BigInt, BigInt);
type AnchorFields<'py> = (Bound<'py, PyAny>, String, Option<RatioFields>);

fn time_base((numerator, denominator): RatioFields) -> TimeBase {
    TimeBase {
        numerator,
        denominator,
    }
}

// Preserve Python string code points, including lone surrogates, for exact ID equality.
fn clock_id(value: &Bound<'_, PyAny>) -> PyResult<Vec<u8>> {
    value
        .call_method1("encode", ("utf-8", "surrogatepass"))?
        .extract()
}

fn anchor((id, kind, ratio): AnchorFields<'_>) -> PyResult<ClockAnchor<Vec<u8>>> {
    let kind = match kind.as_str() {
        "pts" => ClockKind::Pts,
        "electrosurgery" => ClockKind::Electrosurgery,
        "examination" => ClockKind::Examination,
        _ => return Err(PyValueError::new_err("Unknown clock kind")),
    };
    Ok(ClockAnchor {
        id: clock_id(&id)?,
        kind,
        time_base: ratio.map(time_base),
    })
}

fn evidence_error(error: EvidenceError) -> PyErr {
    match error {
        EvidenceError::InvalidTimeBase(error) => zero_division(error),
        error => PyValueError::new_err(error.to_string()),
    }
}

#[pyfunction(signature = (timestamp, numerator, denominator, coordinates))]
fn validate_pts_clock_reference(
    timestamp: BigInt,
    numerator: BigInt,
    denominator: BigInt,
    coordinates: Option<EndpointFields>,
) -> PyResult<()> {
    super::validate_pts_reference(
        &timestamp,
        time_base((numerator, denominator)),
        coordinates.map(
            |(numerator, denominator, first_timestamp, last_timestamp)| VideoEndpoints {
                time_base: time_base((numerator, denominator)),
                first_timestamp,
                last_timestamp,
            },
        ),
    )
    .map_err(evidence_error)
}

#[pyfunction]
fn validate_time_offset_clocks(
    reference: AnchorFields<'_>,
    target: AnchorFields<'_>,
    video_clock_ids: &Bound<'_, PySet>,
) -> PyResult<()> {
    let video_clock_ids = video_clock_ids
        .iter()
        .map(|id| clock_id(&id))
        .collect::<PyResult<HashSet<_>>>()?;
    super::validate_offset_clocks(anchor(reference)?, anchor(target)?, video_clock_ids)
        .map_err(evidence_error)
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(validate_pts_clock_reference, module)?)?;
    module.add_function(wrap_pyfunction!(validate_time_offset_clocks, module)?)
}
