"""Validated package authoring through the core KB and ledger contracts."""

import os
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import yaml

from lx_dtypes.evaluation import assess_examination
from lx_dtypes.knowledge_bases import (
    PackagedKnowledgeBase,
    PackagedKnowledgeBaseResourceError,
    get_packaged_knowledge_base,
    list_packaged_knowledge_bases,
)
from lx_dtypes.language import DEFAULT_LANGUAGE, LanguageCode, validate_language
from lx_dtypes.models.base.app_base_model.pydantic.InterfaceMixIns import (
    ListFieldSerializationMixIn,
)
from lx_dtypes.models.contracts.package_channel import (
    LX_PACKAGE_MANIFEST_FILENAME,
    LX_PACKAGE_MANIFEST_SCHEMA,
    LxPackageManifest,
    PackageChannelEntry,
)
from lx_dtypes.models.contracts.package_kind import PackageKind
from lx_dtypes.models.contracts.validation import ValidationReport
from lx_dtypes.models.interface.KnowledgeBase import KnowledgeBase
from lx_dtypes.models.interface.KnowledgeBaseConfig import KnowledgeBaseConfig
from lx_dtypes.models.knowledge_base import KB_MODELS
from lx_dtypes.package_archive import (
    BinaryUpload,
    PackageArchiveError,
    package_member_path,
    read_package_zip,
    verify_package_manifest,
)
from lx_dtypes.package_kinds import (
    PackageKindDependencyFinding,
    PackageKindInference,
    audit_package_kind_dependencies,
    infer_legacy_package_kind,
)
from lx_dtypes.serialization import parse_str_list
from lx_dtypes.terminology.terminology_loader import (
    get_terminology_service,
    load_module_kb,
)
from lx_dtypes.terminology.terminology_schemas import ImportTerminologyBundleResponse
from lx_dtypes.terminology.terminology_service import (
    TerminologyError,
    TerminologyService,
)
from lx_dtypes.utils.kb_package_lint import check_kb_package
from lx_dtypes.utils.kb_yaml_lint import KbYamlLintIssue, discover_yaml_files
from lx_dtypes.utils.parser import camel_to_snake


@dataclass(frozen=True)
class PackageValidationResult:
    """Authoring diagnostics and optional ledger assessments in input order."""

    knowledge_base: KnowledgeBase | None
    files: tuple[Path, ...]
    issues: tuple[KbYamlLintIssue, ...]
    examinations: tuple[ValidationReport, ...] = ()

    @property
    def ok(self) -> bool:
        return (
            self.knowledge_base is not None
            and not self.issues
            and all(report.ok for report in self.examinations)
        )


class PackageValidationError(ValueError):
    """Raised when a package fails strict validation.

    The full :class:`PackageValidationResult` is available as ``result``; the
    exception message lists every package issue and every examination error.
    """

    def __init__(self, result: PackageValidationResult):
        self.result = result
        messages = [issue.format() for issue in result.issues]
        messages.extend(
            f"examinations[{index}]: {issue.code}: {issue.message}"
            for index, report in enumerate(result.examinations)
            for issue in report.issues
            if issue.level == "error"
        )
        super().__init__("\n".join(messages) or "Package could not be loaded.")


# Authoring-quality errors that registered (historical) releases keep as warnings;
# new artifacts are still rejected by the strict authoring gate.
_HISTORICAL_AUTHORING_CODES = frozenset({"missing_german_name"})


class PackageAuthoringWarning(UserWarning):
    """Advisory authoring diagnostic encountered while reading registered data."""


def validate_package(
    config_path: Path,
    *,
    examinations: Sequence[object] = (),
    template_name: str | None = None,
    language: LanguageCode = DEFAULT_LANGUAGE,
    input_dirs: Sequence[Path] | None = None,
) -> PackageValidationResult:
    """Load one exact manifest, check its graph, and assess optional ledger examples.

    Authoring warnings fail this quality gate. Ledger identity warnings retain
    the advisory API's legacy semantics. Invalid packages skip ledger assessment.
    Dependencies are resolved in the manifest's enclosing module tree.
    """
    validate_language(language)
    checked = check_kb_package(config_path, input_dirs=input_dirs)
    reports = (
        tuple(
            assess_examination(
                checked.knowledge_base,
                payload,
                template_name=template_name,
                language=language,
            )
            for payload in examinations
        )
        if checked.knowledge_base is not None and not checked.issues
        else ()
    )
    return PackageValidationResult(
        checked.knowledge_base, checked.files, checked.issues, reports
    )


