from pathlib import Path
from shutil import copytree
from uuid import UUID

import pytest

from lx_dtypes.models.contracts.dtypes_record_persistence import (
    DtypesRecordPersistencePayload,
    dump_dtypes_record_persistence_payload,
)
from lx_dtypes.models.knowledge_base.electrical_curve_profile import (
    ElectricalCurveProfile,
)
from lx_dtypes.models.knowledge_base.examination import Examination
from lx_dtypes.models.knowledge_base.finding._Finding import Finding
from lx_dtypes.models.knowledge_base.report_template import (
    ReportFinding,
    ReportTemplate,
    ReportTemplateSection,
)
from lx_dtypes.models.knowledge_base.study_preset import StudyPreset
from lx_dtypes.models.knowledge_base.time_reference import TimeReference
from lx_dtypes.models.ledger.p_examination import PExamination
from lx_dtypes.models.ledger.p_finding import PFinding
from lx_dtypes.models.ledger.p_finding_classification_choice import (
    PFindingClassificationChoice,
)
from lx_dtypes.models.ledger.p_finding_classification_choice_descriptor import (
    PFindingClassificationChoiceDescriptor,
)
from lx_dtypes.models.ledger.p_finding_classifications import PFindingClassifications
from lx_dtypes.packages import (
    PackageValidationError,
    create_package,
    export_package,
    load_package,
    load_registered_package,
    validate_package,
)
from lx_dtypes.scripts import lint_kb_yaml
from lx_dtypes.scripts.package import main as package_cli
from lx_dtypes.stats import evaluate_study_dataset
from lx_dtypes.terminology.terminology_service import TerminologyService
from lx_dtypes.utils.study_setup_yaml import parse_study_setup_yaml
from lx_dtypes.validation import assess_examination
from tests.fixtures.lx_dtypes.models.interface import retained_release_warnings
from tests.paths import PACKAGE_ROOT, REPOSITORY_ROOT


