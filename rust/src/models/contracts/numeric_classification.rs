//! Numeric classification rule contracts (`lx_dtypes/models/contracts/numeric_classification.py`).

use std::collections::HashSet;

/// The endpoints of one classification rule.
#[derive(Clone, Copy, Debug)]
pub struct Interval {
    pub lower: f64,
    pub upper: Option<f64>,
    pub lower_inclusive: bool,
    pub upper_inclusive: bool,
}

impl Interval {
    pub fn validate(self) -> Result<(), &'static str> {
        if !self.lower.is_finite() || self.upper.is_some_and(|upper| !upper.is_finite()) {
            return Err("rule endpoints must be finite");
        }
        match self.upper {
            Some(upper) if upper <= self.lower => Err("upper must exceed lower"),
            None if self.upper_inclusive => Err("an unbounded upper endpoint cannot be inclusive"),
            _ => Ok(()),
        }
    }
}

#[derive(Debug)]
pub struct Rule<'a> {
    pub choice: &'a str,
    pub interval: Interval,
}

pub fn validate_partition(rules: &[Rule<'_>]) -> Result<(), &'static str> {
    let Some(last) = rules.last() else {
        return Err("at least one rule is required");
    };
    for rule in rules {
        rule.interval.validate()?;
    }
    let unique: HashSet<_> = rules.iter().map(|rule| rule.choice).collect();
    if unique.len() != rules.len() {
        return Err("choice names must be unique");
    }
    for pair in rules.windows(2) {
        let (left, right) = (pair[0].interval, pair[1].interval);
        if left.upper != Some(right.lower) {
            return Err("rules must be ordered without gaps or overlaps");
        }
        if left.upper_inclusive == right.lower_inclusive {
            return Err("each shared endpoint must belong to exactly one rule");
        }
    }
    if last.interval.upper.is_some() {
        return Err("the last rule must have an unbounded upper endpoint");
    }
    Ok(())
}