def load_package(
    config_path: Path, *, input_dirs: Sequence[Path] | None = None
) -> KnowledgeBase:
    """Return a fully checked authoring package or raise with typed diagnostics."""
    result = validate_package(config_path, input_dirs=input_dirs)
    if not result.ok or result.knowledge_base is None:
        raise PackageValidationError(result)
    return result.knowledge_base


def packaged_dependency_input_dirs(config_path: Path) -> tuple[Path, ...]:
    """Return the shipped release folders that satisfy a package's dependencies.

    Walks ``depends_on`` and ``modules`` from ``config_path`` and selects exactly
    one shipped release per module: the catalog default, or the exact version a
    study preset in this package names in ``terminology_requirements``. A pinned
    version that lx-dtypes does not ship raises ``ValueError``. A retained
    (non-default) release contributes the self-contained release tree it was
    published with. Modules lx-dtypes does not ship are left to other input
    folders. The order is deterministic: dependency declaration order.
    """
    config_path = config_path.resolve()
    config = KnowledgeBaseConfig.from_yaml_file(config_path)
    shipped: dict[str, list[PackagedKnowledgeBase]] = {}
    for descriptor in list_packaged_knowledge_bases():
        shipped.setdefault(descriptor.module_name, []).append(descriptor)

    pins: dict[str, str] = {}
    own = KnowledgeBase.create_from_config(config, warn_concepts=False)
    for preset in sorted(own.study_preset.values(), key=lambda item: item.name):
        for requirement in preset.study_metadata.terminology_requirements:
            pinned = pins.setdefault(requirement.module, requirement.version)
            if pinned != requirement.version:
                raise ValueError(
                    f"terminology_requirements name {requirement.module} at both "
                    f"{pinned} and {requirement.version}; a package check resolves "
                    "exactly one release per module."
                )
    for module_name, version in sorted(pins.items()):
        releases = shipped.get(module_name)
        if releases is not None and version not in {r.version for r in releases}:
            available = ", ".join(sorted(r.version for r in releases))
            raise ValueError(
                f"terminology_requirements pin {module_name}@{version}, which "
                f"this lx-dtypes does not ship (shipped: {available}). Pin a "
                "shipped version, or pass the release folder with --input-dir "
                "instead of --shipped."
            )

    selected: set[str] = set()
    directories: list[Path] = []
    pending = [*config.depends_on, *config.modules]
    while pending:
        module_name = pending.pop(0)
        if module_name in selected or module_name not in shipped:
            continue
        selected.add(module_name)
        descriptor = get_packaged_knowledge_base(module_name, pins.get(module_name))
        if descriptor.default:
            resource = descriptor.verified_resource_directory()
            if not isinstance(resource, Path):
                raise PackagedKnowledgeBaseResourceError(
                    "Shipped packages must be installed as filesystem resources."
                )
            directory = resource
            dependency = KnowledgeBaseConfig.from_yaml_file(resource / "config.yaml")
            pending.extend([*dependency.depends_on, *dependency.modules])
        else:
            # A retained release resolves against the tree it was published with.
            directory = descriptor.installed_data_root()
        if directory not in directories:
            directories.append(directory)
    return tuple(directories)


def load_registered_package(
    module_name: str,
    *,
    version: str | None = None,
    service: TerminologyService | None = None,
) -> KnowledgeBase:
    """Revalidate an exact registered source, retaining historical read support.

    Structural/graph errors fail. Authoring warnings are emitted as
    ``PackageAuthoringWarning``; new artifact authoring stays strictly gated.
    """
    selected_service = service if service is not None else get_terminology_service()
    kb = load_module_kb(module_name, version=version, service=selected_service)
    source = kb.config.source_file
    if source is None:
        raise ValueError("Registered knowledge base has no attributable source file.")
    result = validate_package(
        source,
        input_dirs=selected_service.source_paths(kb.config.name, kb.config.version),
    )
    if result.knowledge_base is None or any(
        issue.severity == "error" and issue.code not in _HISTORICAL_AUTHORING_CODES
        for issue in result.issues
    ):
        raise PackageValidationError(result)
    for issue in result.issues:
        warnings.warn(issue.format(), PackageAuthoringWarning, stacklevel=2)
    validated = result.knowledge_base
    if validated.config.knowledge_base_identity != kb.config.knowledge_base_identity:
        raise ValueError("Registered package identity changed during validation.")
    return validated


