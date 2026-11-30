"""HTTP response contract of the report-template runtime validation routes."""

from __future__ import annotations

from lx_dtypes.models.knowledge_base.validators.ValidatorRuntimeDataDict import (
    ReportTemplateRuntimeValidationResultDataDict,
)

from .ReportConceptCoverage import ReportConceptCoverage


class ReportTemplateRuntimeValidationResponseDataDict(
    ReportTemplateRuntimeValidationResultDataDict
):
    """Validator results with the resolved knowledge base and concept coverage.

    Returned by the ``validate`` and ``validate-from-ledger`` report-template
    routes. ``knowledge_base_module`` and ``knowledge_base_version`` identify
    the knowledge base that evaluated the examination. ``concept_coverage``
    is serialized in JSON mode.
    """

    knowledge_base_module: str
    knowledge_base_version: str
    concept_coverage: ReportConceptCoverage


__all__ = ["ReportTemplateRuntimeValidationResponseDataDict"]
