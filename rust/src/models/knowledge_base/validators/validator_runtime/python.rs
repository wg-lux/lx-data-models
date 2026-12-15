//! Convert the Python ledger and typed validator models to Rust inputs.

use std::collections::{HashMap, HashSet};

use pyo3::exceptions::{PyOverflowError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyFloat, PyInt, PyString};

use super::{
    evaluate_examinations, ClassificationInput, Classifications, Clause, Condition,
    ExaminationDependencies, ExaminationIssue, Ledger, NumericOverflow, Occurrence, Operator,
    Requirement, Rule, Scalar, ScalarKind, Target, Violation,
};

type WireClassifications<'py> = HashMap<String, Vec<Bound<'py, PyAny>>>;
type WireClause<'py> = (String, String, Vec<Bound<'py, PyAny>>);
type WireRequirement = (String, String, Vec<String>, Option<String>);
type WireCondition<'py> = (
    Vec<WireClause<'py>>,
    Vec<WireClause<'py>>,
    Vec<WireRequirement>,
);
type WireHint = (HashSet<String>, HashSet<String>, HashSet<String>);
type WireTarget = (String, Option<String>, Option<String>, Option<WireHint>);

type WireViolation = (&'static str, Option<usize>, Vec<String>, Vec<String>);
type WireEvaluation = (usize, usize, Vec<WireViolation>);

#[derive(FromPyObject)]
#[pyo3(from_item_all)]
struct WireOccurrence<'py> {
    finding: String,
    classifications: WireClassifications<'py>,
    interventions: Vec<String>,
    classification_units: HashMap<String, Vec<String>>,
}

fn scalar(value: &Bound<'_, PyAny>) -> PyResult<Scalar> {
    let py = value.py();
    let text = value.str()?.extract()?;
    let (kind, number) = if value.is_instance_of::<PyBool>() {
        (ScalarKind::Boolean(value.extract()?), Ok(None))
    } else if value.is_instance_of::<PyInt>() {
        let number = match value.extract::<f64>() {
            Ok(number) => Ok(Some(number)),
            Err(error) if error.is_instance_of::<PyOverflowError>(py) => Err(NumericOverflow),
            Err(error) => return Err(error),
        };
        (ScalarKind::Integer, number)
    } else if value.is_instance_of::<PyFloat>() {
        (ScalarKind::Float, Ok(Some(value.extract()?)))
    } else if value.is_instance_of::<PyString>() {
        // Use CPython's conversion for Unicode decimal digits, spelling and rounding.
        let number = match py
            .get_type::<PyFloat>()
            .call1((value.call_method0("strip")?,))
        {
            Ok(number) => Some(number.extract()?),
            Err(error) if error.is_instance_of::<PyValueError>(py) => None,
            Err(error) => return Err(error),
        };
        (ScalarKind::Text, Ok(number))
    } else {
        (ScalarKind::Other, Ok(None))
    };
    Ok(Scalar { kind, text, number })
}

fn classifications(fields: WireClassifications<'_>) -> PyResult<Classifications> {
    fields
        .into_iter()
        .map(|(name, values)| {
            let values = values.iter().map(scalar).collect::<PyResult<_>>()?;
            Ok((name, values))
        })
        .collect()
}

impl WireOccurrence<'_> {
    fn into_occurrence(self) -> PyResult<Occurrence> {
        Ok(Occurrence {
            finding: self.finding,
            classifications: classifications(self.classifications)?,
            interventions: self.interventions.into_iter().collect(),
            classification_units: self
                .classification_units
                .into_iter()
                .map(|(name, units)| (name, units.into_iter().collect()))
                .collect(),
        })
    }
}

fn clause((classification, comparator, expected): WireClause<'_>) -> PyResult<Clause> {
    Ok(Clause {
        classification,
        comparator,
        expected: expected.iter().map(scalar).collect::<PyResult<_>>()?,
    })
}

fn requirements(fields: Vec<WireRequirement>) -> Vec<Requirement> {
    fields
        .into_iter()
        .map(|(kind, name, choice_names, classification)| Requirement {
            kind,
            name,
            choice_names,
            classification,
        })
        .collect()
}

fn condition(
    (any, all, references): WireCondition<'_>,
) -> PyResult<(Option<Condition>, Vec<Requirement>)> {
    let convert_group = |group: Vec<WireClause<'_>>| {
        group
            .into_iter()
            .filter(|(classification, _, expected)| {
                !classification.is_empty() && !expected.is_empty()
            })
            .map(clause)
            .collect::<PyResult<_>>()
    };
    Ok((
        Some(Condition {
            any: convert_group(any)?,
            all: convert_group(all)?,
        }),
        requirements(references),
    ))
}

fn numeric_overflow(_: NumericOverflow) -> PyErr {
    PyOverflowError::new_err("int too large to convert to float")
}

fn violation(item: Violation) -> WireViolation {
    match item {
        Violation::FindingAbsent => ("finding_absent", None, vec![], vec![]),
        Violation::TargetAbsent(index) => ("target_absent", index, vec![], vec![]),
        Violation::TargetPresent => ("target_present", None, vec![], vec![]),
        Violation::InvalidCondition => ("invalid_condition", None, vec![], vec![]),
        Violation::UnsupportedOperator => ("unsupported_operator", None, vec![], vec![]),
        Violation::ConditionDataMissing {
            occurrence,
            classifications,
        } => (
            "condition_data_missing",
            Some(occurrence),
            vec![],
            classifications,
        ),
        Violation::RequirementsMissing {
            occurrence,
            references,
            classifications,
        } => (
            "requirements_missing",
            Some(occurrence),
            references,
            classifications,
        ),
    }
}

