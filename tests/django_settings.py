"""Pytest settings for lx_dtypes API contract tests.

This module forces an isolated test configuration so local/prod environment
variables (for example `DJANGO_SETTINGS_MODULE=...settings_prod`) do not leak
into pytest runs.
"""

from __future__ import annotations

import json
import os
import tempfile
from importlib.util import find_spec
from pathlib import Path
from typing import Any, cast

from tests.paths import PACKAGE_ROOT

INSTALLED_APPS: list[str] = []

try:
    # Preferred in the monorepo: tested baseline with in-memory SQLite
    from lx_annotate.settings.settings_test import *  # type: ignore
except Exception:  # noqa: BLE001  # pragma: no cover - standalone fallback
    from lx_dtypes.django_settings import *  # type: ignore

    INSTALLED_APPS = list(INSTALLED_APPS)  # type: ignore[name-defined]

    required_apps = [
        "django.contrib.contenttypes",
        "django.contrib.auth",
        "django.contrib.sessions",
        "django.contrib.messages",
        "django.contrib.staticfiles",
    ]

    if find_spec("rest_framework") is not None:
        required_apps.append("rest_framework")

    for app in required_apps:
        if app not in INSTALLED_APPS:
            INSTALLED_APPS.append(app)

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }

    class DisableMigrations:
        def __contains__(self, item: object) -> bool:
            return True

        def __getitem__(self, item: object) -> None:
            return None

    MIGRATION_MODULES = cast(Any, DisableMigrations())
    MEDIA_ROOT = Path(tempfile.mkdtemp(prefix="lx_dtypes_test_media_"))
    STATIC_ROOT = str(Path(tempfile.mkdtemp(prefix="lx_dtypes_test_static_")))
    SECRET_KEY = "lx-dtypes-test-secret"
    DEBUG = True

INSTALLED_APPS = list(INSTALLED_APPS)  # type: ignore[name-defined]
if "lx_dtypes.django.apps.LxDtypesDjangoConfig" not in INSTALLED_APPS:
    INSTALLED_APPS.append("lx_dtypes.django.apps.LxDtypesDjangoConfig")

ROOT_URLCONF = "lx_dtypes.django.urls"

# API tests exercise the same explicit, versioned registry contract as a
# deployment. They do not use checkout-relative or process-local KB overrides.
_test_registry_dir = Path(tempfile.mkdtemp(prefix="lx_dtypes_test_registry_"))
# Leave the host override unset so resolver tests can isolate the environment
# registry. API tests that exercise the Django override set it explicitly.
TERMINOLOGY_ROOT = None
_test_registry_path = _test_registry_dir / "registry.json"
_test_registry_path.write_text(
    json.dumps(
        {
            "active": {
                "module_name": "report_template_examples",
                "version": "0.1.1",
            },
            "modules": {
                "report_template_examples": {
                    "0.1.1": {"input_dirs": [str(PACKAGE_ROOT / "data")]}
                }
            },
        }
    ),
    encoding="utf-8",
)
os.environ.setdefault("LX_DTYPES_KB_REGISTRY", str(_test_registry_path))
