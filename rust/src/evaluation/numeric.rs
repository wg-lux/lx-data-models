//! Numeric classification evaluation (`lx_dtypes/evaluation/numeric.py`).

use sha2::{Digest, Sha256};

use crate::models::contracts::numeric_classification::{Interval, Rule};

/// Resolve the index of the matching rule of a previously validated partition.
pub fn classify(value: f64, whole_number: bool, rules: &[Rule<'_>]) -> Result<usize, &'static str> {
    classify_by(value, whole_number, rules, |rule| rule.interval)
}

pub(crate) fn classify_by<T>(
    value: f64,
    whole_number: bool,
    rules: &[T],
    interval_of: impl Fn(&T) -> Interval,
) -> Result<usize, &'static str> {
    const OUTSIDE: &str = "measurement is outside the classification domain";
    if !value.is_finite() {
        return Err(OUTSIDE);
    }
    if whole_number && value.fract() != 0.0 {
        return Err("this rule set requires a whole-number measurement; no rounding is applied");
    }
    let first = interval_of(rules.first().ok_or(OUTSIDE)?);
    if value < first.lower || (value == first.lower && !first.lower_inclusive) {
        return Err(OUTSIDE);
    }
    let index = rules.partition_point(|rule| {
        let interval = interval_of(rule);
        interval
            .upper
            .is_some_and(|upper| value > upper || (value == upper && !interval.upper_inclusive))
    });
    (index < rules.len()).then_some(index).ok_or(OUTSIDE)
}

/// Hash the exact UTF-8 JSON supplied by the contract serializer.
pub fn rules_digest(json: &[u8]) -> String {
    format!("{:x}", Sha256::digest(json))
}
