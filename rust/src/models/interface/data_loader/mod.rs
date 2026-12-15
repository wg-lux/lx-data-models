//! Port of `lx_dtypes/models/interface/DataLoader.py`: discover knowledge-base
//! `config.yaml` files and resolve which config each module reference uses.
//!
//! The Pydantic `DataLoader` and `KnowledgeBaseConfig` stay in Python; they pass
//! the configs as [`ModuleConfig`] values and receive indices back. Building
//! and importing knowledge bases also stays in Python.

#[cfg(feature = "python")]
pub(crate) mod python;

use std::cell::RefCell;
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};

use crate::models::interface::data_roots::{module_search_root, PACKAGE_CATEGORIES};
use crate::utils::dataloader::resolve_kb_module_load_order;
use crate::utils::pathlib::{self, PathError, PurePath};

/// The fields of a `KnowledgeBaseConfig` that resolution reads.
#[derive(Debug, Clone, Default)]
pub struct ModuleConfig {
    pub name: String,
    pub source_file: Option<PathBuf>,
    pub depends_on: Vec<String>,
    pub modules: Vec<String>,
}

/// How a module is referenced; it decides which neighbouring directory wins.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Relation {
    /// Requested directly.
    Root,
    /// Listed in the referencing module's `modules`.
    Module,
    /// Listed in the referencing module's `depends_on`.
    Dependency,
}

/// Failures with the Python exception class each maps to.
#[derive(Debug)]
pub enum DataLoaderError {
    /// `ModuleConfigNotFoundError`
    ModuleConfigNotFound(String),
    /// `AmbiguousModuleConfigError`
    AmbiguousModuleConfig(String),
    /// `ValueError` (dependency cycles and ordering errors)
    Value(String),
    /// Errors from `Path.resolve()` and `Path.exists()`
    Path(PathError),
}

impl From<PathError> for DataLoaderError {
    fn from(error: PathError) -> Self {
        Self::Path(error)
    }
}

pub type Result<T> = std::result::Result<T, DataLoaderError>;

/// Catalog indices by module name and the closure's load order.
pub type ModuleClosure = (Vec<(String, usize)>, Vec<String>);

/// `DataLoader.fetch_config_yamls`: every `config.yaml` below the existing
/// input directories, in `Path.rglob` order. Missing inputs are skipped.
pub fn fetch_config_yamls(input_dirs: &[PathBuf]) -> Result<Vec<PathBuf>> {
    let mut config_files = Vec::new();
    for input_dir in input_dirs {
        if pathlib::is_existing_dir(input_dir)? {
            config_files.extend(pathlib::rglob_literal(input_dir, "config.yaml"));
        }
    }
    Ok(config_files)
}

/// `sorted({path.resolve() for path in config_files})`: the order in which
/// `DataLoader.load_module_configs` parses discovered configs.
pub fn resolve_config_files(config_files: &[PathBuf]) -> Result<Vec<PathBuf>> {
    let mut files = config_files
        .iter()
        .map(|path| pathlib::resolve(path))
        .collect::<std::result::Result<Vec<_>, _>>()?;
    files.sort();
    files.dedup();
    Ok(files)
}

/// The files `DataLoader.load_module_configs` parses for `input_dirs`.
pub fn discover_module_config_files(input_dirs: &[PathBuf]) -> Result<Vec<PathBuf>> {
    resolve_config_files(&fetch_config_yamls(input_dirs)?)
}

/// Resolves module references against the discovered configs.
///
/// `catalog` holds every candidate config; candidates sharing a name keep their
/// relative order (the order of `DataLoader._configs_for_name`).
pub struct DataLoader<'a> {
    input_dirs: &'a [PathBuf],
    catalog: &'a [ModuleConfig],
    by_name: HashMap<&'a str, Vec<usize>>,
    resolved_paths: RefCell<HashMap<PathBuf, PathBuf>>,
}

impl<'a> DataLoader<'a> {
    pub fn new(input_dirs: &'a [PathBuf], catalog: &'a [ModuleConfig]) -> Self {
        let mut by_name: HashMap<&str, Vec<usize>> = HashMap::new();
        for (index, config) in catalog.iter().enumerate() {
            by_name.entry(config.name.as_str()).or_default().push(index);
        }
        Self {
            input_dirs,
            catalog,
            by_name,
            resolved_paths: RefCell::default(),
        }
    }

