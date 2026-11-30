//! Packaged knowledge base catalog and immutable YAML content digests.

mod catalog;
mod digest;
#[cfg(feature = "python")]
pub(crate) mod python;

pub use catalog::{
    catalog_violations, Catalog, CatalogError, CatalogViolations, PackagedKnowledgeBase,
};
pub use digest::{knowledge_base_content_sha256, resource_content_sha256, Resource, ResourceKind};
