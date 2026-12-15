//! Mirrors lx_dtypes/models/contracts/numeric_classification.py and lx_dtypes/evaluation/numeric.py.

use lx_dtypes_core::evaluation::numeric::{classify, rules_digest};
use lx_dtypes_core::models::contracts::numeric_classification::{
    validate_partition, Interval, Rule,
};

fn rule(choice: &str, lower: f64, upper: Option<f64>, lower_inclusive: bool) -> Rule<'_> {
    Rule {
        choice,
        interval: Interval {
            lower,
            upper,
            lower_inclusive,
            upper_inclusive: upper.is_some() && !lower_inclusive,
        },
    }
}

#[test]
fn continuous_boundaries_have_exactly_one_owner() {
    let left_closed = [
        rule("a", -1.0, Some(0.0), false),
        rule("b", 0.0, None, false),
    ];
    let right_closed = [rule("a", -1.0, Some(0.0), true), rule("b", 0.0, None, true)];
    for (rules, boundary) in [(left_closed, 0), (right_closed, 1)] {
        assert_eq!(validate_partition(&rules), Ok(()));
        assert_eq!(classify(-0.0, false, &rules), Ok(boundary));
        assert_eq!(classify(-0.5, false, &rules), Ok(0));
        assert_eq!(classify(0.5, false, &rules), Ok(1));
        assert_eq!(classify(f64::MAX, true, &rules), Ok(1));
        assert!(classify(-2.0, false, &rules).is_err());
        assert!(classify(f64::NAN, false, &rules).is_err());
        assert_eq!(
            classify(0.5, true, &rules),
            Err("this rule set requires a whole-number measurement; no rounding is applied")
        );
    }
}

#[test]
fn invalid_partitions_preserve_distinct_errors() {
    let first = || rule("a", 0.0, Some(1.0), true);
    assert_eq!(
        validate_partition(&[first(), rule("a", 1.0, None, true)]),
        Err("choice names must be unique")
    );
    assert_eq!(
        validate_partition(&[first(), rule("b", 2.0, None, true)]),
        Err("rules must be ordered without gaps or overlaps")
    );
    assert_eq!(
        validate_partition(&[first(), rule("b", 1.0, None, false)]),
        Err("each shared endpoint must belong to exactly one rule")
    );
    assert_eq!(
        validate_partition(&[first()]),
        Err("the last rule must have an unbounded upper endpoint")
    );
    assert_eq!(
        rule("a", 2.0, Some(1.0), true).interval.validate(),
        Err("upper must exceed lower")
    );
}

#[test]
fn rule_hash_uses_the_bytes_as_supplied() {
    assert_eq!(
        rules_digest(b"{}"),
        "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"
    );
    assert_ne!(rules_digest(b"{}"), rules_digest(b"{ }"));
}
