"""Verify the release wheel against its source checkout and an optional prior wheel."""

from __future__ import annotations

import argparse
import subprocess
import tomllib
from configparser import ConfigParser
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile

from packaging.markers import Marker
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

ROOT = Path(__file__).resolve().parents[1]


def payload(wheel: ZipFile) -> set[str]:
    return {
        name
        for name in wheel.namelist()
        if name.startswith("lx_dtypes/") or name == "lx_kb_lint.py"
        if not name.endswith("/")
    }


def dist_info(wheel: ZipFile, filename: str) -> bytes:
    (path,) = (
        name for name in wheel.namelist() if name.endswith(f".dist-info/{filename}")
    )
    return wheel.read(path)


class EntryPoints(ConfigParser):
    def optionxform(self, optionstr: str) -> str:
        return optionstr


def scripts(wheel: ZipFile) -> dict[str, str]:
    config = EntryPoints(interpolation=None)
    config.read_string(dist_info(wheel, "entry_points.txt").decode("utf-8"))
    return dict(config["console_scripts"])


def verify_dependencies(
    dependencies: list[str], extras: dict[str, list[str]], requires_dist: list[str]
) -> None:
    """Check that packaging preserves runtime and optional dependency bounds."""
    expected = {Requirement(item) for item in dependencies}
    for extra, items in extras.items():
        for item in items:
            requirement = Requirement(item)
            condition = f'extra == "{extra}"'
            if requirement.marker:
                condition = f"({requirement.marker}) and {condition}"
            requirement.marker = Marker(condition)
            expected.add(requirement)
    actual = {Requirement(item) for item in requires_dist}
    assert actual == expected, (expected - actual, actual - expected)


def verify(wheel_path: Path, previous_path: Path | None) -> None:
    tracked_paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "lx_dtypes", "lx_kb_lint.py"], cwd=ROOT
    )
    tracked = set(tracked_paths.decode().split("\0")) - {""}
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    with ZipFile(wheel_path) as wheel:
        files = payload(wheel)
        (extension,) = {name for name in files if name.endswith((".so", ".pyd"))}
        assert extension.startswith("lx_dtypes/_rust_core."), extension
        shipped = files - {extension}
        assert shipped == tracked, (tracked - shipped, shipped - tracked)
        for name in sorted(shipped):
            assert wheel.read(name) == (ROOT / name).read_bytes(), name
        assert scripts(wheel) == project["scripts"]
        metadata = BytesParser().parsebytes(dist_info(wheel, "METADATA"))
        assert metadata["Version"] == project["version"]
        assert metadata["Name"] == project["name"]
        assert SpecifierSet(metadata["Requires-Python"]) == SpecifierSet(
            project["requires-python"]
        )
        verify_dependencies(
            project["dependencies"],
            project.get("optional-dependencies", {}),
            metadata.get_all("Requires-Dist", []),
        )
        if previous_path is not None:
            with ZipFile(previous_path) as previous:
                previous_metadata = BytesParser().parsebytes(
                    dist_info(previous, "METADATA")
                )
                for name in ("Name", "Summary"):
                    assert metadata[name] == previous_metadata[name], name
                assert SpecifierSet(metadata["Requires-Python"]) == SpecifierSet(
                    previous_metadata["Requires-Python"]
                )
                assert scripts(previous).items() <= scripts(wheel).items()
                assert dist_info(wheel, "licenses/LICENSE") == dist_info(
                    previous, "licenses/LICENSE"
                )
                assert set(metadata.get_all("Provides-Extra", [])) == set(
                    previous_metadata.get_all("Provides-Extra", [])
                )
                assert {
                    Requirement(item) for item in metadata.get_all("Requires-Dist", [])
                } == {
                    Requirement(item)
                    for item in previous_metadata.get_all("Requires-Dist", [])
                }
                for name in sorted(payload(previous)):
                    if name.startswith("lx_dtypes/data/"):
                        assert wheel.read(name) == previous.read(name), name
    print(f"Verified {len(shipped)} package files, entry points and {extension}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    verify(args.wheel, args.previous)
