from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from django.test import Client
from pydantic import ValidationError

from lx_dtypes.django.api import main as api_main
from lx_dtypes.knowledge_bases import (
    BUILTIN_KNOWLEDGE_BASE_PROVIDER,
    PackagedKnowledgeBase,
    get_packaged_knowledge_base,
    list_packaged_knowledge_bases,
)
from lx_dtypes.models.contracts.core_concepts import CoreConceptCollection
from lx_dtypes.models.contracts.json_types import JsonObject
from lx_dtypes.models.contracts.knowledge_base import KnowledgeBaseIdentity
from lx_dtypes.models.contracts.knowledge_base_graph import (
    ExaminationReportingContext,
    KnowledgeBaseGraphResolver,
    KnowledgeBaseGraphSnapshot,
    build_examination_reporting_context,
    build_knowledge_base_graph_snapshot,
)
from lx_dtypes.models.contracts.package_kind import PackageKind
from lx_dtypes.models.interface.DataLoader import DataLoader


def _core_concepts() -> dict[str, Any]:
    return CoreConceptCollection.model_validate(
        {
            "module_name": "demo_graph",
            "knowledge_base_module": "demo_graph",
            "knowledge_base_version": "1.2.3",
            "classification": [
                {
                    "name": "lesion_size",
                    "classification_types": ["measurement"],
                    "classification_choices": ["size_value"],
                    "kb_module_name": "demo_findings",
                }
            ],
            "classification_type": [{"name": "measurement"}],
            "classification_choice": [
                {
                    "name": "size_value",
                    "classification_choice_descriptors": ["size_mm"],
                }
            ],
            "classification_choice_descriptor": [
                {
                    "name": "size_mm",
                    "classification_choice_descriptor_type": "numeric",
                    "unit": "millimeter",
                }
            ],
            "examination": [
                {
                    "name": "gastroscopy",
                    "examination_types": ["endoscopy"],
                    "findings": ["polyp"],
                    "indications": ["screening"],
                }
            ],
            "examination_type": [{"name": "endoscopy"}],
            "finding": [
                {
                    "name": "polyp",
                    "finding_types": ["lesion"],
                    "classifications": ["lesion_size"],
                    "interventions": ["biopsy"],
                },
                {
                    "name": "unrelated_finding",
                    "finding_types": ["lesion"],
                },
            ],
            "finding_type": [{"name": "lesion"}],
            "indication": [
                {
                    "name": "screening",
                    "indication_types": ["preventive"],
                }
            ],
            "indication_type": [{"name": "preventive"}],
            "intervention": [{"name": "biopsy", "intervention_types": ["sampling"]}],
            "intervention_type": [{"name": "sampling"}],
            "unit": [{"name": "millimeter", "unit_types": ["length"]}],
            "unit_type": [{"name": "length"}],
            "information_source": [
                {
                    "name": "demo_guideline",
                    "information_source_types": ["guideline"],
                }
            ],
            "information_source_type": [{"name": "guideline"}],
            "citation": [
                {
                    "name": "demo_citation",
                    "citation_key": "demo-2026",
                    "title": "Demo guideline",
                }
            ],
        }
    ).model_dump(mode="json")


def _template_payload(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "name_de": "Gastroskopiebericht",
        "name_en": "Gastroscopy report",
        "description": "Structured report.",
        "version": "1.0.0",
        "examination": "gastroscopy",
        "guideline_references": [],
        "coverage_version": "report_concept_coverage_v1",
        "coverage_concepts": [],
        "report_sections": [],
        "validators": {
            "findings_validators": [
                {
                    "name": "finding_exists",
                    "created_at": datetime.now(UTC),
                    "uuid": str(uuid4()),
                }
            ]
        },
        "lifecycle_status": "published",
        "readiness": {"can_publish": True},
        "issues": [],
    }


class _GraphKb:
    report_template = {  # noqa: RUF012 - immutable test fixture catalog
        "gastroscopy_report": object(),
        "draft_report": object(),
    }

    def export_core_concepts(self) -> dict[str, Any]:
        return _core_concepts()

    def get_report_template_lifecycle_status(self, name: str) -> str:
        return "draft" if name == "draft_report" else "published"

    def export_report_template(self, name: str) -> dict[str, Any]:
        return _template_payload(name)


