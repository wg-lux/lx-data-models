//! CPython value operations for the report coverage engine.

use pyo3::basic::CompareOp;
use pyo3::exceptions::{PyIndexError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyBytes, PyFloat, PyInt, PyList, PySet, PyString, PyTuple};

use super::{Concept, Constraint, FindingSelector, Status, Value};

struct Types<'py> {
    mapping: Bound<'py, PyAny>,
    sequence: Bound<'py, PyAny>,
}

impl<'py> Types<'py> {
    fn new(py: Python<'py>) -> PyResult<Self> {
        let abc = py.import("collections.abc")?;
        Ok(Self {
            mapping: abc.getattr("Mapping")?,
            sequence: abc.getattr("Sequence")?,
        })
    }

    fn wrap(&self, value: Bound<'py, PyAny>) -> Node<'_, 'py> {
        Node { value, types: self }
    }
}

#[derive(Clone)]
struct Node<'a, 'py> {
    value: Bound<'py, PyAny>,
    types: &'a Types<'py>,
}

impl Node<'_, '_> {
    fn is_sequence(&self) -> PyResult<bool> {
        Ok(self.value.is_instance(&self.types.sequence)?
            && !self.value.is_instance_of::<PyString>()
            && !self.value.is_instance_of::<PyBytes>())
    }
}

impl Value for Node<'_, '_> {
    type Error = PyErr;

    fn is_null(&self) -> bool {
        self.value.is_none()
    }

    fn is_mapping(&self) -> PyResult<bool> {
        self.value.is_instance(&self.types.mapping)
    }

    fn key(&self, name: &str) -> PyResult<Option<Self>> {
        if !self.value.contains(name)? {
            return Ok(None);
        }
        Ok(Some(self.types.wrap(self.value.get_item(name)?)))
    }

    fn sequence(&self) -> PyResult<Option<impl Iterator<Item = PyResult<Self>>>> {
        if !self.is_sequence()? {
            return Ok(None);
        }
        let types = self.types;
        Ok(Some(
            self.value
                .try_iter()?
                .map(move |item| item.map(|item| types.wrap(item))),
        ))
    }

    fn index(&self, name: &str) -> PyResult<Option<Self>> {
        if !self.is_sequence()? {
            return Ok(None);
        }
        let py = self.value.py();
        let result = py
            .get_type::<PyInt>()
            .call1((name,))
            .and_then(|index| self.value.get_item(index));
        match result {
            Ok(value) => Ok(Some(self.types.wrap(value))),
            Err(error)
                if error.is_instance_of::<PyIndexError>(py)
                    || error.is_instance_of::<PyTypeError>(py)
                    || error.is_instance_of::<PyValueError>(py) =>
            {
                Ok(None)
            }
            Err(error) => Err(error),
        }
    }

    fn list(&self) -> PyResult<Option<impl Iterator<Item = PyResult<Self>>>> {
        if self.value.is_instance_of::<PyList>() {
            self.sequence()
        } else {
            Ok(None)
        }
    }

    fn equals_text(&self, name: &str) -> PyResult<bool> {
        // Selection uses Python's inequality operator, including its handling of enums.
        Ok(!self.value.rich_compare(name, CompareOp::Ne)?.is_truthy()?)
    }

    fn non_empty_text(&self) -> PyResult<bool> {
        Ok(self.value.is_instance_of::<PyString>()
            && self.value.call_method0("strip")?.is_truthy()?)
    }

    fn is_opaque(&self) -> PyResult<bool> {
        Ok(self.is_mapping()?
            || self.value.is_instance_of::<PyTuple>()
            || self.value.is_instance_of::<PySet>())
    }

    fn strict_equal(&self, other: &Self) -> PyResult<bool> {
        if !self.value.get_type().is(other.value.get_type()) {
            return Ok(false);
        }
        if let (Some(left), Some(right)) = (self.list()?, other.list()?) {
            let mut both = left.zip(right);
            if self.value.len()? != other.value.len()? {
                return Ok(false);
            }
            return both.try_fold(true, |equal, (left, right)| {
                Ok(equal && left?.strict_equal(&right?)?)
            });
        }
        let compared = self.value.rich_compare(&other.value, CompareOp::Eq)?;
        Ok(compared.is_instance_of::<PyBool>() && compared.extract()?)
    }

    fn is_finite_number(&self) -> PyResult<bool> {
        Ok(!self.value.is_instance_of::<PyBool>()
            && (self.value.is_instance_of::<PyInt>() || self.value.is_instance_of::<PyFloat>())
            && self.value.extract::<f64>()?.is_finite())
    }

    fn in_range(&self, min: f64, max: f64) -> PyResult<bool> {
        // CPython compares integer values to float bounds without rounding large integers.
        Ok(self.value.rich_compare(min, CompareOp::Ge)?.is_truthy()?
            && self.value.rich_compare(max, CompareOp::Le)?.is_truthy()?)
    }
}

