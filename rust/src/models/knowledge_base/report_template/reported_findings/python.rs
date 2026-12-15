//! CPython shape and scalar operations for runtime finding normalization.

use pyo3::prelude::*;
use pyo3::types::{PyBool, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple};

use super::{Buckets, Classifications, Kind, Value};

struct Types<'py> {
    mapping: Bound<'py, PyAny>,
    sequence: Bound<'py, PyAny>,
    enumeration: Bound<'py, PyAny>,
}

impl<'py> Types<'py> {
    fn new(py: Python<'py>) -> PyResult<Self> {
        let collections = py.import("collections.abc")?;
        let enumeration = py.import("enum")?;
        Ok(Self {
            mapping: collections.getattr("Mapping")?,
            sequence: collections.getattr("Sequence")?,
            enumeration: enumeration.getattr("Enum")?,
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

struct RecursionGuard<'py>(Python<'py>);

impl Drop for RecursionGuard<'_> {
    fn drop(&mut self) {
        // SAFETY: The GIL token is retained and every successful enter has one guard.
        let _gil = self.0;
        unsafe { pyo3::ffi::Py_LeaveRecursiveCall() }
    }
}

impl<'py> Value for Node<'_, 'py> {
    type Error = PyErr;
    type RecursionGuard = RecursionGuard<'py>;

    fn enter_identifier(&self) -> PyResult<Self::RecursionGuard> {
        let py = self.value.py();
        // SAFETY: The GIL is held and the context points at a NUL-terminated literal.
        let exceeded = unsafe {
            pyo3::ffi::Py_EnterRecursiveCall(c" while normalizing a finding identifier".as_ptr())
        };
        if exceeded != 0 {
            Err(PyErr::fetch(py))
        } else {
            Ok(RecursionGuard(py))
        }
    }

    fn is_null(&self) -> bool {
        self.value.is_none()
    }

    fn kind(&self) -> PyResult<Kind> {
        let value = &self.value;
        Ok(if value.is_none() {
            Kind::Null
        } else if value.is_instance_of::<PyString>() {
            Kind::Text
        } else if value.is_instance_of::<PyInt>()
            || value.is_instance_of::<PyFloat>()
            || value.is_instance_of::<PyBool>()
        {
            Kind::Number
        } else if value.is_instance(&self.types.mapping)? {
            Kind::Mapping
        } else if value.is_instance_of::<PyList>() {
            Kind::List
        } else {
            Kind::Other
        })
    }

    fn enum_value(&self) -> PyResult<Option<Self>> {
        if !self.value.is_instance(&self.types.enumeration)? {
            return Ok(None);
        }
        Ok(Some(self.types.wrap(self.value.getattr("value")?)))
    }

    fn string(&self, strip: bool) -> PyResult<String> {
        if !strip {
            return self.value.str()?.extract();
        }
        if self.value.is_instance_of::<PyString>() {
            return self.value.call_method0("strip")?.extract();
        }
        self.value.str()?.call_method0("strip")?.extract()
    }

    fn is_empty_string_or_null(&self) -> PyResult<bool> {
        let py = self.value.py();
        let empty = PyString::new(py, "").into_any();
        PyTuple::new(py, [py.None().into_bound(py), empty])?.contains(&self.value)
    }

    fn is_sequence(&self) -> PyResult<bool> {
        self.value.is_instance(&self.types.sequence)
    }

    fn is_truthy(&self) -> PyResult<bool> {
        self.value.is_truthy()
    }

    fn elements(&self) -> PyResult<impl Iterator<Item = PyResult<Self>>> {
        let types = self.types;
        Ok(self
            .value
            .try_iter()?
            .map(move |item| item.map(|item| types.wrap(item))))
    }

    fn entries(&self) -> PyResult<impl Iterator<Item = PyResult<(Self, Self)>>> {
        let types = self.types;
        Ok(self
            .value
            .call_method0("items")?
            .try_iter()?
            .map(move |entry| {
                let (name, value): (Bound<'_, PyAny>, Bound<'_, PyAny>) = entry?.extract()?;
                Ok((types.wrap(name), types.wrap(value)))
            }))
    }

    fn contains(&self, key: &str) -> PyResult<bool> {
        self.value.contains(key)
    }

    fn get(&self, key: &str) -> PyResult<Self> {
        Ok(self.types.wrap(self.value.call_method1("get", (key,))?))
    }

    fn text(&self, value: String) -> Self {
        self.types
            .wrap(PyString::new(self.value.py(), &value).into_any())
    }

    fn present(&self) -> Self {
        self.types
            .wrap(PyBool::new(self.value.py(), true).to_owned().into_any())
    }
}

fn values_dict<'py>(
    py: Python<'py>,
    values: Buckets<Node<'_, 'py>>,
) -> PyResult<Bound<'py, PyDict>> {
    let dict = PyDict::new(py);
    for (name, values) in values {
        dict.set_item(
            name,
            PyList::new(py, values.into_iter().map(|value| value.value))?,
        )?;
    }
    Ok(dict)
}

