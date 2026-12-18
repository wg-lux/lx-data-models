"""Keep study documents, terminology, reports and historical exceptions explicit."""

import json
from pathlib import Path, PurePosixPath

import pytest
import yaml

from lx_dtypes.models.interface.data_roots import (
    CHANNEL_CATEGORIES,
    PACKAGE_CATEGORIES,
    PACKAGE_KINDS,
    RETAINED_RELEASES_DIRECTORY,
    DataCategory,
    DataChannel,
    module_search_root,
    package_data_root,
)
from lx_dtypes.models.interface.DataLoader import DataLoader
from lx_dtypes.utils.kb_yaml_lint import discover_yaml_files, lint_kb_yaml_files
from lx_dtypes.utils.study_setup_yaml import parse_study_setup_yaml
from tests.paths import REPOSITORY_ROOT

# Each package folder admits exactly one catalog kind; release_archive/ retains every kind.
FOLDER_KINDS = {category.value: kind.value for category, kind in PACKAGE_KINDS.items()}
INVENTORY_SECTIONS = (*PACKAGE_CATEGORIES, RETAINED_RELEASES_DIRECTORY)


def test_channels_cover_the_baseline_without_promoting_host_files() -> None:
    root = package_data_root()
    assert set(CHANNEL_CATEGORIES) == set(DataChannel)
    assert set(CHANNEL_CATEGORIES[DataChannel.BASELINE]) == set(DataCategory)
    assert set(CHANNEL_CATEGORIES[DataChannel.EDITOR]) == {
        DataCategory.TERMINOLOGY,
        DataCategory.REPORT_TEMPLATES,
    }
    assert set(CHANNEL_CATEGORIES[DataChannel.FRONTEND]) == {
        DataCategory.STUDIES,
        DataCategory.FORM_CHOICES,
        DataCategory.REPORT_TEMPLATES,
    }
    assert set(CHANNEL_CATEGORIES[DataChannel.SITE]) == {
        DataCategory.FORM_CHOICES,
        DataCategory.VIDEO_MASKS,
    }
    resources = [category.packaged_path() for category in DataCategory]
    assert all(path.exists() for path in resources)
    for path in root.glob("*/**/*"):
        if path.is_file() and "__pycache__" not in path.parts:
            assert sum(path.is_relative_to(base) for base in resources) == 1, path


def test_native_search_and_default_discovery_follow_package_categories() -> None:
    root = package_data_root()
    for directory in root.iterdir():
        if directory.is_dir():
            manifest = directory / "example" / "config.yaml"
            expected = root if directory.name in PACKAGE_CATEGORIES else directory
            assert module_search_root(manifest) == expected
    assert set(DataLoader().fetch_config_yamls()) == {
        path
        for name in PACKAGE_CATEGORIES
        for path in (root / name).rglob("config.yaml")
    }
    retained = DataCategory.RETAINED_RELEASES.packaged_path() / "coloreg" / "0.1.0"
    assert (
        DataLoader(input_dirs=[retained]).load_knowledge_base("coloreg").config.version
        == "0.1.0"
    )


def test_inventory_covers_every_definition_manifest() -> None:
    root = package_data_root()
    inventory = yaml.safe_load((root / "definitions.yml").read_text())
    for section in INVENTORY_SECTIONS:
        # An inventory section lists exactly the manifests stored in its folder.
        declared = {root / item["manifest"] for item in inventory[section]}
        assert declared == set((root / section).rglob("config.yaml")), section
        for item in inventory[section]:
            config = yaml.safe_load((root / item["manifest"]).read_text())
            assert (config["name"], config["version"]) == (
                item["module"],
                item["version"],
            )
    assert {
        path.relative_to(root).parts[0] for path in root.rglob("config.yaml")
    } <= set(INVENTORY_SECTIONS)


def test_package_folder_matches_catalog_kind() -> None:
    catalog = json.loads((package_data_root() / "catalog.json").read_text())
    for entry in catalog["knowledge_bases"]:
        _, folder, *_ = PurePosixPath(entry["resource_root"]).parts
        if folder != RETAINED_RELEASES_DIRECTORY:
            assert FOLDER_KINDS[folder] == entry["package_kind"], entry["module_name"]


