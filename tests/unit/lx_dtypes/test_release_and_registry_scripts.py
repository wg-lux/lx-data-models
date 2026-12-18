from __future__ import annotations

import json
import tarfile
import tomllib
import zipfile
from argparse import Namespace
from io import BytesIO
from pathlib import Path

import pytest
from _pytest.capture import CaptureFixture
from _pytest.monkeypatch import MonkeyPatch
from packaging.requirements import Requirement

from lx_dtypes.scripts.kb_registry import _add_entry
from lx_dtypes.scripts.release import (
    build_parser,
    cmd_build,
    read_project_version,
    read_version_locations,
    verify_knowledge_base_artifacts,
    verify_migration_artifacts,
    verify_storage_artifacts,
    verify_wheel_platform_tags,
    version_mismatches,
    write_project_version,
)


def test_add_entry_writes_expected_registry_shape(tmp_path: Path) -> None:
    registry_path = tmp_path / "kb_registry.json"
    data_root = tmp_path / "data"
    data_root.mkdir()

    _add_entry(
        registry_path=registry_path,
        module_name="report_template_examples",
        version="0.1.0",
        input_dirs=[data_root],
        medical_field="gastroenterology",
    )

    payload = json.loads(registry_path.read_text())
    assert payload == {
        "modules": {
            "report_template_examples": {
                "0.1.0": {
                    "medical_field": "gastroenterology",
                    "sources": [
                        {
                            "kind": "filesystem",
                            "input_dirs": [str(data_root.resolve())],
                        }
                    ],
                }
            }
        }
    }


def test_write_project_version_does_not_rewrite_kb_module_versions(
    monkeypatch: MonkeyPatch, tmp_path: Path
) -> None:
    project_root = tmp_path
    pyproject_path = project_root / "pyproject.toml"
    pyproject_path.write_text('[project]\nname = "lx-dtypes"\nversion = "0.1.1"\n')
    kb_config_path = (
        project_root
        / "lx_dtypes"
        / "data"
        / "terminology"
        / "star_upper_gi"
        / "config.yaml"
    )
    kb_config_path.parent.mkdir(parents=True)
    kb_config_path.write_text("name: star_upper_gi\nversion: 0.1.1\n")
    demo_kb_config_path = project_root / "demo-data" / "star_upper_gi" / "config.yaml"
    demo_kb_config_path.parent.mkdir(parents=True)
    demo_kb_config_path.write_text("name: star_upper_gi\nversion: 0.1.1\n")
    kb_package_path = project_root / "package.nix"
    kb_package_path.write_text('version = "0.1.1";\nkbModuleVersion = "0.1.1";\n')

    monkeypatch.chdir(project_root)

    import lx_dtypes.scripts.release as release_module

    monkeypatch.setattr(release_module, "_project_root", lambda: project_root)
    monkeypatch.setattr(release_module, "_pyproject_path", lambda: pyproject_path)
    monkeypatch.setattr(
        release_module,
        "_init_path",
        lambda: project_root / "lx_dtypes" / "__init__.py",
    )
    assert read_project_version() == "0.1.1"
    write_project_version("0.1.2")
    assert read_project_version() == "0.1.2"
    assert "version: 0.1.1" in kb_config_path.read_text()
    assert "version: 0.1.1" in demo_kb_config_path.read_text()
    assert 'version = "0.1.1";' in kb_package_path.read_text()
    assert 'kbModuleVersion = "0.1.1";' in kb_package_path.read_text()