def test_graph_snapshot_is_deterministic_and_typed() -> None:
    identity = KnowledgeBaseIdentity(
        knowledge_base_module="demo_graph",
        knowledge_base_version="1.2.3",
    )

    first = build_knowledge_base_graph_snapshot(_GraphKb(), identity=identity)
    second = build_knowledge_base_graph_snapshot(_GraphKb(), identity=identity)

    assert first.snapshot_id == second.snapshot_id
    assert first.snapshot_id.startswith("sha256:")
    assert first.declaring_modules == ["demo_findings", "demo_graph"]
    assert [template.name for template in first.report_templates] == [
        "gastroscopy_report"
    ]
    assert any(
        edge.source.name == "gastroscopy"
        and edge.relationship == "has_finding"
        and edge.target.name == "polyp"
        for edge in first.edges
    )
    assert any(
        edge.source.name == "gastroscopy_report"
        and edge.relationship == "for_examination"
        and edge.target.name == "gastroscopy"
        for edge in first.edges
    )


def test_snapshot_does_not_mutate_exporter_and_canonicalizes_record_order() -> None:
    payload = _core_concepts()
    payload["finding"][0]["id"] = 42
    original = deepcopy(payload)

    class SharedPayloadKb(_GraphKb):
        def export_core_concepts(self) -> dict[str, Any]:
            return payload

    identity = KnowledgeBaseIdentity(
        knowledge_base_module="demo_graph", knowledge_base_version="1.2.3"
    )
    first = build_knowledge_base_graph_snapshot(SharedPayloadKb(), identity=identity)
    assert payload == original
    payload["finding"].reverse()
    second = build_knowledge_base_graph_snapshot(SharedPayloadKb(), identity=identity)
    assert first.snapshot_id == second.snapshot_id


@pytest.mark.parametrize(
    "corruption",
    [
        "missing_edge",
        "wrong_target",
        "changed_content",
        "draft_template",
        "unknown_exam",
    ],
)
def test_snapshot_rejects_corrupted_projection(corruption: str) -> None:
    snapshot = build_knowledge_base_graph_snapshot(
        _GraphKb(),
        identity=KnowledgeBaseIdentity(
            knowledge_base_module="demo_graph", knowledge_base_version="1.2.3"
        ),
    )
    payload = snapshot.model_dump(mode="json")
    if corruption == "missing_edge":
        payload["edges"].pop()
    elif corruption == "wrong_target":
        payload["edges"][0]["target"]["name"] = "unknown"
    elif corruption == "changed_content":
        payload["concepts"]["finding"][0]["description"] = "changed"
    elif corruption == "draft_template":
        payload["report_templates"][0]["lifecycle_status"] = "draft"
    else:
        payload["report_templates"][0]["examination"] = "unknown"
    with pytest.raises(ValidationError):
        KnowledgeBaseGraphSnapshot.model_validate(payload)


def test_template_digest_changes_with_compiled_content_at_the_same_version() -> None:
    class RevisedTemplateKb(_GraphKb):
        def export_report_template(self, name: str) -> JsonObject:
            payload = super().export_report_template(name)
            payload["description"] = "Revised template content"
            return payload

    identity = KnowledgeBaseIdentity(
        knowledge_base_module="demo_graph", knowledge_base_version="1.2.3"
    )
    original = build_knowledge_base_graph_snapshot(_GraphKb(), identity=identity)
    repeated = build_knowledge_base_graph_snapshot(_GraphKb(), identity=identity)
    revised = build_knowledge_base_graph_snapshot(
        RevisedTemplateKb(), identity=identity
    )

    first = original.report_templates[0]
    assert first.template_hash
    assert repeated.report_templates[0].template_hash == first.template_hash
    assert revised.report_templates[0].version == first.version
    assert revised.report_templates[0].template_hash != first.template_hash


def test_context_checks_identity_and_detects_nested_snapshot_mutation() -> None:
    snapshot = build_knowledge_base_graph_snapshot(
        _GraphKb(),
        identity=KnowledgeBaseIdentity(
            knowledge_base_module="demo_graph", knowledge_base_version="1.2.3"
        ),
    )
    context = build_examination_reporting_context(
        snapshot, examination_name="gastroscopy"
    )
    payload = context.model_dump(mode="json")
    payload["identity"]["knowledge_base_version"] = "9.9.9"
    with pytest.raises(ValidationError, match="identity"):
        ExaminationReportingContext.model_validate(payload)
    snapshot.edges.clear()
    with pytest.raises(ValidationError, match="relationships"):
        build_examination_reporting_context(snapshot, examination_name="gastroscopy")


