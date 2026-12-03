"""Package-scoped linting using the same loader and compiler as reporting clients."""

from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import yaml
from pydantic import ValidationError

from lx_dtypes.knowledge_bases import (
    PackagedKnowledgeBaseCatalog,
    get_packaged_knowledge_base_catalog,
)
from lx_dtypes.models.contracts.adapters import kb_to_core_concepts_payload
from lx_dtypes.models.contracts.package_channel import LX_PACKAGE_MANIFEST_FILENAME
from lx_dtypes.models.contracts.package_kind import PackageKind
from lx_dtypes.models.interface.data_roots import module_search_root
from lx_dtypes.models.interface.DataLoader import DataLoader
from lx_dtypes.models.interface.KnowledgeBase import (
    KnowledgeBase,
    ReportTemplateConceptWarning,
)
from lx_dtypes.models.interface.KnowledgeBaseConfig import KnowledgeBaseConfig
from lx_dtypes.models.knowledge_base.report_template.TemplateReadiness import (
    ReportTemplateReadinessSummary,
)
from lx_dtypes.package_archive import PackageArchiveError, verify_package_manifest
from lx_dtypes.utils.kb_yaml_lint import (
    KbYamlLintIssue,
    discover_yaml_files,
    lint_kb_yaml_files,
    lint_name_version,
)


@dataclass(frozen=True)
class KbPackageCheck:
    knowledge_base: KnowledgeBase | None
    files: tuple[Path, ...]
    issues: tuple[KbYamlLintIssue, ...]


def lint_kb_package(
    config_path: Path, *, strict_aliases: bool = True, strict_mixed_styles: bool = True
) -> tuple[list[Path], list[KbYamlLintIssue]]:
    """Compatibility entry point for the CLI's source-located diagnostics."""
    result = check_kb_package(
        config_path,
        strict_aliases=strict_aliases,
        strict_mixed_styles=strict_mixed_styles,
    )
    return list(result.files), list(result.issues)


