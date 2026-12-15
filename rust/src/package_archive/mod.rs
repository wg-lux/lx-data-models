//! Validation policy for ZIP members and terminology package manifests.

#[cfg(feature = "python")]
pub(crate) mod python;

use std::collections::HashSet;
use std::fmt;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ArchiveError {
    pub status: u16,
    pub message: &'static str,
}

impl fmt::Display for ArchiveError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(self.message)
    }
}

impl std::error::Error for ArchiveError {}

const fn bad_archive(message: &'static str) -> ArchiveError {
    ArchiveError {
        status: 400,
        message,
    }
}

const fn archive_too_large(message: &'static str) -> ArchiveError {
    ArchiveError {
        status: 413,
        message,
    }
}

const UNSAFE_PATH: ArchiveError = bad_archive("Unsafe ZIP entry path.");
const TOO_MANY_ENTRIES: ArchiveError =
    archive_too_large("Terminology ZIP contains too many entries.");
const UNPACKED_SIZE: ArchiveError =
    archive_too_large("Unpacked terminology exceeds the size limit.");
const MISSING_CONFIG: ArchiveError =
    bad_archive("Terminology ZIP must contain a root config.yaml.");

fn normalize_member(raw: &[u8]) -> Result<Vec<u8>, ArchiveError> {
    if raw.starts_with(b"/") || raw.iter().any(|byte| matches!(byte, 0 | b'\\' | b':')) {
        return Err(UNSAFE_PATH);
    }

    let mut normalized = Vec::with_capacity(raw.len());
    for part in raw.split(|byte| *byte == b'/') {
        match part {
            b"" | b"." => continue,
            b".." => return Err(UNSAFE_PATH),
            _ => {}
        }
        if !normalized.is_empty() {
            normalized.push(b'/');
        }
        normalized.extend_from_slice(part);
    }

    if normalized.is_empty() {
        return Err(UNSAFE_PATH);
    }
    Ok(normalized)
}

/// Require a portable relative archive path and remove redundant separators and dots.
pub fn package_member_path(raw: &str) -> Result<String, ArchiveError> {
    normalize_member(raw.as_bytes())
        .map(|name| String::from_utf8(name).expect("path was valid UTF-8"))
}

fn parents(name: &[u8]) -> impl Iterator<Item = &[u8]> {
    name.iter()
        .enumerate()
        .filter_map(|(offset, byte)| (*byte == b'/').then_some(&name[..offset]))
}

fn is_metadata(name: &[u8]) -> bool {
    name.split(|byte| *byte == b'/').next() == Some(b"__MACOSX")
        || name.rsplit(|byte| *byte == b'/').next() == Some(b".DS_Store")
}

/// Tracks archive members in archive order with a budget for their decoded contents.
#[derive(Debug)]
pub struct BoundedZip {
    entries: HashSet<Vec<u8>>,
    directories: HashSet<Vec<u8>>,
    files: HashSet<Vec<u8>>,
    remaining: usize,
    max_files: usize,
}

impl BoundedZip {
    pub fn new(
        entry_count: usize,
        max_files: usize,
        max_unpacked_bytes: usize,
    ) -> Result<Self, ArchiveError> {
        if max_files == 0 || max_unpacked_bytes == 0 {
            return Err(bad_archive("Upload limits must be positive"));
        }
        if entry_count > max_files {
            return Err(TOO_MANY_ENTRIES);
        }
        Ok(Self {
            entries: HashSet::new(),
            directories: HashSet::new(),
            files: HashSet::new(),
            remaining: max_unpacked_bytes,
            max_files,
        })
    }

    pub const fn remaining(&self) -> usize {
        self.remaining
    }

    /// Return the normalized path of a file to decode, or skip a directory or metadata.
    pub fn add_entry(
        &mut self,
        raw: &str,
        directory: bool,
        symlink: bool,
        declared_size: u64,
    ) -> Result<Option<String>, ArchiveError> {
        self.add_entry_bytes(raw.as_bytes(), directory, symlink, declared_size)
            .map(|name| name.map(|name| String::from_utf8(name).expect("path was valid UTF-8")))
    }

    fn add_entry_bytes(
        &mut self,
        raw: &[u8],
        directory: bool,
        symlink: bool,
        declared_size: u64,
    ) -> Result<Option<Vec<u8>>, ArchiveError> {
        if self.entries.len() >= self.max_files {
            return Err(TOO_MANY_ENTRIES);
        }
        let name = normalize_member(raw)?;
        if self.entries.contains(&name) {
            return Err(bad_archive("ZIP contains duplicate entry paths."));
        }
        if symlink {
            return Err(bad_archive("ZIP symlinks are not supported."));
        }

        if directory || raw.ends_with(b"/") {
            if self.files.contains(&name)
                || parents(&name).any(|parent| self.files.contains(parent))
            {
                return Err(bad_archive("ZIP contains conflicting paths."));
            }
            self.entries.insert(name.clone());
            self.directories.insert(name);
            return Ok(None);
        }

        if is_metadata(&name) {
            self.entries.insert(name);
            return Ok(None);
        }

        if self.directories.contains(&name)
            || parents(&name).any(|parent| self.files.contains(parent))
        {
            return Err(bad_archive(
                "ZIP contains duplicate or conflicting file paths.",
            ));
        }
        if declared_size > self.remaining as u64 {
            return Err(UNPACKED_SIZE);
        }

        self.directories.extend(parents(&name).map(<[u8]>::to_vec));
        self.entries.insert(name.clone());
        self.files.insert(name.clone());
        Ok(Some(name))
    }

    /// Charge the actual decoded length before visiting the next member.
    pub fn charge(&mut self, bytes: usize) -> Result<(), ArchiveError> {
        self.remaining = self.remaining.checked_sub(bytes).ok_or(UNPACKED_SIZE)?;
        Ok(())
    }
}

/// Return the single enclosing folder (including its separator), if any.
pub fn package_root_prefix<'a>(
    members: impl IntoIterator<Item = &'a str>,
) -> Result<Option<&'a str>, ArchiveError> {
    let mut prefix = None;
    let mut root_config = false;
    let mut single_folder = true;
    for member in members {
        if member == "config.yaml" {
            return Ok(None);
        }
        if let Some((root, relative)) = member.split_once('/') {
            let folder = &member[..=root.len()];
            if prefix.get_or_insert(folder) != &folder {
                single_folder = false;
            }
            root_config |= relative == "config.yaml";
        } else {
            single_folder = false;
        }
    }
    if single_folder && root_config {
        return Ok(prefix);
    }
    Err(MISSING_CONFIG)
}

/// List manifest disagreements in the same order as their config fields.
pub fn manifest_mismatches<T: PartialEq>(
    declared: [Option<T>; 3],
    expected: [T; 3],
) -> Vec<&'static str> {
    ["name", "version", "package_kind"]
        .into_iter()
        .zip(declared.into_iter().zip(expected))
        .filter_map(|(field, (left, right))| (left != Some(right)).then_some(field))
        .collect()
}
