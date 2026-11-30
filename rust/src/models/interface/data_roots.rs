//! Port of `module_search_root` from `lx_dtypes/models/interface/data_roots.py`.

use std::path::{Path, PathBuf};

use crate::utils::pathlib::PurePath;

/// The directory whose configs count as one release tree for `config_path`.
///
/// Current packaged manifests (`.../data/terminology|report_templates/...`)
/// share the `data` directory; anything under a `versions` directory, and
/// independently authored trees, keep their enclosing directory.
pub fn module_search_root(config_path: &Path) -> PathBuf {
    let path = PurePath::new(config_path);
    let root = path.parent().parent();
    for ancestor in path.parents() {
        if ancestor.name() == b"versions" {
            break;
        }
        let category = matches!(ancestor.name(), b"terminology" | b"report_templates");
        if category && ancestor.parent().name() == b"data" {
            return ancestor.parent().to_path_buf();
        }
    }
    root.to_path_buf()
}
