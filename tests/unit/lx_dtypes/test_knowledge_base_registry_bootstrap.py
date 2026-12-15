from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from lx_dtypes import knowledge_base_registry as registry_module
from lx_dtypes.knowledge_base_registry import PACKAGED_KNOWLEDGE_BASE_MODULES
from lx_dtypes.knowledge_bases import (
    BUILTIN_KNOWLEDGE_BASE_PROVIDER,
    get_packaged_knowledge_base,
)
from lx_dtypes.models.interface.data_roots import package_data_root
from lx_dtypes.scripts.kb_registry import main
from lx_dtypes.terminology.terminology_service import TerminologyService
from tests.fixtures.lx_dtypes.models.interface import assert_retained_release_warnings


@pytest.fixture(autouse=True)
def check_retained_release_warnings(monkeypatch: pytest.MonkeyPatch) -> None:
    validate = registry_module._validate_identity

    def checked(registry: Path, module: str, version: str) -> None:
        if (module, version) == ("star_upper_gi", "0.1.1.post1"):
            assert_retained_release_warnings(
                lambda: validate(registry, module, version)
            )
        else:
            validate(registry, module, version)

    monkeypatch.setattr(registry_module, "_validate_identity", checked)


@pytest.fixture
def hydrated_registry(tmp_path: Path) -> Path:
    registry = tmp_path / "registry.json"
    assert_retained_release_warnings(
        TerminologyService(registry_path=registry).provision
    )
    return registry


def test_provision_migrates_previous_shipped_paths(hydrated_registry: Path) -> None:
    payload = json.loads(hydrated_registry.read_text())
    legacy = package_data_root() / "terminology"
    modules = payload["modules"]
    modules["endoreg_reference"]["2.0.0"] = {"input_dirs": [str(legacy)]}
    modules["endoreg_reference"]["1.1.0"] = {
        "input_dirs": [str(package_data_root() / "versions/endoreg_reference/1.1.0")]
    }
    old_bundle = Path("versions/coloreg/0.1.0")
    modules["coloreg"]["0.1.0"] = {
        "sources": [{"kind": "filesystem", "input_dirs": [str(legacy / old_bundle)]}]
    }
    hydrated_registry.write_text(json.dumps(payload))
    TerminologyService(registry_path=hydrated_registry).provision()
    updated = json.loads(hydrated_registry.read_text())
    assert updated["active"] == payload["active"]
    for name, version, relative in [
        ("endoreg_reference", "2.0.0", Path("release_archive/endoreg_reference/2.0.0")),
        ("endoreg_reference", "1.1.0", Path("release_archive/endoreg_reference/1.1.0")),
        ("coloreg", "0.1.0", Path("release_archive/coloreg/0.1.0")),
    ]:
        entry = updated["modules"][name][version]
        tree = hydrated_registry.parent / "shipped" / entry["shipped_tree_sha256"]
        assert entry["sources"][0]["input_dirs"] == [str(tree / "data" / relative)]
        assert (
            entry["hydrated_from_sha256"]
            == get_packaged_knowledge_base(name, version).content_sha256
        )


def test_bootstrap_preserves_hydrated_edits_and_active_identity(
    hydrated_registry: Path,
) -> None:
    payload = json.loads(hydrated_registry.read_text())
    payload["active"] = {"module_name": "coloreg", "version": "0.3.0"}
    hydrated_registry.write_text(json.dumps(payload))
    descriptor = get_packaged_knowledge_base("dgvs_reporting")
    entry = payload["modules"][descriptor.module_name][descriptor.version]
    root = Path(entry["sources"][0]["input_dirs"][0])
    config = root / "report_templates" / descriptor.module_name / "config.yaml"
    edited = config.read_bytes() + b"\n# Local builder edit retained across startup\n"
    config.write_bytes(edited)
    original = hydrated_registry.read_bytes()

    assert main(_bootstrap_args(hydrated_registry)) == 0
    assert main(_bootstrap_args(hydrated_registry)) == 0
    assert hydrated_registry.read_bytes() == original
    assert config.read_bytes() == edited