def check_kb_package(
    config_path: Path,
    *,
    strict_aliases: bool = True,
    strict_mixed_styles: bool = True,
    input_dirs: Sequence[Path] | None = None,
    package_kinds: Mapping[tuple[str, str], PackageKind] | None = None,
) -> KbPackageCheck:
    """Check one dependency closure, never merging independent package releases.

    Package kinds are the declared ``config.yaml`` kinds, completed by
    ``package_kinds`` (default: the installed catalog's reviewed kinds).
    """
    config_path = config_path.resolve()
    reviewed = (
        package_kinds
        if package_kinds is not None
        else _catalog_kinds(get_packaged_knowledge_base_catalog())
    )
    manifest_issues = _manifest_issues(config_path)
    selected_configs: set[Path] = set()
    files, issues = discover_yaml_files(
        paths=[],
        config_paths=[config_path],
        resolved_configs=selected_configs,
        input_dirs=input_dirs,
    )
    issues.extend(manifest_issues)
    issues.extend(
        lint_kb_yaml_files(
            files,
            strict_aliases=strict_aliases,
            strict_mixed_styles=strict_mixed_styles,
            check_authoring=True,
        )
    )
    # Authoring-quality errors do not prevent loading; structural errors do.
    if any(
        issue.severity == "error"
        and issue.code not in {"version_in_name", "missing_german_name"}
        for issue in issues
    ):
        return KbPackageCheck(None, tuple(files), tuple(issues))

    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always", ReportTemplateConceptWarning)
        try:
            loader = DataLoader(
                input_dirs=list(input_dirs)
                if input_dirs is not None
                else [module_search_root(config_path)]
            )
            for path in sorted(selected_configs):
                selected = KnowledgeBaseConfig.from_yaml_file(path)
                issues.extend(
                    lint_name_version(selected.name, model_name="package", file=path)
                )
                loader.module_configs[selected.name] = selected
                loader.module_config_candidates.setdefault(selected.name, []).append(
                    selected
                )
            config = KnowledgeBaseConfig.from_yaml_file(config_path)
            kb = loader.load_knowledge_base(config.name)
        except (ValueError, TypeError, KeyError, OSError, yaml.YAMLError) as exc:
            issues.append(
                KbYamlLintIssue(
                    code="package_load_error",
                    severity="error",
                    file=config_path,
                    line=1,
                    column=1,
                    message=str(exc),
                )
            )
            kb = None
    for warning in captured:
        message = warning.message
        if isinstance(message, ReportTemplateConceptWarning):
            for definition in message.definitions or (message,):
                issues.append(
                    KbYamlLintIssue(
                        code="report_template_concept_definition",
                        severity="warning",
                        file=definition.source_file,
                        line=definition.line,
                        column=definition.column,
                        message=str(definition).removeprefix(
                            f"{definition.source_file}:{definition.line}:{definition.column}: "
                        ),
                    )
                )
        else:
            issues.append(
                KbYamlLintIssue(
                    code="runtime_warning",
                    severity="warning",
                    file=Path(warning.filename),
                    line=warning.lineno,
                    column=1,
                    message=str(message),
                )
            )
    if kb is None:
        return KbPackageCheck(None, tuple(files), tuple(issues))

    try:
        kb_to_core_concepts_payload(kb)
    except ValidationError as exc:
        issues.append(
            KbYamlLintIssue(
                code="invalid_knowledge_base",
                severity="error",
                file=config_path,
                line=1,
                column=1,
                message=str(exc),
            )
        )

    for name, template in sorted(kb.report_template.items()):
        source, source_line, source_column = kb.definition_source(
            "report_template", name
        ) or (template.source_file or config_path, 1, 1)
        try:
            payload = kb.export_report_template_preview(name)
            summary = ReportTemplateReadinessSummary.model_validate(
                payload["readiness"]
            )
        except (ValueError, TypeError, KeyError) as exc:
            issues.append(
                KbYamlLintIssue(
                    code="template_compile_error",
                    severity="error",
                    file=source,
                    line=source_line,
                    column=source_column,
                    message=f"Template '{name}' cannot compile: {exc}",
                )
            )
            continue
        for issue in summary.issues:
            if issue.severity == "info" and not issue.blocks_publish:
                continue
            model_names = {
                "template": ("report_template",),
                "section": ("report_template_section",),
                "finding": ("report_finding", "finding"),
                "examination": ("examination",),
                "validator": (
                    "findings_validator",
                    "examination_validator",
                    "classification_validator",
                    "intervention_validator",
                    "unit_validator",
                ),
                "registry": (),
            }[issue.scope]
            location = next(
                (
                    location
                    for model in model_names
                    if issue.reference
                    and (location := kb.definition_source(model, issue.reference))
                ),
                (source, source_line, source_column),
            )
            issues.append(
                KbYamlLintIssue(
                    code=issue.code,
                    severity="error"
                    if issue.blocks_publish or issue.severity == "blocking"
                    else "warning",
                    file=location[0],
                    line=location[1],
                    column=location[2],
                    message=issue.message,
                )
            )
    issues.extend(
        _kind_issues(config_path, kb, input_dirs=input_dirs, reviewed=reviewed)
    )
    return KbPackageCheck(kb, tuple(files), tuple(issues))


def _catalog_kinds(
    catalog: PackagedKnowledgeBaseCatalog,
) -> dict[tuple[str, str], PackageKind]:
    return {
        (item.module_name, item.version): item.package_kind
        for item in catalog.knowledge_bases
        if item.package_kind is not None
    }


def _kind_content_issue(
    config_path: Path, kb: KnowledgeBase, kind: PackageKind
) -> KbYamlLintIssue | None:
    """Keep package kinds separate: own records must belong to the declared kind.

    The error blocks new imports and registered reads; there are no exceptions.
    """
    from lx_dtypes.package_kinds import package_kind_content_violations

    violations = package_kind_content_violations(kb, kind)
    # Validators in study/application_data packages have their own diagnostic.
    foreign = [
        model
        for model in violations.foreign_models
        if not (
            model.endswith("_validator")
            and kind in (PackageKind.study, PackageKind.application_data)
        )
    ]
    reasons: list[str] = []
    if foreign:
        reasons.append(f"defines {', '.join(foreign)} records")
    if violations.terminology_reference_kinds:
        reasons.append(
            "carries terminology concepts in reference catalogs ("
            + ", ".join(violations.terminology_reference_kinds)
            + ")"
        )
    if not reasons:
        return None
    message = (
        f"{kb.config.name}@{kb.config.version} is a {kind.value} package but "
        + " and ".join(reasons)
        + ". Keep package kinds separate: define clinical concepts in terminology "
        "packages and reference them through depends_on."
    )
    return _config_issue(config_path, "package_kind_content_violation", message)


def _config_issue(config_path: Path, code: str, message: str) -> KbYamlLintIssue:
    return KbYamlLintIssue(
        code=code, severity="error", file=config_path, line=1, column=1, message=message
    )


