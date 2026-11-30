use std::fs;
use std::sync::atomic::{AtomicUsize, Ordering};

use lx_dtypes_core::knowledge_bases::{catalog_violations, knowledge_base_content_sha256, Catalog};
use sha2::{Digest, Sha256};

#[test]
fn collects_duplicate_releases_and_invalid_defaults_in_stable_order() {
    let errors = catalog_violations([
        ("z", "2", true),
        ("z", "1", true),
        ("a", "1", false),
        ("a", "1", false),
        ("a", "1", false),
        ("ok", "1", true),
    ]);
    assert_eq!(errors.duplicate_identities, ["a@1"]);
    assert_eq!(errors.invalid_defaults, ["a", "z"]);
}

#[test]
fn hashes_raw_yaml_in_sibling_order_and_detects_changes() {
    static NEXT_ID: AtomicUsize = AtomicUsize::new(0);
    let root = std::env::temp_dir().join(format!(
        "lx-kb-catalog-{}-{}",
        std::process::id(),
        NEXT_ID.fetch_add(1, Ordering::Relaxed)
    ));
    let bundle = root.join("data/demo");
    fs::create_dir_all(bundle.join("a")).unwrap();
    fs::write(bundle.join("a/x.YAML"), b"first\0\r\n").unwrap();
    fs::write(bundle.join("a.yml"), b"second").unwrap();
    fs::write(bundle.join("config.yaml"), b"name: demo\n").unwrap();
    fs::write(bundle.join(".yml"), b"hidden file without a suffix").unwrap();
    fs::write(bundle.join("readme.txt"), b"ignored").unwrap();
    let expected = format!(
        "{:x}",
        Sha256::digest(b"a/x.YAML\0first\0\r\n\0a.yml\0second\0config.yaml\0name: demo\n\0")
    );
    assert_eq!(knowledge_base_content_sha256(&bundle).unwrap(), expected);

    let json = format!(
        r#"{{"schema_version":1,"knowledge_bases":[{{"module_name":"demo","version":"1","default":true,"package_kind":"terminology","resource_root":"data/demo","content_sha256":"{expected}"}}]}}"#
    );
    fs::write(root.join("data/catalog.json"), json).unwrap();
    let catalog = Catalog::load(&root).unwrap();
    catalog.verify_content(&root).unwrap();
    fs::write(bundle.join("a.yml"), b"changed").unwrap();
    let error = catalog.verify_content(&root).unwrap_err().to_string();
    assert!(error.contains("digest mismatch for demo@1"));
    fs::remove_dir_all(root).unwrap();
}