def test_cmd_build_checks_only_current_version_artifacts(
    monkeypatch: MonkeyPatch, tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "lx-dtypes"\nversion = "0.2.14"\n'
    )
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    old_wheel = dist_dir / "lx_dtypes-0.2.13-py3-none-any.whl"
    current_wheel = dist_dir / "lx_dtypes-0.2.14-py3-none-any.whl"
    current_sdist = dist_dir / "lx_dtypes-0.2.14.tar.gz"
    for artifact in (old_wheel, current_wheel, current_sdist):
        artifact.touch()

    import lx_dtypes.scripts.release as release_module

    commands: list[list[str]] = []
    monkeypatch.setattr(release_module, "_project_root", lambda: tmp_path)
    monkeypatch.setattr(
        release_module, "_pyproject_path", lambda: tmp_path / "pyproject.toml"
    )
    monkeypatch.setattr(
        release_module,
        "run_command",
        lambda args, *, cwd: commands.append(args),
    )
    verified_artifacts: list[Path] = []
    verified_storage: list[Path] = []
    monkeypatch.setattr(
        release_module,
        "verify_storage_artifacts",
        lambda *, version, artifacts: verified_storage.extend(artifacts),
    )
    monkeypatch.setattr(
        release_module,
        "verify_migration_artifacts",
        lambda root, *, version, artifacts: verified_artifacts.extend(artifacts),
    )
    verified_knowledge_base_artifacts: list[Path] = []
    monkeypatch.setattr(
        release_module,
        "verify_knowledge_base_artifacts",
        lambda root, *, version, artifacts: verified_knowledge_base_artifacts.extend(
            artifacts
        ),
    )

    assert cmd_build(Namespace()) == 0
    assert verified_artifacts == [current_wheel, current_sdist]
    assert verified_storage == [current_wheel, current_sdist]
    assert verified_knowledge_base_artifacts == [current_wheel, current_sdist]
    assert commands[1][-1] == "lx_dtypes.scripts.verify_packaged_report_templates"
    assert commands[2][-2:] == [str(current_wheel), str(current_sdist)]
    assert str(old_wheel) not in commands[2]
    output = capsys.readouterr().out
    assert "lx-dtypes 0.2.14 artifacts only" in output
    assert "do not upload dist/*" in output


def _write_release_artifacts(
    root: Path,
    *,
    version: str,
    include_migration: bool = True,
    artifact_migration_contents: bytes | None = None,
    include_knowledge_base: bool = True,
    artifact_knowledge_base_contents: bytes | None = None,
) -> list[Path]:
    migration_root = root / "lx_dtypes" / "django" / "migrations"
    migration_root.mkdir(parents=True)
    migration_contents = b"from django.db import migrations\n"
    migration_path = migration_root / "0001_initial.py"
    migration_path.write_bytes(migration_contents)
    (migration_root / "max_migration.txt").write_text("0001_initial\n")
    packaged_migration_contents = artifact_migration_contents or migration_contents
    knowledge_base_root = (
        root / "lx_dtypes" / "data" / "report_templates" / "report_template_examples"
    )
    knowledge_base_root.mkdir(parents=True)
    knowledge_base_contents = b"name: report_template_examples\nversion: 0.1.0\n"
    (knowledge_base_root / "config.yaml").write_bytes(knowledge_base_contents)
    packaged_knowledge_base_contents = (
        artifact_knowledge_base_contents or knowledge_base_contents
    )

    wheel = root / f"lx_dtypes-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, mode="w") as archive:
        if include_migration:
            archive.writestr(
                "lx_dtypes/django/migrations/0001_initial.py",
                packaged_migration_contents,
            )
        archive.writestr(
            "lx_dtypes/django/migrations/max_migration.txt",
            "0001_initial\n",
        )
        if include_knowledge_base:
            archive.writestr(
                "lx_dtypes/data/report_templates/report_template_examples/config.yaml",
                packaged_knowledge_base_contents,
            )

    sdist = root / f"lx_dtypes-{version}.tar.gz"
    with tarfile.open(sdist, mode="w:gz") as archive:
        files = {
            "lx_dtypes/django/migrations/max_migration.txt": b"0001_initial\n",
        }
        if include_migration:
            files["lx_dtypes/django/migrations/0001_initial.py"] = (
                packaged_migration_contents
            )
        if include_knowledge_base:
            files[
                "lx_dtypes/data/report_templates/report_template_examples/config.yaml"
            ] = packaged_knowledge_base_contents
        for relative_path, contents in files.items():
            info = tarfile.TarInfo(f"lx_dtypes-{version}/{relative_path}")
            info.size = len(contents)
            archive.addfile(info, BytesIO(contents))
    return [wheel, sdist]


def test_verify_migration_artifacts_matches_source_tree(tmp_path: Path) -> None:
    artifacts = _write_release_artifacts(tmp_path, version="0.2.16")

    verify_migration_artifacts(
        tmp_path,
        version="0.2.16",
        artifacts=artifacts,
    )


