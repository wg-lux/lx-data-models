//! Legacy package-kind inference (`lx_dtypes/package_kinds.py`).

use std::collections::{BTreeMap, HashSet};

/// Apply the legacy rules to positive counts of records owned by the package.
pub fn infer_package_kind<'a>(
    counts: &BTreeMap<String, usize>,
    triggers: &HashSet<String>,
    groups: &'a [(String, HashSet<String>)],
) -> (Option<&'a str>, String) {
    if counts.is_empty() {
        return (None, "The package defines no records of its own.".into());
    }
    let summary = counts
        .iter()
        .map(|(name, count)| format!("{name}={count}"))
        .collect::<Vec<_>>()
        .join(", ");
    if counts.keys().any(|name| triggers.contains(name)) {
        return (
            Some("report_templates"),
            format!("Defines report templates or sections ({summary})."),
        );
    }
    for (kind, models) in groups {
        if counts.keys().all(|name| models.contains(name)) {
            return (
                Some(kind),
                format!("Defines only {kind} records ({summary})."),
            );
        }
    }
    (
        None,
        format!("Records do not determine one package kind ({summary})."),
    )
}