def _manifest_issues(config_path: Path) -> list[KbYamlLintIssue]:
    """Typed kind and lx-package.json diagnostics read from the raw manifest."""
    try:
        content = config_path.read_bytes()
        raw = yaml.safe_load(content)
    except (OSError, yaml.YAMLError):
        return []  # Reported by YAML discovery as invalid_config_yaml.
    if not isinstance(raw, Mapping):
        return []
    issues: list[KbYamlLintIssue] = []
    kind = raw.get("package_kind")
    if kind is not None and kind not in {item.value for item in PackageKind}:
        issues.append(
            _config_issue(
                config_path,
                "invalid_package_kind",
                f"package_kind {kind!r} is not one of: "
                + ", ".join(item.value for item in PackageKind)
                + ".",
            )
        )
    manifest = config_path.parent / LX_PACKAGE_MANIFEST_FILENAME
    if manifest.is_file():
        try:
            verify_package_manifest(
                {
                    "config.yaml": content,
                    LX_PACKAGE_MANIFEST_FILENAME: manifest.read_bytes(),
                }
            )
        except PackageArchiveError as exc:
            issues.append(
                _config_issue(config_path, "package_manifest_mismatch", str(exc))
            )
    return issues


def _kind_issues(
    config_path: Path,
    kb: KnowledgeBase,
    *,
    input_dirs: Sequence[Path] | None,
    reviewed: Mapping[tuple[str, str], PackageKind],
) -> list[KbYamlLintIssue]:
    from lx_dtypes.package_kinds import (
        PACKAGE_KIND_OWN_MODELS,
        infer_legacy_package_kind,
        loaded_package_kind_findings,
        own_record_counts,
    )

    issues: list[KbYamlLintIssue] = []
    config = kb.config
    kind = config.package_kind or reviewed.get((config.name, config.version))
    if kind is PackageKind.study or kind is PackageKind.application_data:
        validators = sorted(
            name for name in own_record_counts(kb) if name.endswith("_validator")
        )
        if validators:
            issues.append(
                _config_issue(
                    config_path,
                    "validators_in_package_kind",
                    f"{kind.value} packages carry no validators; found "
                    + ", ".join(validators)
                    + ". Move them into a terminology or report_templates package.",
                )
            )
    if kind is None:
        # Undeclared, unreviewed packages are held to the kind their own records
        # imply, so omitting package_kind never bypasses the content boundary.
        content_kind = infer_legacy_package_kind(kb).package_kind
        own_models = set(own_record_counts(kb))
        if content_kind is None and not any(
            own_models <= allowed for allowed in PACKAGE_KIND_OWN_MODELS.values()
        ):
            issues.append(
                _config_issue(
                    config_path,
                    "package_kind_content_violation",
                    f"{config.name}@{config.version} declares no package_kind and "
                    "no single package kind may own all of its records ("
                    + ", ".join(sorted(own_models))
                    + "). Keep package kinds separate and declare package_kind.",
                )
            )
    else:
        content_kind = kind
    if content_kind is not None:
        content_issue = _kind_content_issue(config_path, kb, content_kind)
        if content_issue is not None:
            issues.append(content_issue)
    issues.extend(_study_reference_issues(config_path, kb, reviewed))
    try:
        findings = loaded_package_kind_findings(kb, package_kinds=reviewed)
    except ValueError as exc:
        return [*issues, _config_issue(config_path, "package_kind_conflict", str(exc))]
    issues.extend(
        _config_issue(
            config_path,
            "package_kind_dependency_violation",
            finding.format().removeprefix("violation: ")
            + " is not an allowed package-kind dependency.",
        )
        for finding in findings
        if finding.status == "violation"
    )
    return issues


class _OwnedRecord(Protocol):
    @property
    def kb_module_name(self) -> str: ...


# Packages a study may name in ``terminology_requirements``: both define concepts.
_STUDY_REQUIREMENT_KINDS = frozenset(
    {PackageKind.terminology, PackageKind.report_templates}
)