#[pyclass(module = "lx_dtypes._rust_core", frozen)]
struct RuntimeLedger {
    ledger: Ledger,
}

#[pymethods]
impl RuntimeLedger {
    #[new]
    fn new(occurrences: Vec<WireOccurrence<'_>>) -> PyResult<Self> {
        let occurrences = occurrences
            .into_iter()
            .map(WireOccurrence::into_occurrence)
            .collect::<PyResult<Vec<_>>>()?;
        Ok(Self {
            ledger: Ledger::new(occurrences),
        })
    }

    #[pyo3(signature = (finding, operator, target, optional, per_occurrence, condition_fields))]
    fn evaluate(
        &self,
        finding: &str,
        operator: &str,
        target: WireTarget,
        optional: bool,
        per_occurrence: bool,
        condition_fields: Option<WireCondition<'_>>,
    ) -> PyResult<WireEvaluation> {
        let target = match target {
            (kind, None, None, None) if kind == "finding" => Target::Finding,
            (
                kind,
                Some(classification),
                None,
                Some((descriptor_types, descriptor_free_choices, choice_names)),
            ) if kind == "classification" => Target::Classification(
                classification,
                ClassificationInput {
                    descriptor_types,
                    descriptor_free_choices,
                    choice_names,
                },
            ),
            (kind, None, Some(name), None) if kind == "intervention" => Target::Intervention(name),
            (kind, Some(classification), Some(name), None) if kind == "unit" => Target::Unit {
                classification,
                name,
            },
            _ => return Err(PyValueError::new_err("invalid runtime validator target")),
        };
        let operator = match operator {
            "exists" => Operator::Exists,
            "missing" => Operator::Missing,
            "condition" => Operator::Condition,
            _ => Operator::Unsupported,
        };
        let (condition, requirements) = condition_fields
            .map(condition)
            .transpose()?
            .unwrap_or_default();
        let evaluation = self
            .ledger
            .evaluate(&Rule {
                finding,
                operator,
                target,
                optional,
                per_occurrence,
                condition,
                requirements,
            })
            .map_err(numeric_overflow)?;
        Ok((
            evaluation.matched,
            evaluation.triggered,
            evaluation.violations.into_iter().map(violation).collect(),
        ))
    }
}

#[pyfunction]
fn evaluate_clause(
    fields: WireClause<'_>,
    values: WireClassifications<'_>,
) -> PyResult<Option<bool>> {
    clause(fields)?
        .evaluate(&classifications(values)?)
        .map_err(numeric_overflow)
}

#[pyfunction]
fn missing_report_requirements(
    references: Vec<WireRequirement>,
    occurrence: WireOccurrence<'_>,
    occurrences: Vec<WireOccurrence<'_>>,
) -> PyResult<Vec<String>> {
    let occurrence = occurrence.into_occurrence()?;
    let ledger = RuntimeLedger::new(occurrences)?;
    Ok(ledger
        .ledger
        .missing_references(&requirements(references), &occurrence))
}

type WireStatuses = Vec<(String, bool)>;
type WireExaminationIssue = (&'static str, String, Vec<String>);
type WireExamination = (WireStatuses, WireStatuses, Vec<WireExaminationIssue>);

#[pyfunction]
fn evaluate_examination_dependencies(
    roots: Vec<String>,
    definitions: HashMap<String, (Vec<String>, Vec<String>)>,
    evaluate_finding: &Bound<'_, PyAny>,
) -> PyResult<Vec<WireExamination>> {
    let definitions = definitions
        .into_iter()
        .map(|(name, (findings, examinations))| {
            (
                name,
                ExaminationDependencies {
                    findings,
                    examinations,
                },
            )
        })
        .collect();
    let results = evaluate_examinations(&roots, &definitions, |name| {
        evaluate_finding.call1((name,))?.extract::<bool>()
    })?;
    Ok(results
        .into_iter()
        .map(|result| {
            let issues = result
                .issues
                .into_iter()
                .map(|issue| match issue {
                    ExaminationIssue::Cycle(cycle) => {
                        let name = cycle.last().cloned().unwrap_or_default();
                        ("cycle", name, cycle)
                    }
                    ExaminationIssue::Unknown(name) => ("unknown", name, vec![]),
                    ExaminationIssue::FailedFinding {
                        validator,
                        dependency,
                    } => ("failed_finding", validator, vec![dependency]),
                    ExaminationIssue::FailedExamination {
                        validator,
                        dependency,
                    } => ("failed_examination", validator, vec![dependency]),
                    ExaminationIssue::FindingIssues(name) => ("finding_issues", name, vec![]),
                })
                .collect();
            (result.findings, result.examinations, issues)
        })
        .collect())
}

pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<RuntimeLedger>()?;
    module.add_function(wrap_pyfunction!(evaluate_examination_dependencies, module)?)?;
    module.add_function(wrap_pyfunction!(evaluate_clause, module)?)?;
    module.add_function(wrap_pyfunction!(missing_report_requirements, module)?)?;
    Ok(())
}