def test_indexed_resolver_isolated_from_input_and_returned_context_mutation() -> None:
    snapshot = build_knowledge_base_graph_snapshot(
        _GraphKb(),
        identity=KnowledgeBaseIdentity(
            knowledge_base_module="demo_graph", knowledge_base_version="1.2.3"
        ),
    )
    expected = build_examination_reporting_context(
        snapshot, examination_name="gastroscopy"
    )
    resolver = KnowledgeBaseGraphResolver(snapshot)
    snapshot.concepts.finding.clear()
    snapshot.report_templates[0].name = "changed"
    first = resolver.reporting_context("gastroscopy")
    assert first == expected
    first.concepts.finding.clear()
    first.report_templates[0].name = "changed-again"
    assert resolver.reporting_context("gastroscopy") == expected
    with pytest.raises(KeyError):
        resolver.reporting_context("unknown")


def test_graph_projection_strips_template_source_file_paths() -> None:
    class SourcePathKb(_GraphKb):
        def export_report_template(self, name: str) -> dict[str, Any]:
            payload = _template_payload(name)
            payload["issues"] = [
                {
                    "code": "x001",
                    "source": {
                        "file": "/opt/local/lib/python3.12/site-packages/lx_dtypes/data/foo.yaml",
                        "line": 42,
                    },
                },
                {
                    "code": "x002",
                    "source": [
                        {
                            "file": "/opt/local/lib/python3.12/site-packages/lx_dtypes/data/bar.yaml",
                            "line": 99,
                        },
                    ],
                },
            ]
            return payload

    identity = KnowledgeBaseIdentity(
        knowledge_base_module="demo_graph",
        knowledge_base_version="1.2.3",
    )

    snapshot = build_knowledge_base_graph_snapshot(
        SourcePathKb(),
        identity=identity,
    )
    templates = snapshot.report_templates
    assert [template.name for template in templates] == ["gastroscopy_report"]

    issues = templates[0].issues
    assert issues == [
        {"code": "x001", "source": {"line": 42}},
        {"code": "x002", "source": [{"line": 99}]},
    ]


@pytest.mark.parametrize(
    ("module_name", "module_version", "expected_templates"),
    [
        (
            "dgvs_reporting",
            "0.1.0",
            {
                "colonoscopy_training_basic": "DGVS-AWMF-021-022-v2.1-2025-07",
            },
        ),
        ("coloreg", "0.1.0", {"coloreg_colonoscopy": "1.0.0"}),
        ("coloreg", "0.2.0", {"coloreg_colonoscopy": "1.0.0"}),
        ("coloreg", "0.3.0", {"coloreg_colonoscopy": "2.0.0"}),
        (
            "mst_3_0",
            "3.0.0",
            {
                "mst_colonoscopy_report": "3.0",
                "mst_egd_report": "3.0",
                "mst_enteroscopy_report": "3.0",
                "mst_ercp_report": "3.0",
                "mst_eus_report": "3.0",
                "mst_gastroscopy_report": "3.0",
                "mst_vce_report": "3.0",
            },
        ),
        (
            "star_upper_gi",
            "0.1.2",
            {
                "star_upper_gi_mini_report_template": "0.1.1",
                "star_upper_gi_standard_report_template": "2025.1",
            },
        ),
    ],
)
def test_packaged_reporting_bundle_builds_versioned_graph_snapshot(
    module_name: str,
    module_version: str,
    expected_templates: dict[str, str],
) -> None:
    descriptor = get_packaged_knowledge_base(module_name, module_version)
    kb = DataLoader(input_dirs=[descriptor.installed_data_root()]).load_knowledge_base(
        module_name
    )

    snapshot = build_knowledge_base_graph_snapshot(
        kb,
        identity=KnowledgeBaseIdentity(
            knowledge_base_module=module_name,
            knowledge_base_version=module_version,
        ),
    )

    assert {
        template.name: template.version for template in snapshot.report_templates
    } == expected_templates


def test_coloreg_template_findings_include_localized_capture_concepts() -> None:
    kb = DataLoader().load_knowledge_base("coloreg")
    snapshot = build_knowledge_base_graph_snapshot(
        kb, identity=kb.config.knowledge_base_identity
    )
    context = build_examination_reporting_context(
        snapshot, examination_name="colonoscopy"
    )
    concepts = context.concepts
    findings = {record.name: record for record in concepts.finding}
    assert findings["coloreg_polyp_resection"].name_de == "Polypenresektion"
    assert findings["coloreg_polyp_follow_up"].name_de == "Resektionsnachsorge"
    for finding_name in ("coloreg_polyp_resection", "coloreg_polyp_follow_up"):
        finding = findings[finding_name]
        for names, records in (
            (finding.classifications, concepts.classification),
            (finding.interventions, concepts.intervention),
        ):
            assert set(names) <= {record.name for record in records if record.name_de}
    assert any(
        item.name == "lesion_size_mm_value"
        and item.name_de == "Läsionsgröße in Millimetern"
        for item in concepts.classification_choice_descriptor
    )