@pytest.mark.parametrize("kind", ["whl", "tar.gz"])
@pytest.mark.parametrize(
    "entry",
    [
        "temp/run.yml",
        "storage/registry.json",
        "docs/_build/index.html",
        ".envrc",
        "output",
        "demo-data/example.yml",
        "tests/conftest.py",
        ".agents/skills/example.md",
        "devenv.nix",
        "../escape.py",
    ],
)
def test_release_rejects_runtime_storage(tmp_path: Path, kind: str, entry: str) -> None:
    artifact = tmp_path / f"lx_dtypes-0.2.16.{kind}"
    if kind == "whl":
        with zipfile.ZipFile(artifact, "w") as archive:
            archive.writestr(entry, "scratch")
    else:
        with tarfile.open(artifact, "w:gz") as archive:
            # Reject symlinks as well as regular file contents.
            info = tarfile.TarInfo(f"lx_dtypes-0.2.16/{entry}")
            info.type = tarfile.SYMTYPE
            info.linkname = "../source"
            archive.addfile(info)
    with pytest.raises(
        SystemExit, match="contains (generated/runtime storage|invalid member)"
    ):
        verify_storage_artifacts(version="0.2.16", artifacts=[artifact])


def test_release_storage_check_preserves_packaged_data(tmp_path: Path) -> None:
    artifacts = _write_release_artifacts(tmp_path, version="0.2.16")
    verify_storage_artifacts(version="0.2.16", artifacts=artifacts)


def test_verify_migration_artifacts_rejects_packaging_omission(
    tmp_path: Path,
) -> None:
    artifacts = _write_release_artifacts(
        tmp_path,
        version="0.2.16",
        include_migration=False,
    )

    with pytest.raises(SystemExit, match="missing migration"):
        verify_migration_artifacts(
            tmp_path,
            version="0.2.16",
            artifacts=artifacts,
        )


def test_verify_migration_artifacts_rejects_content_drift(tmp_path: Path) -> None:
    artifacts = _write_release_artifacts(
        tmp_path,
        version="0.2.16",
        artifact_migration_contents=b"from django.db import models\n",
    )

    with pytest.raises(SystemExit, match="differs from the source tree"):
        verify_migration_artifacts(
            tmp_path,
            version="0.2.16",
            artifacts=artifacts,
        )


def test_verify_knowledge_base_artifacts_matches_source_tree(tmp_path: Path) -> None:
    artifacts = _write_release_artifacts(tmp_path, version="0.2.17")

    verify_knowledge_base_artifacts(
        tmp_path,
        version="0.2.17",
        artifacts=artifacts,
    )


def test_verify_knowledge_base_artifacts_rejects_packaging_omission(
    tmp_path: Path,
) -> None:
    artifacts = _write_release_artifacts(
        tmp_path,
        version="0.2.17",
        include_knowledge_base=False,
    )

    with pytest.raises(SystemExit, match="knowledge-base data contract differs"):
        verify_knowledge_base_artifacts(
            tmp_path,
            version="0.2.17",
            artifacts=artifacts,
        )


def test_verify_knowledge_base_artifacts_rejects_content_drift(
    tmp_path: Path,
) -> None:
    artifacts = _write_release_artifacts(
        tmp_path,
        version="0.2.17",
        artifact_knowledge_base_contents=(
            b"name: report_template_examples\nversion: 9.9.9\n"
        ),
    )

    with pytest.raises(SystemExit, match="knowledge-base data contract differs"):
        verify_knowledge_base_artifacts(
            tmp_path,
            version="0.2.17",
            artifacts=artifacts,
        )


def _release_project(tmp_path: Path, monkeypatch: MonkeyPatch) -> Path:
    """Create a minimal project with every versioned release file at 0.1.1."""
    import lx_dtypes.scripts.release as release_module

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "lx-dtypes"\nversion = "0.1.1"\n'
    )
    (tmp_path / "CITATION.cff").write_text(
        'cff-version: 1.2.0\ntitle: "lx-dtypes"\nversion: 0.1.1\n'
        "date-released: 2026-01-01\n"
    )
    (tmp_path / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n\n### Added\n- Thing.\n\n"
        "## [0.1.1] - 2026-01-01\n"
    )
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "lx-dtypes"\nversion = "0.1.1"\n'
        'source = { editable = "." }\n'
    )
    kb_config = tmp_path / "lx_dtypes" / "data" / "config.yaml"
    kb_config.parent.mkdir(parents=True)
    kb_config.write_text("name: star_upper_gi\nversion: 0.1.1\n")
    monkeypatch.setattr(release_module, "_project_root", lambda: tmp_path)
    monkeypatch.setattr(
        release_module, "_pyproject_path", lambda: tmp_path / "pyproject.toml"
    )
    monkeypatch.setattr(
        release_module, "_init_path", lambda: tmp_path / "lx_dtypes" / "__init__.py"
    )
    return tmp_path


