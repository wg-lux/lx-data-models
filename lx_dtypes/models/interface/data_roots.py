"""Packaged resources and their independent authoring and delivery channels."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType

from lx_dtypes import _rust_core
from lx_dtypes.models.contracts.package_kind import PackageKind
from lx_dtypes.models.data_categories import DataCategory, package_data_root

__all__ = [
    "CHANNEL_CATEGORIES",
    "PACKAGE_CATEGORIES",
    "PACKAGE_KINDS",
    "REGISTRY_DIRECTORIES",
    "RETAINED_RELEASES_DIRECTORY",
    "DataCategory",
    "DataChannel",
    "default_data_roots",
    "module_search_root",
    "package_data_root",
    "resolve_default_data_root",
]


class DataChannel(StrEnum):
    """Sources of definitions or edits, independent of registry activation."""

    BASELINE = "lx-data-models"
    EDITOR = "lx-terminology-editor"
    FRONTEND = "lx-annotate"
    SITE = "site"


# A channel describes what it contributes, not what it can display or import.
# Only the installed distribution supplies a baseline for every category.
CHANNEL_CATEGORIES: Mapping[DataChannel, tuple[DataCategory, ...]] = MappingProxyType(
    {
        DataChannel.BASELINE: tuple(DataCategory),
        DataChannel.EDITOR: (DataCategory.TERMINOLOGY, DataCategory.REPORT_TEMPLATES),
        DataChannel.FRONTEND: (
            DataCategory.REPORT_TEMPLATES,
            DataCategory.STUDIES,
            DataCategory.FORM_CHOICES,
        ),
        DataChannel.SITE: (DataCategory.FORM_CHOICES, DataCategory.VIDEO_MASKS),
    }
)

# Only current config.yaml trees participate in shared package discovery.
# A standalone study document is distinct from a PackageKind.study archive.
PACKAGE_KINDS: Mapping[DataCategory, PackageKind] = MappingProxyType(
    {
        DataCategory.TERMINOLOGY: PackageKind.terminology,
        DataCategory.REFERENCE_DATA: PackageKind.application_data,
        DataCategory.REPORT_TEMPLATES: PackageKind.report_templates,
    }
)
PACKAGE_CATEGORIES: tuple[str, ...] = tuple(
    category.value for category in PACKAGE_KINDS
)
RETAINED_RELEASES_DIRECTORY = DataCategory.RETAINED_RELEASES.value
REGISTRY_DIRECTORIES = (*PACKAGE_CATEGORIES, RETAINED_RELEASES_DIRECTORY)


def default_data_roots() -> tuple[Path, ...]:
    """Return only the immutable data shipped in the installed package.

    Runtime deployments that need another knowledge-base version must resolve it
    through a registry; see :mod:`lx_dtypes.models.interface.registry_location`
    for how its location is chosen. Checkout-relative and settings-based data
    overlays made the effective clinical terminology depend on process working
    directory and are intentionally unsupported.
    """

    return (package_data_root(),)


def resolve_default_data_root() -> Path | None:
    """Return the first packaged data root that exists, or ``None``.

    The returned path contains only the immutable data bundled with this
    installation. It is not influenced by the working directory or settings.
    """
    roots = default_data_roots()
    for root in roots:
        if root.exists():
            return root
    return None


def module_search_root(config_path: Path) -> Path:
    """Include sibling definition categories for current packaged manifests.

    Historical bundles and independently authored module trees retain their
    enclosing directory as the discovery scope.
    """
    return Path(_rust_core.module_search_root(config_path))
