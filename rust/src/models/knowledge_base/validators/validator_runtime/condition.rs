use std::cmp::Ordering;
use std::collections::{BTreeSet, HashMap};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ScalarKind {
    Text,
    Other,
    Integer,
    Float,
    Boolean(bool),
}

#[derive(Clone, Debug)]
pub struct Scalar {
    pub kind: ScalarKind,
    /// The scalar's representation in the ledger compatibility contract.
    pub text: String,
    /// Numeric coercion, including overflow of a source integer.
    pub number: Result<Option<f64>, NumericOverflow>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct NumericOverflow;

impl Scalar {
    fn equals(&self, other: &Self) -> Result<bool, NumericOverflow> {
        let identical = match (self.kind, other.kind) {
            (ScalarKind::Text, ScalarKind::Text) | (ScalarKind::Integer, ScalarKind::Integer) => {
                self.text == other.text
            }
            (ScalarKind::Boolean(left), ScalarKind::Boolean(right)) => left == right,
            (ScalarKind::Boolean(value), ScalarKind::Integer | ScalarKind::Float) => {
                other.number == Ok(Some(if value { 1.0 } else { 0.0 }))
            }
            (ScalarKind::Integer | ScalarKind::Float, ScalarKind::Boolean(_)) => {
                return other.equals(self);
            }
            _ => false,
        };
        if identical {
            return Ok(true);
        }
        if let (Some(left), Some(right)) = (self.number?, other.number?) {
            return Ok(left == right);
        }
        Ok(self.text == other.text)
    }

    fn compare(&self, other: &Self) -> Result<Option<Ordering>, NumericOverflow> {
        Ok(match (self.number?, other.number?) {
            (Some(left), Some(right)) => left.partial_cmp(&right),
            _ => Some(self.text.cmp(&other.text)),
        })
    }
}

pub type Classifications = HashMap<String, Vec<Scalar>>;

#[derive(Debug)]
pub struct Clause {
    pub classification: String,
    pub comparator: String,
    pub expected: Vec<Scalar>,
}

impl Clause {
    pub fn evaluate(&self, classes: &Classifications) -> Result<Option<bool>, NumericOverflow> {
        let Some(values) = classes.get(&self.classification).filter(|v| !v.is_empty()) else {
            return Ok(None);
        };
        let Some(expected) = self.expected.first() else {
            return Ok(Some(false));
        };
        let comparator = self.comparator.as_str();
        let negative = matches!(comparator, "ne" | "not_in");
        for value in values {
            let matches = match comparator {
                "eq" | "ne" => value.equals(expected)?,
                "gt" => value.compare(expected)? == Some(Ordering::Greater),
                "gte" => matches!(
                    value.compare(expected)?,
                    Some(Ordering::Greater | Ordering::Equal)
                ),
                "lt" => value.compare(expected)? == Some(Ordering::Less),
                "lte" => matches!(
                    value.compare(expected)?,
                    Some(Ordering::Less | Ordering::Equal)
                ),
                "in" | "not_in" => {
                    let mut found = false;
                    for expected in &self.expected {
                        if value.equals(expected)? {
                            found = true;
                            break;
                        }
                    }
                    found
                }
                _ => false,
            };
            if matches {
                return Ok(Some(!negative));
            }
        }
        Ok(Some(negative))
    }
}

#[derive(Debug, Default)]
pub struct Condition {
    pub any: Vec<Clause>,
    pub all: Vec<Clause>,
}

#[derive(Debug, PartialEq, Eq)]
pub(super) enum ConditionMatch {
    Matched,
    Unmatched,
    Missing(Vec<String>),
}

impl Condition {
    pub(super) fn evaluate(
        &self,
        classes: &Classifications,
    ) -> Result<ConditionMatch, NumericOverflow> {
        let evaluate_group = |clauses: &[Clause], desired: bool| {
            let mut matched = false;
            let mut missing = BTreeSet::new();
            for clause in clauses {
                match clause.evaluate(classes)? {
                    Some(value) => matched |= value == desired,
                    None => {
                        missing.insert(clause.classification.clone());
                    }
                }
            }
            Ok::<_, NumericOverflow>((matched, missing))
        };
        let (any_true, any_missing) = evaluate_group(&self.any, true)?;
        let (all_false, all_missing) = evaluate_group(&self.all, false)?;
        if all_false || (!self.any.is_empty() && !any_true && any_missing.is_empty()) {
            return Ok(ConditionMatch::Unmatched);
        }
        let missing: BTreeSet<_> = if any_true {
            all_missing
        } else {
            all_missing.union(&any_missing).cloned().collect()
        };
        if missing.is_empty() {
            Ok(ConditionMatch::Matched)
        } else {
            Ok(ConditionMatch::Missing(missing.into_iter().collect()))
        }
    }
}

pub(super) fn python_whitespace(character: char) -> bool {
    character.is_whitespace() || matches!(character, '\u{1c}'..='\u{1f}')
}
