from __future__ import annotations

from types import SimpleNamespace
from typing import Any, NoReturn

import pytest

from lx_dtypes.django.api import findings_routes, indications_routes


class _ApiError(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        self.status = status
        self.code = code
        super().__init__(message)


class _Relation(list[Any]):
    def all(self) -> _Relation:
        return self

    def prefetch_related(self, *args: str) -> _Relation:
        del args
        return self


def _api_error(status: int, code: str, message: str) -> NoReturn:
    raise _ApiError(status, code, message)


def _orm_models_for_patient_examination(patient_examination: object) -> Any:
    class _Query:
        def filter(self, **kwargs: object) -> _Query:
            del kwargs
            return self

        def first(self) -> object:
            return patient_examination

    return lambda: {"PatientExamination": SimpleNamespace(objects=_Query())}


def _lookup(
    *,
    examinations: dict[str, dict[str, Any]] | None = None,
    findings: dict[str, dict[str, Any]] | None = None,
    classifications: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    return {
        "examination": examinations or {},
        "finding": findings or {},
        "classification": classifications or {},
        "classification_choice": {},
        "indication": {},
    }


def _patch_lookups(
    monkeypatch: pytest.MonkeyPatch,
    lookup: dict[str, dict[str, dict[str, Any]]],
) -> None:
    monkeypatch.setattr(findings_routes, "_kb_lookup", lambda *args, **kwargs: lookup)
    # Indications load through the central loader rather than findings' cache.
    core = {
        "examination": [
            {"name": name, **record} for name, record in lookup["examination"].items()
        ],
    }
    monkeypatch.setattr(
        indications_routes,
        "load_module_kb",
        lambda *args, **kwargs: SimpleNamespace(export_core_concepts=lambda: core),
    )


@pytest.mark.parametrize(
    "resolver, record",
    [
        (
            findings_routes._resolve_exam_kb_finding_names,
            SimpleNamespace(name="colonoscopy"),
        ),
        (
            findings_routes._resolve_kb_finding_classification_names,
            SimpleNamespace(name="colon_polyp"),
        ),
        (
            findings_routes._resolve_kb_classification_choice_names,
            SimpleNamespace(name="polyp_size"),
        ),
        (
            indications_routes._resolve_kb_finding_names,
            SimpleNamespace(name="colonoscopy"),
        ),
        (
            indications_routes._resolve_exam_kb_indication_names,
            SimpleNamespace(name="colonoscopy"),
        ),
    ],
)
def test_resolution_helpers_fail_closed_when_concept_is_missing(
    monkeypatch: pytest.MonkeyPatch,
    resolver: Any,
    record: SimpleNamespace,
) -> None:
    _patch_lookups(monkeypatch, _lookup())

    assert resolver(record, module_name="incompatible_module", version="1.0.0") == set()


@pytest.mark.parametrize(
    "resolver, record_name, lookup",
    [
        (
            findings_routes._resolve_exam_kb_finding_names,
            "colonoscopy",
            _lookup(examinations={"colonoscopy": {"findings": "colon_polyp"}}),
        ),
        (
            findings_routes._resolve_kb_finding_classification_names,
            "colon_polyp",
            _lookup(findings={"colon_polyp": {"classifications": "polyp_size"}}),
        ),
        (
            findings_routes._resolve_kb_classification_choice_names,
            "polyp_size",
            _lookup(
                classifications={"polyp_size": {"classification_choices": "small"}}
            ),
        ),
        (
            indications_routes._resolve_kb_finding_names,
            "colonoscopy",
            _lookup(examinations={"colonoscopy": {"findings": "colon_polyp"}}),
        ),
        (
            indications_routes._resolve_exam_kb_indication_names,
            "colonoscopy",
            _lookup(examinations={"colonoscopy": {"indications": "screening"}}),
        ),
    ],
)
def test_resolution_helpers_fail_closed_for_malformed_relation_collections(
    monkeypatch: pytest.MonkeyPatch,
    resolver: Any,
    record_name: str,
    lookup: dict[str, dict[str, dict[str, Any]]],
) -> None:
    _patch_lookups(monkeypatch, lookup)

    assert (
        resolver(
            SimpleNamespace(name=record_name),
            module_name="malformed_module",
            version="1.0.0",
        )
        == set()
    )


def test_resolution_helpers_preserve_explicit_empty_and_populated_allowlists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_lookups(
        monkeypatch,
        _lookup(
            examinations={
                "colonoscopy": {
                    "findings": ["colon-polyp"],
                    "indications": [],
                }
            },
            findings={"colon_polyp": {"classifications": ["polyp size"]}},
            classifications={"polyp_size": {"classification_choices": ["small-polyp"]}},
        ),
    )

    examination = SimpleNamespace(name="colonoscopy")
    assert findings_routes._resolve_exam_kb_finding_names(
        examination, module_name="catalog", version="1.0.0"
    ) == {"colon_polyp"}
    assert findings_routes._resolve_kb_finding_classification_names(
        SimpleNamespace(name="colon_polyp"),
        module_name="catalog",
        version="1.0.0",
    ) == {"polyp_size"}
    assert findings_routes._resolve_kb_classification_choice_names(
        SimpleNamespace(name="polyp_size"),
        module_name="catalog",
        version="1.0.0",
    ) == {"small_polyp"}
    assert (
        indications_routes._resolve_exam_kb_indication_names(
            examination, module_name="catalog", version="1.0.0"
        )
        == set()
    )


def test_empty_classification_allowlist_does_not_expose_orm_classifications() -> None:
    classification = SimpleNamespace(
        id=1,
        name="host_only_classification",
        description="Not present in the selected KB",
        choices=_Relation(),
        classification_types=_Relation(),
    )
    finding = SimpleNamespace(
        id=2,
        name="colon_polyp",
        description="Polyp",
        finding_classifications=_Relation([classification]),
    )

    serialized = findings_routes._serialize_finding(
        finding,
        allowed_classification_names=set(),
        required_classification_names=set(),
    )

    assert serialized["classifications"] == []
    assert serialized["FindingClassifications"] == []


def test_explicit_catalog_module_requires_explicit_version() -> None:
    with pytest.raises(_ApiError) as exc_info:
        findings_routes._resolve_catalog_kb_identity(
            module_name="dgvs_reporting",
            module_version=None,
            orm_models=dict,
            patient_examination_id=None,
            api_error=_api_error,
        )

    assert exc_info.value.status == 409
    assert exc_info.value.code == "knowledge-base-identity-required"


def test_explicit_catalog_identity_must_match_pinned_patient_examination() -> None:
    patient_examination = SimpleNamespace(
        knowledge_base_module="dgvs_reporting",
        knowledge_base_version="0.1.0",
    )

    with pytest.raises(_ApiError) as exc_info:
        findings_routes._resolve_catalog_kb_identity(
            module_name="star_upper_gi",
            module_version="0.1.2",
            orm_models=_orm_models_for_patient_examination(patient_examination),
            patient_examination_id=17,
            api_error=_api_error,
        )

    assert exc_info.value.status == 409
    assert exc_info.value.code == "knowledge-base-identity-conflict"


def test_explicit_catalog_identity_rejects_unpinned_patient_examination() -> None:
    patient_examination = SimpleNamespace(
        knowledge_base_module=None,
        knowledge_base_version=None,
    )

    with pytest.raises(
        findings_routes.PatientExaminationKnowledgeBaseIdentityError,
        match="requires an explicit knowledge-base identity",
    ):
        findings_routes._resolve_catalog_kb_identity(
            module_name="dgvs_reporting",
            module_version="1.0.0",
            patient_examination_id=42,
            orm_models=_orm_models_for_patient_examination(patient_examination),
            api_error=_api_error,
        )


def test_explicit_catalog_identity_accepts_matching_patient_examination() -> None:
    patient_examination = SimpleNamespace(
        knowledge_base_module="dgvs_reporting",
        knowledge_base_version="0.1.0",
    )

    assert findings_routes._resolve_catalog_kb_identity(
        module_name="dgvs_reporting",
        module_version="0.1.0",
        orm_models=_orm_models_for_patient_examination(patient_examination),
        patient_examination_id=17,
        api_error=_api_error,
    ) == ("dgvs_reporting", "0.1.0")


def test_indication_lookup_passes_exact_identity_to_central_loader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[tuple[str, str | None]] = []

    def load(module_name: str, *, version: str | None = None) -> Any:
        captured.append((module_name, version))
        return SimpleNamespace(
            export_core_concepts=lambda: {
                "examination": [{"name": "colonoscopy", "indications": ["screening"]}],
            }
        )

    monkeypatch.setattr(indications_routes, "load_module_kb", load)
    assert indications_routes._resolve_exam_kb_indication_names(
        SimpleNamespace(name="colonoscopy"),
        module_name="historical",
        version="1.0.0",
    ) == {"screening"}
    assert captured == [("historical", "1.0.0")]


def test_indication_helpers_reuse_supplied_empty_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_load(*args: object, **kwargs: object) -> NoReturn:
        pytest.fail("A supplied lookup must not trigger another KB load")

    monkeypatch.setattr(indications_routes, "load_module_kb", unexpected_load)
    for resolver in (
        indications_routes._resolve_kb_finding_names,
        indications_routes._resolve_exam_kb_indication_names,
    ):
        assert (
            resolver(
                SimpleNamespace(name="colonoscopy"),
                module_name="historical",
                version="1.0.0",
                lookup={},
            )
            == set()
        )


def test_examination_graph_pages_and_pinned_edges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from django.test import Client

    from lx_dtypes.django.api import main

    def item(pk: int, name: str, **relations: Any) -> Any:
        return SimpleNamespace(id=pk, name=name, description=None, **relations)

    choices = _Relation([item(20, "routine"), item(21, "excluded")])
    screening = item(
        3,
        "screening",
        classifications=_Relation([item(4, "reason", choices=choices)]),
        expected_interventions=_Relation([item(5, "clip"), item(6, "excluded")]),
    )
    exam = item(1, "scope", indications=_Relation([item(1, "excluded"), screening]))
    patient = SimpleNamespace(
        examination_id=1, knowledge_base_module="demo", knowledge_base_version="1"
    )
    models = {
        kind: _orm_models_for_patient_examination(obj)()["PatientExamination"]
        for kind, obj in (("Examination", exam), ("PatientExamination", patient))
    }
    monkeypatch.setattr(main, "_orm_models", lambda: models)
    core = {
        "examination": [
            {"name": "scope", "findings": ["polyp"], "indications": ["screening"]}
        ],
        "finding": [
            {
                "name": "polyp",
                "interventions": ["clip"],
                "caused_by_interventions": ["biopsy"],
            }
        ],
        "indication": [
            {
                "name": "screening",
                "interventions": ["clip"],
                "classifications": ["reason"],
            }
        ],
        "classification": [{"name": "reason", "classification_choices": ["routine"]}],
        "intervention": [{"name": name} for name in ("clip", "biopsy", "excluded")],
    }
    monkeypatch.setattr(
        findings_routes,
        "_kb_lookup",
        lambda *args, **kwargs: findings_routes._build_kb_lookup(core),
    )
    client = Client()

    def fetch(kind: str, **params: str | int) -> Any:
        return client.get(
            f"/base_api/examinations/1/{kind}/",
            {"patient_examination_id": 9, **params},
            secure=True,
        )

    findings_routes.clear_findings_route_caches()
    try:
        page = fetch("indications", limit=1).json()
        assert page["count"] == 1
        row = page["results"][0]
        assert [x["id"] for x in row["interventions"]] == [5]
        assert row["intervention_names"] == ["clip"]
        assert [x["id"] for x in row["classifications"][0]["choices"]] == [20]
        page = fetch("interventions", limit=1, offset=1).json()
        assert page == {
            "count": 2,
            "offset": 1,
            "results": [
                {
                    "name": "clip",
                    "findings": ["polyp"],
                    "caused_findings": [],
                    "indications": ["screening"],
                }
            ],
        }
        assert fetch("interventions").json()[0]["caused_findings"] == ["polyp"]
        for kind in ("indications", "interventions"):
            assert fetch(kind, limit=201).status_code == 422
            assert (
                fetch(kind, module_name="demo", module_version="2").status_code == 409
            )
            patient.examination_id = 2
            assert fetch(kind).status_code == 404
            patient.examination_id = 1
    finally:
        findings_routes.clear_findings_route_caches()
