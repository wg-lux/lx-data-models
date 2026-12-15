use std::collections::{BTreeMap, BTreeSet, HashSet};
use std::fmt;
use std::fs::File;
use std::path::{Component, Path};

use serde::Deserialize;

use super::knowledge_base_content_sha256;

#[derive(Debug, Default, PartialEq, Eq)]
pub struct CatalogViolations {
    pub duplicate_identities: Vec<String>,
    pub invalid_defaults: Vec<String>,
}

pub fn catalog_violations<'a>(
    entries: impl IntoIterator<Item = (&'a str, &'a str, bool)>,
) -> CatalogViolations {
    let mut identities = HashSet::new();
    let mut duplicates = BTreeSet::new();
    let mut defaults = BTreeMap::new();
    for (module, version, is_default) in entries {
        if !identities.insert((module, version)) {
            duplicates.insert(format!("{module}@{version}"));
        }
        *defaults.entry(module).or_insert(0) += usize::from(is_default);
    }
    CatalogViolations {
        duplicate_identities: duplicates.into_iter().collect(),
        invalid_defaults: defaults
            .into_iter()
            .filter(|(_, count)| *count != 1)
            .map(|(module, _)| module.to_owned())
            .collect(),
    }
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Catalog {
    pub schema_version: u32,
    pub knowledge_bases: Vec<PackagedKnowledgeBase>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PackagedKnowledgeBase {
    pub module_name: String,
    pub version: String,
    pub medical_field: Option<String>,
    pub resource_root: String,
    pub content_sha256: String,
    #[serde(default)]
    pub default: bool,
    pub package_kind: Option<PackageKind>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PackageKind {
    Terminology,
    ReportTemplates,
    Study,
    ApplicationData,
}

#[derive(Debug)]
pub struct CatalogError(String);

impl fmt::Display for CatalogError {
    fn fmt(&self, writer: &mut fmt::Formatter<'_>) -> fmt::Result {
        writer.write_str(&self.0)
    }
}

impl std::error::Error for CatalogError {}

impl Catalog {
    /// Load an installed catalog beneath the directory corresponding to `lx_dtypes/`.
    pub fn load(package_root: &Path) -> Result<Self, CatalogError> {
        let catalog_path = package_root.join("data/catalog.json");
        let error = |error: &dyn std::error::Error| {
            CatalogError(format!("{}: {error}", catalog_path.display()))
        };
        let file = File::open(&catalog_path).map_err(|cause| error(&cause))?;
        let catalog: Self = serde_json::from_reader(file).map_err(|cause| error(&cause))?;
        catalog.validate()?;
        Ok(catalog)
    }

    fn validate(&self) -> Result<(), CatalogError> {
        if self.schema_version != 1 {
            return Err(CatalogError(format!(
                "unsupported catalog schema version {}",
                self.schema_version
            )));
        }
        let issues = catalog_violations(self.knowledge_bases.iter().map(|item| {
            (
                item.module_name.as_str(),
                item.version.as_str(),
                item.default,
            )
        }));
        if !issues.duplicate_identities.is_empty() {
            return Err(CatalogError(format!(
                "catalog contains duplicate module/version identities: {}",
                issues.duplicate_identities.join(", ")
            )));
        }
        if !issues.invalid_defaults.is_empty() {
            return Err(CatalogError(format!(
                "each packaged module must have exactly one default version: {}",
                issues.invalid_defaults.join(", ")
            )));
        }
        for entry in &self.knowledge_bases {
            let identity = format!("{}@{}", entry.module_name, entry.version);
            let relative = Path::new(&entry.resource_root);
            if entry.module_name.is_empty() || entry.version.is_empty() {
                return Err(CatalogError(format!(
                    "invalid empty catalog identity: {identity}"
                )));
            }
            if entry.resource_root.contains('\\')
                || !relative
                    .components()
                    .any(|part| matches!(part, Component::Normal(_)))
                || !relative
                    .components()
                    .all(|part| matches!(part, Component::Normal(_) | Component::CurDir))
            {
                return Err(CatalogError(format!(
                    "invalid catalog resource path for {identity}: {}",
                    entry.resource_root
                )));
            }
            if entry.content_sha256.len() != 64
                || !entry
                    .content_sha256
                    .bytes()
                    .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
            {
                return Err(CatalogError(format!(
                    "invalid catalog digest for {identity}"
                )));
            }
            if entry.package_kind.is_none() {
                return Err(CatalogError(format!(
                    "catalog lacks a package kind for {identity}"
                )));
            }
        }
        Ok(())
    }

    /// Verify content bytes against the reviewed digest for every catalog entry.
    pub fn verify_content(&self, package_root: &Path) -> Result<(), CatalogError> {
        self.validate()?;
        for entry in &self.knowledge_bases {
            let root = package_root.join(&entry.resource_root);
            let identity = format!("{}@{}", entry.module_name, entry.version);
            if !root.join("config.yaml").is_file() {
                return Err(CatalogError(format!(
                    "packaged knowledge base has no config.yaml: {identity}"
                )));
            }
            let actual = knowledge_base_content_sha256(&root)
                .map_err(|error| CatalogError(format!("{}: {error}", root.display())))?;
            if actual != entry.content_sha256 {
                return Err(CatalogError(format!("packaged knowledge-base digest mismatch for {identity}: expected {}, got {actual}", entry.content_sha256)));
            }
        }
        Ok(())
    }
}
