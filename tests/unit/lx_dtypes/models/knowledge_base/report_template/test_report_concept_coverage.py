import pytest
from pydantic import ValidationError

from lx_dtypes import ReportConceptCoverage as ExportedReportConceptCoverage
from lx_dtypes.models.knowledge_base.report_template import (
    ReportConceptApplicability,
    ReportConceptCoverage,
    ReportConceptCoverageIdentity,
    ReportConceptCoverageItem,
    ReportConceptCoverageProvenance,
)


def _identity() -> ReportConceptCoverageIdentity:
    return ReportConceptCoverageIdentity(
        module_name="coloreg",
        module_version="2026.03.27",
        module_digest="d" * 64,
        template_name="colonoscopy",
        template_version="1.2.0",
        template_digest="a" * 64,
    )


def _coverage() -> ReportConceptCoverage:
    return ReportConceptCoverage(
        identity=_identity(),
        provenance=ReportConceptCoverageProvenance(
            resolver="lx_dtypes.report_coverage",
            resolver_version="1.0.0",
            evidence_digest="b" * 64,
        ),
        concepts=(
            ReportConceptCoverageItem(
                concept_id="polyp.size_mm",
                label="Polyp size",
                applicability=ReportConceptApplicability(status="required"),
                validation_status="present",
                evidence_path=("findings", "0", "classifications", "size_mm"),
            ),
        ),
    )


def test_report_concept_coverage_is_exported_and_round_trips() -> None:
    coverage = _coverage()
    assert ExportedReportConceptCoverage is ReportConceptCoverage
    assert coverage.model_dump()["contract_version"] == "report_concept_coverage_v1"
    assert coverage.concepts[0].concept_id == "polyp.size_mm"


def test_not_applicable_requires_undetermined_status_and_reason() -> None:
    with pytest.raises(ValidationError):
        ReportConceptCoverageItem(
            concept_id="exam.incomplete",
            label="Incomplete examination",
            applicability=ReportConceptApplicability(
                status="not_applicable", reason="Not relevant"
            ),
            validation_status="present",
            evidence_path=("examination", "completion"),
        )

    with pytest.raises(ValidationError):
        ReportConceptApplicability(status="conditional")


def test_coverage_rejects_invalid_digest_and_unknown_contract_version() -> None:
    with pytest.raises(ValidationError):
        ReportConceptCoverageIdentity(
            module_name="coloreg",
            module_version="2026.03.27",
            module_digest="d" * 64,
            template_name="colonoscopy",
            template_version="1.2.0",
            template_digest="not-a-digest",
        )
    with pytest.raises(ValidationError):
        ReportConceptCoverage.model_validate(
            {**_coverage().model_dump(), "contract_version": "v2"}
        )


def test_coverage_rejects_module_version_and_digest_mismatches() -> None:
    coverage = _coverage()
    with pytest.raises(ValueError, match="identity"):
        coverage.validate_compatibility(
            _identity().model_copy(update={"module_version": "2026.04.01"})
        )
    with pytest.raises(ValueError, match="identity"):
        coverage.validate_compatibility(
            _identity().model_copy(update={"template_digest": "c" * 64})
        )


def test_review_preserves_order_and_uncertainty_without_changing_wire_format() -> None:
    base = _coverage()
    concepts = tuple(
        ReportConceptCoverageItem.model_validate(
            {
                **base.concepts[0].model_dump(),
                "concept_id": key,
                "applicability": applicability,
                "validation_status": status,
            }
        )
        for key, applicability, status in (
            ("unresolved", {"status": "required"}, "unknown"),
            (
                "conditional",
                {"status": "conditional", "rule": "study.enabled"},
                "missing",
            ),
            (
                "excluded",
                {"status": "not_applicable", "reason": "excluded"},
                "undetermined",
            ),
            ("uncertain", {"status": "unknown"}, "present"),
        )
    )
    coverage = ReportConceptCoverage(
        identity=base.identity, provenance=base.provenance, concepts=concepts
    )
    encoded = coverage.model_dump_json()
    assert "review_action" not in encoded
    items = ReportConceptCoverage.model_validate_json(encoded).review_items(
        expected_identity=base.identity,
        expected_evidence_digest=base.provenance.evidence_digest,
    )
    assert [(item.concept_id, item.review_action) for item in items] == [
        ("unresolved", "resolve_evidence"),
        ("conditional", "check_applicability"),
        ("uncertain", "check_applicability"),
    ]


def test_review_rejects_ambiguous_or_empty_coverage_and_wrong_identity() -> None:
    coverage = _coverage()
    with pytest.raises(ValidationError, match="duplicate concept_id"):
        ReportConceptCoverage(
            identity=coverage.identity,
            provenance=coverage.provenance,
            concepts=coverage.concepts * 2,
        )
    with pytest.raises(ValueError, match="requires coverage concepts"):
        ReportConceptCoverage(
            identity=coverage.identity, provenance=coverage.provenance
        ).review_items(
            expected_identity=coverage.identity,
            expected_evidence_digest=coverage.provenance.evidence_digest,
        )
    with pytest.raises(ValueError, match="identity"):
        coverage.review_items(
            expected_identity=coverage.identity.model_copy(
                update={"template_name": "other"}
            ),
            expected_evidence_digest=coverage.provenance.evidence_digest,
        )
