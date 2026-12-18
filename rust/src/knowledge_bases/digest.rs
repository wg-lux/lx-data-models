use std::fs::{self, File};
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};

pub enum ResourceKind {
    Directory,
    File,
    Other,
}

/// Resource operations shared by native filesystem paths and Python Traversables.
pub trait Resource: Sized {
    type Error;

    fn children(&self) -> Result<Vec<(String, Self)>, Self::Error>;
    fn kind(&self) -> Result<ResourceKind, Self::Error>;
    fn update_digest(&self, digest: &mut Sha256) -> Result<(), Self::Error>;

    fn check_depth(&self, _depth: usize) -> Result<(), Self::Error> {
        Ok(())
    }
}

/// Hash each YAML file in sibling-name order, descending into each directory before
/// visiting the next sibling. Each path and each body is followed by a NUL byte.
pub fn resource_content_sha256<R: Resource>(root: &R) -> Result<String, R::Error> {
    fn children<R: Resource>(root: &R) -> Result<impl Iterator<Item = (String, R)>, R::Error> {
        let mut entries = root.children()?;
        entries.sort_by(|(left, _), (right, _)| left.cmp(right));
        Ok(entries.into_iter())
    }

    let mut digest = Sha256::new();
    let mut stack = vec![(String::new(), children(root)?)];
    while let Some((parent, entries)) = stack.last_mut() {
        let Some((name, resource)) = entries.next() else {
            stack.pop();
            continue;
        };
        let relative = if parent.is_empty() {
            name
        } else {
            format!("{parent}/{name}")
        };
        match resource.kind()? {
            ResourceKind::Directory => {
                resource.check_depth(stack.len())?;
                stack.push((relative, children(&resource)?));
            }
            ResourceKind::File
                if relative
                    .rsplit('/')
                    .next()
                    .and_then(|name| name.rsplit_once('.'))
                    .is_some_and(|(stem, suffix)| {
                        !stem.is_empty()
                            && (suffix.eq_ignore_ascii_case("yml")
                                || suffix.eq_ignore_ascii_case("yaml"))
                    }) =>
            {
                digest.update(relative.as_bytes());
                digest.update(b"\0");
                resource.update_digest(&mut digest)?;
                digest.update(b"\0");
            }
            _ => (),
        }
    }
    Ok(format!("{:x}", digest.finalize()))
}

struct FilesystemResource {
    path: PathBuf,
    depth_limit: usize,
}

impl Resource for FilesystemResource {
    type Error = io::Error;

    fn children(&self) -> Result<Vec<(String, Self)>, Self::Error> {
        fs::read_dir(&self.path)?
            .map(|entry| {
                let entry = entry?;
                let name = entry.file_name().into_string().map_err(|_| {
                    io::Error::new(ErrorKind::InvalidData, "resource name is not UTF-8")
                })?;
                Ok((
                    name,
                    Self {
                        path: entry.path(),
                        depth_limit: self.depth_limit,
                    },
                ))
            })
            .collect()
    }

    fn kind(&self) -> Result<ResourceKind, Self::Error> {
        match self.path.metadata() {
            Ok(meta) if meta.is_dir() => Ok(ResourceKind::Directory),
            Ok(meta) if meta.is_file() => Ok(ResourceKind::File),
            Ok(_) => Ok(ResourceKind::Other),
            Err(error) if error.kind() == ErrorKind::NotFound => Ok(ResourceKind::Other),
            Err(error) => Err(error),
        }
    }

    fn update_digest(&self, digest: &mut Sha256) -> Result<(), Self::Error> {
        io::copy(&mut File::open(&self.path)?, digest)?;
        Ok(())
    }

    fn check_depth(&self, depth: usize) -> io::Result<()> {
        if depth >= self.depth_limit {
            return Err(io::Error::other("maximum recursion depth exceeded"));
        }
        Ok(())
    }
}

pub fn knowledge_base_content_sha256(root: &Path) -> io::Result<String> {
    filesystem_digest(root.to_owned(), usize::MAX)
}

pub(super) fn filesystem_digest(path: PathBuf, depth_limit: usize) -> io::Result<String> {
    resource_content_sha256(&FilesystemResource { path, depth_limit })
}