    pub fn config(&self, index: usize) -> &'a ModuleConfig {
        &self.catalog[index]
    }

    fn candidates(&self, module_name: &str) -> &[usize] {
        self.by_name.get(module_name).map_or(&[], Vec::as_slice)
    }

    /// `Path.resolve()`, cached for one resolution run.
    fn resolve(&self, path: &Path) -> Result<PathBuf> {
        if let Some(resolved) = self.resolved_paths.borrow().get(path) {
            return Ok(resolved.clone());
        }
        let resolved = pathlib::resolve(path)?;
        self.resolved_paths
            .borrow_mut()
            .insert(path.to_path_buf(), resolved.clone());
        Ok(resolved)
    }

    fn resolve_all(&self, paths: impl IntoIterator<Item = PathBuf>) -> Result<Vec<PathBuf>> {
        paths.into_iter().map(|path| self.resolve(&path)).collect()
    }

    /// `<input_dir>/terminology|report_templates/<name>/config.yaml`
    fn canonical_config_paths(&self, module_name: &str) -> Vec<PathBuf> {
        self.input_dirs
            .iter()
            .flat_map(|input_dir| {
                PACKAGE_CATEGORIES.map(|category| {
                    input_dir
                        .join(category)
                        .join(module_name)
                        .join("config.yaml")
                })
            })
            .collect()
    }

    /// `<input_dir>/<name>/config.yaml`
    fn root_config_paths(&self, module_name: &str) -> Vec<PathBuf> {
        self.input_dirs
            .iter()
            .map(|input_dir| input_dir.join(module_name).join("config.yaml"))
            .collect()
    }

    /// `DataLoader._preferred_config_paths`: exact `config.yaml` paths to try,
    /// most specific first.
    pub fn preferred_config_paths(
        &self,
        module_name: &str,
        context: Option<&ModuleConfig>,
        relation: Relation,
    ) -> Result<Vec<PathBuf>> {
        if let Some(source_file) = context.and_then(|config| config.source_file.as_deref()) {
            let context_dir = PurePath::new(source_file).parent();
            let parent_dir = context_dir.parent().to_path_buf();
            let context_dir = context_dir.to_path_buf();
            let child = context_dir.join(module_name).join("config.yaml");
            let sibling = parent_dir.join(module_name).join("config.yaml");
            let contextual = if relation == Relation::Module {
                [child, sibling]
            } else {
                [sibling, child]
            };
            // Resolve in the Python order; the result puts root paths first.
            let contextual = self.resolve_all(contextual)?;
            let canonical = self.resolve_all(self.canonical_config_paths(module_name))?;
            // Grouped packages name their module in terminology/config.yaml.
            let grouped = self.resolve_all(
                std::iter::once(parent_dir.join("terminology").join("config.yaml")).chain(
                    self.input_dirs
                        .iter()
                        .map(|input_dir| input_dir.join("terminology").join("config.yaml")),
                ),
            )?;
            let root = self.resolve_all(self.root_config_paths(module_name))?;
            return Ok([contextual, canonical, root, grouped].concat());
        }

        if relation == Relation::Root {
            let root_matches = self.resolve_all(self.root_config_paths(module_name))?;
            let mut candidate_paths = HashSet::new();
            for &index in self.candidates(module_name) {
                if let Some(source_file) = &self.catalog[index].source_file {
                    candidate_paths.insert(self.resolve(source_file)?);
                }
            }
            let matches: Vec<PathBuf> = root_matches
                .into_iter()
                .filter(|path| candidate_paths.contains(path))
                .collect();
            if matches.len() == 1 {
                return Ok(matches);
            }
            if matches.is_empty() {
                // An unversioned authoring scan still has one canonical location.
                let mut canonical = self.resolve_all(self.canonical_config_paths(module_name))?;
                canonical.extend(
                    self.resolve_all(
                        self.input_dirs
                            .iter()
                            .map(|input_dir| input_dir.join("terminology").join("config.yaml")),
                    )?,
                );
                canonical.retain(|path| candidate_paths.contains(path));
                if canonical.len() == 1 {
                    return Ok(canonical);
                }
            }
        }
        Ok(Vec::new())
    }

    /// `DataLoader.resolve_module_config`: the index of the config used for
    /// `module_name` when referenced from `context`.
    pub fn resolve_module_config(
        &self,
        module_name: &str,
        context: Option<&ModuleConfig>,
        relation: Relation,
    ) -> Result<usize> {
        let mut candidates = self.candidates(module_name).to_vec();
        if candidates.is_empty() {
            return Err(DataLoaderError::ModuleConfigNotFound(
                if relation == Relation::Dependency {
                    format!("Module '{module_name}' is referenced but no configuration was loaded for it.")
                } else {
                    format!(
                        "Module '{module_name}' is not loaded. Call 'load_module_configs' first."
                    )
                },
            ));
        }

        for preferred_path in self.preferred_config_paths(module_name, context, relation)? {
            let mut matched = Vec::new();
            for &index in &candidates {
                if let Some(source_file) = &self.catalog[index].source_file {
                    if self.resolve(source_file)? == preferred_path {
                        matched.push(index);
                    }
                }
            }
            if let [index] = matched[..] {
                return Ok(index);
            }
        }

        // Prefer the caller's release tree over unrelated retained copies.
        if let Some(source_file) = context.and_then(|config| config.source_file.as_deref()) {
            let scope = module_search_root(source_file);
            let scoped: Vec<usize> = candidates
                .iter()
                .copied()
                .filter(|&index| {
                    self.catalog[index]
                        .source_file
                        .as_deref()
                        .is_some_and(|path| module_search_root(path) == scope)
                })
                .collect();
            if !scoped.is_empty() {
                candidates = scoped;
            }
        }

        if let [index] = candidates[..] {
            return Ok(index);
        }
        let candidate_paths: Vec<String> = candidates
            .iter()
            .map(|&index| match &self.catalog[index].source_file {
                Some(path) => path.to_string_lossy().into_owned(),
                None => "<unknown>".to_owned(),
            })
            .collect();
        Err(DataLoaderError::AmbiguousModuleConfig(format!(
            "Module '{module_name}' is ambiguous; found multiple config.yaml candidates: {}.",
            candidate_paths.join(", ")
        )))
    }

    /// `DataLoader._reference_relation`
    pub fn reference_relation(module_name: &str, context: Option<&ModuleConfig>) -> Relation {
        match context {
            None => Relation::Root,
            Some(config) if config.modules.iter().any(|name| name == module_name) => {
                Relation::Module
            }
            Some(_) => Relation::Dependency,
        }
    }

    /// `DataLoader._collect_module_closure`: the transitive closure over
    /// `depends_on` and `modules` as `(name, index)` in completion order, and
    /// the names in first-visit (preferred) order.
    pub fn collect_module_closure(
        &self,
        module_names: &[String],
        context: Option<&ModuleConfig>,
    ) -> Result<ModuleClosure> {
        struct Closure {
            resolved: Vec<(String, usize)>,
            resolved_names: HashSet<String>,
            visiting: HashSet<String>,
            preferred_order: Vec<String>,
        }

        fn visit(
            loader: &DataLoader<'_>,
            closure: &mut Closure,
            name: &str,
            parent: Option<&ModuleConfig>,
        ) -> Result<()> {
            if closure.resolved_names.contains(name) {
                return Ok(());
            }
            if closure.visiting.contains(name) {
                return Err(DataLoaderError::Value(format!(
                    "Circular dependency or module reference detected while visiting '{name}'."
                )));
            }
            let relation = DataLoader::reference_relation(name, parent);
            let index = loader.resolve_module_config(name, parent, relation)?;
            let config = loader.config(index);
            closure.visiting.insert(name.to_owned());
            closure.preferred_order.push(name.to_owned());
            for dependency in &config.depends_on {
                visit(loader, closure, dependency, Some(config))?;
            }
            for child in &config.modules {
                visit(loader, closure, child, Some(config))?;
            }
            closure.visiting.remove(name);
            closure.resolved_names.insert(name.to_owned());
            closure.resolved.push((name.to_owned(), index));
            Ok(())
        }

        let mut closure = Closure {
            resolved: Vec::new(),
            resolved_names: HashSet::new(),
            visiting: HashSet::new(),
            preferred_order: Vec::new(),
        };
        for name in module_names {
            visit(self, &mut closure, name, context)?;
        }
        Ok((closure.resolved, closure.preferred_order))
    }

    /// `DataLoader._get_initialized_config`: the selected config's index and,
    /// when it references other modules, its new `modules` (the transitive
    /// closure, dependencies before dependents, declared order where possible).
    pub fn initialized_config(
        &self,
        module_name: &str,
        context: Option<&ModuleConfig>,
        relation: Relation,
    ) -> Result<(usize, Option<Vec<String>>)> {
        let index = self.resolve_module_config(module_name, context, relation)?;
        let config = self.config(index);
        let mut requested = Vec::new();
        for name in config.depends_on.iter().chain(&config.modules) {
            if !requested.contains(name) {
                requested.push(name.clone());
            }
        }
        if requested.is_empty() {
            return Ok((index, None));
        }
        let (closure, preferred_order) = self.collect_module_closure(&requested, Some(config))?;
        let dependencies: Vec<(&str, &[String])> = closure
            .iter()
            .map(|(name, index)| (name.as_str(), self.config(*index).depends_on.as_slice()))
            .collect();
        let load_order = resolve_kb_module_load_order(&dependencies, &preferred_order)
            .map_err(DataLoaderError::Value)?;
        Ok((index, Some(load_order)))
    }

    /// `DataLoader.resolved_module_configs`: the root followed by every module
    /// of its closure, each as `initialized_config` returns it.
    pub fn resolved_module_configs(
        &self,
        module_name: &str,
    ) -> Result<Vec<(usize, Option<Vec<String>>)>> {
        let root = self.initialized_config(module_name, None, Relation::Root)?;
        let root_config = ModuleConfig {
            modules: root.1.clone().unwrap_or_default(),
            ..self.config(root.0).clone()
        };
        let mut resolved = vec![root];
        for name in &root_config.modules {
            resolved.push(self.initialized_config(name, Some(&root_config), Relation::Module)?);
        }
        Ok(resolved)
    }
}
