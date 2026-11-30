//! Native operations for the lx-dtypes package.
//!
//! The module tree mirrors the upstream `lx_dtypes` Python package: each Rust
//! module ports the Python module of the same path (`snake_case` file names,
//! `mod.rs` for packages).

pub mod evaluation;
pub mod knowledge_bases;
pub mod models;
pub mod package_kinds;
#[cfg(feature = "python")]
mod python;
pub mod utils;

pub use evaluation::numeric::{classify, rules_digest};
pub use models::contracts::numeric_classification::{validate_partition, Interval, Rule};
pub use package_kinds::infer_package_kind;
pub mod package_archive;
pub mod yaml_parser;