def test_current_definitions_load_and_have_no_unclassified_yaml() -> None:
    root = package_data_root()
    manifests = sorted(
        p
        for p in root.rglob("config.yaml")
        if p.relative_to(root).parts[0] != RETAINED_RELEASES_DIRECTORY
    )
    loader = DataLoader(input_dirs=[p.parent for p in manifests])
    selected: set[Path] = set()
    study_documents = set((root / "studies").rglob("*.yml"))
    for manifest in manifests:
        config = yaml.safe_load(manifest.read_text())
        kb = loader.load_knowledge_base(config["name"])
        assert (kb.config.name, kb.config.version) == (
            config["name"],
            config["version"],
        )
        module_files: set[Path] = set()
        for resolved in loader.resolved_module_configs(config["name"]):
            module_files.update(resolved.data.get_files_with_suffix(".yaml"))
            module_files.update(resolved.data.get_files_with_suffix(".yml"))
        assert not lint_kb_yaml_files(
            module_files,
            strict_aliases=True,
            strict_mixed_styles=True,
            check_authoring=True,
        )
        # Reporting dependencies must not pull research setup into clinical capture.
        assert not module_files & study_documents, manifest
        selected.update(module_files)
    inventory = yaml.safe_load((root / "definitions.yml").read_text())
    sidecars = {root / item["path"] for item in inventory["sidecars"]}
    assert all(path.is_file() for path in sidecars)
    current_yaml = {
        p
        for category in PACKAGE_CATEGORIES
        for p in (root / category).rglob("*")
        if p.suffix in {".yaml", ".yml"}
    }
    assert not selected & sidecars
    assert current_yaml == selected | set(manifests) | {
        p for p in sidecars if p.relative_to(root).parts[0] in PACKAGE_CATEGORIES
    }
    assert not list(root.rglob("*.csv"))


def test_standalone_yaml_identifies_its_contract_and_loader() -> None:
    root = package_data_root()
    inventory = yaml.safe_load((root / "definitions.yml").read_text())
    # The root holds only the inventory; host-facing YAML lives in its own folder.
    assert {
        path.name for path in root.iterdir() if path.suffix in {".yaml", ".yml"}
    } == {"definitions.yml", "structure.yml"}
    host_folders = ("vocabularies", "migrations")
    standalone = {
        root / item["path"]: item
        for item in inventory["sidecars"]
        if Path(item["path"]).parts[0] in host_folders
    }
    assert set(standalone) == {
        path
        for folder in host_folders
        for path in (root / folder).rglob("*")
        if path.suffix in {".yaml", ".yml"}
    }
    for path, entry in standalone.items():
        loader = entry["loader"].rsplit(".", 1)[-1]
        assert (
            path.read_text()
            .splitlines()[0]
            .endswith(f" | {entry['contract']} | {loader}")
        ), path


def test_study_documents_are_separate_and_validate() -> None:
    root = package_data_root()
    inventory = yaml.safe_load((root / "definitions.yml").read_text())
    assert set(inventory["resource_contracts"]) == {"studies", *INVENTORY_SECTIONS}
    assert inventory["resource_contracts"]["studies"]["loader"] == (
        "lx_dtypes.utils.study_setup_yaml.parse_study_setup_yaml"
    )
    paths = {root / item["path"] for item in inventory["studies"]}
    assert paths == set((root / "studies").glob("*.yml"))
    for path in paths:
        raw = path.read_text()
        assert raw.startswith(
            "# Study setup | StudySetupDefinition | parse_study_setup_yaml\n"
        )
        setup = parse_study_setup_yaml(raw)
        assert setup.cohorts
    assert not list((root / "studies").rglob("config.yaml"))


