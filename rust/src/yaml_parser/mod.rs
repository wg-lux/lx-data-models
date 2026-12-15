//! Native YAML composition behind `lx_dtypes.utils.parser`.
//!
//! Adapted from the `lx-data-models` native YAML composer, copyright (c) 2025
//! AG-Lux. Distributed under the MIT license in the repository's LICENSE file.
//! The composer declines documents outside its PyYAML-compatible subset so
//! callers can apply their existing SafeLoader fallback.

pub mod document;
#[cfg(feature = "python")]
pub(crate) mod python;
