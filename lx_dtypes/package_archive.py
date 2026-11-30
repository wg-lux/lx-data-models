"""Canonical bounded ZIP decoding shared by authoring and registry uploads."""

import stat
import zipfile
from collections.abc import Mapping
from io import BytesIO
from pathlib import PurePosixPath
from typing import Protocol

import yaml
from pydantic import ValidationError

from lx_dtypes import _rust_core
from lx_dtypes.models.contracts.package_channel import (
    LX_PACKAGE_MANIFEST_FILENAME,
    LxPackageManifest,
)


class BinaryUpload(Protocol):
    def read(self, size: int = -1, /) -> bytes: ...


class PackageArchiveError(ValueError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def package_member_path(raw: str) -> PurePosixPath:
    """Require portable relative paths, including on Windows hosts."""
    return PurePosixPath(_rust_core.archive_member_path(raw))


def read_bounded_zip(
    upload: BinaryUpload,
    *,
    max_zip_bytes: int = 32 * 1024 * 1024,
    max_unpacked_bytes: int = 128 * 1024 * 1024,
    max_files: int = 4096,
) -> dict[str, bytes]:
    if min(max_zip_bytes, max_unpacked_bytes, max_files) <= 0:
        raise ValueError("Upload limits must be positive")
    try:
        content = upload.read(max_zip_bytes + 1)
    except (OSError, ValueError) as exc:
        raise PackageArchiveError(400, "Terminology ZIP could not be read.") from exc
    if len(content) > max_zip_bytes:
        raise PackageArchiveError(413, "Terminology ZIP exceeds the upload limit.")
    files: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            members = _rust_core.ArchiveMembers(
                len(entries), max_files, max_unpacked_bytes
            )
            for info in entries:
                name = members.add_entry(
                    info.orig_filename,
                    info.is_dir(),
                    stat.S_ISLNK(info.external_attr >> 16),
                    info.file_size,
                )
                if name is None:
                    continue
                with archive.open(info) as source:
                    data = source.read(members.remaining + 1)
                members.charge(len(data))
                files[name] = data
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as exc:
        raise PackageArchiveError(
            400, "Terminology upload must be a readable ZIP file."
        ) from exc
    return files


def read_package_zip(
    upload: BinaryUpload,
    *,
    max_zip_bytes: int = 32 * 1024 * 1024,
    max_unpacked_bytes: int = 128 * 1024 * 1024,
    max_files: int = 4096,
) -> dict[str, bytes]:
    files = read_bounded_zip(
        upload,
        max_zip_bytes=max_zip_bytes,
        max_unpacked_bytes=max_unpacked_bytes,
        max_files=max_files,
    )
    prefix = _rust_core.archive_root_prefix(list(files))
    if prefix is not None:
        files = {name.removeprefix(prefix): value for name, value in files.items()}
    return files


def verify_package_manifest(files: Mapping[str, bytes]) -> LxPackageManifest | None:
    """Validate an optional root ``lx-package.json`` against the root ``config.yaml``.

    Archives without the manifest are legacy shares and return ``None``; their
    kind, if any, is the one declared by ``config.yaml``. A present manifest
    must be valid and agree exactly on ``name``, ``version`` and
    ``package_kind``, otherwise the archive is rejected.
    """
    content = files.get(LX_PACKAGE_MANIFEST_FILENAME)
    if content is None:
        return None
    try:
        manifest = LxPackageManifest.model_validate_json(content)
    except ValidationError as exc:
        raise PackageArchiveError(
            400, f"{LX_PACKAGE_MANIFEST_FILENAME} is not a valid lx-package/1 manifest."
        ) from exc
    try:
        config = yaml.safe_load(files["config.yaml"].decode("utf-8"))
    except (KeyError, UnicodeError, yaml.YAMLError) as exc:
        raise PackageArchiveError(
            400, "ZIP requires a valid UTF-8 root config.yaml."
        ) from exc
    if not isinstance(config, Mapping):
        raise PackageArchiveError(400, "config.yaml must contain an object.")
    declared = (
        config.get("name"),
        config.get("version"),
        config.get("package_kind"),
    )
    expected = (manifest.name, manifest.version, manifest.package_kind.value)
    mismatched = _rust_core.archive_manifest_mismatches(declared, expected)
    if mismatched:
        raise PackageArchiveError(
            400,
            f"{LX_PACKAGE_MANIFEST_FILENAME} does not match config.yaml: "
            f"{', '.join(mismatched)}.",
        )
    return manifest