type Selector = (String, Option<String>, Option<String>);
type ConstraintFields<'py> = (String, Vec<Bound<'py, PyAny>>, Option<f64>, Option<f64>);
type ConceptFields<'py> = (
    bool,
    Vec<Option<bool>>,
    Vec<String>,
    Vec<String>,
    Option<Selector>,
    ConstraintFields<'py>,
);
type SelectedEvidence<'py> = (Vec<String>, bool, Bound<'py, PyAny>);

fn selector((finding, classification, choice): Selector) -> FindingSelector {
    FindingSelector {
        finding,
        classification,
        choice,
    }
}

fn constraint<'a, 'py>(
    types: &'a Types<'py>,
    (kind, allowed, min, max): ConstraintFields<'py>,
) -> PyResult<Constraint<Node<'a, 'py>>> {
    Ok(match kind.as_str() {
        "allowed_values" => {
            Constraint::Allowed(allowed.into_iter().map(|value| types.wrap(value)).collect())
        }
        "non_empty_string" => Constraint::NonEmptyText,
        "non_empty_string_list" => Constraint::NonEmptyTextList,
        "number_range" => Constraint::NumberRange { min, max },
        _ => return Err(PyValueError::new_err("unknown concept value constraint")),
    })
}

fn status_name(value: Status) -> &'static str {
    match value {
        Status::Missing => "missing",
        Status::Unknown => "unknown",
        Status::Invalid => "invalid",
        Status::Present => "present",
        Status::Undetermined => "undetermined",
    }
}

fn unpack<'py>(py: Python<'py>, value: Option<Node<'_, 'py>>) -> (bool, Bound<'py, PyAny>) {
    match value {
        Some(value) => (true, value.value),
        None => (false, py.None().into_bound(py)),
    }
}

#[pyfunction]
fn coverage_path_value<'py>(
    value: Bound<'py, PyAny>,
    path: Vec<String>,
) -> PyResult<(bool, Bound<'py, PyAny>)> {
    let py = value.py();
    let types = Types::new(py)?;
    Ok(unpack(py, super::path_value(types.wrap(value), &path)?))
}

#[pyfunction]
fn coverage_indexed_mappings(value: Bound<'_, PyAny>) -> PyResult<Vec<(usize, Bound<'_, PyAny>)>> {
    let types = Types::new(value.py())?;
    Ok(super::indexed_mappings(types.wrap(value))?
        .into_iter()
        .map(|(index, value)| (index, value.value))
        .collect())
}

#[pyfunction]
fn coverage_selected_values(
    payload: Bound<'_, PyAny>,
    selection: Selector,
    path: Vec<String>,
) -> PyResult<Vec<SelectedEvidence<'_>>> {
    let py = payload.py();
    let types = Types::new(py)?;
    Ok(
        super::selected_finding_values(&types.wrap(payload), &selector(selection), &path)?
            .into_iter()
            .map(|item| {
                let (exists, value) = unpack(py, item.value);
                (item.path, exists, value)
            })
            .collect(),
    )
}

#[pyfunction]
fn coverage_values_status<'py>(
    py: Python<'py>,
    entries: Vec<(bool, Bound<'py, PyAny>)>,
    constraints: ConstraintFields<'py>,
) -> PyResult<&'static str> {
    let types = Types::new(py)?;
    let values: Vec<_> = entries
        .into_iter()
        .map(|(exists, value)| exists.then(|| types.wrap(value)))
        .collect();
    Ok(status_name(super::values_status(
        &values,
        &constraint(&types, constraints)?,
    )?))
}

#[pyfunction]
fn coverage_concept_status<'py>(
    payload: Bound<'py, PyAny>,
    fields: ConceptFields<'py>,
) -> PyResult<(&'static str, Vec<Vec<String>>)> {
    let (not_applicable, validators, evidence_path, value_path, selection, constraints) = fields;
    let types = Types::new(payload.py())?;
    let coverage = super::concept_coverage(
        types.wrap(payload),
        Concept {
            not_applicable,
            validators,
            evidence_path,
            value_path,
            selector: selection.map(selector),
            constraint: constraint(&types, constraints)?,
        },
    )?;
    Ok((status_name(coverage.status), coverage.evidence_paths))
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(coverage_path_value, module)?)?;
    module.add_function(wrap_pyfunction!(coverage_indexed_mappings, module)?)?;
    module.add_function(wrap_pyfunction!(coverage_selected_values, module)?)?;
    module.add_function(wrap_pyfunction!(coverage_values_status, module)?)?;
    module.add_function(wrap_pyfunction!(coverage_concept_status, module)?)?;
    Ok(())
}
