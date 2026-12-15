"""The resolver, the terminology service and the registry CLI share one registry."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

from lx_dtypes.knowledge_base_registry import configured_registry_path
from lx_dtypes.models.interface import registry_location
from lx_dtypes.models.interface.KnowledgeBaseResolver import (
    KnowledgeBaseIdentityRequiredError,
    KnowledgeBaseRegistryError,
    clear_knowledge_base_resolver_caches,
    load_knowledge_base,
)
from lx_dtypes.terminology import terminology_loader

MODULE = "registry_location_module"
VERSION = "1.0.0"


def _write_kb_root(root: Path) -> None:
    module_dir = root / MODULE
    module_dir.mkdir(parents=True)
    (module_dir / "config.yaml").write_text(
        f"name: {MODULE}\n"
        "description: Registry location test module\n"
        f"version: {VERSION}\n"
        "depends_on: []\nmodules: []\ndata:\n  dirs: []\n"
    )


def _write_registry(registry: Path, source_root: Path) -> None:
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(
        json.dumps({"modules": {MODULE: {VERSION: {"input_dirs": [str(source_root)]}}}})
    )


@pytest.fixture
def unconfigured(
    settings: object, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[Path]:
    """No explicit registry; the per-user default lives under ``tmp_path``."""

    monkeypatch.setattr(settings, "LX_DTYPES_KB_REGISTRY", None, raising=False)
    monkeypatch.setattr(settings, "TERMINOLOGY_ROOT", None, raising=False)
    monkeypatch.delenv("LX_DTYPES_KB_REGISTRY", raising=False)
    user_root = tmp_path / "user-data"
    monkeypatch.setattr(
        registry_location, "user_data_path", lambda *args, **kwargs: user_root
    )
    terminology_loader.get_terminology_service.cache_clear()
    clear_knowledge_base_resolver_caches()
    yield user_root / "terminology" / "registry.json"
    terminology_loader.get_terminology_service.cache_clear()
    clear_knowledge_base_resolver_caches()


def _service_registry() -> Path:
    terminology_loader.get_terminology_service.cache_clear()
    return terminology_loader.get_terminology_service().registry_path


@pytest.mark.parametrize("source", ["setting", "root", "environment"])
def test_every_explicit_configuration_selects_one_file_for_all_components(
    unconfigured: Path,
    settings: object,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    source: str,
) -> None:
    expected = tmp_path / "configured" / "registry.json"
    if source == "setting":
        monkeypatch.setattr(settings, "LX_DTYPES_KB_REGISTRY", expected)
    elif source == "root":
        monkeypatch.setattr(settings, "TERMINOLOGY_ROOT", expected.parent)
    else:
        monkeypatch.setenv("LX_DTYPES_KB_REGISTRY", str(expected))

    assert registry_location.explicit_registry_path() == expected
    assert _service_registry() == expected
    assert configured_registry_path() == expected


def test_host_root_takes_precedence_over_the_environment(
    unconfigured: Path,
    settings: object,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(settings, "TERMINOLOGY_ROOT", tmp_path / "host")
    monkeypatch.setenv("LX_DTYPES_KB_REGISTRY", str(tmp_path / "env.json"))

    expected = tmp_path / "host" / "registry.json"
    assert registry_location.explicit_registry_path() == expected
    assert _service_registry() == expected
    assert configured_registry_path() == expected


def test_versioned_resolver_load_reads_the_registry_the_service_configured(
    unconfigured: Path,
    settings: object,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "source"
    _write_kb_root(source_root)
    registry = tmp_path / "host" / "registry.json"
    _write_registry(registry, source_root)
    # Previously the resolver ignored TERMINOLOGY_ROOT and raised here.
    monkeypatch.setattr(settings, "TERMINOLOGY_ROOT", registry.parent)

    kb = load_knowledge_base(MODULE, version=VERSION)

    assert kb.config.source_file is not None
    assert kb.config.source_file.is_relative_to(source_root)


def test_versioned_resolver_load_reads_a_provisioned_default_registry(
    unconfigured: Path, tmp_path: Path
) -> None:
    source_root = tmp_path / "source"
    _write_kb_root(source_root)
    _write_registry(unconfigured, source_root)

    assert _service_registry() == unconfigured
    kb = load_knowledge_base(MODULE, version=VERSION)
    assert kb.config.source_file is not None
    assert kb.config.source_file.is_relative_to(source_root)


def test_missing_default_registry_fails_without_creating_storage(
    unconfigured: Path,
) -> None:
    with pytest.raises(KnowledgeBaseRegistryError, match="hydrate_shipped_terminology"):
        load_knowledge_base(MODULE, version=VERSION)
    assert not unconfigured.parent.parent.exists()


def test_default_registry_never_blocks_unversioned_development_loads(
    unconfigured: Path, tmp_path: Path
) -> None:
    source_root = tmp_path / "source"
    _write_kb_root(source_root)
    _write_registry(unconfigured, source_root)

    kb = load_knowledge_base("report_template_examples")

    assert kb.config.name == "report_template_examples"


def test_explicit_configuration_still_requires_a_version(
    unconfigured: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry = tmp_path / "configured" / "registry.json"
    _write_registry(registry, tmp_path)
    monkeypatch.setenv("LX_DTYPES_KB_REGISTRY", str(registry))

    with pytest.raises(KnowledgeBaseIdentityRequiredError):
        load_knowledge_base(MODULE)


def test_operator_cli_never_falls_back_to_the_default_registry(
    unconfigured: Path,
) -> None:
    with pytest.raises(ValueError, match="TERMINOLOGY_ROOT"):
        configured_registry_path()


@pytest.mark.parametrize("value", ["relative/registry.json", "   "])
def test_invalid_environment_values_are_configuration_errors(
    unconfigured: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("LX_DTYPES_KB_REGISTRY", value)
    if value.strip():
        with pytest.raises(ImproperlyConfigured):
            registry_location.explicit_registry_path()
    else:
        assert registry_location.explicit_registry_path() is None
