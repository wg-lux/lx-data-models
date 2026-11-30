"""One configured terminology service for all application routes."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from platformdirs import user_data_path

from lx_dtypes.models.interface.data_roots import package_data_root
from lx_dtypes.models.interface.KnowledgeBase import KnowledgeBase
from lx_dtypes.terminology.terminology_service import (
    TerminologyError,
    TerminologyService,
)


def _host_setting(name: str) -> object:
    # Honour a selected but not-yet-evaluated Django settings module too.
    # A standalone Python caller need not configure Django just for this path.
    if settings.configured or os.environ.get("DJANGO_SETTINGS_MODULE"):
        return getattr(settings, name, None)
    return None


def _absolute_path(configured: object, setting: str) -> Path:
    if not isinstance(configured, (str, Path)) or not str(configured).strip():
        raise ImproperlyConfigured(
            f"{setting} must be an absolute path or None; got {configured!r}"
        )
    path = Path(configured)
    if not path.is_absolute():
        raise ImproperlyConfigured(
            f"{setting} must be an absolute path; got {configured!r}"
        )
    return path.resolve()


def _terminology_root(path: str | Path | None = None) -> Path:
    """Resolve a terminology directory without creating it."""
    configured: object = path if path is not None else _host_setting("TERMINOLOGY_ROOT")
    if configured is None:
        configured = (
            user_data_path("lx-dtypes", appauthor=False, ensure_exists=False)
            / "terminology"
        )
    return _absolute_path(configured, "TERMINOLOGY_ROOT")


def _registry_path(root: str | Path | None = None) -> Path:
    if root is not None:
        return _terminology_root(root) / "registry.json"
    configured = _host_setting("LX_DTYPES_KB_REGISTRY")
    if configured is not None:
        return _absolute_path(configured, "LX_DTYPES_KB_REGISTRY")
    if (host_root := _host_setting("TERMINOLOGY_ROOT")) is not None:
        return _absolute_path(host_root, "TERMINOLOGY_ROOT") / "registry.json"
    if configured := os.environ.get("LX_DTYPES_KB_REGISTRY", "").strip():
        return _absolute_path(configured, "LX_DTYPES_KB_REGISTRY")
    return _terminology_root() / "registry.json"


def hydrate_shipped_terminology(path: str | Path | None = None) -> Path:
    """Seed the configured registry from lx_dtypes/data, preserving existing edits."""
    service = TerminologyService(registry_path=_registry_path(path))
    service.provision()
    return service.registry_path


@lru_cache(maxsize=1)
def get_terminology_service() -> TerminologyService:
    """Construct the service without reading or provisioning its registry.

    Safe to call while registering routes. Run hydrate_shipped_terminology()
    explicitly during deployment or in a test fixture that needs editable data.
    """
    return TerminologyService(registry_path=_registry_path())


def active_kb_identity(*, service: TerminologyService | None = None) -> tuple[str, str]:
    """Read selection from an explicit caller service or the configured host."""
    selected_service = service if service is not None else get_terminology_service()
    identity = selected_service.active_identity()
    if identity is None:
        raise TerminologyError(409, "No active knowledge-base bundle is selected.")
    return identity


def load_module_kb(
    module_name: str,
    *,
    version: str | None = None,
    service: TerminologyService | None = None,
) -> KnowledgeBase:
    """Load from one caller-owned registry without changing global settings."""
    selected_service = service if service is not None else get_terminology_service()
    module_name = module_name.strip()
    if not module_name:
        raise TerminologyError(409, "A knowledge-base module name is required.")
    if version is None:
        active_module, active_version = active_kb_identity(service=selected_service)
        if module_name != active_module:
            raise TerminologyError(
                409,
                "An explicit version is required for a non-active module.",
            )
        version = active_version
    else:
        version = version.strip()
        if not version:
            raise TerminologyError(409, "Knowledge-base version must not be empty.")
    return selected_service.load(module_name, version)


def resolve_module_path(
    module_name: str,
    *,
    version: str | None = None,
    for_write: bool = False,
    service: TerminologyService | None = None,
) -> Path:
    """Resolve the source directory of the exact KB, never an unrelated default."""
    module_name = module_name.strip()
    kb = load_module_kb(module_name, version=version, service=service)
    config = kb.config
    if (
        config is None
        or config.name != module_name
        or (version is not None and config.version != version.strip())
    ):
        raise TerminologyError(
            409,
            "Resolved knowledge-base identity does not match the request.",
        )
    if config.source_file is None:
        raise TerminologyError(409, "Knowledge base has no attributable source file.")
    source = Path(config.source_file)
    if not source.is_absolute():
        raise TerminologyError(409, "Resolved module source must be an absolute path.")
    try:
        source = source.resolve(strict=True)
        if not source.is_file():
            raise ValueError("Module source must be a file")
    except (OSError, ValueError, RuntimeError) as exc:
        raise TerminologyError(409, "Resolved module source is unavailable.") from exc
    module_path = source.parent
    if module_path.name != module_name or source.name != "config.yaml":
        raise TerminologyError(
            409,
            "Module source is outside its named module directory.",
        )
    if for_write and module_path.is_relative_to(package_data_root().resolve()):
        raise TerminologyError(
            409,
            "Shipped data is read-only; hydrate or import an editable bundle first.",
        )
    return module_path
