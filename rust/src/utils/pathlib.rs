//! The CPython 3.12 `pathlib`/`posixpath` behaviour the knowledge-base loader
//! depends on, so ported modules make identical path decisions.
//!
//! Paths are handled as raw bytes (`os.fsencode`), as CPython does on POSIX.

use std::collections::HashMap;
use std::ffi::OsString;
use std::fs;
use std::io;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Component, Path, PathBuf};

/// A path operation failed the way the Python call would raise.
#[derive(Debug)]
pub enum PathError {
    /// `Path.resolve()` met a symlink loop: `RuntimeError("Symlink loop from %r")`.
    SymlinkLoop(PathBuf),
    /// An `OSError` for `path` that CPython does not suppress.
    Os { error: io::Error, path: PathBuf },
}

fn bytes(path: &Path) -> &[u8] {
    path.as_os_str().as_bytes()
}

fn path_from(bytes: Vec<u8>) -> PathBuf {
    PathBuf::from(OsString::from_vec(bytes))
}

/// `posixpath.join(a, b)`
fn join(a: &[u8], b: &[u8]) -> Vec<u8> {
    if b.starts_with(b"/") {
        return b.to_vec();
    }
    let mut joined = a.to_vec();
    if !(joined.is_empty() || joined.ends_with(b"/")) {
        joined.push(b'/');
    }
    joined.extend_from_slice(b);
    joined
}

/// `posixpath.split(p)`
fn split(p: &[u8]) -> (Vec<u8>, Vec<u8>) {
    let index = p.iter().rposition(|c| *c == b'/').map_or(0, |i| i + 1);
    let (mut head, tail) = (p[..index].to_vec(), p[index..].to_vec());
    if !head.is_empty() && head.iter().any(|c| *c != b'/') {
        while head.last() == Some(&b'/') {
            head.pop();
        }
    }
    (head, tail)
}

/// `posixpath.normpath(p)`
fn normpath(p: &[u8]) -> Vec<u8> {
    if p.is_empty() {
        return b".".to_vec();
    }
    let initial_slashes = if p.starts_with(b"//") && !p.starts_with(b"///") {
        2
    } else {
        usize::from(p.starts_with(b"/"))
    };
    let mut parts: Vec<&[u8]> = Vec::new();
    for part in p.split(|c| *c == b'/') {
        if part.is_empty() || part == b"." {
            continue;
        }
        if part != b".."
            || (initial_slashes == 0 && parts.is_empty())
            || parts.last() == Some(&&b".."[..])
        {
            parts.push(part);
        } else if !parts.is_empty() {
            parts.pop();
        }
    }
    let mut normalized = vec![b'/'; initial_slashes];
    normalized.extend(parts.join(&b'/'));
    if normalized.is_empty() {
        b".".to_vec()
    } else {
        normalized
    }
}

/// `posixpath.abspath(p)`
fn abspath(p: &[u8]) -> io::Result<Vec<u8>> {
    if p.starts_with(b"/") {
        return Ok(normpath(p));
    }
    let cwd = std::env::current_dir()?;
    Ok(normpath(&join(bytes(&cwd), p)))
}

/// `posixpath._joinrealpath(path, rest, strict=False, seen)`
fn join_realpath(
    mut path: Vec<u8>,
    rest: &[u8],
    seen: &mut HashMap<Vec<u8>, Option<Vec<u8>>>,
) -> Result<(Vec<u8>, bool), PathError> {
    let mut rest = rest;
    if rest.starts_with(b"/") {
        rest = &rest[1..];
        path = b"/".to_vec();
    }
    while !rest.is_empty() {
        let (name, remainder) = match rest.iter().position(|c| *c == b'/') {
            Some(index) => (&rest[..index], &rest[index + 1..]),
            None => (rest, &b""[..]),
        };
        rest = remainder;
        if name.is_empty() || name == b"." {
            continue;
        }
        if name == b".." {
            if path.is_empty() {
                path = b"..".to_vec();
            } else {
                let (head, tail) = split(&path);
                path = if tail == b".." {
                    join(&join(&head, b".."), b"..")
                } else {
                    head
                };
            }
            continue;
        }
        let new_path = join(&path, name);
        let is_link = fs::symlink_metadata(path_from(new_path.clone()))
            .is_ok_and(|metadata| metadata.file_type().is_symlink());
        if !is_link {
            path = new_path;
            continue;
        }
        if let Some(cached) = seen.get(&new_path) {
            match cached {
                Some(resolved) => {
                    path = resolved.clone();
                    continue;
                }
                // An unresolved symlink seen again: a loop.
                None => return Ok((join(&new_path, rest), false)),
            }
        }
        seen.insert(new_path.clone(), None);
        let target = fs::read_link(path_from(new_path.clone())).map_err(|error| PathError::Os {
            error,
            path: path_from(new_path.clone()),
        })?;
        let (resolved, ok) = join_realpath(path, bytes(&target), seen)?;
        if !ok {
            return Ok((join(&resolved, rest), false));
        }
        seen.insert(new_path, Some(resolved.clone()));
        path = resolved;
    }
    Ok((path, true))
}

fn is_eloop(error: &io::Error) -> bool {
    error.raw_os_error() == Some(libc::ELOOP)
}

