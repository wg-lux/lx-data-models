//! `lx_dtypes._rust_core` functions behind `DataLoader.py`,
//! `data_roots.py` and `utils/dataloader.py`.

use std::path::PathBuf;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyString;

use super::{DataLoader, DataLoaderError, ModuleClosure, ModuleConfig, Relation};
use crate::models::interface::data_roots;
use crate::utils::dataloader;
use crate::utils::pathlib::PathError;

/// `(name, source_file, depends_on, modules)` of a `KnowledgeBaseConfig`.
type ConfigFields = (String, Option<PathBuf>, Vec<String>, Vec<String>);
/// An initialized config: catalog index and replacement `modules`, if any.
type Initialized = (usize, Option<Vec<String>>);

const DATA_LOADER_MODULE: &str = "lx_dtypes.models.interface.DataLoader";

fn module_config((name, source_file, depends_on, modules): ConfigFields) -> ModuleConfig {
    ModuleConfig {
        name,
        source_file,
        depends_on,
        modules,
    }
}

fn relation(name: &str) -> PyResult<Relation> {
    match name {
        "root" => Ok(Relation::Root),
        "module" => Ok(Relation::Module),
        "dependency" => Ok(Relation::Dependency),
        other => Err(PyValueError::new_err(format!("unknown relation {other:?}"))),
    }
}

/// Raise an instance of `DataLoader.<class_name>` (a `ValueError` subclass).
fn data_loader_error(py: Python<'_>, class_name: &str, message: String) -> PyErr {
    let class = match py
        .import(DATA_LOADER_MODULE)
        .and_then(|module| module.getattr(class_name))
    {
        Ok(class) => class,
        Err(error) => return error,
    };
    match class.call1((message,)) {
        Ok(instance) => PyErr::from_value(instance),
        Err(error) => error,
    }
}

fn path_error(py: Python<'_>, error: PathError) -> PyErr {
    match error {
        PathError::SymlinkLoop(path) => {
            let repr = PyString::new(py, &path.to_string_lossy())
                .repr()
                .map(|repr| repr.to_string())
                .unwrap_or_default();
            PyRuntimeError::new_err(format!("Symlink loop from {repr}"))
        }
        // OSError(errno, strerror, filename) picks the subclass, as CPython does.
        PathError::Os { error, path } => {
            let Some(errno) = error.raw_os_error() else {
                return PyErr::from(error);
            };
            let build = || -> PyResult<PyErr> {
                let os = py.import("os")?;
                let strerror = os.call_method1("strerror", (errno,))?;
                let builtins = py.import("builtins")?;
                let instance = builtins
                    .getattr("OSError")?
                    .call1((errno, strerror, path))?;
                Ok(PyErr::from_value(instance))
            };
            build().unwrap_or_else(|error| error)
        }
    }
}

fn to_py_err(py: Python<'_>, error: DataLoaderError) -> PyErr {
    match error {
        DataLoaderError::ModuleConfigNotFound(message) => {
            data_loader_error(py, "ModuleConfigNotFoundError", message)
        }
        DataLoaderError::AmbiguousModuleConfig(message) => {
            data_loader_error(py, "AmbiguousModuleConfigError", message)
        }
        DataLoaderError::Value(message) => PyValueError::new_err(message),
        DataLoaderError::Path(error) => path_error(py, error),
    }
}

