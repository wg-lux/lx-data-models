//! FHIR R4 clinical bundle reference indexing and relationship validation.

use std::collections::HashMap;
use std::fmt;

#[cfg(feature = "python")]
pub(crate) mod python;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ClinicalResourceKind {
    Patient,
    Observation,
    Condition,
    DiagnosticReport,
    Other,
}

impl ClinicalResourceKind {
    const fn model_name(self) -> &'static str {
        match self {
            Self::Patient => "FhirPatient",
            Self::Observation => "FhirObservation",
            Self::Condition => "FhirCondition",
            Self::DiagnosticReport => "FhirDiagnosticReport",
            Self::Other => "FHIR resource",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ReferenceError {
    DuplicateTarget,
    Unresolved,
    WrongType(ClinicalResourceKind),
    DifferentPatients,
}

impl fmt::Display for ReferenceError {
    fn fmt(&self, output: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::DuplicateTarget => write!(output, "Duplicate FHIR reference target"),
            Self::Unresolved => write!(output, "Unresolved FHIR reference"),
            Self::WrongType(expected) => {
                write!(
                    output,
                    "FHIR reference target has wrong type; expected {}",
                    expected.model_name()
                )
            }
            Self::DifferentPatients => {
                write!(
                    output,
                    "DiagnosticReport and Observation reference different patients"
                )
            }
        }
    }
}

impl std::error::Error for ReferenceError {}

/// Build an ordered alias index from the aliases attached to each entry.
/// Repeating an alias in a single entry is harmless.
pub fn index_references<T: AsRef<[String]>>(
    entry_aliases: &[T],
) -> Result<Vec<(&str, usize)>, ReferenceError> {
    let mut seen = HashMap::new();
    let mut index = Vec::new();
    for (position, entry) in entry_aliases.iter().enumerate() {
        for alias in entry.as_ref() {
            match seen.entry(alias.as_str()) {
                std::collections::hash_map::Entry::Vacant(slot) => {
                    slot.insert(position);
                    index.push((alias.as_str(), position));
                }
                std::collections::hash_map::Entry::Occupied(slot) if *slot.get() == position => {}
                std::collections::hash_map::Entry::Occupied(_) => {
                    return Err(ReferenceError::DuplicateTarget);
                }
            }
        }
    }
    Ok(index)
}

#[derive(Clone, Copy, Debug)]
pub enum ClinicalResourceLinks<'a> {
    Patient,
    Condition {
        subject: &'a str,
    },
    Observation {
        subject: &'a str,
    },
    DiagnosticReport {
        subject: &'a str,
        results: &'a [String],
    },
    Other,
}

impl ClinicalResourceLinks<'_> {
    pub const fn kind(self) -> ClinicalResourceKind {
        match self {
            Self::Patient => ClinicalResourceKind::Patient,
            Self::Condition { .. } => ClinicalResourceKind::Condition,
            Self::Observation { .. } => ClinicalResourceKind::Observation,
            Self::DiagnosticReport { .. } => ClinicalResourceKind::DiagnosticReport,
            Self::Other => ClinicalResourceKind::Other,
        }
    }
}

/// The same resource identity may be reached through its relative reference or full URL.
#[derive(Clone, Copy, Debug)]
pub struct ClinicalTarget<'a> {
    pub identity: usize,
    pub links: ClinicalResourceLinks<'a>,
}

/// Check that every subject is a patient and each report's observations refer
/// to that same patient. Each bundle entry is checked in its input order.
pub fn validate_links<'a>(
    entries: impl IntoIterator<Item = ClinicalResourceLinks<'a>>,
    index: &HashMap<&str, ClinicalTarget<'a>>,
) -> Result<(), ReferenceError> {
    fn resolve<'a>(
        index: &HashMap<&str, ClinicalTarget<'a>>,
        reference: &str,
        kind: ClinicalResourceKind,
    ) -> Result<ClinicalTarget<'a>, ReferenceError> {
        let resource = index.get(reference).ok_or(ReferenceError::Unresolved)?;
        if resource.links.kind() != kind {
            return Err(ReferenceError::WrongType(kind));
        }
        Ok(*resource)
    }

    use ClinicalResourceKind::{Observation, Patient};
    for entry in entries {
        match entry {
            ClinicalResourceLinks::Observation { subject }
            | ClinicalResourceLinks::Condition { subject } => {
                resolve(index, subject, Patient)?;
            }
            ClinicalResourceLinks::DiagnosticReport { subject, results } => {
                let patient = resolve(index, subject, Patient)?;
                for reference in results {
                    let observation = resolve(index, reference, Observation)?;
                    let ClinicalResourceLinks::Observation { subject } = observation.links else {
                        unreachable!("resolve verifies the resource kind before returning")
                    };
                    if resolve(index, subject, Patient)?.identity != patient.identity {
                        return Err(ReferenceError::DifferentPatients);
                    }
                }
            }
            ClinicalResourceLinks::Patient | ClinicalResourceLinks::Other => {}
        }
    }
    Ok(())
}