def test_packaged_provider_registry_serves_full_dgvs_reporting_context(
    terminology_root: Path,
) -> None:
    descriptor = get_packaged_knowledge_base("dgvs_reporting", "0.1.0")
    registry_path = terminology_root / "registry.json"
    registry_path.write_text(
        json.dumps(
            {
                "modules": {
                    descriptor.module_name: {
                        descriptor.version: {
                            "sources": [
                                {
                                    "kind": "provider",
                                    "provider": BUILTIN_KNOWLEDGE_BASE_PROVIDER,
                                    "content_sha256": descriptor.content_sha256,
                                }
                            ]
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    response = Client().get(
        "/base_api/knowledge-bases/dgvs_reporting/0.1.0/examinations/"
        "colonoscopy/reporting-context",
        secure=True,
    )

    assert response.status_code == 200, response.content.decode()
    payload = response.json()
    assert payload["identity"] == {
        "knowledge_base_module": "dgvs_reporting",
        "knowledge_base_version": "0.1.0",
    }
    assert payload["examination_name"] == "colonoscopy"
    assert payload["concepts"]["finding"]
    assert payload["concepts"]["classification"]
    assert [template["name"] for template in payload["report_templates"]] == [
        "colonoscopy_training_basic",
    ]
    assert payload["report_templates"][0]["template_hash"].startswith("sha256:")


def test_reporting_context_is_a_closed_examination_projection() -> None:
    snapshot = build_knowledge_base_graph_snapshot(
        _GraphKb(),
        identity=KnowledgeBaseIdentity(
            knowledge_base_module="demo_graph",
            knowledge_base_version="1.2.3",
        ),
    )

    context = build_examination_reporting_context(
        snapshot,
        examination_name="gastroscopy",
    )

    assert context.graph_snapshot_id == snapshot.snapshot_id
    assert context.context_id.startswith("sha256:")
    assert [item.name for item in context.concepts.examination] == ["gastroscopy"]
    assert [item.name for item in context.concepts.finding] == ["polyp"]
    assert [item.name for item in context.concepts.classification] == ["lesion_size"]
    assert [item.name for item in context.concepts.classification_choice] == [
        "size_value"
    ]
    assert [
        item.name for item in context.concepts.classification_choice_descriptor
    ] == ["size_mm"]
    assert [item.name for item in context.concepts.unit] == ["millimeter"]
    assert [item.name for item in context.report_templates] == ["gastroscopy_report"]


def test_graph_and_reporting_context_endpoints_use_exact_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[tuple[str, str | None]] = []

    def load(module_name: str, *, version: str | None = None) -> _GraphKb:
        captured.append((module_name, version))
        return _GraphKb()

    monkeypatch.setattr(api_main, "resolve_module_kb", load)
    client = Client()

    graph_response = client.get(
        "/base_api/knowledge-bases/demo_graph/1.2.3/graph",
        secure=True,
    )
    context_response = client.get(
        "/base_api/knowledge-bases/demo_graph/1.2.3/examinations/"
        "gastroscopy/reporting-context",
        secure=True,
    )

    assert graph_response.status_code == 200
    assert context_response.status_code == 200
    assert captured == [("demo_graph", "1.2.3"), ("demo_graph", "1.2.3")]
    assert graph_response.json()["identity"] == {
        "knowledge_base_module": "demo_graph",
        "knowledge_base_version": "1.2.3",
    }
    assert context_response.json()["examination_name"] == "gastroscopy"
    assert (
        context_response.json()["graph_snapshot_id"]
        == graph_response.json()["snapshot_id"]
    )


@pytest.mark.parametrize("suffix", ["reporting-context", "indications"])
def test_reporting_context_endpoint_rejects_unknown_examination(
    monkeypatch: pytest.MonkeyPatch,
    suffix: str,
) -> None:
    monkeypatch.setattr(
        api_main,
        "resolve_module_kb",
        lambda *args, **kwargs: _GraphKb(),
    )

    response = Client().get(
        f"/base_api/knowledge-bases/demo_graph/1.2.3/examinations/unknown/{suffix}",
        secure=True,
    )

    assert response.status_code == 404
    assert "unknown" in response.json()["detail"]


@pytest.mark.parametrize("suffix", ["graph", "examinations/gastroscopy/indications"])
def test_graph_api_does_not_echo_invalid_concept_content(
    monkeypatch: pytest.MonkeyPatch,
    suffix: str,
) -> None:
    class InvalidGraphKb(_GraphKb):
        def export_core_concepts(self) -> dict[str, Any]:
            payload = _core_concepts()
            payload["examination"][0]["findings"] = ["untrusted-content-marker"]
            return payload

    monkeypatch.setattr(
        api_main, "resolve_module_kb", lambda *args, **kwargs: InvalidGraphKb()
    )
    response = Client().get(
        f"/base_api/knowledge-bases/demo_graph/1.2.3/{suffix}", secure=True
    )
    assert response.status_code == 409
    assert b"untrusted-content-marker" not in response.content


@pytest.mark.parametrize("has_indications", [True, False])
def test_direct_indications_are_versioned_and_examination_scoped(
    monkeypatch: pytest.MonkeyPatch, has_indications: bool
) -> None:
    class IndicationsKb(_GraphKb):
        def export_core_concepts(self) -> dict[str, Any]:
            payload = _core_concepts()
            payload["indication"].append({"name": "unrelated"})
            payload["indication"][0].update(
                name_de="Vorsorge", classifications=["lesion_size"]
            )
            if not has_indications:
                payload["examination"][0]["indications"] = []
            return payload

    captured: list[tuple[str, str | None]] = []

    def load(module_name: str, *, version: str | None = None) -> IndicationsKb:
        captured.append((module_name, version))
        return IndicationsKb()

    monkeypatch.setattr(api_main, "resolve_module_kb", load)
    response = Client().get(
        "/base_api/knowledge-bases/demo_graph/1.2.3/examinations/gastroscopy/indications",
        secure=True,
    )
    assert response.status_code == 200
    assert captured == [("demo_graph", "1.2.3")]
    assert [item["name"] for item in response.json()] == (
        ["screening"] if has_indications else []
    )
    if has_indications:
        assert response.json()[0]["name_de"] == "Vorsorge"
        assert response.json()[0]["classifications"] == ["lesion_size"]
        assert response.json()[0]["id"] is None


def test_direct_indication_results_do_not_mutate_resolver() -> None:
    resolver = KnowledgeBaseGraphResolver(
        build_knowledge_base_graph_snapshot(
            _GraphKb(),
            identity=KnowledgeBaseIdentity(
                knowledge_base_module="demo_graph", knowledge_base_version="1.2.3"
            ),
        )
    )
    indications = resolver.indications_for_examination("gastroscopy")
    indications[0].indication_types.clear()
    assert resolver.indications_for_examination("gastroscopy")[0].indication_types == [
        "preventive"
    ]
    with pytest.raises(KeyError):
        resolver.indications_for_examination("unknown")


def test_reporting_context_accepts_findings_without_classification_requirements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class LegacyTemplateKb(_GraphKb):
        def export_report_template(self, name: str) -> dict[str, Any]:
            return {
                **_template_payload(name),
                "version": None,
                "report_sections": [
                    {"name": "findings", "findings": [{"finding": "unrelated_finding"}]}
                ],
            }

    monkeypatch.setattr(
        api_main, "resolve_module_kb", lambda *_args, **_kwargs: LegacyTemplateKb()
    )
    response = Client().get(
        "/base_api/knowledge-bases/demo_graph/1.2.3/examinations/"
        "gastroscopy/reporting-context",
        secure=True,
    )

    assert response.status_code == 200, response.content.decode()
    context = response.json()
    assert {item["name"] for item in context["concepts"]["finding"]} == {
        "polyp",
        "unrelated_finding",
    }
    # An unversioned archived template follows its package version.
    assert context["report_templates"][0]["version"] == "1.2.3"


@pytest.mark.parametrize(
    "descriptor",
    [
        item
        for item in list_packaged_knowledge_bases()
        if item.package_kind == PackageKind.report_templates
    ],
    ids=lambda item: f"{item.module_name}@{item.version}",
)
def test_every_shipped_reporting_package_resolves_each_examination(
    descriptor: PackagedKnowledgeBase,
) -> None:
    kb = DataLoader(input_dirs=[descriptor.installed_data_root()]).load_knowledge_base(
        descriptor.module_name
    )
    snapshot = build_knowledge_base_graph_snapshot(
        kb, identity=kb.config.knowledge_base_identity
    )
    resolver = KnowledgeBaseGraphResolver(snapshot)

    for examination in snapshot.concepts.examination:
        context = resolver.reporting_context(examination.name)
        assert context.examination_name == examination.name