fn with_loader<T>(
    py: Python<'_>,
    input_dirs: Vec<PathBuf>,
    catalog: Vec<ConfigFields>,
    run: impl FnOnce(&DataLoader<'_>) -> super::Result<T>,
) -> PyResult<T> {
    let catalog: Vec<ModuleConfig> = catalog.into_iter().map(module_config).collect();
    let loader = DataLoader::new(&input_dirs, &catalog);
    run(&loader).map_err(|error| to_py_err(py, error))
}

#[pyfunction]
fn data_loader_fetch_config_yamls(
    py: Python<'_>,
    input_dirs: Vec<PathBuf>,
) -> PyResult<Vec<PathBuf>> {
    py.detach(|| super::fetch_config_yamls(&input_dirs))
        .map_err(|error| to_py_err(py, error))
}

#[pyfunction]
fn data_loader_resolve_config_files(
    py: Python<'_>,
    config_files: Vec<PathBuf>,
) -> PyResult<Vec<PathBuf>> {
    py.detach(|| super::resolve_config_files(&config_files))
        .map_err(|error| to_py_err(py, error))
}

#[pyfunction(signature = (input_dirs, catalog, module_name, context, relation_name))]
fn data_loader_preferred_config_paths(
    py: Python<'_>,
    input_dirs: Vec<PathBuf>,
    catalog: Vec<ConfigFields>,
    module_name: &str,
    context: Option<ConfigFields>,
    relation_name: &str,
) -> PyResult<Vec<PathBuf>> {
    let relation = relation(relation_name)?;
    let context = context.map(module_config);
    with_loader(py, input_dirs, catalog, |loader| {
        loader.preferred_config_paths(module_name, context.as_ref(), relation)
    })
}

#[pyfunction(signature = (input_dirs, catalog, module_name, context, relation_name))]
fn data_loader_resolve_module_config(
    py: Python<'_>,
    input_dirs: Vec<PathBuf>,
    catalog: Vec<ConfigFields>,
    module_name: &str,
    context: Option<ConfigFields>,
    relation_name: &str,
) -> PyResult<usize> {
    let relation = relation(relation_name)?;
    let context = context.map(module_config);
    with_loader(py, input_dirs, catalog, |loader| {
        loader.resolve_module_config(module_name, context.as_ref(), relation)
    })
}

#[pyfunction(signature = (input_dirs, catalog, module_names, context=None))]
fn data_loader_collect_module_closure(
    py: Python<'_>,
    input_dirs: Vec<PathBuf>,
    catalog: Vec<ConfigFields>,
    module_names: Vec<String>,
    context: Option<ConfigFields>,
) -> PyResult<ModuleClosure> {
    let context = context.map(module_config);
    with_loader(py, input_dirs, catalog, |loader| {
        loader.collect_module_closure(&module_names, context.as_ref())
    })
}

#[pyfunction(signature = (input_dirs, catalog, module_name, context, relation_name))]
fn data_loader_initialized_config(
    py: Python<'_>,
    input_dirs: Vec<PathBuf>,
    catalog: Vec<ConfigFields>,
    module_name: &str,
    context: Option<ConfigFields>,
    relation_name: &str,
) -> PyResult<Initialized> {
    let relation = relation(relation_name)?;
    let context = context.map(module_config);
    with_loader(py, input_dirs, catalog, |loader| {
        loader.initialized_config(module_name, context.as_ref(), relation)
    })
}

#[pyfunction]
fn data_loader_resolved_module_configs(
    py: Python<'_>,
    input_dirs: Vec<PathBuf>,
    catalog: Vec<ConfigFields>,
    module_name: &str,
) -> PyResult<Vec<Initialized>> {
    with_loader(py, input_dirs, catalog, |loader| {
        loader.resolved_module_configs(module_name)
    })
}

#[pyfunction]
fn resolve_kb_module_load_order(
    modules: Vec<(String, Vec<String>)>,
    preferred_order: Vec<String>,
) -> PyResult<Vec<String>> {
    let modules: Vec<(&str, &[String])> = modules
        .iter()
        .map(|(name, depends_on)| (name.as_str(), depends_on.as_slice()))
        .collect();
    dataloader::resolve_kb_module_load_order(&modules, &preferred_order)
        .map_err(PyValueError::new_err)
}

#[pyfunction]
fn module_search_root(config_path: PathBuf) -> PathBuf {
    data_roots::module_search_root(&config_path)
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(data_loader_fetch_config_yamls, module)?)?;
    module.add_function(wrap_pyfunction!(data_loader_resolve_config_files, module)?)?;
    module.add_function(wrap_pyfunction!(
        data_loader_preferred_config_paths,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(data_loader_resolve_module_config, module)?)?;
    module.add_function(wrap_pyfunction!(
        data_loader_collect_module_closure,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(data_loader_initialized_config, module)?)?;
    module.add_function(wrap_pyfunction!(
        data_loader_resolved_module_configs,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(resolve_kb_module_load_order, module)?)?;
    module.add_function(wrap_pyfunction!(module_search_root, module)?)?;
    Ok(())
}