def test_prepare_updates_every_release_file(
    monkeypatch: MonkeyPatch, tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    import lx_dtypes.scripts.release as release_module

    root = _release_project(tmp_path, monkeypatch)
    commands: list[list[str]] = []

    def fake_lock(args: list[str], *, cwd: Path) -> None:
        commands.append(args)
        lock = root / "uv.lock"
        lock.write_text(lock.read_text().replace('"0.1.1"', '"0.2.0"'))

    monkeypatch.setattr(release_module, "run_command", fake_lock)
    args = build_parser().parse_args(
        ["prepare", "0.2.0", "--release-date", "2026-11-23"]
    )
    assert args.func(args) == 0

    assert commands == [["uv", "lock"]]
    assert read_version_locations() == {
        "pyproject.toml": "0.2.0",
        "CITATION.cff": "0.2.0",
        "uv.lock": "0.2.0",
    }
    citation = (root / "CITATION.cff").read_text()
    assert 'version: "0.2.0"' in citation
    assert "date-released: 2026-11-23" in citation
    changelog = (root / "CHANGELOG.md").read_text()
    assert "## [0.2.0] - Unreleased\n\n### Added\n- Thing." in changelog
    assert "## [Unreleased]" not in changelog
    # Knowledge-base module versions are independent of the package version.
    assert "version: 0.1.1" in (root / "lx_dtypes/data/config.yaml").read_text()
    assert version_mismatches() == []
    assert "Still inconsistent" not in capsys.readouterr().out


def test_prepare_does_not_invent_release_notes(
    monkeypatch: MonkeyPatch, tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _release_project(tmp_path, monkeypatch)
    (root / "CHANGELOG.md").write_text("# Changelog\n\n## [0.1.1] - 2026-01-01\n")
    args = build_parser().parse_args(["prepare", "0.2.0", "--no-lock"])
    assert args.func(args) == 0

    assert "0.2.0" not in (root / "CHANGELOG.md").read_text()
    output = capsys.readouterr().out
    assert "Add a '## [0.2.0]' section" in output
    assert "Still inconsistent: uv.lock: 0.1.1 (expected 0.2.0)" in output
    assert "Still inconsistent: CHANGELOG.md: no section for 0.2.0" in output


def test_check_version_reports_drift(
    monkeypatch: MonkeyPatch, tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _release_project(tmp_path, monkeypatch)
    args = build_parser().parse_args(["check-version"])
    assert args.func(args) == 0

    citation = root / "CITATION.cff"
    citation.write_text(citation.read_text().replace("0.1.1", "0.0.9"))
    assert args.func(args) == 1
    assert "CITATION.cff: 0.0.9 (expected 0.1.1)" in capsys.readouterr().err


def test_repository_release_files_agree() -> None:
    assert version_mismatches() == []


def test_dev_extra_includes_docs_requirements(pytestconfig: pytest.Config) -> None:
    with (pytestconfig.rootpath / "pyproject.toml").open("rb") as source:
        extras = tomllib.load(source)["project"]["optional-dependencies"]
    assert set(map(Requirement, extras["docs"])) <= set(map(Requirement, extras["dev"]))


@pytest.mark.parametrize(
    "wheel_name",
    [
        "lx_dtypes-0.8.1-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
        "lx_dtypes-0.8.1-cp312-cp312-musllinux_1_2_x86_64.whl",
        "lx_dtypes-0.8.1-py3-none-any.whl",
    ],
)
def test_wheel_platform_check_accepts_pypi_tags(wheel_name: str) -> None:
    verify_wheel_platform_tags([Path(wheel_name), Path("lx_dtypes-0.8.1.tar.gz")])


def test_wheel_platform_check_rejects_host_linux_tag() -> None:
    with pytest.raises(SystemExit, match="linux_x86_64"):
        verify_wheel_platform_tags(
            [Path("lx_dtypes-0.8.0-cp312-cp312-linux_x86_64.whl")]
        )


def test_wheel_preserves_runtime_and_development_bounds() -> None:
    from scripts.verify_wheel import verify_dependencies

    runtime = ["pandera[pandas]>=0.27,<0.31"]
    extras = {"dev": ["pytest-django>=4.11.1,<4.13"]}
    wheel = [
        "pandera[pandas]<0.31,>=0.27",
        'pytest-django<4.13,>=4.11.1; extra == "dev"',
    ]
    verify_dependencies(runtime, extras, wheel)
    for index, incorrect in enumerate(
        ["pandera[pandas]>=0.27", "pytest-django<4.13,>=4.11.1"]
    ):
        changed = wheel.copy()
        changed[index] = incorrect
        with pytest.raises(AssertionError):
            verify_dependencies(runtime, extras, changed)
