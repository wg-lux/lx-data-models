use std::collections::{HashMap, HashSet};

use super::condition::{
    python_whitespace, Classifications, Condition, ConditionMatch, NumericOverflow, Scalar,
    ScalarKind,
};

#[derive(Debug, Default)]
pub struct Occurrence {
    pub finding: String,
    pub classifications: Classifications,
    pub interventions: HashSet<String>,
    pub classification_units: HashMap<String, HashSet<String>>,
}

impl Occurrence {
    fn values(&self, classification: &str) -> &[Scalar] {
        self.classifications
            .get(classification)
            .map_or(&[], Vec::as_slice)
    }

    fn has_unit(&self, classification: &str, unit: &str) -> bool {
        self.classification_units
            .get(classification)
            .is_some_and(|units| units.contains(unit))
    }
}

#[derive(Debug)]
pub struct Requirement {
    pub kind: String,
    pub name: String,
    pub choice_names: Vec<String>,
    pub classification: Option<String>,
}

#[derive(Debug, Default)]
pub struct ClassificationInput {
    pub descriptor_types: HashSet<String>,
    pub descriptor_free_choices: HashSet<String>,
    pub choice_names: HashSet<String>,
}

impl ClassificationInput {
    fn is_complete(&self, values: &[Scalar]) -> bool {
        if self.descriptor_types.is_empty() {
            return !values.is_empty();
        }
        let accepts_text =
            self.descriptor_types.contains("text") || self.descriptor_types.contains("selection");
        values.iter().any(|value| match value.kind {
            ScalarKind::Text => {
                let trimmed = value.text.trim_matches(python_whitespace);
                self.descriptor_free_choices.contains(&value.text)
                    || (accepts_text && !trimmed.is_empty() && !self.choice_names.contains(trimmed))
            }
            ScalarKind::Integer | ScalarKind::Float => self.descriptor_types.contains("numeric"),
            ScalarKind::Boolean(_) => self.descriptor_types.contains("boolean"),
            ScalarKind::Other => false,
        })
    }
}

#[derive(Debug)]
pub enum Target {
    Finding,
    Classification(String, ClassificationInput),
    Intervention(String),
    Unit {
        classification: String,
        name: String,
    },
}