@pytest.mark.parametrize("damage", ["marker", "digest", "path", "identity"])
def test_bootstrap_rejects_invalid_hydrated_copy(
    hydrated_registry: Path,
    damage: str,
) -> None:
    payload = json.loads(hydrated_registry.read_text())
    entry = payload["modules"]["dgvs_reporting"]["0.2.0"]
    root = Path(entry["sources"][0]["input_dirs"][0])
    tree = hydrated_registry.parent / "shipped" / entry["shipped_tree_sha256"]
    if damage == "marker":
        (tree / "origin.json").write_text("{}")
    elif damage == "digest":
        entry["hydrated_from_sha256"] = "0" * 64
    elif damage == "path":
        entry["sources"][0]["input_dirs"] = [str(root / "unrelated")]
    else:
        config = root / "report_templates" / "dgvs_reporting" / "config.yaml"
        config.write_text(config.read_text().replace("0.2.0", "9.9.9"))
    hydrated_registry.write_text(json.dumps(payload))
    original = hydrated_registry.read_bytes()

    assert main(_bootstrap_args(hydrated_registry)) == 1
    assert hydrated_registry.read_bytes() == original


def test_bootstrap_preserves_retained_historical_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    validated: list[tuple[str, str]] = []

    def record_validation(registry: Path, module: str, version: str) -> None:
        del registry
        validated.append((module, version))

    monkeypatch.setattr(registry_module, "_validate_identity", record_validation)
    path = tmp_path / "registry.json"
    registry_module.bootstrap_packaged_knowledge_bases(path)
    payload = json.loads(path.read_text())
    payload["active"] = {"module_name": "polyp_size_category", "version": "1.0.0"}
    path.write_text(json.dumps(payload))
    registry_module.bootstrap_packaged_knowledge_bases(path)
    assert json.loads(path.read_text())["active"] == payload["active"]
    assert ("polyp_size_category", "1.0.0") in validated
    assert ("polyp_size_category", "2.0.0") in validated
    assert ("star_upper_gi", "0.1.1.post1") in validated


