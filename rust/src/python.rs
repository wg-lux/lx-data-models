//! The `lx_dtypes._rust_core` extension module.

use std::collections::{BTreeMap, HashSet};

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

use crate::evaluation::numeric;
use crate::models::contracts::numeric_classification::{self, Interval, Rule};
use crate::package_kinds;

type RuleFields = (String, f64, Option<f64>, bool, bool);

fn interval(
    lower: f64,
    upper: Option<f64>,
    lower_inclusive: bool,
    upper_inclusive: bool,
) -> Interval {
    Interval {
        lower,
        upper,
        lower_inclusive,
        upper_inclusive,
    }
}

fn borrow_rules(fields: &[RuleFields]) -> Vec<Rule<'_>> {
    fields
        .iter()
        .map(
            |(choice, lower, upper, lower_inclusive, upper_inclusive)| Rule {
                choice,
                interval: interval(*lower, *upper, *lower_inclusive, *upper_inclusive),
            },
        )
        .collect()
}

#[pyfunction]
#[pyo3(signature = (lower, upper, lower_inclusive, upper_inclusive))]
fn validate_interval(
    lower: f64,
    upper: Option<f64>,
    lower_inclusive: bool,
    upper_inclusive: bool,
) -> PyResult<()> {
    interval(lower, upper, lower_inclusive, upper_inclusive)
        .validate()
        .map_err(PyValueError::new_err)
}

#[pyfunction]
fn validate_partition(rules: Vec<RuleFields>) -> PyResult<()> {
    numeric_classification::validate_partition(&borrow_rules(&rules)).map_err(PyValueError::new_err)
}

#[pyfunction]
fn classify(value: f64, whole_number: bool, rules: Vec<RuleFields>) -> PyResult<usize> {
    numeric::classify(value, whole_number, &borrow_rules(&rules)).map_err(PyValueError::new_err)
}

/// Endpoints from an already validated partition. Python retains labels and provenance.
#[pyclass(frozen, module = "lx_dtypes._rust_core")]
struct NumericPartition {
    intervals: Vec<Interval>,
    whole_number: bool,
}

#[pymethods]
impl NumericPartition {
    #[new]
    fn new(fields: Vec<(f64, Option<f64>, bool, bool)>, whole_number: bool) -> Self {
        Self {
            intervals: fields
                .into_iter()
                .map(|(l, u, li, ui)| interval(l, u, li, ui))
                .collect(),
            whole_number,
        }
    }

    fn classify_many(&self, py: Python<'_>, values: Vec<f64>) -> PyResult<Vec<usize>> {
        py.detach(|| {
            values
                .into_iter()
                .map(|value| {
                    numeric::classify_by(value, self.whole_number, &self.intervals, |i| *i)
                })
                .collect::<Result<Vec<_>, _>>()
        })
        .map_err(PyValueError::new_err)
    }
}

#[pyfunction]
fn rules_digest(json: &[u8]) -> String {
    numeric::rules_digest(json)
}

#[pyfunction]
fn infer_package_kind(
    counts: BTreeMap<String, usize>,
    triggers: HashSet<String>,
    groups: Vec<(String, HashSet<String>)>,
) -> (Option<String>, String) {
    let (kind, reason) = package_kinds::infer_package_kind(&counts, &triggers, &groups);
    (kind.map(str::to_owned), reason)
}

#[pymodule]
fn _rust_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(validate_interval, module)?)?;
    module.add_function(wrap_pyfunction!(validate_partition, module)?)?;
    module.add_function(wrap_pyfunction!(classify, module)?)?;
    module.add_class::<NumericPartition>()?;
    module.add_function(wrap_pyfunction!(rules_digest, module)?)?;
    module.add_function(wrap_pyfunction!(infer_package_kind, module)?)?;
    crate::models::knowledge_base::validators::validator_runtime::python::register(module)?;
    crate::models::knowledge_base::report_template::report_concept_coverage_builder::python::register(module)?;
    crate::models::interface::data_loader::python::register(module)?;
    crate::package_archive::python::register(module)?;
    crate::models::contracts::time::python::register(module)?;
    crate::models::contracts::time_reference::python::register(module)?;
    crate::models::contracts::video_segment_timeline::python::register(module)?;
    crate::models::contracts::fhir_clinical::python::register(module)?;
    crate::models::contracts::german_fhir::python::register(module)?;
    crate::models::knowledge_base::report_template::report_template_graph::python::register(
        module,
    )?;
    crate::models::knowledge_base::report_template::reported_findings::python::register(module)?;
    crate::yaml_parser::python::register(module)?;
    crate::models::contracts::knowledge_base::python::register(module)?;
    crate::knowledge_bases::python::register(module)
}