def test_authored_report_package_produces_filterable_study_observations(
    tmp_path: Path,
) -> None:
    examples = REPOSITORY_ROOT / "docs/examples"
    source = examples / "dtypes_packages/study_reporting"
    archive = export_package(
        source / "config.yaml",
        tmp_path / "report.zip",
        input_dirs=[source, PACKAGE_ROOT / "data/terminology/lx_units"],
    )
    service = TerminologyService(tmp_path / "registry.json")
    with archive.open("rb") as stream:
        imported = service.import_zip(stream).imported
    kb = load_registered_package(
        imported.module_name, version=imported.version, service=service
    )
    setup = parse_study_setup_yaml(
        (examples / "study_metadata/study_reporting.yml").read_text(encoding="utf-8")
    )
    metadata = setup.cohorts[0].study_metadata
    definition = metadata.analysis_definitions[0]
    examination = metadata.inclusion_criteria[0].concepts[0].name
    exported = kb.export_report_template("training_measurement_report")
    assert exported["examination"] == examination
    field = exported["report_sections"][0]["findings"][0]
    assert field["finding"] == definition.unit_finding and field["multiple_allowed"]
    diameter, result = field["classifications"]
    measured = diameter["input"]["choices"][0]
    descriptor = measured["descriptors"][0]
    assert (descriptor["type"], descriptor["unit_abbreviation"]) == ("numeric", "mm")
    assert [choice["name"] for choice in result["input"]["choices"]] == [
        "training_passed",
        "training_failed",
        "training_unassessed",
    ]

    record = PExamination(
        uuid=UUID(int=1),
        patient="synthetic_patient",
        examination=examination,
        **kb.config.knowledge_base_identity.model_dump(),
    )
    for index, (size, outcome) in enumerate(
        [
            (10.0, "passed"),
            (20.0, "failed"),
            (21.0, "unassessed"),
            (9.0, "passed"),
            (None, "passed"),
        ],
        start=1,
    ):
        finding = PFinding(
            uuid=UUID(int=100 * index),
            finding=field["finding"],
            patient_examination=examination,
        )
        group = PFindingClassifications(patient_finding=str(finding.uuid))
        group.patient_finding_classification_choices.append(
            PFindingClassificationChoice(
                classification=result["classification"],
                classification_choice=f"training_{outcome}",
                patient_finding_classifications=str(group.uuid),
            )
        )
        choice = PFindingClassificationChoice(
            classification=diameter["classification"],
            classification_choice=measured["name"],
            patient_finding_classifications=str(group.uuid),
        )
        if size is not None:
            choice.patient_finding_classification_choice_descriptors.append(
                PFindingClassificationChoiceDescriptor(
                    classification_choice_descriptor=descriptor["name"],
                    descriptor_value=size,
                    patient_finding_classification_choice=str(choice.uuid),
                )
            )
        group.patient_finding_classification_choices.append(choice)
        finding.patient_finding_classifications.append(group)
        record.patient_findings.append(finding)

    # Exercise the JSON snapshot contract read by the host's study record source.
    snapshot = dump_dtypes_record_persistence_payload(record)
    persisted = DtypesRecordPersistencePayload.model_validate(snapshot)
    restored = PExamination.model_validate(persisted.model_dump(mode="python"))
    complete = restored.model_copy(
        update={"patient_findings": restored.patient_findings[:-1]}
    )
    report = assess_examination(kb, complete, template_name=exported["name"])
    assert report.study_evaluated and report.ok, report.issues
    report = assess_examination(kb, restored, template_name=exported["name"])
    assert report.study_evaluated and not report.ok
    assert [issue.code for issue in report.issues] == [
        "classification_value_not_present"
    ]
    validation = kb.evaluate_report_template_validators(
        exported["name"], p_examination=restored
    )
    assert validation["issues"][0]["details"]["occurrence_index"] == 4

    statistics = evaluate_study_dataset(definition, [restored], kb)
    assert statistics.total_units == 5
    assert (
        statistics.included_units,
        statistics.excluded_units,
        statistics.inclusion_unknown,
    ) == (3, 1, 1)
    lower, upper = statistics.endpoints
    assert (lower.numerator, lower.denominator, lower.rate) == (1, 1, 1.0)
    assert (upper.negative, upper.denominator, upper.missing, upper.rate) == (
        1,
        1,
        1,
        0.0,
    )


@pytest.mark.parametrize(
    "family", ["time_reference", "electrical_curve_profile", "study_preset"]
)
def test_non_graph_package_records_require_and_preserve_german_names(
    tmp_path: Path, family: str
) -> None:
    records = {
        "time_reference": TimeReference(name="video_to_generator"),
        "study_preset": StudyPreset(name="collection"),
        "electrical_curve_profile": ElectricalCurveProfile(
            name="power_response",
            curve_quantities=["power"],
            response_quantities=["power"],
            phase_bins=8,
            min_duration_num=1,
            min_duration_den=20,
            max_duration_num=30,
            max_duration_den=1,
            max_sample_gap_num=1,
            max_sample_gap_den=100,
            max_mean_mahalanobis_squared=2.5,
        ),
    }
    record = records[family]
    destination = tmp_path / "terms"
    with pytest.raises(PackageValidationError, match="missing_german_name"):
        create_package(destination, name="terms", version="1.0.0", records=[record])
    assert not destination.exists()
    record.name_de = {
        "time_reference": "Zeitbezug zwischen Video und Generator",
        "study_preset": "Studiensammlung",
        "electrical_curve_profile": "Leistungsantwort",
    }[family]
    manifest = create_package(
        destination, name="terms", version="1.0.0", records=[record]
    )
    restored = load_package(manifest)
    restored_records = {
        "time_reference": restored.time_reference,
        "study_preset": restored.study_preset,
        "electrical_curve_profile": restored.electrical_curve_profile,
    }
    assert restored_records[family][record.name].name_de == record.name_de


@pytest.fixture
def package(tmp_path: Path) -> Path:
    return create_package(
        tmp_path / "terms",
        name="terms",
        version="1.0.0",
        records=[
            Finding(
                name="lesion",
                name_de="Läsion",
                name_en="Lesion",
                description="Synthetic test finding.",
            ),
            Examination(
                name="exam",
                name_de="Untersuchung",
                name_en="Examination",
                findings=["lesion"],
            ),
        ],
    )


