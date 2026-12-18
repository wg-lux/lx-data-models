//! Package resource adapter for the existing Python Traversable protocol.

#![allow(clippy::useless_conversion)] // PyO3 0.22's wrapper generates an identity conversion.

use pyo3::exceptions::PyRecursionError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use sha2::{Digest, Sha256};

use super::{catalog_violations, resource_content_sha256, Resource, ResourceKind};

struct Traversable<'py> {
    object: Bound<'py, PyAny>,
    recursion_limit: usize,
}

impl Resource for Traversable<'_> {
    type Error = PyErr;

    fn children(&self) -> PyResult<Vec<(String, Self)>> {
        self.object
            .call_method0("iterdir")?
            .try_iter()?
            .map(|entry| {
                let entry = entry?;
                Ok((
                    entry.getattr("name")?.extract()?,
                    Self {
                        object: entry,
                        recursion_limit: self.recursion_limit,
                    },
                ))
            })
            .collect()
    }

    fn kind(&self) -> PyResult<ResourceKind> {
        if self.object.call_method0("is_dir")?.is_truthy()? {
            Ok(ResourceKind::Directory)
        } else if self.object.call_method0("is_file")?.is_truthy()? {
            Ok(ResourceKind::File)
        } else {
            Ok(ResourceKind::Other)
        }
    }

    fn update_digest(&self, digest: &mut Sha256) -> PyResult<()> {
        let bytes = self.object.call_method0("read_bytes")?;
        digest.update(bytes.cast::<PyBytes>()?.as_bytes());
        Ok(())
    }

    fn check_depth(&self, depth: usize) -> PyResult<()> {
        if depth >= self.recursion_limit {
            return Err(PyRecursionError::new_err(
                "maximum recursion depth exceeded",
            ));
        }
        Ok(())
    }
}

#[pyfunction]
fn knowledge_base_content_sha256(root: Bound<'_, PyAny>) -> PyResult<String> {
    let py = root.py();
    let recursion_limit = py
        .import("sys")?
        .call_method0("getrecursionlimit")?
        .extract()?;
    // Path subclasses and virtual resources can override traversal and reads.
    let path_type = if cfg!(windows) {
        "WindowsPath"
    } else {
        "PosixPath"
    };
    if root
        .get_type()
        .is(py.import("pathlib")?.getattr(path_type)?)
    {
        let path = root.extract()?;
        if let Ok(hash) = py.detach(move || super::digest::filesystem_digest(path, recursion_limit))
        {
            return Ok(hash);
        }
        // Replay exceptional trees through pathlib for its filename-bearing
        // errors, surrogate handling, symlink behaviour and recursion errors.
    }
    resource_content_sha256(&Traversable {
        object: root,
        recursion_limit,
    })
}

#[pyfunction]
fn knowledge_base_catalog_violations(
    entries: Vec<(String, String, bool)>,
) -> (Vec<String>, Vec<String>) {
    let result = catalog_violations(
        entries
            .iter()
            .map(|(module, version, default)| (module.as_str(), version.as_str(), *default)),
    );
    (result.duplicate_identities, result.invalid_defaults)
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(knowledge_base_content_sha256, module)?)?;
    module.add_function(wrap_pyfunction!(knowledge_base_catalog_violations, module)?)?;
    Ok(())
}