def test_current_reporting_and_terminology_records_are_separate() -> None:
    root = package_data_root()
    reporting_models = {"report_template", "report_template_section", "report_finding"}
    validator_models = {
        "classification_validator",
        "findings_validator",
        "examination_validator",
        "intervention_validator",
        "unit_validator",
    }
    for category in PACKAGE_CATEGORIES:
        for path in (root / category).rglob("*"):
            if path.suffix not in {".yaml", ".yml"}:
                continue
            records = yaml.safe_load(path.read_text())
            if not isinstance(records, list):
                continue  # Manifests and declared sidecars are mappings.
            models = {record["model"] for record in records}
            if category == "report_templates":
                assert models <= reporting_models | validator_models, path
            else:
                assert not models & reporting_models, path
    # Terminology is independently loadable: it never depends on report packages.
    manifests = list((root / "terminology").rglob("config.yaml"))
    loader = DataLoader(input_dirs=[p.parent for p in manifests])
    for manifest in manifests:
        kb = loader.load_knowledge_base(yaml.safe_load(manifest.read_text())["name"])
        assert not kb.report_template
        assert not kb.report_template_section
        assert not kb.report_finding


@pytest.mark.parametrize(
    "module",
    [
        "coloreg",
        "star_upper_gi",
        "mst_3_0",
        "dgvs_reporting",
        "report_template_examples",
    ],
)
def test_report_manifest_lint_resolves_terminology_dependencies(module: str) -> None:
    manifest = package_data_root() / "report_templates" / module / "config.yaml"
    files, issues = discover_yaml_files(paths=[], config_paths=[manifest])
    assert not issues
    assert not lint_kb_yaml_files(files, strict_aliases=True, strict_mixed_styles=True)


def test_current_modules_have_explicit_sources() -> None:
    root = package_data_root()
    inventory = yaml.safe_load((root / "definitions.yml").read_text())
    provenance = inventory["source_provenance"]
    current_modules = {
        yaml.safe_load(path.read_text())["name"]
        for path in root.rglob("config.yaml")
        if RETAINED_RELEASES_DIRECTORY not in path.relative_to(root).parts
    }
    assert set(provenance["module_sources"]) == current_modules
    for source_ids in provenance["module_sources"].values():
        assert source_ids
        assert set(source_ids) <= provenance["sources"].keys()
    for source in provenance["sources"].values():
        assert source["authority"] and source["scope"]
        if "canonical_document" in source:
            assert (REPOSITORY_ROOT / source["canonical_document"]).is_file()
        if "url" in source:
            assert source["url"].startswith("https://")


def test_legacy_unit_wrapper_composes_with_canonical_units(tmp_path: Path) -> None:
    (tmp_path / "config.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "unit_composition",
                "version": "1.0.0",
                "depends_on": ["lx_units", "lx_utils_units"],
                "data": {"files": [], "dirs": []},
            }
        )
    )
    loader = DataLoader(
        input_dirs=[
            package_data_root() / "terminology" / "lx_units",
            package_data_root() / "terminology" / "lx_utils",
            tmp_path,
        ]
    )
    canonical = loader.load_knowledge_base("lx_units")
    combined = loader.load_knowledge_base("unit_composition")
    assert combined.unit.keys() == canonical.unit.keys()
    for name, unit in canonical.unit.items():
        assert combined.unit[name].model_dump(
            exclude={"created_at", "uuid"}
        ) == unit.model_dump(exclude={"created_at", "uuid"})
    assert all(unit.kb_module_name == "lx_units" for unit in combined.unit.values())


@pytest.mark.parametrize(
    ("manifest", "expected"),
    [
        ("data/terminology/lx_utils/unit/config.yaml", "data"),
        ("data/report_templates/coloreg/config.yaml", "data"),
        ("data/reference_data/endoreg_reference/config.yaml", "data"),
        (
            "data/release_archive/coloreg/0.1.0/coloreg/config.yaml",
            "data/release_archive/coloreg/0.1.0",
        ),
        # A bundle keeps its own scope even if it holds a category-named folder.
        (
            "data/release_archive/coloreg/0.1.0/terminology/lx_units/config.yaml",
            "data/release_archive/coloreg/0.1.0/terminology",
        ),
        (
            "data/terminology/versions/site/1/site/config.yaml",
            "data/terminology/versions/site/1",
        ),
        (
            "data/terminology/release_archive/site/1/site/config.yaml",
            "data/terminology/release_archive/site/1",
        ),
        ("custom/modules/unit/config.yaml", "custom/modules"),
    ],
)
def test_module_search_scope_preserves_release_isolation(
    manifest: str, expected: str
) -> None:
    assert module_search_root(Path(manifest)) == Path(expected)