/// The required value[x] shape depends on whether the value is on a component
/// or the containing Observation.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ObservationValueContext {
    Component,
    Observation { has_components: bool },
}

pub fn validate_observation_values(
    context: ObservationValueContext,
    extra_fields: &[String],
    has_absent_reason: bool,
    value_fields: &[bool],
) -> Result<(), &'static str> {
    if extra_fields.iter().any(|field| field.starts_with("value")) {
        return Err("Unsupported Observation value[x] in this clinical contract");
    }
    if has_absent_reason {
        return Err("dataAbsentReason requires a supported absent-result contract");
    }
    let count = value_fields.iter().filter(|&&present| present).count();
    match context {
        ObservationValueContext::Component if count != 1 => {
            Err("Observation.component requires exactly one value[x]")
        }
        ObservationValueContext::Observation { .. } if count > 1 => {
            Err("Observation permits at most one top-level value[x]")
        }
        ObservationValueContext::Observation {
            has_components: false,
        } if count == 0 => Err("Observation requires a value[x] or component"),
        _ => Ok(()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn observation_components_require_one_value_without_ignoring_extras() {
        let component = ObservationValueContext::Component;
        let observation = |has_components| ObservationValueContext::Observation { has_components };
        assert_eq!(
            validate_observation_values(component, &[], false, &[true]),
            Ok(())
        );
        assert_eq!(
            validate_observation_values(component, &["valueRange".into()], true, &[]),
            Err("Unsupported Observation value[x] in this clinical contract")
        );
        assert_eq!(
            validate_observation_values(component, &[], true, &[true]),
            Err("dataAbsentReason requires a supported absent-result contract")
        );
        assert_eq!(
            validate_observation_values(component, &[], false, &[]),
            Err("Observation.component requires exactly one value[x]")
        );
        assert_eq!(
            validate_observation_values(observation(true), &[], false, &[true, true]),
            Err("Observation permits at most one top-level value[x]")
        );
        assert_eq!(
            validate_observation_values(observation(false), &[], false, &[]),
            Err("Observation requires a value[x] or component")
        );
        assert_eq!(
            validate_observation_values(observation(true), &[], false, &[]),
            Ok(())
        );
    }

    #[test]
    fn index_distinguishes_a_second_alias_from_a_duplicate_target() {
        let aliases = vec![
            vec![
                "urn:patient".to_owned(),
                "Patient/a".into(),
                "urn:patient".into(),
            ],
            vec!["Patient/b".to_owned()],
        ];
        assert_eq!(
            index_references(&aliases).unwrap(),
            [("urn:patient", 0), ("Patient/a", 0), ("Patient/b", 1)]
        );
        assert_eq!(
            index_references(&[aliases[0].clone(), aliases[0].clone()]),
            Err(ReferenceError::DuplicateTarget)
        );
    }

    #[test]
    fn report_links_compare_patients_reached_through_distinct_aliases() {
        let patient = ClinicalTarget {
            identity: 1,
            links: ClinicalResourceLinks::Patient,
        };
        let observation = ClinicalTarget {
            identity: 3,
            links: ClinicalResourceLinks::Observation {
                subject: "Patient/p",
            },
        };
        let index = HashMap::from([
            ("Patient/p", patient),
            ("urn:uuid:p", patient),
            (
                "Patient/q",
                ClinicalTarget {
                    identity: 2,
                    ..patient
                },
            ),
            ("Observation/a", observation),
        ]);
        let results = [String::from("Observation/a")];
        let report = |subject| ClinicalResourceLinks::DiagnosticReport {
            subject,
            results: &results,
        };
        assert_eq!(validate_links([report("urn:uuid:p")], &index), Ok(()));
        assert_eq!(
            validate_links([report("Patient/q")], &index),
            Err(ReferenceError::DifferentPatients)
        );
        assert_eq!(
            validate_links([report("Observation/a")], &index),
            Err(ReferenceError::WrongType(ClinicalResourceKind::Patient))
        );
        assert_eq!(
            validate_links([report("Patient/missing")], &index),
            Err(ReferenceError::Unresolved)
        );
    }
}