def _study_reference_issues(
    config_path: Path,
    kb: KnowledgeBase,
    reviewed: Mapping[tuple[str, str], PackageKind],
) -> list[KbYamlLintIssue]:
    """Resolve the package's own study metadata against its loaded closure.

    A study names terminology by exact ``module``/``version``; each named package
    must be in this package's ``depends_on`` closure at that version, and every
    examination, finding, classification and choice the study names must be
    defined in that package's own closure. Without this check a study package
    loads while pointing at concepts no host can resolve.
    """
    owners = kb.composed_module_names()
    configs = kb.resolved_module_configs()
    problems: list[str] = []
    for preset in sorted(kb.study_preset.values(), key=lambda item: item.name):
        if preset.kb_module_name not in owners:
            continue
        metadata = preset.study_metadata
        closures: dict[tuple[str, str], frozenset[str]] = {}
        for requirement in metadata.terminology_requirements:
            identity = f"{requirement.module}@{requirement.version}"
            config = configs.get(requirement.module)
            if config is None or config.version != requirement.version:
                problems.append(
                    f"{preset.name} requires {identity}, which is not in its "
                    "depends_on closure at that version"
                )
                continue
            kind = config.package_kind or reviewed.get((config.name, config.version))
            if kind is not None and kind not in _STUDY_REQUIREMENT_KINDS:
                problems.append(
                    f"{preset.name} requires {identity}, whose package_kind is "
                    f"{kind.value}; "
                    "terminology requirements name terminology or "
                    "report_templates packages"
                )
            closures[(requirement.module, requirement.version)] = frozenset(
                {config.name, *config.modules}
            )

        def unresolved(
            module: str,
            version: str,
            records: Mapping[str, _OwnedRecord],
            name: str,
            *,
            closures: Mapping[tuple[str, str], frozenset[str]] = closures,
        ) -> bool:
            closure = closures.get((module, version))
            if closure is None:
                return False  # The missing requirement is already reported.
            record = records.get(name)
            return record is None or record.kb_module_name not in closure

        def missing(
            label: str,
            module: str,
            version: str,
            name: str,
            *,
            preset_name: str = preset.name,
        ) -> None:
            problems.append(
                f"{preset_name} names {label} {name!r}, which "
                f"{module}@{version} and its dependencies do not define"
            )

        for criterion in metadata.inclusion_criteria:
            for concept in criterion.concepts:
                records = (
                    kb.examination if concept.kind == "examination" else kb.finding
                )
                if unresolved(concept.module, concept.version, records, concept.name):
                    missing(concept.kind, concept.module, concept.version, concept.name)
        for analysis in metadata.analysis_definitions:
            if unresolved(
                analysis.module, analysis.version, kb.finding, analysis.unit_finding
            ):
                missing(
                    "analysis unit finding",
                    analysis.module,
                    analysis.version,
                    analysis.unit_finding,
                )
        for rule in (
            *metadata.text_extraction,
            *metadata.classification_text_extraction,
        ):
            if unresolved(rule.module, rule.version, kb.finding, rule.finding):
                missing(
                    "text-extraction finding", rule.module, rule.version, rule.finding
                )
        for rule in metadata.classification_text_extraction:
            if unresolved(
                rule.module, rule.version, kb.classification, rule.classification
            ):
                missing(
                    "classification", rule.module, rule.version, rule.classification
                )
                continue
            classification = kb.classification.get(rule.classification)
            choices = classification.classification_choices if classification else []
            if rule.choice not in ([choices] if isinstance(choices, str) else choices):
                problems.append(
                    f"{preset.name} names choice {rule.choice!r}, which is not a "
                    f"choice of classification {rule.classification!r}"
                )
    return [
        _config_issue(
            config_path,
            "study_reference_unresolved",
            f"Study preset {problem}. Add the terminology package to depends_on "
            "at the required version, or correct the reference.",
        )
        for problem in problems
    ]


def check_packaged_knowledge_bases(
    catalog: PackagedKnowledgeBaseCatalog | None = None,
) -> dict[tuple[str, str], KbPackageCheck]:
    """Lint every shipped release; unclassified releases are errors here."""
    selected = catalog if catalog is not None else get_packaged_knowledge_base_catalog()
    reviewed = _catalog_kinds(selected)
    results: dict[tuple[str, str], KbPackageCheck] = {}
    for descriptor in selected.knowledge_bases:
        module = descriptor.verified_resource_directory()
        if not isinstance(module, Path):
            raise TypeError(
                "Shipped packages must be installed as filesystem resources"
            )
        config_path = module / "config.yaml"
        result = check_kb_package(
            config_path,
            input_dirs=[descriptor.installed_data_root()],
            package_kinds=reviewed,
        )
        if (
            descriptor.package_kind is None
            and result.knowledge_base is not None
            and result.knowledge_base.config.package_kind is None
        ):
            result = KbPackageCheck(
                result.knowledge_base,
                result.files,
                (
                    *result.issues,
                    _config_issue(
                        config_path,
                        "unclassified_shipped_package",
                        f"{descriptor.module_name}@{descriptor.version} has "
                        "neither a declared nor a catalog package_kind.",
                    ),
                ),
            )
        results[(descriptor.module_name, descriptor.version)] = result
    return results