def test_create_load_validate_and_cli_share_contracts(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kb = load_package(package)
    payload = {
        "patient": "synthetic",
        "examination": "exam",
        **kb.config.knowledge_base_identity.model_dump(),
    }
    result = validate_package(package, examinations=[payload], language="en")
    assert result.ok
    assert result.examinations == (assess_examination(kb, payload, language="en"),)
    assert result.files == (package.parent / "records.yml",)
    assert "source_file:" not in result.files[0].read_text()
    monkeypatch.setattr("sys.argv", ["ok", "--config", str(package)])
    assert lint_kb_yaml.main() == 0


@pytest.mark.parametrize("kind", ["terminology", "study", "application_data"])
def test_package_cli_starter_is_editable_and_valid(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "My example"
    options = ["--kind", kind] if kind != "terminology" else []
    assert package_cli(["init", str(folder), *options]) == 0
    kb = load_package(folder / "config.yaml")
    assert kb.config.name == "my_example"
    assert kb.config.version == "1.0.0"
    assert kb.config.package_kind == kind

    records = folder / "data" / "records.yml"
    records.write_text(records.read_text().replace("example_", "demo_"))
    assert package_cli(["check", str(folder)]) == 0
    archive = tmp_path / "example.zip"
    assert package_cli(["export", str(folder), str(archive)]) == 0
    service = TerminologyService(tmp_path / "runtime" / "terminology" / "registry.json")
    with archive.open("rb") as upload:
        imported = service.import_zip(upload).imported
    assert imported.module_name == "my_example"
    (installed,) = service.source_paths("my_example", "1.0.0")
    assert installed.is_relative_to(service.import_root)
    assert (installed / "my_example" / "data" / "records.yml").read_bytes() == (
        records.read_bytes()
    )
    monkeypatch.chdir(folder)
    assert package_cli(["check"]) == 0


def test_package_cli_reports_invalid_edits_and_preserves_existing_folders(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "definitions"
    assert package_cli(["init", str(folder)]) == 0
    records = folder / "data" / "records.yml"
    records.write_text("- model: unknown_record\n  name: draft\n")

    assert package_cli(["check", str(folder / "config.yaml")]) == 1
    assert "records.yml:1:" in capsys.readouterr().err
    assert package_cli(["init", str(folder)]) == 1
    assert "already exists" in capsys.readouterr().err
    assert records.read_text() == "- model: unknown_record\n  name: draft\n"


def _study_using(folder: Path, module: str, version: str, examination: str) -> Path:
    """A starter study that depends on one terminology module at one version."""
    assert package_cli(["init", str(folder), "--kind", "study"]) == 0
    config = folder / "config.yaml"
    config.write_text(
        config.read_text().replace("depends_on: []", f"depends_on:\n- {module}")
    )
    (folder / "data" / "records.yml").write_text(
        f"""- model: study_preset
  name: example_study
  name_de: Beispielstudie
  name_en: Example study
  centers:
  - name: example_center
  study_metadata:
    terminology_requirements:
    - module: {module}
      version: {version}
    inclusion_criteria:
    - name: selected_examinations
      concepts:
      - module: {module}
        version: {version}
        kind: examination
        name: {examination}
"""
    )
    return folder


def test_package_cli_resolves_shipped_terminology_only_on_request(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from zipfile import ZipFile

    study = _study_using(
        tmp_path / "my_study", "lx_examinations", "0.1.0", "colonoscopy"
    )
    capsys.readouterr()

    assert package_cli(["check", str(study)]) == 1
    error = capsys.readouterr().err
    assert "[module_resolution_error] Module 'lx_examinations'" in error
    assert "lx_examinations is shipped with lx-dtypes; rerun with --shipped." in error

    assert package_cli(["check", str(study), "--shipped"]) == 0
    assert "my_study@1.0.0 passed" in capsys.readouterr().out

    archive = tmp_path / "my_study.zip"
    assert package_cli(["export", str(study), str(archive)]) == 1
    assert "rerun with --bundle-shipped." in capsys.readouterr().err
    assert not archive.exists()
    assert package_cli(["export", str(study), str(archive), "--shipped"]) == 0
    with ZipFile(archive) as content:
        # --shipped only validates the external dependencies; it omits them.
        assert sorted(content.namelist()) == [
            "config.yaml",
            "data/records.yml",
            "lx-package.json",
        ]


@pytest.mark.parametrize("provisioned", [False, True])
def test_package_cli_bundles_shipped_dependencies_for_site_import(
    tmp_path: Path, provisioned: bool
) -> None:
    import json
    from zipfile import ZipFile

    import yaml

    study = _study_using(
        tmp_path / "my_study", "lx_examinations", "0.1.0", "colonoscopy"
    )
    archive = tmp_path / "study.zip"
    assert package_cli(["export", str(study), str(archive), "--bundle-shipped"]) == 0

    with ZipFile(archive) as content:
        names = set(content.namelist())
        identity = json.loads(content.read("lx-package.json"))
        examinations = yaml.safe_load(
            content.read("dependencies/lx_examinations/config.yaml")
        )
    assert {"config.yaml", "data/records.yml", "lx-package.json"} <= names
    assert (identity["name"], identity["version"], identity["package_kind"]) == (
        "my_study",
        "1.0.0",
        "study",
    )
    # The resolved shipped closure travels with the study, one release per module.
    closure = {"lx_examinations", *examinations["depends_on"]}
    assert "lx_findings" in closure
    for module in closure:
        assert f"dependencies/{module}/config.yaml" in names

    # Hosts validate an uploaded ZIP on its own, even with the releases registered.
    service = TerminologyService(tmp_path / "site" / "registry.json")
    if provisioned:
        with retained_release_warnings():
            service.provision()
    with archive.open("rb") as stream:
        imported = service.import_zip(stream).imported
    assert (imported.module_name, imported.version) == ("my_study", "1.0.0")
    kb = load_registered_package("my_study", version="1.0.0", service=service)
    findings = kb.examination["colonoscopy"].findings
    assert isinstance(findings, list) and findings
    assert set(findings) <= set(kb.finding)


@pytest.mark.parametrize(
    "args", [["check"], ["export", "study", "out.zip", "--shipped"]]
)
def test_package_cli_rejects_invalid_bundle_mode(args: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        package_cli([*args, "--bundle-shipped"])
    assert exc.value.code == 2


def test_package_cli_rejects_a_pinned_release_that_is_not_shipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    study = _study_using(
        tmp_path / "my_study", "lx_examinations", "9.9.9", "colonoscopy"
    )
    capsys.readouterr()

    assert package_cli(["check", str(study), "--shipped"]) == 1
    error = capsys.readouterr().err
    assert "lx_examinations@9.9.9" in error
    assert "does not ship (shipped: 0.1.0)" in error
    archive = tmp_path / "study.zip"
    assert package_cli(["export", str(study), str(archive), "--bundle-shipped"]) == 1
    assert "lx_examinations@9.9.9" in capsys.readouterr().err
    assert not archive.exists()


def test_package_cli_input_dir_resolves_a_separate_terminology_package(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    terminology = tmp_path / "terminology"
    assert package_cli(["init", str(terminology / "my_terms")]) == 0
    study = _study_using(
        tmp_path / "studies" / "my_study", "my_terms", "1.0.0", "example_examination"
    )
    capsys.readouterr()

    assert package_cli(["check", str(study)]) == 1
    error = capsys.readouterr().err
    assert "Module 'my_terms'" in error
    assert "--shipped" not in error

    assert package_cli(["check", str(study), "--input-dir", str(terminology)]) == 0


@pytest.mark.parametrize(
    "change,code",
    [
        ({"examination": "missing"}, "terminology.inadmissible"),
        ({"knowledge_base_version": "2.0.0"}, "terminology.identity_mismatch"),
        ({"examination": None}, "contract.string_type"),
    ],
)
def test_package_assessment_reuses_ledger_failures(
    package: Path, change: dict[str, object], code: str
) -> None:
    payload = {
        "patient": "synthetic",
        "examination": "exam",
        "knowledge_base_module": "terms",
        "knowledge_base_version": "1.0.0",
        **change,
    }
    result = validate_package(package, examinations=[payload])
    assert not result.ok
    assert result.examinations[0].issues[0].code == code


def test_reporting_package_uses_sibling_terminology(package: Path) -> None:
    config = create_package(
        package.parent.parent / "reporting",
        name="reporting",
        version="1.0.0",
        depends_on=["terms"],
        records=[
            ReportFinding(
                name="lesion_reference", name_de="Läsionsverweis", finding="lesion"
            )
        ],
    )
    kb = load_package(config)
    assert kb.finding["lesion"].kb_module_name == "terms"
    assert kb.report_finding["lesion_reference"].finding == "lesion"


def test_failed_creation_preserves_destination_and_cleans_staging(
    tmp_path: Path,
) -> None:
    with pytest.raises(PackageValidationError):
        create_package(
            tmp_path / "broken",
            name="broken",
            version="1.0.0",
            records=[
                Examination(
                    name="exam",
                    name_de="Untersuchung",
                    name_en="Examination",
                    findings=["missing"],
                )
            ],
        )
    assert list(tmp_path.iterdir()) == []


def test_creation_never_overwrites_existing_package(package: Path) -> None:
    before = package.read_bytes()
    with pytest.raises(FileExistsError):
        create_package(package.parent, name="terms", version="2.0.0")
    assert package.read_bytes() == before


def test_dangling_graph_fails_before_ledger_evaluation(package: Path) -> None:
    records = package.parent / "records.yml"
    records.write_text(records.read_text().replace("- lesion", "- absent"))
    result = validate_package(package, examinations=[{}])
    assert not result.ok
    assert "invalid_knowledge_base" in {issue.code for issue in result.issues}
    assert result.examinations == ()


def test_creation_does_not_mix_concepts_with_reporting(tmp_path: Path) -> None:
    with pytest.raises(PackageValidationError) as error:
        create_package(
            tmp_path / "mixed",
            name="mixed",
            version="1.0.0",
            records=[
                Finding(name="lesion", name_de="Läsion", name_en="Lesion"),
                ReportFinding(name="reference", name_de="Verweis", finding="lesion"),
            ],
        )
    assert "report_template_concept_definition" in {
        issue.code for issue in error.value.result.issues
    }
    assert not (tmp_path / "mixed").exists()


def test_created_template_uses_existing_study_engine(package: Path) -> None:
    config = create_package(
        package.parent.parent / "study",
        name="study",
        version="1.0.0",
        depends_on=["terms"],
        records=[
            ReportTemplateSection(
                name="baseline",
                name_de="Befunde",
                title_de="Befunde",
                title_en="Findings",
                findings=["lesion"],
            ),
            ReportTemplate(
                name="template",
                name_de="Vorlage",
                name_en="Template",
                examination="exam",
                report_sections=["baseline"],
            ),
        ],
    )
    kb = load_package(config)
    payload = {
        "patient": "synthetic",
        "examination": "exam",
        **kb.config.knowledge_base_identity.model_dump(),
    }
    result = validate_package(config, examinations=[payload], template_name="template")
    assert result.examinations == (
        assess_examination(kb, payload, template_name="template"),
    )
    assert result.examinations[0].study_evaluated


def test_training_package_and_optional_employees_share_runtime_registry(
    tmp_path: Path,
) -> None:
    source = (
        Path(__file__).resolve().parents[3]
        / "docs/examples/dtypes_packages/training_preset"
    )
    root = copytree(source, tmp_path / "training_preset")
    config = root / "config.yaml"
    # Employees are application data: a separate package the preset depends on.
    config.write_text(
        config.read_text().replace("# - training_staff", "- training_staff")
    )
    result = validate_package(config)
    assert result.ok, result.issues
    kb = result.knowledge_base
    assert kb is not None
    assert len(kb.study_preset) == 1
    assert len(kb.center_employee_list) == 1
    owners = kb.composed_module_names()
    assert all(
        record.kb_module_name not in owners
        for record in kb.center_employee_list.values()
    )


def test_portable_zip_roundtrip_with_external_dependency(
    package: Path, tmp_path: Path
) -> None:
    from lx_dtypes.packages import export_package, import_package

    config = create_package(
        tmp_path / "reporting",
        name="reporting",
        version="1.0.0",
        depends_on=["terms"],
        records=[ReportFinding(name="reference", name_de="Verweis", finding="lesion")],
    )
    (config.parent / "opaque.bin").write_bytes(b"\x00\xffasset")
    archive = export_package(config, tmp_path / "package.zip")
    # Source roots need not be available after transport.
    from shutil import rmtree

    rmtree(config.parent)
    rmtree(package.parent)
    imported = import_package(archive, tmp_path / "installed")
    assert load_package(imported).report_finding["reference"].finding == "lesion"
    assert (imported.parent / "opaque.bin").read_bytes() == b"\x00\xffasset"
    assert (imported.parent / "dependencies/terms/config.yaml").is_file()
    with pytest.raises(FileExistsError):
        import_package(archive, imported.parent)
    with pytest.raises(FileExistsError):
        export_package(imported, archive)


def test_build_isolated_from_ambient_dependencies(
    package: Path, tmp_path: Path
) -> None:
    from lx_dtypes.packages import build_package

    with pytest.raises(PackageValidationError):
        build_package(
            tmp_path / "invalid",
            {
                "config.yaml": "name: missing\nversion: '1.0.0'\ndepends_on: [terms]\ndata: {files: [records.yml]}\n",
                "records.yml": "[]\n",
            },
        )
    assert not (tmp_path / "invalid").exists()


@pytest.mark.parametrize(
    "name", ["../escape", "/absolute", "C:/drive", "bad\\path", "./config.yaml"]
)
def test_import_rejects_unsafe_or_duplicate_names(tmp_path: Path, name: str) -> None:
    from io import BytesIO
    from zipfile import ZipFile

    from lx_dtypes.packages import import_package

    content = BytesIO()
    with ZipFile(content, "w") as archive:
        archive.writestr(
            "config.yaml",
            "name: sample\nversion: '1.0.0'\ndata: {files: [records.yml]}\n",
        )
        archive.writestr("records.yml", "[]\n")
        archive.writestr(name, "bad")
    content.seek(0)
    with pytest.raises(ValueError):
        import_package(content, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def test_archive_limits_symlinks_and_outer_folder(tmp_path: Path) -> None:
    import stat
    from io import BytesIO
    from zipfile import ZipFile, ZipInfo

    from lx_dtypes.package_archive import read_package_zip
    from lx_dtypes.packages import import_package

    content = BytesIO()
    with ZipFile(content, "w") as archive:
        archive.writestr(
            "outer/config.yaml",
            "name: sample\nversion: '1.0.0'\ndata: {files: [records.yml]}\n",
        )
        archive.writestr("outer/records.yml", "[]\n")
    raw = content.getvalue()
    manifest = import_package(BytesIO(raw), tmp_path / "installed")
    assert load_package(manifest).config.name == "sample"
    for limits in ({"max_files": 1}, {"max_zip_bytes": 1}, {"max_unpacked_bytes": 1}):
        with pytest.raises(ValueError, match="limit|too many"):
            read_package_zip(BytesIO(raw), **limits)
    content = BytesIO()
    with ZipFile(content, "w") as archive:
        link = ZipInfo("config.yaml")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "elsewhere")
    with pytest.raises(ValueError, match="symlinks"):
        import_package(BytesIO(content.getvalue()), tmp_path / "invalid")


def test_export_preserves_nested_layout(package: Path, tmp_path: Path) -> None:
    from lx_dtypes.packages import build_package, export_package_files

    manifest = build_package(
        tmp_path / "nested",
        {
            "config.yaml": "name: bundle\nversion: '1.0.0'\nmodules: [terms]\ndata: {files: [records.yml]}\n",
            "records.yml": "[]\n",
            "terms/config.yaml": package.read_bytes(),
            "terms/records.yml": (package.parent / "records.yml").read_bytes(),
            "terms/asset.bin": b"opaque",
        },
    )
    files = export_package_files(manifest)
    assert files["terms/asset.bin"] == b"opaque"
    assert "terms/config.yaml" in files
    assert not any(name.startswith("dependencies/") for name in files)


def test_registered_package_retains_separate_explicit_dependency_roots(
    package: Path, tmp_path: Path
) -> None:
    from lx_dtypes.packages import export_package_files, load_registered_package
    from lx_dtypes.terminology.terminology_service import TerminologyService

    config = create_package(
        tmp_path / "reporting",
        name="reporting",
        version="1.0.0",
        depends_on=["terms"],
        records=[ReportFinding(name="reference", name_de="Verweis", finding="lesion")],
    )
    moved = tmp_path / "elsewhere/reporting"
    moved.parent.mkdir()
    config.parent.rename(moved)
    service = TerminologyService(tmp_path / "registry.json")
    service.register_local("reporting", "1.0.0", input_dirs=[moved, package.parent])
    kb = load_registered_package("reporting", version="1.0.0", service=service)
    assert kb.report_finding["reference"].finding == "lesion"
    files = export_package_files(
        moved / "config.yaml", input_dirs=service.source_paths("reporting", "1.0.0")
    )
    assert "dependencies/terms/config.yaml" in files
    records = moved / "records.yml"
    records.write_text(records.read_text() + "  unexpected_field: invalid\n")
    with pytest.raises(PackageValidationError):
        load_registered_package("reporting", version="1.0.0", service=service)


def test_archive_bytes_are_reproducible(package: Path) -> None:
    from io import BytesIO
    from zipfile import ZipFile

    from lx_dtypes.packages import package_archive_bytes

    first = package_archive_bytes(package)
    assert first == package_archive_bytes(package)
    with ZipFile(BytesIO(first)) as archive:
        assert all(
            info.date_time == (1980, 1, 1, 0, 0, 0) for info in archive.infolist()
        )


def test_failed_archive_publication_leaves_no_partial_file(
    package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lx_dtypes.packages import export_package

    def fail(*args: object, **kwargs: object) -> None:
        raise OSError("publication unavailable")

    monkeypatch.setattr("lx_dtypes.packages.os.link", fail)
    with pytest.raises(OSError, match="publication unavailable"):
        export_package(package, tmp_path / "output.zip")
    assert not (tmp_path / "output.zip").exists()
    assert not list(tmp_path.glob(".lx-package-*"))


def test_failed_folder_publication_cleans_reserved_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lx_dtypes.packages import build_package

    def fail(*args: object, **kwargs: object) -> None:
        raise OSError("publication unavailable")

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError, match="publication unavailable"):
        build_package(
            tmp_path / "output",
            {
                "config.yaml": "name: sample\nversion: '1.0.0'\ndata: {files: [records.yml]}\n",
                "records.yml": "[]\n",
            },
        )
    assert list(tmp_path.iterdir()) == []


def test_registered_reads_emit_historical_authoring_warnings(tmp_path: Path) -> None:
    from lx_dtypes.packages import PackageAuthoringWarning, load_registered_package
    from lx_dtypes.terminology.terminology_service import TerminologyService

    root = tmp_path / "historical"
    root.mkdir()
    (root / "config.yaml").write_text(
        "name: historical\nversion: '1.0.0'\ndata: {files: [records.yml]}\n"
    )
    (root / "records.yml").write_text("- model: examination\n  name: exam\n")
    service = TerminologyService(tmp_path / "registry.json")
    service.register_local("historical", "1.0.0", input_dirs=[root])
    with pytest.warns(PackageAuthoringWarning) as recorded:
        kb = load_registered_package("historical", version="1.0.0", service=service)
    messages = [str(warning.message) for warning in recorded]
    assert len(messages) == 2
    assert any("coverage" in message for message in messages)
    assert any("[missing_german_name]" in message for message in messages)
    assert "exam" in kb.examination
    with pytest.raises(PackageValidationError):
        load_package(root / "config.yaml")
