use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyString};

use super::{manifest_mismatches, normalize_member, package_root_prefix, ArchiveError, BoundedZip};

fn archive_error(py: Python<'_>, error: ArchiveError) -> PyErr {
    match py
        .import("lx_dtypes.package_archive")
        .and_then(|module| module.getattr("PackageArchiveError"))
        .and_then(|exception| exception.call1((error.status, error.message)))
    {
        Ok(instance) => PyErr::from_value(instance),
        Err(error) => error,
    }
}

fn encode(path: &Bound<'_, PyString>) -> PyResult<Vec<u8>> {
    // A Python str can hold surrogates, for example a POSIX path from os.fsdecode.
    path.call_method1("encode", ("utf-8", "surrogatepass"))?
        .extract()
}

fn decode(py: Python<'_>, path: &[u8]) -> PyResult<Py<PyAny>> {
    PyBytes::new(py, path)
        .call_method1("decode", ("utf-8", "surrogatepass"))
        .map(Bound::unbind)
}

#[pyfunction]
fn archive_member_path(py: Python<'_>, raw: &Bound<'_, PyString>) -> PyResult<Py<PyAny>> {
    let normalized = normalize_member(&encode(raw)?).map_err(|error| archive_error(py, error))?;
    decode(py, &normalized)
}

#[pyclass(module = "lx_dtypes._rust_core")]
struct ArchiveMembers {
    zip: BoundedZip,
}

#[pymethods]
impl ArchiveMembers {
    #[new]
    fn new(
        py: Python<'_>,
        entry_count: usize,
        max_files: usize,
        max_unpacked_bytes: usize,
    ) -> PyResult<Self> {
        BoundedZip::new(entry_count, max_files, max_unpacked_bytes)
            .map(|zip| Self { zip })
            .map_err(|error| archive_error(py, error))
    }

    #[getter]
    fn remaining(&self) -> usize {
        self.zip.remaining()
    }

    fn add_entry(
        &mut self,
        py: Python<'_>,
        raw: &Bound<'_, PyString>,
        directory: bool,
        symlink: bool,
        declared_size: u64,
    ) -> PyResult<Option<Py<PyAny>>> {
        self.zip
            .add_entry_bytes(&encode(raw)?, directory, symlink, declared_size)
            .map_err(|error| archive_error(py, error))?
            .map(|name| decode(py, &name))
            .transpose()
    }

    fn charge(&mut self, py: Python<'_>, bytes: usize) -> PyResult<()> {
        self.zip
            .charge(bytes)
            .map_err(|error| archive_error(py, error))
    }
}

#[pyfunction]
fn archive_root_prefix(py: Python<'_>, names: Vec<String>) -> PyResult<Option<String>> {
    package_root_prefix(names.iter().map(String::as_str))
        .map(|prefix| prefix.map(str::to_owned))
        .map_err(|error| archive_error(py, error))
}

type ManifestFields<T> = (T, T, T);

#[pyfunction]
fn archive_manifest_mismatches(
    declared: ManifestFields<Bound<'_, PyAny>>,
    expected: ManifestFields<Bound<'_, PyString>>,
) -> PyResult<Vec<&'static str>> {
    let declared = [declared.0, declared.1, declared.2];
    let [name, version, kind] =
        declared.map(|field| field.cast::<PyString>().ok().map(encode).transpose());
    let (name_expected, version_expected, kind_expected) = expected;
    Ok(manifest_mismatches(
        [name?, version?, kind?],
        [
            encode(&name_expected)?,
            encode(&version_expected)?,
            encode(&kind_expected)?,
        ],
    ))
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<ArchiveMembers>()?;
    module.add_function(wrap_pyfunction!(archive_member_path, module)?)?;
    module.add_function(wrap_pyfunction!(archive_root_prefix, module)?)?;
    module.add_function(wrap_pyfunction!(archive_manifest_mismatches, module)?)
}
