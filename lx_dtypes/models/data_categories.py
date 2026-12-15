"""Packaged resource locations shared by contracts and runtime loaders."""

from enum import StrEnum
from pathlib import Path, PurePosixPath


def package_data_root() -> Path:
    """Return the ``lx_dtypes/data`` directory of the installed package."""
    return Path(__file__).resolve().parents[1] / "data"


class DataCategory(StrEnum):
    """Disjoint resource locations relative to the immutable wheel data root."""

    TERMINOLOGY = "terminology"
    REFERENCE_DATA = "reference_data"
    REPORT_TEMPLATES = "report_templates"
    STUDIES = "studies"
    FORM_CHOICES = "vocabularies/form_choices"
    TABLE_IMPORT = "vocabularies/table_import_vocabulary.yml"
    MIGRATIONS = "migrations"
    VIDEO_MASKS = "video_masks"
    RETAINED_RELEASES = "release_archive"

    @property
    def parts(self) -> tuple[str, ...]:
        return PurePosixPath(self.value).parts

    def packaged_path(self) -> Path:
        """Return the baseline location, never a deployment or user path."""
        return package_data_root().joinpath(*self.parts)
