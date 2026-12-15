//! Python entrypoints for exact clock arithmetic.

#![allow(clippy::useless_conversion)] // PyO3 0.22 emits identity conversions.

use num_bigint::BigInt;
use num_rational::BigRational;
use pyo3::{exceptions::PyZeroDivisionError, prelude::*};

pub(super) type RatioFields = (BigInt, BigInt);

fn parts(value: BigRational) -> RatioFields {
    value.into_raw()
}

pub(crate) fn zero_division(error: super::ZeroDenominator) -> PyErr {
    PyZeroDivisionError::new_err(error.to_string())
}

#[pyfunction]
fn tick_clock_seconds(
    ticks: BigInt,
    time_base_num: BigInt,
    time_base_den: BigInt,
) -> PyResult<RatioFields> {
    super::tick_seconds(&ticks, &time_base_num, time_base_den)
        .map(parts)
        .map_err(zero_division)
}

#[pyfunction]
fn examination_clock_seconds(days: i64, seconds: i64, microseconds: i64) -> RatioFields {
    parts(super::examination_seconds(days, seconds, microseconds))
}

#[pyfunction]
fn clock_offset_seconds(target: RatioFields, reference: RatioFields) -> PyResult<RatioFields> {
    let target = super::fraction(target.0, target.1).map_err(zero_division)?;
    let reference = super::fraction(reference.0, reference.1).map_err(zero_division)?;
    Ok(parts(super::offset_seconds(target, reference)))
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(tick_clock_seconds, module)?)?;
    module.add_function(wrap_pyfunction!(examination_clock_seconds, module)?)?;
    module.add_function(wrap_pyfunction!(clock_offset_seconds, module)?)
}
