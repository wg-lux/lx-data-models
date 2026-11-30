use std::path::PathBuf;
use std::process::ExitCode;

use lx_dtypes_core::knowledge_bases::Catalog;

fn main() -> ExitCode {
    let mut args = std::env::args_os().skip(1);
    let Some(package_root) = args.next().filter(|_| args.next().is_none()) else {
        eprintln!("Usage: lx-dtypes-kb-integrity <lx_dtypes package directory>");
        return ExitCode::from(2);
    };
    let package_root = PathBuf::from(package_root);
    match Catalog::load(&package_root).and_then(|catalog| {
        catalog.verify_content(&package_root)?;
        Ok(catalog)
    }) {
        Ok(catalog) => {
            println!(
                "Verified YAML content digests for {} packaged knowledge bases.",
                catalog.knowledge_bases.len()
            );
            ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("{error}");
            ExitCode::FAILURE
        }
    }
}
