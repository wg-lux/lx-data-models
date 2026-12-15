//! PyO3 bindings for the Pydantic knowledge-base identity adapter.

#![allow(clippy::useless_conversion)]

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

use super::{validate_identity_presence, validate_identity_segments};

#[pyfunction]
fn validate_knowledge_base_identity_segments(module_name: &str, version: &str) -> PyResult<()> {
    validate_identity_segments(module_name, version)
        .map_err(|error| PyValueError::new_err(error.to_string()))
}

#[pyfunction]
fn validate_knowledge_base_identity_presence(has_module: bool, has_version: bool) -> PyResult<()> {
    validate_identity_presence(has_module, has_version)
        .map_err(|error| PyValueError::new_err(error.to_string()))
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(
        validate_knowledge_base_identity_segments,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        validate_knowledge_base_identity_presence,
        module
    )?)?;
    Ok(())
}
