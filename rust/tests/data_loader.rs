//! Port of the DataLoader resolution rules (upstream DataLoader.py).

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};

use lx_dtypes_core::models::interface::data_loader::{
    discover_module_config_files, DataLoader, DataLoaderError, ModuleConfig, Relation,
};
use lx_dtypes_core::models::interface::data_roots::module_search_root;
use lx_dtypes_core::utils::dataloader::resolve_kb_module_load_order;

fn temp_dir() -> PathBuf {
    static COUNTER: AtomicUsize = AtomicUsize::new(0);
    let path = std::env::temp_dir().join(format!(
        "lx-dtypes-core-data-loader-{}-{}",
        std::process::id(),
        COUNTER.fetch_add(1, Ordering::SeqCst)
    ));
    let _ = fs::remove_dir_all(&path);
    fs::create_dir_all(&path).unwrap();
    fs::canonicalize(path).unwrap()
}

fn config(
    name: &str,
    source_file: Option<&Path>,
    depends_on: &[&str],
    modules: &[&str],
) -> ModuleConfig {
    ModuleConfig {
        name: name.to_owned(),
        source_file: source_file.map(Path::to_path_buf),
        depends_on: depends_on.iter().map(|name| (*name).to_owned()).collect(),
        modules: modules.iter().map(|name| (*name).to_owned()).collect(),
    }
}

fn write_config(dir: &Path) -> PathBuf {
    fs::create_dir_all(dir).unwrap();
    let path = dir.join("config.yaml");
    fs::write(&path, "name: x\n").unwrap();
    path
}

fn strings(names: &[&str]) -> Vec<String> {
    names.iter().map(|name| (*name).to_owned()).collect()
}

#[test]
fn load_order_follows_dependencies_then_preference() {
    let (a, b, c) = (strings(&["mod_b"]), strings(&["mod_c"]), Vec::new());
    let modules = [("mod_a", &a[..]), ("mod_b", &b[..]), ("mod_c", &c[..])];
    let order = resolve_kb_module_load_order(&modules, &strings(&["mod_a", "mod_b", "mod_c"]));
    assert_eq!(order.unwrap(), ["mod_c", "mod_b", "mod_a"]);

    let free = [("z", &c[..]), ("y", &c[..]), ("x", &c[..])];
    assert_eq!(
        resolve_kb_module_load_order(&free, &strings(&["y"])).unwrap(),
        ["y", "x", "z"]
    );

    let cycle_a = strings(&["b"]);
    let cycle_b = strings(&["a"]);
    let cyclic = [("b", &cycle_b[..]), ("a", &cycle_a[..])];
    assert_eq!(
        resolve_kb_module_load_order(&cyclic, &[]).unwrap_err(),
        "Circular dependency detected among modules: a, b"
    );
    let missing = [("a", &cycle_a[..])];
    assert_eq!(
        resolve_kb_module_load_order(&missing, &[]).unwrap_err(),
        "Module 'a' depends on 'b', which was not collected for ordering."
    );
}

#[test]
fn closure_and_initialized_modules_match_python() {
    let catalog = [
        config("root", None, &[], &["mod_a"]),
        config("mod_a", None, &["mod_b"], &[]),
        config("mod_b", None, &[], &["mod_c"]),
        config("mod_c", None, &[], &[]),
    ];
    let loader = DataLoader::new(&[], &catalog);
    let (closure, preferred) = loader
        .collect_module_closure(&strings(&["mod_b", "mod_a"]), None)
        .unwrap();
    assert_eq!(preferred, ["mod_b", "mod_c", "mod_a"]);
    let names: Vec<&str> = closure.iter().map(|(name, _)| name.as_str()).collect();
    assert_eq!(names, ["mod_c", "mod_b", "mod_a"]);

    // Only depends_on orders modules; mod_c follows by preference.
    let (index, modules) = loader
        .initialized_config("root", None, Relation::Root)
        .unwrap();
    assert_eq!(index, 0);
    assert_eq!(modules.unwrap(), ["mod_b", "mod_a", "mod_c"]);
    let (_, modules) = loader
        .initialized_config("mod_c", None, Relation::Root)
        .unwrap();
    assert_eq!(modules, None);
}