def build_package(
    destination: Path,
    files: Mapping[str, str | bytes],
    *,
    config_path: str = "config.yaml",
    dependency_dirs: Sequence[Path] = (),
) -> Path:
    """Build a self-contained authored tree, validating before publishing it.

    The mapping includes every dependency. Paths are portable and relative;
    dependencies outside the staged tree cannot satisfy missing definitions,
    except those in ``dependency_dirs``, which the caller explicitly provides.
    """
    selected = package_member_path(config_path)
    if selected.name != "config.yaml":
        raise ValueError("The package manifest must be named config.yaml.")
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".lx-package-", dir=destination.parent) as temporary:
        root = Path(temporary) / "package"
        root.mkdir()
        seen: set[str] = set()
        for name, content in files.items():
            relative = package_member_path(name)
            if relative.as_posix() in seen:
                raise ValueError("Duplicate package file path.")
            seen.add(relative.as_posix())
            target = root.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(
                content.encode("utf-8") if isinstance(content, str) else content
            )
        manifest = root.joinpath(*selected.parts)
        load_package(manifest, input_dirs=[root, *dependency_dirs])
        _publish_folder(root, destination)
    return destination.joinpath(*selected.parts)


def read_package_archive(
    archive: Path | BinaryUpload, *, dependency_dirs: Sequence[Path] = ()
) -> dict[str, bytes]:
    """Return validated portable files for publication by a host storage adapter.

    ``dependency_dirs`` are explicitly provided dependency folders, as in
    :func:`build_package`.
    """
    if isinstance(archive, Path):
        with archive.open("rb") as source:
            files = read_package_zip(source)
    else:
        files = read_package_zip(archive)
    # A present lx-package.json must agree with config.yaml; legacy ZIPs omit it.
    verify_package_manifest(files)
    with TemporaryDirectory(prefix="lx-package-read-") as temporary:
        build_package(
            Path(temporary) / "package", files, dependency_dirs=dependency_dirs
        )
    return files


def import_package(archive: Path | BinaryUpload, destination: Path) -> Path:
    """Import a bounded ZIP into a new validated folder, without registration."""
    return build_package(destination, read_package_archive(archive))


def export_package_files(
    config_path: Path,
    *,
    input_dirs: Sequence[Path] | None = None,
    provided_dirs: Sequence[Path] = (),
) -> dict[str, bytes]:
    """Export a portable, validated ZIP including the complete dependency closure.

    Existing internal layout and opaque resources are retained. Dependencies
    outside the package tree are placed under ``dependencies/<module>``.
    A root ``lx-package.json`` is generated from the manifest when it declares
    ``package_kind``. An existing root ``lx-package.json`` must agree with
    ``config.yaml`` (otherwise ``PackageArchiveError``) and is rewritten in the
    canonical byte form.

    Dependencies below ``provided_dirs`` (also listed in ``input_dirs``) are
    validated but not bundled: the consumer must provide them itself.
    """
    provided = tuple(path.resolve() for path in provided_dirs)
    root_config = load_package(config_path, input_dirs=input_dirs).config
    config_path = config_path.resolve()
    configs: set[Path] = set()
    _, issues = discover_yaml_files(
        paths=[],
        config_paths=[config_path],
        resolved_configs=configs,
        input_dirs=input_dirs,
    )
    if issues:
        raise ValueError("\n".join(issue.format() for issue in issues))
    roots: dict[Path, Path] = {config_path.parent: Path()}
    for manifest in sorted(configs, key=lambda path: (len(path.parts), str(path))):
        if any(manifest.is_relative_to(root) for root in roots):
            continue
        if any(manifest.is_relative_to(root) for root in provided):
            continue
        config = KnowledgeBaseConfig.from_yaml_file(manifest)
        name = package_member_path(config.name)
        if len(name.parts) != 1:
            raise ValueError("Dependency names must be path-safe.")
        roots[manifest.parent] = Path("dependencies") / config.name
    files: dict[str, bytes] = {}
    for root, prefix in roots.items():
        for source in sorted(root.rglob("*")):
            if source.is_symlink():
                raise ValueError(f"Package symlinks are not supported: {source}")
            if not source.is_file():
                continue
            name = (prefix / source.relative_to(root)).as_posix()
            package_member_path(name)
            if name in files:
                raise ValueError(f"Conflicting package resource: {name}")
            files[name] = source.read_bytes()
    if LX_PACKAGE_MANIFEST_FILENAME in files:
        # An existing root manifest must agree with config.yaml; it is then
        # regenerated in the canonical byte form.
        verify_package_manifest(files)
        del files[LX_PACKAGE_MANIFEST_FILENAME]
    if root_config.package_kind is not None:
        files[LX_PACKAGE_MANIFEST_FILENAME] = LxPackageManifest.model_validate(
            {
                "schema": LX_PACKAGE_MANIFEST_SCHEMA,
                "name": root_config.name,
                "version": root_config.version,
                "package_kind": root_config.package_kind,
            }
        ).to_json_bytes()
    # Check portability and the archive limits through the same import boundary.
    return read_package_archive(
        BytesIO(_archive_bytes(files)), dependency_dirs=provided
    )


