//! Exact clock readings and signed offsets between recorded anchors.

#[cfg(feature = "python")]
pub(crate) mod python;

use num_bigint::BigInt;
use num_rational::BigRational;
use std::fmt;

const SECONDS_PER_DAY: i64 = 86_400;
const MICROSECONDS_PER_SECOND: i64 = 1_000_000;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ZeroDenominator(BigInt);

impl fmt::Display for ZeroDenominator {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "Fraction({}, 0)", self.0)
    }
}

impl std::error::Error for ZeroDenominator {}

/// An exact fraction with Python's zero-denominator failure semantics.
pub fn fraction(numerator: BigInt, denominator: BigInt) -> Result<BigRational, ZeroDenominator> {
    ensure_nonzero_denominator(&numerator, &denominator)?;
    Ok(BigRational::new(numerator, denominator))
}

pub(crate) fn ensure_nonzero_denominator(
    numerator: &BigInt,
    denominator: &BigInt,
) -> Result<(), ZeroDenominator> {
    if denominator.bits() == 0 {
        Err(ZeroDenominator(numerator.clone()))
    } else {
        Ok(())
    }
}

/// A tick count multiplied by the rational duration of one tick.
pub fn tick_seconds(
    ticks: &BigInt,
    time_base_num: &BigInt,
    time_base_den: BigInt,
) -> Result<BigRational, ZeroDenominator> {
    fraction(ticks * time_base_num, time_base_den)
}

/// A UTC difference from the Unix epoch expressed as Python timedelta parts.
pub fn examination_seconds(days: i64, seconds: i64, microseconds: i64) -> BigRational {
    let numerator =
        (BigInt::from(days) * SECONDS_PER_DAY + seconds) * MICROSECONDS_PER_SECOND + microseconds;
    BigRational::new(numerator, MICROSECONDS_PER_SECOND.into())
}

/// The amount added to the reference clock reading to reach the target reading.
pub fn offset_seconds(target: BigRational, reference: BigRational) -> BigRational {
    target - reference
}
