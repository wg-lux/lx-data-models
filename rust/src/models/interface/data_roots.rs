//! Port of `module_search_root` from `lx_dtypes/models/interface/data_roots.py`.

use std::path::{Path, PathBuf};

use crate::utils::pathlib::PurePath;

/// Folders of `data/` that hold current, editable packages by role.
/// Retained releases live in `data/release_archive/` and are not a category.
pub const PACKAGE_CATEGORIES: [&str; 3] = ["terminology", "reference_data", "report_templates"];

/// The directory whose configs count as one release tree for `config_path`.
///
/// Current packaged manifests (`.../data/<category>/...`, see [`PACKAGE_CATEGORIES`])
/// share the `data` directory; anything under a current or legacy release archive, and
/// independently authored trees, keep their enclosing directory.
pub fn module_search_root(config_path: &Path) -> PathBuf {
    let path = PurePath::new(config_path);
    let root = path.parent().parent();
    for ancestor in path.parents() {
        if matches!(ancestor.name(), b"release_archive" | b"versions") {
            break;
        }
        let category = PACKAGE_CATEGORIES
            .iter()
            .any(|name| ancestor.name() == name.as_bytes());
        if category && ancestor.parent().name() == b"data" {
            return ancestor.parent().to_path_buf();
        }
    }
    root.to_path_buf()
}
