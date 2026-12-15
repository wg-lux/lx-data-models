//! Mirrors lx_dtypes/package_kinds.py.

use std::collections::{BTreeMap, HashSet};

use lx_dtypes_core::package_kinds::infer_package_kind;

#[test]
fn inference_uses_trigger_precedence_and_sorted_counts() {
    let counts = BTreeMap::from([("report_template".into(), 1), ("finding".into(), 2)]);
    let triggers = HashSet::from(["report_template".into()]);
    let groups = [("terminology".into(), HashSet::from(["finding".into()]))];
    assert_eq!(
        infer_package_kind(&counts, &triggers, &groups),
        (
            Some("report_templates"),
            "Defines report templates or sections (finding=2, report_template=1).".into(),
        )
    );
    assert_eq!(
        infer_package_kind(&counts, &HashSet::new(), &groups),
        (
            None,
            "Records do not determine one package kind (finding=2, report_template=1).".into(),
        )
    );
    assert_eq!(
        infer_package_kind(&BTreeMap::from([("finding".into(), 2)]), &triggers, &groups),
        (
            Some("terminology"),
            "Defines only terminology records (finding=2).".into(),
        )
    );
    assert_eq!(
        infer_package_kind(&BTreeMap::new(), &triggers, &groups),
        (None, "The package defines no records of its own.".into())
    );
}