impl Target {
    fn present(&self, occurrence: &Occurrence, complete: bool) -> bool {
        match self {
            Self::Finding => true,
            Self::Classification(classification, hint) => {
                let values = occurrence.values(classification);
                if complete {
                    hint.is_complete(values)
                } else {
                    !values.is_empty()
                }
            }
            Self::Intervention(name) => occurrence.interventions.contains(name),
            Self::Unit {
                classification,
                name,
            } => occurrence.has_unit(classification, name),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Operator {
    Exists,
    Missing,
    Condition,
    Unsupported,
}

pub struct Rule<'a> {
    pub finding: &'a str,
    pub operator: Operator,
    pub target: Target,
    pub optional: bool,
    pub per_occurrence: bool,
    pub condition: Option<Condition>,
    pub requirements: Vec<Requirement>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Violation {
    FindingAbsent,
    TargetAbsent(Option<usize>),
    TargetPresent,
    InvalidCondition,
    UnsupportedOperator,
    ConditionDataMissing {
        occurrence: usize,
        classifications: Vec<String>,
    },
    RequirementsMissing {
        occurrence: usize,
        references: Vec<String>,
        classifications: Vec<String>,
    },
}

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Evaluation {
    pub matched: usize,
    pub triggered: usize,
    pub violations: Vec<Violation>,
}

#[derive(Debug, Default)]
pub struct Ledger {
    occurrences: HashMap<String, Vec<Occurrence>>,
}

impl Ledger {
    pub fn new(occurrences: impl IntoIterator<Item = Occurrence>) -> Self {
        let mut by_finding: HashMap<String, Vec<Occurrence>> = HashMap::new();
        for occurrence in occurrences {
            by_finding
                .entry(occurrence.finding.clone())
                .or_default()
                .push(occurrence);
        }
        Self {
            occurrences: by_finding,
        }
    }

    pub fn missing_references(
        &self,
        requirements: &[Requirement],
        occurrence: &Occurrence,
    ) -> Vec<String> {
        let mut missing = Vec::new();
        for requirement in requirements {
            let name = &requirement.name;
            let classification = requirement.classification.as_deref();
            let present = match requirement.kind.as_str() {
                "classification" => !occurrence.values(name).is_empty(),
                "classification_choice" => {
                    let matches = |values: &[Scalar]| {
                        values.iter().any(|value| {
                            value.text == *name || requirement.choice_names.contains(&value.text)
                        })
                    };
                    if let Some(classification) = classification {
                        matches(occurrence.values(classification))
                    } else {
                        occurrence
                            .classifications
                            .values()
                            .any(|values| matches(values))
                    }
                }
                "finding" => self.occurrences.contains_key(name),
                "intervention" => occurrence.interventions.contains(name),
                "unit" => occurrence.has_unit(classification.unwrap_or_default(), name),
                _ => continue,
            };
            if !present {
                let reference = if requirement.kind == "classification_choice" {
                    let mut unique = HashSet::new();
                    requirement
                        .choice_names
                        .iter()
                        .chain([name])
                        .filter(|name| unique.insert(*name))
                        .map(String::as_str)
                        .collect::<Vec<_>>()
                        .join("|")
                } else {
                    name.clone()
                };
                missing.push(format!("{}:{reference}", requirement.kind));
            }
        }
        missing
    }

    pub fn evaluate(&self, rule: &Rule<'_>) -> Result<Evaluation, NumericOverflow> {
        let occurrences = self
            .occurrences
            .get(rule.finding)
            .map_or(&[][..], Vec::as_slice);
        let mut result = Evaluation {
            matched: occurrences.len(),
            ..Evaluation::default()
        };
        let classification = matches!(rule.target, Target::Classification(..));
        match rule.operator {
            Operator::Exists if classification && occurrences.is_empty() => {
                if !rule.optional {
                    result.violations.push(Violation::FindingAbsent);
                }
            }
            Operator::Exists if classification && rule.per_occurrence => {
                result
                    .violations
                    .extend(occurrences.iter().enumerate().filter_map(|(index, item)| {
                        (!rule.target.present(item, true))
                            .then_some(Violation::TargetAbsent(Some(index)))
                    }));
            }
            Operator::Exists => {
                if !occurrences
                    .iter()
                    .any(|item| rule.target.present(item, true))
                {
                    result.violations.push(Violation::TargetAbsent(None));
                }
            }
            Operator::Missing => {
                if occurrences
                    .iter()
                    .any(|item| rule.target.present(item, false))
                {
                    result.violations.push(Violation::TargetPresent);
                }
            }
            Operator::Unsupported => result.violations.push(Violation::UnsupportedOperator),
            Operator::Condition => {
                let Some(condition) = &rule.condition else {
                    result.violations.push(Violation::InvalidCondition);
                    return Ok(result);
                };
                if classification && occurrences.is_empty() {
                    result.violations.push(Violation::FindingAbsent);
                }
                for (occurrence, item) in occurrences.iter().enumerate() {
                    match condition.evaluate(&item.classifications)? {
                        ConditionMatch::Unmatched => (),
                        ConditionMatch::Missing(classifications) => {
                            result.violations.push(Violation::ConditionDataMissing {
                                occurrence,
                                classifications,
                            });
                        }
                        ConditionMatch::Matched => {
                            result.triggered += 1;
                            let references = self.missing_references(&rule.requirements, item);
                            let classifications = if matches!(rule.target, Target::Finding) {
                                rule.requirements
                                    .iter()
                                    .filter_map(|reference| {
                                        let name = reference
                                            .classification
                                            .as_deref()?
                                            .trim_matches(python_whitespace);
                                        (!name.is_empty() && item.values(name).is_empty())
                                            .then(|| name.to_owned())
                                    })
                                    .collect()
                            } else {
                                Vec::new()
                            };
                            if !rule.target.present(item, false)
                                || !references.is_empty()
                                || !classifications.is_empty()
                            {
                                result.violations.push(Violation::RequirementsMissing {
                                    occurrence,
                                    references,
                                    classifications,
                                });
                            }
                        }
                    }
                }
            }
        }
        Ok(result)
    }
}
