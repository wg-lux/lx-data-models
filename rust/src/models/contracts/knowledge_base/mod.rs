//! Canonical module and version identity for one knowledge-base artifact.

use std::fmt::{self, Display, Formatter};

use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

#[cfg(feature = "python")]
pub(crate) mod python;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum IdentityError {
    MissingModule,
    MissingVersion,
    AmbiguousModule,
    AmbiguousVersion,
    Incomplete,
}

impl Display for IdentityError {
    fn fmt(&self, formatter: &mut Formatter<'_>) -> fmt::Result {
        let message = match self {
            Self::MissingModule => "knowledge_base_module must not be empty",
            Self::MissingVersion => "knowledge_base_version must not be empty",
            Self::AmbiguousModule => "knowledge_base_module must not contain '@'",
            Self::AmbiguousVersion => "knowledge_base_version must not contain '@'",
            Self::Incomplete => {
                "knowledge_base_module and knowledge_base_version must be provided together"
            }
        };
        formatter.write_str(message)
    }
}

impl std::error::Error for IdentityError {}

#[derive(Clone, Debug, Deserialize, Eq, Hash, JsonSchema, PartialEq, Serialize)]
#[serde(try_from = "IdentityFields")]
pub struct KnowledgeBaseIdentity {
    knowledge_base_module: String,
    knowledge_base_version: String,
}

#[derive(Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct IdentityFields {
    #[schemars(length(min = 1))]
    knowledge_base_module: String,
    #[schemars(length(min = 1))]
    knowledge_base_version: String,
}

impl TryFrom<IdentityFields> for KnowledgeBaseIdentity {
    type Error = IdentityError;

    fn try_from(fields: IdentityFields) -> Result<Self, Self::Error> {
        Self::new(
            &fields.knowledge_base_module,
            &fields.knowledge_base_version,
        )
    }
}

impl KnowledgeBaseIdentity {
    pub fn new(module_name: &str, version: &str) -> Result<Self, IdentityError> {
        let module_name = module_name.trim();
        let version = version.trim();
        if module_name.is_empty() {
            return Err(IdentityError::MissingModule);
        }
        if version.is_empty() {
            return Err(IdentityError::MissingVersion);
        }
        validate_identity_segments(module_name, version)?;
        Ok(Self {
            knowledge_base_module: module_name.to_owned(),
            knowledge_base_version: version.to_owned(),
        })
    }

    pub fn from_optional(
        module_name: Option<&str>,
        version: Option<&str>,
    ) -> Result<Option<Self>, IdentityError> {
        validate_identity_presence(module_name.is_some(), version.is_some())?;
        match module_name.zip(version) {
            Some((module_name, version)) => Self::new(module_name, version).map(Some),
            None => Ok(None),
        }
    }

    pub fn module_name(&self) -> &str {
        &self.knowledge_base_module
    }

    pub fn version(&self) -> &str {
        &self.knowledge_base_version
    }

    pub fn canonical_name(&self) -> String {
        self.to_string()
    }
}

impl Display for KnowledgeBaseIdentity {
    fn fmt(&self, formatter: &mut Formatter<'_>) -> fmt::Result {
        write!(formatter, "{}@{}", self.module_name(), self.version())
    }
}

// The Python model reports missing fields before its post-validation hook.
pub(crate) fn validate_identity_segments(
    module_name: &str,
    version: &str,
) -> Result<(), IdentityError> {
    if module_name.contains('@') {
        return Err(IdentityError::AmbiguousModule);
    }
    if version.contains('@') {
        return Err(IdentityError::AmbiguousVersion);
    }
    Ok(())
}

pub(crate) fn validate_identity_presence(
    has_module: bool,
    has_version: bool,
) -> Result<(), IdentityError> {
    if has_module != has_version {
        return Err(IdentityError::Incomplete);
    }
    Ok(())
}