#[test]
fn errors_keep_python_messages() {
    let catalog = [
        config("root", None, &[], &["mod_a"]),
        config("mod_a", None, &["ghost"], &[]),
        config("loop_a", None, &["loop_b"], &[]),
        config("loop_b", None, &["loop_a"], &[]),
    ];
    let loader = DataLoader::new(&[], &catalog);
    let message = |error| match error {
        DataLoaderError::ModuleConfigNotFound(message) | DataLoaderError::Value(message) => message,
        other => panic!("unexpected {other:?}"),
    };
    assert_eq!(
        message(
            loader
                .initialized_config("unknown", None, Relation::Root)
                .unwrap_err()
        ),
        "Module 'unknown' is not loaded. Call 'load_module_configs' first."
    );
    assert_eq!(
        message(
            loader
                .initialized_config("root", None, Relation::Root)
                .unwrap_err()
        ),
        "Module 'ghost' is referenced but no configuration was loaded for it."
    );
    assert_eq!(
        message(
            loader
                .initialized_config("loop_a", None, Relation::Root)
                .unwrap_err()
        ),
        "Circular dependency or module reference detected while visiting 'loop_b'."
    );
}

#[test]
fn bundles_prefer_their_own_copy_and_roots_must_be_unique() {
    let root = temp_dir();
    let canonical = write_config(&root.join("terminology/lx_units"));
    let bundle = write_config(&root.join("editor_bundle"));
    let scoped = write_config(&root.join("editor_bundle/lx_units"));
    let catalog = [
        config("editor_bundle", Some(&bundle), &[], &["lx_units"]),
        config("lx_units", Some(&canonical), &[], &[]),
        config("lx_units", Some(&scoped), &[], &[]),
    ];
    let input_dirs = [root.clone()];
    let loader = DataLoader::new(&input_dirs, &catalog);
    let resolved = loader.resolved_module_configs("editor_bundle").unwrap();
    assert_eq!(resolved.len(), 2);
    assert_eq!(
        loader.config(resolved[1].0).source_file.as_deref(),
        Some(scoped.as_path())
    );

    // A root request takes the unique canonical terminology location.
    let selected = loader
        .resolve_module_config("lx_units", None, Relation::Root)
        .unwrap();
    assert_eq!(
        loader.config(selected).source_file.as_deref(),
        Some(canonical.as_path())
    );

    let (first, second) = (root.join("first"), root.join("second"));
    let duplicates = [
        config(
            "duplicate",
            Some(&write_config(&first.join("duplicate"))),
            &[],
            &[],
        ),
        config(
            "duplicate",
            Some(&write_config(&second.join("duplicate"))),
            &[],
            &[],
        ),
    ];
    let input_dirs = [first.clone(), second.clone()];
    let loader = DataLoader::new(&input_dirs, &duplicates);
    match loader.resolve_module_config("duplicate", None, Relation::Root) {
        Err(DataLoaderError::AmbiguousModuleConfig(message)) => assert_eq!(
            message,
            format!(
                "Module 'duplicate' is ambiguous; found multiple config.yaml candidates: {}, {}.",
                first.join("duplicate/config.yaml").display(),
                second.join("duplicate/config.yaml").display()
            )
        ),
        other => panic!("unexpected {other:?}"),
    }
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn discovery_resolves_sorts_and_skips_symlinked_directories() {
    let root = temp_dir();
    let b = write_config(&root.join("b"));
    let a = write_config(&root.join("a/nested"));
    std::os::unix::fs::symlink(root.join("a"), root.join("link")).unwrap();
    let missing = root.join("missing");
    let input_dirs = [root.clone(), root.join("./b/.."), missing];
    let files = discover_module_config_files(&input_dirs).unwrap();
    assert_eq!(files, [a, b]);
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn search_root_groups_current_packaged_data() {
    let current = Path::new("/p/lx_dtypes/data/terminology/lx_units/config.yaml");
    assert_eq!(module_search_root(current), Path::new("/p/lx_dtypes/data"));
    let retained =
        Path::new("/p/data/terminology/versions/coloreg/0.1.0/terminology/m/config.yaml");
    assert_eq!(
        module_search_root(retained),
        Path::new("/p/data/terminology/versions/coloreg/0.1.0/terminology")
    );
    assert_eq!(module_search_root(Path::new("config.yaml")), Path::new("."));
}