fn units_dict(py: Python<'_>, units: Buckets<String>) -> PyResult<Bound<'_, PyDict>> {
    let dict = PyDict::new(py);
    for (name, units) in units {
        dict.set_item(name, units)?;
    }
    Ok(dict)
}

type NormalizedClassifications<'py> = (Bound<'py, PyDict>, Bound<'py, PyDict>);

fn classifications<'py>(
    py: Python<'py>,
    classifications: Classifications<Node<'_, 'py>>,
) -> PyResult<NormalizedClassifications<'py>> {
    Ok((
        values_dict(py, classifications.values)?,
        units_dict(py, classifications.units)?,
    ))
}

#[pyfunction]
fn finding_as_str_list(value: Bound<'_, PyAny>) -> PyResult<Vec<Bound<'_, PyAny>>> {
    let types = Types::new(value.py())?;
    Ok(super::as_str_list(&types.wrap(value))?
        .into_iter()
        .map(|item| item.value)
        .collect())
}

#[pyfunction]
fn normalize_finding_identifier(value: Bound<'_, PyAny>) -> PyResult<String> {
    let types = Types::new(value.py())?;
    super::normalize_identifier(&types.wrap(value))
}

#[pyfunction]
fn normalize_finding_interventions(value: Bound<'_, PyAny>) -> PyResult<Vec<String>> {
    let types = Types::new(value.py())?;
    super::normalize_interventions(&types.wrap(value))
}

#[pyfunction]
fn normalize_finding_classifications(
    value: Bound<'_, PyAny>,
) -> PyResult<NormalizedClassifications<'_>> {
    let py = value.py();
    let types = Types::new(py)?;
    classifications(py, super::normalize_classifications(&types.wrap(value))?)
}

#[pyfunction]
fn normalize_reported_findings(payload: Bound<'_, PyAny>) -> PyResult<Vec<Bound<'_, PyDict>>> {
    let py = payload.py();
    let types = Types::new(py)?;
    super::normalize_reported_findings(&types.wrap(payload))?
        .into_iter()
        .map(|item| {
            let dict = PyDict::new(py);
            let (values, units) = classifications(py, item.classifications)?;
            dict.set_item("finding", item.finding)?;
            dict.set_item("classifications", values)?;
            dict.set_item("classification_units", units)?;
            dict.set_item("interventions", item.interventions)?;
            Ok(dict)
        })
        .collect()
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(finding_as_str_list, module)?)?;
    module.add_function(wrap_pyfunction!(normalize_finding_identifier, module)?)?;
    module.add_function(wrap_pyfunction!(normalize_finding_interventions, module)?)?;
    module.add_function(wrap_pyfunction!(normalize_finding_classifications, module)?)?;
    module.add_function(wrap_pyfunction!(normalize_reported_findings, module)?)?;
    Ok(())
}
