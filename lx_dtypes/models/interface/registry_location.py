"""The single rule for locating the knowledge-base registry file.

Both the low-level resolver (``load_knowledge_base``) and the terminology
service (``lx_dtypes.terminology.terminology_loader``) use this module, so one
configuration always selects one ``registry.json``.

Precedence, first match wins:

1. Django setting ``LX_DTYPES_KB_REGISTRY`` (a file path).
2. Django setting ``TERMINOLOGY_ROOT`` (a directory; ``registry.json`` inside it).
3. Environment variable ``LX_DTYPES_KB_REGISTRY`` (a file path).
4. The per-user default ``<user data dir>/lx-dtypes/terminology/registry.json``.

Steps 1-3 are *explicit* configuration. The per-user default is only a storage
location: it never makes a missing registry appear configured.
"""

from __future__ import annotations

import os
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from platformdirs import user_data_path

REGISTRY_ENV_VAR = "LX_DTYPES_KB_REGISTRY"
REGISTRY_FILENAME = "registry.json"


def _host_setting(name: str) -> object:
    # Honour a selected but not-yet-evaluated Django settings module too.
    # A standalone Python caller need not configure Django just for this path.
    if settings.configured or os.environ.get("DJANGO_SETTINGS_MODULE"):
        return getattr(settings, name, None)
    return None


def absolute_configured_path(configured: object, setting: str) -> Path:
    """Validate one configured location: a nonempty absolute ``str`` or ``Path``.

    ``~`` is expanded. Relative paths are rejected because they would make the
    effective registry depend on the process working directory.
    """

    if not isinstance(configured, (str, Path)) or not str(configured).strip():
        raise ImproperlyConfigured(
            f"{setting} must be an absolute path or None; got {configured!r}"
        )
    path = Path(configured).expanduser()
    if not path.is_absolute():
        raise ImproperlyConfigured(
            f"{setting} must be an absolute path; got {configured!r}"
        )
    return path.resolve()


def default_terminology_root() -> Path:
    """Return the per-user terminology directory without creating it."""

    return user_data_path("lx-dtypes", appauthor=False, ensure_exists=False) / (
        "terminology"
    )


def default_registry_path() -> Path:
    """Return the per-user default registry file without creating it."""

    return default_terminology_root() / REGISTRY_FILENAME


def explicit_registry_path() -> Path | None:
    """Return the explicitly configured registry file, or ``None``.

    Raises:
        ImproperlyConfigured: A configured value is empty, relative or not a path.
    """

    configured = _host_setting(REGISTRY_ENV_VAR)
    if configured is not None:
        return absolute_configured_path(configured, REGISTRY_ENV_VAR)
    host_root = _host_setting("TERMINOLOGY_ROOT")
    if host_root is not None:
        return absolute_configured_path(host_root, "TERMINOLOGY_ROOT") / (
            REGISTRY_FILENAME
        )
    environment_value = os.environ.get(REGISTRY_ENV_VAR, "").strip()
    if environment_value:
        return absolute_configured_path(environment_value, REGISTRY_ENV_VAR)
    return None


def effective_registry_path() -> Path:
    """Return the registry file every runtime component should use."""

    return explicit_registry_path() or default_registry_path()


__all__ = [
    "REGISTRY_ENV_VAR",
    "REGISTRY_FILENAME",
    "absolute_configured_path",
    "default_registry_path",
    "default_terminology_root",
    "effective_registry_path",
    "explicit_registry_path",
]
