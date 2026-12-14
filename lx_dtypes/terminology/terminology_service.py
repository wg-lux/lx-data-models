"""Explicit-path terminology service for the lx-dtypes contracts API.

No environment-variable reads/writes and no implicit provisioning on reads.
Registry writes retain the existing POSIX advisory-lock + atomic-replace model.
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Any, Literal

import yaml

from lx_dtypes.knowledge_base_registry import (
    FilesystemSource,
    ProviderSource,
    RegistryActiveIdentity,
    RegistryEntry,
    RegistryPayload,
)
from lx_dtypes.knowledge_bases import (
    BUILTIN_KNOWLEDGE_BASE_PROVIDER,
    get_packaged_knowledge_base,
)
from lx_dtypes.models.contracts.package_kind import PackageKind
from lx_dtypes.models.interface.KnowledgeBase import KnowledgeBase
from lx_dtypes.models.interface.KnowledgeBaseResolver import (
    clear_knowledge_base_resolver_caches,
    load_knowledge_base,
    resolve_registry_entry_inputs,
    reuse_knowledge_base_config_discovery,
)
from lx_dtypes.models.interface.remote_data_roots import (
    is_remote_data_root,
    resolve_remote_data_root,
)
from lx_dtypes.models.interface.ReportTemplateCompiler import ReportTemplateCompiler
from lx_dtypes.models.interface.ReportTemplateValidator import ReportTemplateValidator
from lx_dtypes.models.knowledge_base import KB_MODEL_NAMES_ORDERED
from lx_dtypes.package_archive import (
    BinaryUpload,
    PackageArchiveError,
    read_package_zip,
    verify_package_manifest,
)
from lx_dtypes.utils.parser import camel_to_snake

from .terminology_schemas import (
    ImportTerminologyBundleResponse,
    ReportTemplateCatalogBundle,
    ReportTemplateCatalogResponse,
    ReportTemplateCatalogTemplate,
    SelectTerminologyBundleResponse,
    TerminologyBundleListResponse,
    TerminologyBundleVersion,
)

Identity = tuple[str, str]
PackageKindSource = Literal["declared", "catalog", "migrated"]


class TerminologyError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate registry key: {key!r}")
        result[key] = value
    return result


def _counts(kb: KnowledgeBase) -> dict[str, int]:
    # Retain the source file's record-list/core-concept compatibility.
    export = getattr(kb, "export_record_lists", None)
    if not callable(export):
        export = getattr(kb, "export_core_concepts", None)
    records = export() if callable(export) else {}
    counts = (
        {
            str(key): len(value)
            for key, value in records.items()
            if isinstance(value, list)
        }
        if isinstance(records, Mapping)
        else {}
    )
    for model in KB_MODEL_NAMES_ORDERED:
        name = camel_to_snake(model)
        value = getattr(kb, name, None)
        if isinstance(value, dict):
            counts[name] = len(value)
    return counts


def _safe_identity(value: object, label: str) -> str:
    name = str(value or "").strip()
    if not name or name in {".", ".."} or any(c in name for c in "/\\\0"):
        raise TerminologyError(
            400, f"Bundle {label} must be a non-empty path-safe value."
        )
    return name


@dataclass(frozen=True)
class TerminologyService:
    registry_path: Path
    max_zip_bytes: int = 32 * 1024 * 1024
    max_unpacked_bytes: int = 128 * 1024 * 1024
    max_files: int = 4096
    review_selection: Callable[[str, str], None] | None = None

    def __post_init__(self) -> None:
        if not self.registry_path.is_absolute():
            raise ValueError("registry_path must be absolute")
        if min(self.max_zip_bytes, self.max_unpacked_bytes, self.max_files) <= 0:
            raise ValueError("Upload limits must be positive")

    @property
    def import_root(self) -> Path:
        return self.registry_path.parent / "terminology-packages"

    def provision(self) -> None:
        """Hydrate editable shipped resources; preserve registered custom bundles."""
        from .hydration import hydrate_registry

        hydrate_registry(self)

    def active_identity(self) -> Identity | None:
        payload, _ = self._snapshot()
        return self._active(payload)

    def list_bundles(self) -> TerminologyBundleListResponse:
        payload, revision = self._snapshot()
        active = self._active(payload)
        bundles = [
            self._bundle((name, version), entry, active)
            for name, versions in sorted(payload.modules.items())
            for version, entry in sorted(versions.items())
        ]
        return TerminologyBundleListResponse(
            revision=revision,
            active=next((bundle for bundle in bundles if bundle.is_active), None),
            bundles=bundles,
        )

    @reuse_knowledge_base_config_discovery()
    def list_report_templates(
        self, *, examination: str | None = None
    ) -> ReportTemplateCatalogResponse:
        """Discover usable templates without changing the active bundle.

        Resolve each registered version independently: one unavailable source
        must not hide valid templates in another version. Public errors never
        expose registry paths or filesystem diagnostics.
        """
        payload, revision = self._snapshot()
        active = self._active(payload)
        bundles: list[ReportTemplateCatalogBundle] = []
        for name, versions in sorted(payload.modules.items()):
            for version, entry in sorted(versions.items()):
                bundle = ReportTemplateCatalogBundle(
                    module_name=name,
                    version=version,
                    is_active=(name, version) == active,
                    templates=[],
                )
                try:
                    metadata = self._bundle((name, version), entry, active)
                    bundle.medical_field = metadata.medical_field
                    bundle.package_kind = metadata.package_kind
                    bundle.package_kind_source = metadata.package_kind_source
                    kb = self._load((name, version), entry)
                    validator = ReportTemplateValidator(
                        kb=kb, compiler=ReportTemplateCompiler(kb=kb)
                    )
                    for template_name, template in sorted(kb.report_template.items()):
                        if (
                            examination is not None
                            and template.examination != examination
                        ):
                            continue
                        if (
                            kb.get_report_template_lifecycle_status(template_name)
                            != "published"
                        ):
                            continue
                        compiled = validator.validate_and_compile(
                            template_name, mode="production"
                        )
                        if not compiled["summary"].can_publish:
                            continue
                        bundle.templates.append(
                            ReportTemplateCatalogTemplate(
                                name=template_name,
                                version=template.version,
                                examination=template.examination,
                                name_de=template.name_de,
                                name_en=template.name_en,
                            )
                        )
                except (
                    TerminologyError,
                    LookupError,
                    ValueError,
                    RuntimeError,
                    OSError,
                ):
                    bundle.templates = []
                    bundle.error = (
                        "Bundle report templates could not be loaded or validated."
                    )
                bundles.append(bundle)
        return ReportTemplateCatalogResponse(revision=revision, bundles=bundles)

    def load(self, module_name: str, version: str) -> KnowledgeBase:
        payload, _ = self._snapshot()
        identity = module_name, version
        return self._load(identity, self._entry(payload, identity))

    def register_local(
        self,
        module_name: str,
        version: str,
        *,
        input_dirs: Sequence[Path],
    ) -> TerminologyBundleVersion:
        """Validate and register caller-owned directories without copying or activation.

        Repeating the same registration is idempotent. An existing identity
        cannot be redirected to another source. Paths must remain available to
        every process using this registry; published contents must be versioned.
        """
        identity = (
            _safe_identity(module_name, "name"),
            _safe_identity(version, "version"),
        )
        if not input_dirs or any(not path.is_absolute() for path in input_dirs):
            raise TerminologyError(
                400, "Local package inputs must be absolute directories."
            )
        try:
            paths = list(
                dict.fromkeys(path.resolve(strict=True) for path in input_dirs)
            )
            if any(not path.is_dir() for path in paths):
                raise ValueError("Input is not a directory")
        except (OSError, ValueError, RuntimeError) as exc:
            raise TerminologyError(
                400, "Local package inputs must be existing directories."
            ) from exc

        # Registration is a validation boundary, including for edited authoring trees.
        clear_knowledge_base_resolver_caches()
        kb = self._load_paths(identity, paths)
        entry = RegistryEntry.model_validate(
            {
                "sources": [
                    {"kind": "filesystem", "input_dirs": [str(path) for path in paths]}
                ],
                "medical_field": self._medical_field(
                    kb.config.medical_field, status=400
                ),
            }
        )
        with self._lock():
            payload, _ = self._snapshot(allow_missing=True)
            versions = payload.modules.setdefault(identity[0], {})
            existing = versions.get(identity[1])
            if existing is not None:
                if existing.model_dump(exclude_none=True) != entry.model_dump(
                    exclude_none=True
                ):
                    raise TerminologyError(
                        409,
                        "This bundle identity is already registered with different sources or metadata.",
                    )
            else:
                versions[identity[1]] = entry
                self._write(payload)
            return self._bundle(identity, entry, self._active(payload))

    def export_fhir(self, identity: Identity | None = None) -> dict[str, Any]:
        payload, _ = self._snapshot()
        active = self._active(payload)
        identity = identity if identity is not None else active
        if identity is None:
            raise TerminologyError(404, "No active terminology bundle is selected.")
        entry = self._entry(payload, identity)
        kb = self._load(identity, entry)
        bundle = self._bundle(identity, entry, active)
        try:
            result = kb.export_fhir_terminology(
                bundle=True,
                medical_field=bundle.medical_field,
            )
        except (ValueError, RuntimeError, OSError) as exc:
            raise TerminologyError(
                409,
                "Terminology bundle could not be exported as FHIR.",
            ) from exc
        if not isinstance(result, dict):
            raise TypeError("FHIR bundle export must return a mapping")
        return result

    def select(
        self,
        module_name: str,
        version: str,
        *,
        expected_revision: str,
        on_selected: Callable[[KnowledgeBase], object],
        clear_application_caches: Callable[[], None],
        load_selected: Callable[[], KnowledgeBase] | None = None,
    ) -> SelectTerminologyBundleResponse:
        identity = module_name, version
        with self._lock():
            payload, revision = self._snapshot()
            if revision != expected_revision:
                raise TerminologyError(
                    409, "Registry changed; reload bundles before selecting."
                )
            entry = self._entry(payload, identity)
            kb = (
                self._load(identity, entry)
                if load_selected is None
                else load_selected()
            )
            if (kb.config.name, kb.config.version) != identity:
                raise TerminologyError(
                    409, "Selected bundle identity differs from the requested identity."
                )
            if self.review_selection is not None and self._active(payload) != identity:
                # The host must approve the exact release before any active state changes.
                try:
                    self.review_selection(*identity)
                except ValueError as exc:
                    raise TerminologyError(
                        409, "Terminology selection requires local migration review."
                    ) from exc
            bundle, counts = self._bundle(identity, entry, identity), _counts(kb)
            payload.active = RegistryActiveIdentity(
                module_name=module_name, version=version
            )
            revision = self._write(payload)
            # No tracker/cache side effects for a rejected compare-and-swap.
            # Keep callbacks under the writer lock so concurrent selections cannot reorder them.
            clear_knowledge_base_resolver_caches()
            clear_application_caches()
            on_selected(kb)
        return SelectTerminologyBundleResponse(
            ok=True,
            revision=revision,
            active=bundle,
            counts=counts,
        )

    def import_zip(
        self, upload: BinaryUpload, *, accept_identical: bool = False
    ) -> ImportTerminologyBundleResponse:
        """Validate and register a package ZIP without selecting it.

        An existing identity is a 409 conflict. With ``accept_identical`` an
        identity previously installed by this method from the same files is
        returned unchanged instead (idempotent channel installs).
        """
        from lx_dtypes.packages import PackageValidationError, load_package

        files = self._zip_files(upload)
        try:
            # A present lx-package.json must agree with config.yaml (fail closed).
            verify_package_manifest(files)
        except PackageArchiveError as exc:
            raise TerminologyError(exc.status, str(exc)) from exc
        try:
            config = yaml.safe_load(files["config.yaml"].decode("utf-8"))
        except (KeyError, UnicodeError, yaml.YAMLError) as exc:
            raise TerminologyError(
                400, "ZIP requires a valid UTF-8 root config.yaml."
            ) from exc
        if not isinstance(config, Mapping):
            raise TerminologyError(400, "config.yaml must contain an object.")
        name = _safe_identity(config.get("name"), "name")
        version = _safe_identity(config.get("version"), "version")
        medical_field = self._medical_field(config.get("medical_field"), status=400)
        package_kind = self._package_kind_value(config.get("package_kind"), status=400)
        identity = name, version
        self.import_root.mkdir(parents=True, exist_ok=True)
        # Hash the identity for storage; unlike character replacement, this does not
        # collapse distinct names (e.g. A+B and A_B) onto the same directory.
        token = sha256(json.dumps(identity, ensure_ascii=True).encode()).hexdigest()
        destination = self.import_root / token
        with TemporaryDirectory(prefix=".staging-", dir=self.import_root) as temporary:
            staged = Path(temporary)
            for relative, content in files.items():
                target = staged / name / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
            self._load_paths(identity, [staged])
            try:
                load_package(staged / name / "config.yaml")
            except PackageValidationError as exc:
                raise TerminologyError(400, str(exc)) from exc
            with self._lock():
                payload, current_revision = self._snapshot(allow_missing=True)
                versions = payload.modules.setdefault(name, {})
                existing = versions.get(version)
                if (
                    accept_identical
                    and existing is not None
                    and self._is_identical_import(existing, destination, name, files)
                ):
                    kb = self._load_paths(identity, [destination])
                    return ImportTerminologyBundleResponse(
                        ok=True,
                        revision=current_revision,
                        imported=self._bundle(
                            identity, existing, self._active(payload)
                        ),
                        counts=_counts(kb),
                    )
                if version in versions or destination.exists():
                    raise TerminologyError(
                        409,
                        "This bundle identity is already registered or installed.",
                    )
                staged.rename(destination)
                try:
                    kb = self._load_paths(identity, [destination])
                    counts = _counts(kb)
                    metadata: dict[str, object] = {"medical_field": medical_field}
                    if package_kind is not None:
                        metadata["package_kind"] = package_kind.value
                    entry = RegistryEntry.model_validate(
                        {
                            "sources": [
                                {"kind": "filesystem", "input_dirs": [str(destination)]}
                            ],
                            **metadata,
                        }
                    )
                    versions[version] = entry
                    imported = self._bundle(identity, entry, self._active(payload))
                    revision = self._write(payload)
                except Exception:
                    # The registry was not committed; do not leave an installed orphan.
                    shutil.rmtree(destination, ignore_errors=True)
                    raise
        clear_knowledge_base_resolver_caches()
        return ImportTerminologyBundleResponse(
            ok=True,
            revision=revision,
            imported=imported,
            counts=counts,
        )

    @staticmethod
    def _is_identical_import(
        entry: RegistryEntry,
        destination: Path,
        name: str,
        files: Mapping[str, bytes],
    ) -> bool:
        """Whether ``entry`` is this service's ZIP install of exactly ``files``."""
        if entry.sources is None or len(entry.sources) != 1:
            return False
        source = entry.sources[0]
        if not isinstance(source, FilesystemSource) or source.input_dirs != [
            str(destination)
        ]:
            return False
        root = destination / name
        if not root.is_dir():
            return False
        installed = {
            path.relative_to(root).as_posix(): path
            for path in root.rglob("*")
            if path.is_file() and not path.is_symlink()
        }
        return set(installed) == set(files) and all(
            installed[relative].read_bytes() == content
            for relative, content in files.items()
        )

    def _snapshot(self, *, allow_missing: bool = False) -> tuple[RegistryPayload, str]:
        try:
            data = self.registry_path.read_bytes()
        except FileNotFoundError as exc:
            if not allow_missing:
                raise TerminologyError(
                    404,
                    "Terminology registry does not exist; provision it first.",
                ) from exc
            return RegistryPayload(modules={}), f"sha256:{sha256(b'').hexdigest()}"
        except OSError as exc:
            raise TerminologyError(
                500, "Terminology registry could not be read."
            ) from exc
        try:
            raw = json.loads(data, object_pairs_hook=_unique_keys)
            # Normalize old path/list/data_root entries before using the package schema.
            if not isinstance(raw, dict):
                raise TypeError("Registry must contain an object")
            raw = raw if "modules" in raw else {"modules": raw}
            if not isinstance(raw["modules"], dict):
                raise TypeError("Registry modules must contain an object")
            for name, versions in raw["modules"].items():
                if (
                    not isinstance(name, str)
                    or not name.strip()
                    or not isinstance(versions, dict)
                ):
                    raise ValueError("Invalid registry module")
                for version, entry in versions.items():
                    if not isinstance(version, str) or not version.strip():
                        raise ValueError("Invalid registry version")
                    if isinstance(entry, (str, list)):
                        entry = {"input_dirs": entry}
                    if isinstance(entry, dict) and "sources" not in entry:
                        key = next(
                            (
                                key
                                for key in ("input_dirs", "data_root", "path")
                                if key in entry
                            ),
                            None,
                        )
                        if key is not None:
                            value = entry[key]
                            entry = {
                                **entry,
                                "input_dirs": [value]
                                if isinstance(value, str)
                                else value,
                            }
                    versions[version] = entry
            payload = RegistryPayload.model_validate(raw)
        except (ValueError, UnicodeError) as exc:
            raise TerminologyError(500, "Terminology registry is invalid.") from exc
        return payload, f"sha256:{sha256(data).hexdigest()}"

    @staticmethod
    def _active(payload: RegistryPayload) -> Identity | None:
        return (
            (payload.active.module_name, payload.active.version)
            if payload.active
            else None
        )

    @staticmethod
    def _entry(payload: RegistryPayload, identity: Identity) -> RegistryEntry:
        try:
            return payload.modules[identity[0]][identity[1]]
        except KeyError as exc:
            raise TerminologyError(
                404,
                f"Bundle '{identity[0]}@{identity[1]}' is not registered.",
            ) from exc

    @staticmethod
    def _medical_field(value: object, *, status: int = 500) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise TerminologyError(status, "medical_field must be a string.")
        return value.strip() or None

    @staticmethod
    def _package_kind_value(value: object, *, status: int) -> PackageKind | None:
        if value is None:
            return None
        try:
            return PackageKind(value)
        except ValueError as exc:
            raise TerminologyError(
                status,
                "package_kind must be one of: "
                + ", ".join(kind.value for kind in PackageKind)
                + ".",
            ) from exc

    @staticmethod
    def _local_config(identity: Identity, entry: RegistryEntry) -> Mapping[str, Any]:
        """Read ``<input>/<module>/config.yaml`` of local filesystem sources only.

        Unlike loading, this never resolves remote or provider sources; an
        unreadable manifest yields no declaration.
        """
        if entry.sources is not None:
            inputs = [
                value
                for source in entry.sources
                if isinstance(source, FilesystemSource)
                for value in source.input_dirs
            ]
        else:
            inputs = list(entry.input_dirs or [])
        for value in inputs:
            if is_remote_data_root(value) or not Path(value).is_absolute():
                continue
            config_path = Path(value) / identity[0] / "config.yaml"
            if not config_path.is_file():
                continue
            try:
                config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, yaml.YAMLError):
                return {}
            return config if isinstance(config, Mapping) else {}
        return {}

    @staticmethod
    def _shipped_package_kind(
        identity: Identity, entry: RegistryEntry
    ) -> PackageKind | None:
        """Return the reviewed catalog kind for an unmodified shipped provenance."""
        try:
            descriptor = get_packaged_knowledge_base(*identity)
        except LookupError:
            return None
        if entry.sources is not None and len(entry.sources) == 1:
            source = entry.sources[0]
            if (
                isinstance(source, ProviderSource)
                and source.provider == BUILTIN_KNOWLEDGE_BASE_PROVIDER
                and source.content_sha256 == descriptor.content_sha256
            ):
                return descriptor.package_kind
        hydrated = (entry.model_extra or {}).get("hydrated_from_sha256")
        if hydrated == descriptor.content_sha256:
            return descriptor.package_kind
        return None

    def _package_kind(
        self, identity: Identity, entry: RegistryEntry
    ) -> tuple[PackageKind | None, PackageKindSource | None]:
        """Resolve ``(kind, source)``; ``(None, None)`` means unclassified.

        Registry metadata, the local ``config.yaml`` and the shipped catalog
        (for shipped provenance) must agree whenever more than one declares it.
        Without any declaration the shared legacy rule is applied to locally
        available sources and reported as ``migrated``; it is never persisted.
        """
        declared: set[PackageKind] = set()
        stored = (entry.model_extra or {}).get("package_kind")
        if stored is not None:
            kind = self._package_kind_value(stored, status=500)
            if kind is not None:
                declared.add(kind)
        configured = self._package_kind_value(
            self._local_config(identity, entry).get("package_kind"), status=409
        )
        if configured is not None:
            declared.add(configured)
        shipped = self._shipped_package_kind(identity, entry)
        kinds = declared | ({shipped} if shipped is not None else set())
        if len(kinds) > 1:
            raise TerminologyError(
                409,
                f"Bundle '{identity[0]}@{identity[1]}' declares conflicting package kinds.",
            )
        if declared:
            return next(iter(declared)), "declared"
        if shipped is not None:
            return shipped, "catalog"
        migrated = self._migrated_package_kind(identity, entry)
        return (migrated, "migrated") if migrated is not None else (None, None)

    def _migrated_package_kind(
        self, identity: Identity, entry: RegistryEntry
    ) -> PackageKind | None:
        """Infer a legacy kind from local sources; unloadable bundles stay unclassified.

        Remote sources are never downloaded for a listing. Loading failures are
        reported by load/select, not hidden behind a guessed kind.
        """
        from lx_dtypes.package_kinds import infer_legacy_package_kind

        try:
            inputs = self._source_inputs(identity, entry)
        except TerminologyError:
            return None
        if any(is_remote_data_root(value) for value in inputs):
            return None
        try:
            kb = self._load(identity, entry)
        except TerminologyError:
            return None
        return infer_legacy_package_kind(kb).package_kind

    def _bundle(
        self,
        identity: Identity,
        entry: RegistryEntry,
        active: Identity | None,
    ) -> TerminologyBundleVersion:
        medical_field = self._medical_field(
            (entry.model_extra or {}).get("medical_field")
        )
        if medical_field is None:
            # Legacy entries may omit metadata. Remote URLs are not filesystem paths.
            for value in self._source_inputs(identity, entry):
                if is_remote_data_root(value):
                    continue
                config_path = Path(value) / identity[0] / "config.yaml"
                if not config_path.is_file():
                    continue
                try:
                    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
                    if isinstance(config, Mapping):
                        field = config.get("medical_field")
                        medical_field = (
                            (field.strip() or None) if isinstance(field, str) else None
                        )
                except (OSError, UnicodeError, yaml.YAMLError):
                    pass
                break
        package_kind, package_kind_source = self._package_kind(identity, entry)
        return TerminologyBundleVersion(
            module_name=identity[0],
            version=identity[1],
            medical_field=medical_field,
            package_kind=package_kind,
            package_kind_source=package_kind_source,
            is_active=identity == active,
        )

    @staticmethod
    def _source_inputs(identity: Identity, entry: RegistryEntry) -> tuple[str, ...]:
        raw = entry.model_dump(exclude_none=True)
        sources = raw.get("sources") or [
            {"kind": "filesystem", "input_dirs": raw.get("input_dirs", [])},
        ]
        for source in sources:
            if source["kind"] == "filesystem":
                for value in source["input_dirs"]:
                    if not is_remote_data_root(value) and not Path(value).is_absolute():
                        raise TerminologyError(
                            500,
                            "Registry filesystem inputs must be absolute paths.",
                        )
        try:
            return resolve_registry_entry_inputs(*identity, raw)
        except (LookupError, ValueError, OSError, RuntimeError) as exc:
            raise TerminologyError(
                409,
                "Registered bundle resources could not be resolved.",
            ) from exc

    def source_paths(
        self, module_name: str, version: str, *, allow_remote: bool = True
    ) -> list[Path]:
        """Resolve registered inputs without provisioning or selecting a bundle."""
        payload, _ = self._snapshot()
        identity = module_name, version
        entry = self._entry(payload, identity)
        if not allow_remote and any(
            is_remote_data_root(value) for value in self._source_inputs(identity, entry)
        ):
            raise TerminologyError(
                409,
                "Deployment setup requires locally registered sources; provision remote artifacts first.",
            )
        return self._resolved_source_paths(identity, entry)

    def _load(self, identity: Identity, entry: RegistryEntry) -> KnowledgeBase:
        return self._load_paths(identity, self._resolved_source_paths(identity, entry))

    def _resolved_source_paths(
        self, identity: Identity, entry: RegistryEntry
    ) -> list[Path]:
        try:
            paths = [
                resolve_remote_data_root(value, module_name=identity[0])
                if is_remote_data_root(value)
                else Path(value)
                for value in self._source_inputs(identity, entry)
            ]
        except (ValueError, RuntimeError, OSError) as exc:
            raise TerminologyError(
                409,
                "Registered bundle resources could not be resolved.",
            ) from exc
        return paths

    @staticmethod
    def _load_paths(identity: Identity, paths: list[Path]) -> KnowledgeBase:
        if not paths or any(not path.is_absolute() for path in paths):
            raise TerminologyError(
                500, "Bundle inputs must be explicit absolute paths."
            )
        if any(not path.is_dir() for path in paths):
            raise TerminologyError(
                409, "Registered bundle source directory is unavailable."
            )
        try:
            kb = load_knowledge_base(identity[0], version=identity[1], input_dirs=paths)
        except (LookupError, ValueError, RuntimeError, OSError, yaml.YAMLError) as exc:
            raise TerminologyError(
                409,
                f"Bundle '{identity[0]}@{identity[1]}' could not be loaded.",
            ) from exc
        if not isinstance(kb, KnowledgeBase):
            raise TypeError("Knowledge-base loader returned an unexpected type")
        return kb

    @contextmanager
    def _lock(self) -> Iterator[None]:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        with self.registry_path.with_name(f".{self.registry_path.name}.lock").open(
            "a+b"
        ) as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _write(self, payload: RegistryPayload) -> str:
        # Validate assignment/mutations too; Pydantic assignment validation is not enabled upstream.
        payload = RegistryPayload.model_validate(payload.model_dump(exclude_none=True))
        encoded = json.dumps(
            payload.model_dump(mode="json", exclude_none=True),
            indent=2,
            sort_keys=True,
        )
        data = (encoded + "\n").encode()
        temporary: Path | None = None
        committed = False
        try:
            with NamedTemporaryFile(
                dir=self.registry_path.parent,
                prefix=f".{self.registry_path.name}.",
                delete=False,
            ) as out:
                temporary = Path(out.name)
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, self.registry_path)
            committed = True
        finally:
            if temporary is not None and not committed:
                temporary.unlink(missing_ok=True)
        return f"sha256:{sha256(data).hexdigest()}"

    def _zip_files(self, upload: BinaryUpload) -> dict[str, bytes]:
        try:
            return read_package_zip(
                upload,
                max_zip_bytes=self.max_zip_bytes,
                max_unpacked_bytes=self.max_unpacked_bytes,
                max_files=self.max_files,
            )
        except PackageArchiveError as exc:
            raise TerminologyError(exc.status, str(exc)) from exc
