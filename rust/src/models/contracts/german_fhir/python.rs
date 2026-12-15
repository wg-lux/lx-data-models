//! CPython bindings for German FHIR identifier validators.

use pyo3::prelude::*;
use pyo3::types::{PyString, PyStringMethods};

#[pyfunction]
fn fhir_is_valid_kvnr(value: &Bound<'_, PyString>) -> bool {
    value.to_str().is_ok_and(super::is_valid_kvnr)
}

#[pyfunction]
fn fhir_is_valid_pzn(value: &Bound<'_, PyString>) -> bool {
    value.to_str().is_ok_and(super::is_valid_pzn)
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(fhir_is_valid_kvnr, module)?)?;
    module.add_function(wrap_pyfunction!(fhir_is_valid_pzn, module)?)?;
    Ok(())
}
