use lx_dtypes_core::package_archive::{
    manifest_mismatches, package_member_path, package_root_prefix, ArchiveError, BoundedZip,
};

#[test]
fn only_portable_paths_survive_normalization() {
    assert_eq!(
        package_member_path("./m//α/./config.yaml"),
        Ok("m/α/config.yaml".to_owned())
    );
    for path in [
        "",
        ".",
        "./",
        "/absolute",
        "//server/share",
        "C:relative",
        "x\\nested",
        "./nested/../config.yaml",
        "embedded\0name",
    ] {
        let error = package_member_path(path).unwrap_err();
        assert_eq!(error.status, 400);
        assert_eq!(error.message, "Unsafe ZIP entry path.");
    }
}

#[test]
fn deduplication_runs_before_metadata_and_type_checks() {
    let mut members = BoundedZip::new(5, 5, 10).unwrap();
    assert_eq!(
        members.add_entry("./__MACOSX//item", false, false, 1_000),
        Ok(None)
    );
    assert_eq!(members.remaining(), 10);
    let error = members
        .add_entry("__MACOSX/item", false, true, 0)
        .unwrap_err();
    assert_eq!(error.message, "ZIP contains duplicate entry paths.");
    assert_eq!(
        members
            .add_entry("m/.DS_Store", false, true, 0)
            .unwrap_err()
            .message,
        "ZIP symlinks are not supported."
    );
    assert_eq!(members.add_entry("m/.DS_Store", false, false, 90), Ok(None));
}

#[test]
fn explicit_directories_can_follow_children_but_cannot_conflict_with_files() {
    let mut members = BoundedZip::new(5, 5, 10).unwrap();
    assert_eq!(
        members.add_entry("m/a", false, false, 0),
        Ok(Some("m/a".to_owned()))
    );
    assert_eq!(
        members.add_entry("m", false, false, 0).unwrap_err().message,
        "ZIP contains duplicate or conflicting file paths."
    );
    assert_eq!(members.add_entry("m/", false, false, 0), Ok(None));
    let error = members
        .add_entry("m/a/directory/", false, false, 0)
        .unwrap_err();
    assert_eq!(error.message, "ZIP contains conflicting paths.");
    let error = members.add_entry("m/a/file", false, false, 0).unwrap_err();
    assert_eq!(
        error.message,
        "ZIP contains duplicate or conflicting file paths."
    );
}

#[test]
fn advertised_and_actual_sizes_are_bounded() {
    assert_eq!(
        BoundedZip::new(3, 2, 10).unwrap_err(),
        ArchiveError {
            status: 413,
            message: "Terminology ZIP contains too many entries."
        }
    );
    let mut members = BoundedZip::new(4, 4, 10).unwrap();
    assert!(members.add_entry("one", false, false, 8).unwrap().is_some());
    members.charge(3).unwrap();
    let error = members.add_entry("two", false, false, 8).unwrap_err();
    assert_eq!(error.status, 413);
    assert!(members.add_entry("two", false, false, 7).unwrap().is_some());
    assert_eq!(members.charge(8), Err(error));
    assert_eq!(members.remaining(), 7);
    members.charge(7).unwrap();
    assert_eq!(members.remaining(), 0);
    assert!(members
        .add_entry("three", false, false, 0)
        .unwrap()
        .is_some());
}

#[test]
fn root_config_is_mandatory_at_root_or_in_one_wrapper() {
    assert_eq!(package_root_prefix(["config.yaml", "b/files"]), Ok(None));
    assert_eq!(
        package_root_prefix(["α/persisted/a", "α/config.yaml"]),
        Ok(Some("α/"))
    );
    for paths in [
        &[][..],
        &["wrapper/outer/config.yaml"][..],
        &["m/config.yaml", "n/else"][..],
        &["m/config.yaml", "README.md"][..],
        &["only/records.yaml"][..],
    ] {
        assert_eq!(
            package_root_prefix(paths.iter().copied())
                .unwrap_err()
                .message,
            "Terminology ZIP must contain a root config.yaml."
        );
    }
}

#[test]
fn manifest_disagreements_are_exact_and_ordered() {
    assert!(manifest_mismatches(
        [Some("m"), Some("1"), Some("terminology")],
        ["m", "1", "terminology"]
    )
    .is_empty());
    assert_eq!(
        manifest_mismatches(
            [Some(" M "), None, Some("Terminology")],
            ["m", "1", "terminology"]
        ),
        ["name", "version", "package_kind"]
    );
}