def _write_custom_bundle(
    root: Path,
    *,
    module_name: str = "custom_reporting",
    version: str = "7.4.0",
) -> None:
    module_dir = root / module_name
    data_dir = module_dir / "data"
    data_dir.mkdir(parents=True)
    (module_dir / "config.yaml").write_text(
        "\n".join(
            [
                f"name: {module_name}",
                f"version: {version}",
                "modules: []",
                "depends_on: []",
                "data:",
                "  dirs:",
                "    - ./data",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (data_dir / "units.yaml").write_text(
        "- model: unit\n  name: custom_unit\n  abbreviation: cu\n",
        encoding="utf-8",
    )


def _bootstrap_args(registry: Path, *extra: str) -> list[str]:
    return ["bootstrap", "--registry", str(registry), *extra]


def test_bootstrap_registers_and_validates_the_packaged_catalog(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry = tmp_path / "terminology" / "registry.json"

    assert main(_bootstrap_args(registry)) == 0

    payload = json.loads(registry.read_text(encoding="utf-8"))
    assert stat.S_IMODE(registry.stat().st_mode) == 0o600
    assert payload["active"] == {
        "module_name": "star_upper_gi",
        "version": "0.1.2",
    }
    assert set(payload["modules"]) == set(PACKAGED_KNOWLEDGE_BASE_MODULES)
    assert set(payload["modules"]["polyp_size_category"]) == {"1.0.0", "2.0.0"}
    assert "0.1.1.post1" in payload["modules"]["star_upper_gi"]
    for module_name in PACKAGED_KNOWLEDGE_BASE_MODULES:
        descriptor = get_packaged_knowledge_base(module_name)
        entry = payload["modules"][descriptor.module_name][descriptor.version]
        assert entry["sources"] == [
            {
                "kind": "provider",
                "provider": BUILTIN_KNOWLEDGE_BASE_PROVIDER,
                "content_sha256": descriptor.content_sha256,
            }
        ]

    event = json.loads(capsys.readouterr().out)
    validated = event.pop("validated")
    assert event == {
        "event": "lx_dtypes.knowledge_base_bootstrap",
        "module": "star_upper_gi",
        "registry": str(registry),
        "reused": [],
        "status": "ok",
        "version": "0.1.2",
    }
    # A first bootstrap has no receipts, so every packaged identity is validated.
    assert "star_upper_gi@0.1.2" in validated
    assert len(validated) == len(set(validated))


def test_bootstrap_uses_environment_registry_and_requested_default(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    registry = tmp_path / "registry.json"
    monkeypatch.setenv("LX_DTYPES_KB_REGISTRY", str(registry))

    assert main(["bootstrap", "--module", "dgvs_reporting"]) == 0

    payload = json.loads(registry.read_text(encoding="utf-8"))
    assert payload["active"] == {
        "module_name": "dgvs_reporting",
        "version": "0.2.0",
    }


def test_bootstrap_preserves_custom_active_identity(tmp_path: Path) -> None:
    registry = tmp_path / "registry.json"
    custom_root = tmp_path / "custom-bundles"
    _write_custom_bundle(custom_root)
    registry.write_text(
        json.dumps(
            {
                "active": {
                    "module_name": "custom_reporting",
                    "version": "7.4.0",
                },
                "modules": {
                    "custom_reporting": {
                        "7.4.0": {"input_dirs": [str(custom_root)]},
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    assert main(_bootstrap_args(registry)) == 0

    payload = json.loads(registry.read_text(encoding="utf-8"))
    assert payload["active"] == {
        "module_name": "custom_reporting",
        "version": "7.4.0",
    }
    assert set(PACKAGED_KNOWLEDGE_BASE_MODULES).issubset(payload["modules"])


def test_bootstrap_activates_default_for_nonempty_registry_without_active(
    tmp_path: Path,
) -> None:
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            {
                "modules": {
                    "deployment_owned": {
                        "4.2.0": {"input_dirs": ["/deployment/terminology"]},
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    assert main(_bootstrap_args(registry)) == 0

    payload = json.loads(registry.read_text(encoding="utf-8"))
    descriptor = get_packaged_knowledge_base("star_upper_gi")
    assert payload["active"] == {
        "module_name": descriptor.module_name,
        "version": descriptor.version,
    }
    assert "deployment_owned" in payload["modules"]


@pytest.mark.parametrize(
    "stale_entry",
    [
        {
            "sources": [
                {
                    "kind": "provider",
                    "provider": BUILTIN_KNOWLEDGE_BASE_PROVIDER,
                    "content_sha256": "0" * 64,
                }
            ]
        },
        {"input_dirs": ["/removed-venv/site-packages/lx_dtypes/data"]},
        {
            "sources": [
                {
                    "kind": "filesystem",
                    "input_dirs": ["/removed-venv/site-packages/lx_dtypes/data"],
                }
            ]
        },
    ],
)
def test_bootstrap_repairs_recognized_stale_packaged_entry(
    tmp_path: Path,
    stale_entry: dict[str, object],
) -> None:
    descriptor = get_packaged_knowledge_base("star_upper_gi")
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            {
                "active": {
                    "module_name": descriptor.module_name,
                    "version": descriptor.version,
                },
                "modules": {
                    descriptor.module_name: {
                        descriptor.version: stale_entry,
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    assert main(_bootstrap_args(registry)) == 0

    payload = json.loads(registry.read_text(encoding="utf-8"))
    source = payload["modules"][descriptor.module_name][descriptor.version]["sources"][
        0
    ]
    assert source["provider"] == BUILTIN_KNOWLEDGE_BASE_PROVIDER
    assert source["content_sha256"] == descriptor.content_sha256


def test_bootstrap_migrates_stale_active_packaged_version(tmp_path: Path) -> None:
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            {
                "active": {"module_name": "star_upper_gi", "version": "0.1.1"},
                "modules": {
                    "star_upper_gi": {
                        "0.1.1": {
                            "input_dirs": ["/removed-venv/site-packages/lx_dtypes/data"]
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    assert main(_bootstrap_args(registry)) == 0

    descriptor = get_packaged_knowledge_base("star_upper_gi")
    payload = json.loads(registry.read_text(encoding="utf-8"))
    assert payload["active"] == {
        "module_name": descriptor.module_name,
        "version": descriptor.version,
    }
    assert "0.1.1" not in payload["modules"]["star_upper_gi"]


def test_bootstrap_rejects_custom_packaged_identity_without_mutation(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    descriptor = get_packaged_knowledge_base("star_upper_gi")
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            {
                "active": {
                    "module_name": descriptor.module_name,
                    "version": descriptor.version,
                },
                "modules": {
                    descriptor.module_name: {
                        descriptor.version: {
                            "sources": [
                                {
                                    "kind": "filesystem",
                                    "input_dirs": ["/deployment/owned"],
                                }
                            ]
                        }
                    }
                },
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    original = registry.read_bytes()

    assert main(_bootstrap_args(registry)) == 1

    event = json.loads(capsys.readouterr().err)
    assert event["status"] == "error"
    assert "immutable knowledge-base identity collision" in event["detail"]
    assert registry.read_bytes() == original


def test_bootstrap_is_byte_idempotent(tmp_path: Path) -> None:
    registry = tmp_path / "registry.json"
    assert main(_bootstrap_args(registry)) == 0
    original = registry.read_bytes()

    assert main(_bootstrap_args(registry)) == 0

    assert registry.read_bytes() == original


def test_bootstrap_missing_packaged_module_fails_closed(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry = tmp_path / "registry.json"

    assert main(_bootstrap_args(registry, "--module", "missing_test_module")) == 1

    event = json.loads(capsys.readouterr().err)
    assert event["status"] == "error"
    assert not registry.exists()


def test_validation_runs_in_process_without_environment_mutation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os
    import subprocess

    custom_root = tmp_path / "bundles"
    _write_custom_bundle(custom_root)
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            {
                "modules": {
                    "custom_reporting": {
                        "7.4.0": {"input_dirs": [str(custom_root)]},
                        "9.0.0": {"input_dirs": [str(custom_root)]},
                    }
                }
            }
        )
    )
    monkeypatch.setenv("LX_DTYPES_KB_REGISTRY", str(tmp_path / "unrelated.json"))
    before = dict(os.environ)

    def unexpected_process(*args: object, **kwargs: object) -> None:
        raise AssertionError("Validation must not spawn subprocesses")

    monkeypatch.setattr(subprocess, "run", unexpected_process)
    registry_module._validate_identity(registry, "custom_reporting", "7.4.0")
    with pytest.raises(ValueError, match="identity does not match"):
        registry_module._validate_identity(registry, "custom_reporting", "9.0.0")
    assert dict(os.environ) == before


def _count_validations(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record validations without loading knowledge bases; receipts are still written."""
    calls: list[str] = []

    def record(registry: Path, module: str, version: str) -> None:
        del registry
        calls.append(f"{module}@{version}")

    monkeypatch.setattr(registry_module, "_validate_identity", record)
    return calls


def test_repeated_bootstrap_reuses_persisted_validation_receipts(
    hydrated_registry: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_validations(monkeypatch)

    first = registry_module.bootstrap_packaged_knowledge_bases(hydrated_registry)
    assert first.validated
    assert first.reused == ()
    receipts = registry_module.validation_receipts_path(hydrated_registry)
    assert stat.S_IMODE(receipts.stat().st_mode) == 0o600
    count = len(calls)

    # A new process reads the same receipts from disk.
    second = registry_module.bootstrap_packaged_knowledge_bases(hydrated_registry)
    assert len(calls) == count
    assert second.validated == ()
    assert set(second.reused) == set(first.validated)

    verified = registry_module.bootstrap_packaged_knowledge_bases(
        hydrated_registry, verify=True
    )
    assert set(verified.validated) == set(first.validated)
    assert len(calls) == 2 * count


def test_changed_inputs_and_validator_revalidate(
    hydrated_registry: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_validations(monkeypatch)
    registry_module.bootstrap_packaged_knowledge_bases(hydrated_registry)
    payload = json.loads(hydrated_registry.read_text())
    entry = payload["modules"]["dgvs_reporting"]["0.2.0"]
    root = Path(entry["sources"][0]["input_dirs"][0])
    config = root / "report_templates" / "dgvs_reporting" / "config.yaml"
    config.write_bytes(config.read_bytes() + b"\n# Local builder edit\n")
    calls.clear()

    edited = registry_module.bootstrap_packaged_knowledge_bases(hydrated_registry)
    assert "dgvs_reporting@0.2.0" in edited.validated
    assert set(edited.validated) == set(calls)
    assert edited.reused

    monkeypatch.setattr(
        registry_module, "_validator_identity", lambda: "lx-dtypes 99.0.0"
    )
    upgraded = registry_module.bootstrap_packaged_knowledge_bases(hydrated_registry)
    assert upgraded.reused == ()


def test_unreadable_receipts_validate_everything_again(
    hydrated_registry: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_validations(monkeypatch)
    first = registry_module.bootstrap_packaged_knowledge_bases(hydrated_registry)
    receipts = registry_module.validation_receipts_path(hydrated_registry)
    receipts.write_text("{not json")
    calls.clear()

    again = registry_module.bootstrap_packaged_knowledge_bases(hydrated_registry)

    assert set(again.validated) == set(first.validated)
    assert registry_module.ValidationReceipts.model_validate_json(
        receipts.read_bytes()
    ).receipts


def test_failed_validation_drops_the_receipt_and_retries(
    hydrated_registry: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_validations(monkeypatch)
    registry_module.bootstrap_packaged_knowledge_bases(hydrated_registry)

    def fail_for_dgvs(registry: Path, module: str, version: str) -> None:
        if module == "dgvs_reporting":
            raise ValueError("broken package")
        calls.append(f"{module}@{version}")

    monkeypatch.setattr(registry_module, "_validate_identity", fail_for_dgvs)
    with pytest.raises(ValueError, match="broken package"):
        registry_module.bootstrap_packaged_knowledge_bases(
            hydrated_registry, verify=True
        )
    receipts = registry_module.ValidationReceipts.model_validate_json(
        registry_module.validation_receipts_path(hydrated_registry).read_bytes()
    )
    assert "dgvs_reporting@0.2.0" not in receipts.receipts

    calls = _count_validations(monkeypatch)
    retried = registry_module.bootstrap_packaged_knowledge_bases(hydrated_registry)
    assert "dgvs_reporting@0.2.0" in retried.validated


@pytest.mark.parametrize("damage", ["marker", "digest", "path", "identity"])
def test_receipts_never_hide_damaged_hydrated_copies(
    hydrated_registry: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    validate = registry_module._validate_identity
    _count_validations(monkeypatch)
    registry_module.bootstrap_packaged_knowledge_bases(hydrated_registry)
    monkeypatch.setattr(registry_module, "_validate_identity", validate)
    payload = json.loads(hydrated_registry.read_text())
    entry = payload["modules"]["dgvs_reporting"]["0.2.0"]
    root = Path(entry["sources"][0]["input_dirs"][0])
    tree = hydrated_registry.parent / "shipped" / entry["shipped_tree_sha256"]
    if damage == "marker":
        (tree / "origin.json").write_text("{}")
    elif damage == "digest":
        entry["hydrated_from_sha256"] = "0" * 64
    elif damage == "path":
        entry["sources"][0]["input_dirs"] = [str(root / "unrelated")]
    else:
        config = root / "report_templates" / "dgvs_reporting" / "config.yaml"
        config.write_text(config.read_text().replace("0.2.0", "9.9.9"))
    hydrated_registry.write_text(json.dumps(payload))

    assert main(_bootstrap_args(hydrated_registry)) == 1
