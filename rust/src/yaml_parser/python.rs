//! The `lx_dtypes._rust_core` extension module.

use std::collections::HashMap;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDate, PyDateTime, PyDelta, PyDict, PyInt, PyList, PyTuple, PyTzInfo};
use pyo3::IntoPyObjectExt;

use super::document::{self, TimeZone, Value};

/// Objects built for anchored nodes, shared by their aliases as in PyYAML.
type Anchors<'py> = HashMap<usize, Bound<'py, PyAny>>;

fn to_python<'py>(
    py: Python<'py>,
    value: Value,
    anchors: &mut Anchors<'py>,
) -> PyResult<Bound<'py, PyAny>> {
    Ok(match value {
        Value::Anchored { id, value } => {
            let object = to_python(py, *value, anchors)?;
            anchors.insert(id, object.clone());
            object
        }
        Value::Alias(id) => anchors
            .get(&id)
            .cloned()
            .ok_or_else(|| PyValueError::new_err("alias precedes its anchor"))?,
        Value::Null => py.None().into_bound(py),
        Value::Bool(flag) => flag.into_bound_py_any(py)?,
        Value::Int(number) => number.into_bound_py_any(py)?,
        Value::BigInt {
            negative,
            radix,
            digits,
        } => {
            let number = py.get_type::<PyInt>().call1((digits, radix))?;
            if negative {
                number.neg()?
            } else {
                number
            }
        }
        Value::Float(number) => number.into_bound_py_any(py)?,
        Value::Str(text) => text.into_bound_py_any(py)?,
        Value::Date { year, month, day } => PyDate::new(py, year, month, day)?.into_any(),
        Value::DateTime {
            year,
            month,
            day,
            hour,
            minute,
            second,
            microsecond,
            tz,
        } => {
            let tzinfo = match tz {
                TimeZone::Naive => None,
                TimeZone::Utc => Some(PyTzInfo::utc(py)?.to_owned()),
                TimeZone::OffsetMinutes(minutes) => {
                    let delta = PyDelta::new(py, 0, minutes * 60, 0, true)?;
                    Some(PyTzInfo::fixed_offset(py, delta)?)
                }
            };
            PyDateTime::new(
                py,
                year,
                month,
                day,
                hour,
                minute,
                second,
                microsecond,
                tzinfo.as_ref(),
            )?
            .into_any()
        }
        Value::Seq(items) => {
            let list = PyList::empty(py);
            for item in items {
                list.append(to_python(py, item, anchors)?)?;
            }
            list.into_any()
        }
        Value::Map(entries) => {
            let dict = PyDict::new(py);
            let count = entries.len();
            for (key, item) in entries {
                // Unhashable keys raise here; the caller then uses PyYAML.
                let key = to_python(py, key, anchors)?;
                dict.set_item(key, to_python(py, item, anchors)?)?;
            }
            // Python may equate distinct YAML keys (e.g. true and 1).
            if dict.len() != count {
                return Err(PyValueError::new_err("duplicate YAML mapping key"));
            }
            dict.into_any()
        }
    })
}

/// Parse one YAML document like `yaml.SafeLoader` with duplicate-key rejection.
///
/// Returns `(value, locations)`, where `locations` holds the 1-based
/// `(line, column)` of each root sequence item, or `None` when the root is not
/// a sequence. Returns `None` instead of a tuple when PyYAML must handle the
/// document: invalid YAML, duplicate keys or anchors, explicit tags, merge keys
/// and the other constructs outside the native subset.
#[pyfunction]
pub(crate) fn yaml_parse_document<'py>(
    py: Python<'py>,
    raw_text: &str,
) -> PyResult<Option<Bound<'py, PyTuple>>> {
    let Ok(parsed) = py.detach(|| document::parse(raw_text)) else {
        return Ok(None);
    };
    let value = match parsed.root {
        Some(root) => match to_python(py, root, &mut Anchors::new()) {
            Ok(value) => value,
            // Values Python rejects (unhashable keys, invalid dates) use PyYAML.
            Err(_) => return Ok(None),
        },
        None => py.None().into_bound(py),
    };
    let locations = match parsed.locations {
        Some(locations) => PyTuple::new(py, locations)?.into_any(),
        None => py.None().into_bound(py),
    };
    Ok(Some(PyTuple::new(py, [value, locations])?))
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(yaml_parse_document, module)?)?;
    Ok(())
}