def _archive_bytes(files: Mapping[str, bytes]) -> bytes:
    content = BytesIO()
    with ZipFile(content, "w", compression=ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    return content.getvalue()


def package_archive_bytes(
    config_path: Path,
    *,
    input_dirs: Sequence[Path] | None = None,
    provided_dirs: Sequence[Path] = (),
) -> bytes:
    """Return validated ZIP bytes for a host-owned storage or HTTP adapter."""
    return _archive_bytes(
        export_package_files(
            config_path, input_dirs=input_dirs, provided_dirs=provided_dirs
        )
    )


def export_package(
    config_path: Path,
    destination: Path,
    *,
    input_dirs: Sequence[Path] | None = None,
    provided_dirs: Sequence[Path] = (),
) -> Path:
    """Export a validated portable ZIP, refusing an existing destination."""
    content = package_archive_bytes(
        config_path, input_dirs=input_dirs, provided_dirs=provided_dirs
    )
    destination = destination.absolute()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(prefix=".lx-package-", dir=destination.parent) as target:
        target.write(content)
        target.flush()
        # Link publication is atomic and cannot replace a concurrent destination.
        os.link(target.name, destination)
    return destination


def install_channel_package(
    entry: PackageChannelEntry,
    payload: bytes,
    *,
    service: TerminologyService,
) -> ImportTerminologyBundleResponse:
    """Verify channel bytes against their validated entry, then import them.

    Accepts ``payload`` supplied by the caller. Size and SHA-256 must match
    ``entry`` exactly, and the archive must carry an
    ``lx-package.json`` declaring the entry's name, version and package kind.
    Import and registration are those of ``service.import_zip``. Installing
    identical bytes again returns the existing registration; different bytes
    for a registered identity fail with 409. Nothing is selected or activated.
    """
    if not isinstance(entry, PackageChannelEntry):
        raise TypeError("entry must be a validated PackageChannelEntry")
    if len(payload) != entry.size:
        raise TerminologyError(
            400, "Channel package size does not match its channel entry."
        )
    if sha256(payload).hexdigest() != entry.sha256:
        raise TerminologyError(
            400, "Channel package SHA-256 does not match its channel entry."
        )
    try:
        files = read_package_zip(
            BytesIO(payload),
            max_zip_bytes=service.max_zip_bytes,
            max_unpacked_bytes=service.max_unpacked_bytes,
            max_files=service.max_files,
        )
        manifest = verify_package_manifest(files)
    except PackageArchiveError as exc:
        raise TerminologyError(exc.status, str(exc)) from exc
    if manifest is None:
        raise TerminologyError(
            400, f"Channel packages require a root {LX_PACKAGE_MANIFEST_FILENAME}."
        )
    if not entry.matches_manifest(manifest):
        raise TerminologyError(
            400,
            f"{LX_PACKAGE_MANIFEST_FILENAME} does not match the channel entry "
            f"{entry.name}@{entry.version}.",
        )
    # Re-installing identical bytes is a no-op returning the registration;
    # different bytes for a registered identity remain a 409 conflict.
    return service.import_zip(BytesIO(payload), accept_identical=True)


def audit_packaged_kind_dependencies() -> tuple[PackageKindDependencyFinding, ...]:
    """Audit every shipped catalog release with the catalog's reviewed kinds."""
    descriptors = list_packaged_knowledge_bases()
    reviewed: dict[tuple[str, str], PackageKind] = {}
    for descriptor in descriptors:
        if descriptor.package_kind is None:
            raise PackagedKnowledgeBaseResourceError(
                f"{descriptor.module_name}@{descriptor.version} lacks package_kind"
            )
        reviewed[(descriptor.module_name, descriptor.version)] = descriptor.package_kind
    findings: dict[tuple[str, str, str, str], PackageKindDependencyFinding] = {}
    for descriptor in descriptors:
        module = descriptor.verified_resource_directory()
        if not isinstance(module, Path):
            raise PackagedKnowledgeBaseResourceError(
                "Packaged knowledge bases must be installed as filesystem resources "
                "to audit their dependency closure."
            )
        for finding in audit_package_kind_dependencies(
            module / "config.yaml",
            input_dirs=[descriptor.installed_data_root()],
            package_kinds=reviewed,
        ):
            key = (
                finding.module,
                finding.version,
                finding.dependency,
                finding.dependency_version,
            )
            findings[key] = finding
    return tuple(findings[key] for key in sorted(findings))


def _publish_folder(staged: Path, destination: Path) -> None:
    """Reserve a new directory before replacing it with the validated tree."""
    destination.mkdir()
    try:
        staged.rename(destination)
    except BaseException:
        destination.rmdir()
        raise


def _record_payload(record: KB_MODELS) -> dict[str, object]:
    payload: dict[str, object] = record.model_dump(
        mode="json", exclude_unset=True, exclude={"source_file", "kb_module_name"}
    )
    # Storage dumps flatten these fields; package YAML uses native lists.
    if isinstance(record, ListFieldSerializationMixIn):
        for field in record._get_all_list_fields():
            value = payload.get(field)
            if isinstance(value, str):
                payload[field] = parse_str_list(value)
    return {"model": camel_to_snake(type(record).__name__), **payload}


def create_package(
    destination: Path,
    *,
    name: str,
    version: str,
    records: Sequence[KB_MODELS] = (),
    depends_on: Sequence[str] = (),
    package_kind: PackageKind | None = None,
    records_path: str = "records.yml",
) -> Path:
    """Create a checked package from core models, without replacing existing files.

    Dependencies must already exist in the enclosing module tree. Concepts and
    reporting records belong in separate packages linked through ``depends_on``.
    ``records_path`` is a portable path relative to the package directory.
    The returned manifest can be passed directly to ``load_package`` or ``ok``.
    """
    data_path = package_member_path(records_path)
    if data_path.parts[0] == "config.yaml":
        raise ValueError("Record files must use a path other than config.yaml.")
    config = KnowledgeBaseConfig.model_validate(
        {
            "name": name,
            "version": version,
            "depends_on": list(depends_on),
            "data": {"files": [data_path.as_posix()]},
            **({"package_kind": package_kind} if package_kind is not None else {}),
        }
    )
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".lx-package-", dir=destination.parent) as staging:
        # Keep staging at the same architectural tier as sibling dependencies.
        root = Path(staging)
        manifest = root / "config.yaml"
        manifest.write_text(
            yaml.safe_dump(config.model_dump(mode="json", exclude_unset=True)),
            encoding="utf-8",
        )
        records_file = root.joinpath(*data_path.parts)
        records_file.parent.mkdir(parents=True, exist_ok=True)
        records_file.write_text(
            yaml.safe_dump(
                [_record_payload(record) for record in records],
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        load_package(manifest)
        _publish_folder(root, destination)
    return destination / "config.yaml"


__all__ = [
    "PackageAuthoringWarning",
    "PackageKindDependencyFinding",
    "PackageKindInference",
    "PackageValidationError",
    "PackageValidationResult",
    "audit_package_kind_dependencies",
    "audit_packaged_kind_dependencies",
    "build_package",
    "create_package",
    "export_package",
    "export_package_files",
    "import_package",
    "infer_legacy_package_kind",
    "install_channel_package",
    "load_package",
    "load_registered_package",
    "package_archive_bytes",
    "packaged_dependency_input_dirs",
    "read_package_archive",
    "validate_package",
]