/// `Path.resolve()` (non-strict): `os.path.realpath` plus the symlink-loop check.
pub fn resolve(path: &Path) -> Result<PathBuf, PathError> {
    let (real, _) = join_realpath(Vec::new(), bytes(path), &mut HashMap::new())?;
    let absolute = path_from(abspath(&real).map_err(|error| PathError::Os {
        error,
        path: path.to_path_buf(),
    })?);
    match fs::metadata(&absolute) {
        Err(error) if is_eloop(&error) => Err(PathError::SymlinkLoop(absolute)),
        _ => Ok(absolute),
    }
}

/// `pathlib._ignore_error`: errors that make `exists()`/`is_dir()` false.
fn ignored(error: &io::Error) -> bool {
    match error.raw_os_error() {
        Some(code) => [libc::ENOENT, libc::ENOTDIR, libc::EBADF, libc::ELOOP].contains(&code),
        // Embedded NUL bytes: CPython's ValueError also yields False.
        None => error.kind() == io::ErrorKind::InvalidInput,
    }
}

/// `path.exists() and path.is_dir()`, raising the errors CPython raises.
pub fn is_existing_dir(path: &Path) -> Result<bool, PathError> {
    match fs::metadata(path) {
        Ok(metadata) => Ok(metadata.is_dir()),
        Err(error) if ignored(&error) => Ok(false),
        Err(error) => Err(PathError::Os {
            error,
            path: path.to_path_buf(),
        }),
    }
}

fn read_dir_entries(path: &Path) -> Vec<fs::DirEntry> {
    // Unreadable directories are skipped, like scandir errors in pathlib.
    fs::read_dir(path).map_or_else(|_| Vec::new(), |entries| entries.flatten().collect())
}

/// `list(path.rglob(name))` in CPython 3.12 order for a literal `name`.
///
/// Directories come from `Path.walk()` without following symlinks; every
/// entry called `name` (of any type) in each of them is yielded.
pub fn rglob_literal(root: &Path, name: &str) -> Vec<PathBuf> {
    let mut starting_points = vec![root.to_path_buf()];
    let mut stack = vec![root.to_path_buf()];
    while let Some(directory) = stack.pop() {
        let children: Vec<PathBuf> = read_dir_entries(&directory)
            .into_iter()
            .filter(|entry| entry.file_type().is_ok_and(|kind| kind.is_dir()))
            .map(|entry| directory.join(entry.file_name()))
            .collect();
        starting_points.extend(children.iter().cloned());
        stack.extend(children.into_iter().rev());
    }
    starting_points
        .iter()
        .flat_map(|directory| {
            read_dir_entries(directory)
                .into_iter()
                .filter(|entry| entry.file_name().as_bytes() == name.as_bytes())
                .map(|entry| directory.join(entry.file_name()))
        })
        .collect()
}

/// A `PurePosixPath` reduced to what the loader compares: anchor and parts.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PurePath {
    absolute: bool,
    parts: Vec<OsString>,
}

impl PurePath {
    pub fn new(path: &Path) -> Self {
        let mut absolute = false;
        let mut parts = Vec::new();
        for component in path.components() {
            match component {
                Component::RootDir => absolute = true,
                Component::CurDir | Component::Prefix(_) => {}
                Component::ParentDir => parts.push(OsString::from("..")),
                Component::Normal(part) => parts.push(part.to_os_string()),
            }
        }
        Self { absolute, parts }
    }

    /// `PurePath.parent`; the anchor (or `.`) is its own parent.
    pub fn parent(&self) -> Self {
        let mut parent = self.clone();
        parent.parts.pop();
        parent
    }

    /// `PurePath.parents`, nearest first.
    pub fn parents(&self) -> impl Iterator<Item = PurePath> + '_ {
        (0..self.parts.len()).rev().map(|length| PurePath {
            absolute: self.absolute,
            parts: self.parts[..length].to_vec(),
        })
    }

    /// `PurePath.name`: the final part, or empty for an anchor or `.`.
    pub fn name(&self) -> &[u8] {
        self.parts.last().map_or(&b""[..], |part| part.as_bytes())
    }

    pub fn to_path_buf(&self) -> PathBuf {
        if self.absolute {
            let mut path = PathBuf::from("/");
            path.extend(&self.parts);
            path
        } else if self.parts.is_empty() {
            PathBuf::from(".")
        } else {
            self.parts.iter().collect()
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalizes_like_posixpath() {
        assert_eq!(normpath(b"a/./b/../c//"), b"a/c");
        assert_eq!(normpath(b"/../a"), b"/a");
        assert_eq!(normpath(b"../../a"), b"../../a");
        assert_eq!(normpath(b"//a"), b"//a");
        assert_eq!(normpath(b"///a"), b"/a");
        assert_eq!(normpath(b""), b".");
        assert_eq!(split(b"/a/b"), (b"/a".to_vec(), b"b".to_vec()));
        assert_eq!(split(b"//"), (b"//".to_vec(), Vec::new()));
        assert_eq!(join(b"a", b"/b"), b"/b");
    }

    #[test]
    fn pure_path_parents_match_pathlib() {
        let path = PurePath::new(Path::new("/x/data/terminology/m/config.yaml"));
        let parents: Vec<PathBuf> = path.parents().map(|p| p.to_path_buf()).collect();
        assert_eq!(parents.last().unwrap(), Path::new("/"));
        assert_eq!(parents[0], Path::new("/x/data/terminology/m"));
        assert_eq!(
            PurePath::new(Path::new("a")).parent().to_path_buf(),
            Path::new(".")
        );
        assert_eq!(
            PurePath::new(Path::new("/")).parent().to_path_buf(),
            Path::new("/")
        );
    }
}
