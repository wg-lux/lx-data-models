//! CPython bindings for FHIR links on validated resource models.

#![allow(clippy::useless_conversion)]

use std::collections::HashMap;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

use super::{
    index_references, validate_links, validate_observation_values, ClinicalResourceLinks,
    ClinicalTarget, ObservationValueContext,
};

type LinkFields = (String, Option<String>, Vec<String>);

fn links(fields: &LinkFields) -> PyResult<ClinicalResourceLinks<'_>> {
    let (kind, subject, results) = fields;
    match (kind.as_str(), subject.as_deref()) {
        ("Patient", None) => Ok(ClinicalResourceLinks::Patient),
        ("Other", None) => Ok(ClinicalResourceLinks::Other),
        ("Condition", Some(subject)) => Ok(ClinicalResourceLinks::Condition { subject }),
        ("Observation", Some(subject)) => Ok(ClinicalResourceLinks::Observation { subject }),
        ("DiagnosticReport", Some(subject)) => {
            Ok(ClinicalResourceLinks::DiagnosticReport { subject, results })
        }
        _ => Err(PyValueError::new_err(
            "Invalid FHIR clinical resource links",
        )),
    }
}

#[pyfunction]
fn fhir_reference_index(aliases: Vec<Vec<String>>) -> PyResult<Vec<(String, usize)>> {
    let index =
        index_references(&aliases).map_err(|error| PyValueError::new_err(error.to_string()))?;
    Ok(index
        .into_iter()
        .map(|(alias, position)| (alias.to_owned(), position))
        .collect())
}

#[pyfunction]
fn fhir_validate_clinical_links(
    entries: Vec<usize>,
    targets: HashMap<String, usize>,
    resources: HashMap<usize, LinkFields>,
) -> PyResult<()> {
    let resources = resources
        .iter()
        .map(|(&identity, fields)| Ok((identity, links(fields)?)))
        .collect::<PyResult<HashMap<_, _>>>()?;
    let lookup = |identity| {
        resources
            .get(&identity)
            .copied()
            .ok_or_else(|| PyValueError::new_err("Unknown FHIR resource identity"))
    };
    let entries = entries
        .into_iter()
        .map(lookup)
        .collect::<PyResult<Vec<_>>>()?;
    let index = targets
        .iter()
        .map(|(name, &identity)| {
            Ok((
                name.as_str(),
                ClinicalTarget {
                    identity,
                    links: lookup(identity)?,
                },
            ))
        })
        .collect::<PyResult<HashMap<_, _>>>()?;
    validate_links(entries, &index).map_err(|error| PyValueError::new_err(error.to_string()))
}

#[pyfunction]
fn fhir_validate_observation_values(
    component: bool,
    has_components: bool,
    extra_fields: Vec<String>,
    has_absent_reason: bool,
    value_fields: Vec<bool>,
) -> PyResult<()> {
    let context = if component {
        ObservationValueContext::Component
    } else {
        ObservationValueContext::Observation { has_components }
    };
    validate_observation_values(context, &extra_fields, has_absent_reason, &value_fields)
        .map_err(PyValueError::new_err)
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(fhir_reference_index, module)?)?;
    module.add_function(wrap_pyfunction!(fhir_validate_clinical_links, module)?)?;
    module.add_function(wrap_pyfunction!(fhir_validate_observation_values, module)?)?;
    Ok(())
}
