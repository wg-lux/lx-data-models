"""Portable spaCy matcher rules and source-bound finding-presence evidence."""

from collections.abc import Mapping, Sequence
from typing import Literal, Protocol

from pydantic import Field, model_validator

from lx_dtypes.models.model import FrozenContractModel

from .json_types import JsonValue
from .knowledge_base import KnowledgeBaseIdentity

type FindingPresence = Literal["present", "absent", "uncertain"]


class FindingMention(FrozenContractModel):
    finding: str = Field(min_length=1)
    presence: FindingPresence
    start: int = Field(ge=0)
    end: int = Field(gt=0)

    @model_validator(mode="after")
    def ordered_span(self) -> "FindingMention":
        if self.end <= self.start:
            raise ValueError("Finding mention must have a nonempty character span")
        return self


class ClassificationTextRule(FrozenContractModel):
    """Match a classification choice; hosts attach it only to a present finding."""

    classification: str = Field(min_length=1, max_length=255)
    choice: str = Field(min_length=1, max_length=255)
    pattern: list[dict[str, JsonValue]] = Field(min_length=1, max_length=100)


class FindingTextRule(FrozenContractModel):
    presence: FindingPresence
    pattern: list[dict[str, JsonValue]] = Field(min_length=1, max_length=100)
    classifications: list[ClassificationTextRule] = Field(
        default_factory=list, exclude_if=lambda rules: not rules
    )


class ClassificationMention(FrozenContractModel):
    finding: str = Field(min_length=1)
    classification: str = Field(min_length=1)
    choice: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)

    @model_validator(mode="after")
    def ordered_span(self) -> "ClassificationMention":
        if self.end <= self.start:
            raise ValueError(
                "Classification mention must have a nonempty character span"
            )
        return self


class FindingExtractionEvidence(KnowledgeBaseIdentity):
    source: Literal["anonymized_text"] = "anonymized_text"
    mentions: list[FindingMention]


class FindingTextExtractor(Protocol):
    def __call__(
        self, text: str, findings: Mapping[str, Sequence[FindingTextRule]]
    ) -> Sequence[FindingMention]: ...


class SourceOffsets(FrozenContractModel):
    """Half-open Unicode character offsets shared by recommendation contracts."""

    start: int = Field(ge=0)
    end: int = Field(gt=0)


class RecommendationSpan(SourceOffsets):
    """Half-open Unicode character offsets in the unchanged source."""

    evidence: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_length(self) -> "RecommendationSpan":
        if self.end - self.start != len(self.evidence):
            raise ValueError("Evidence and source offsets disagree")
        return self


class ClassificationRecommendation(RecommendationSpan):
    classification: str = Field(min_length=1, max_length=255)
    choice: str = Field(min_length=1, max_length=255)


class FindingRecommendationIdentity(SourceOffsets):
    finding: str = Field(min_length=1, max_length=255)
    source: Literal["section_note", "imported_report", "llm"]
    source_document: str = Field(min_length=1, max_length=255)
    source_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    model_id: str = Field(min_length=1, max_length=255)
    model_version: str = Field(min_length=1, max_length=255)
    confidence: float | None = Field(ge=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_offsets(self) -> "FindingRecommendationIdentity":
        if self.end <= self.start:
            raise ValueError("Expected a nonempty source span")
        return self


class FindingRecommendation(FindingRecommendationIdentity, RecommendationSpan):
    id: str = Field(pattern=r"^[a-f0-9]{64}$")
    classifications: list[ClassificationRecommendation]


class FindingReview(FrozenContractModel):
    revision: int = Field(gt=0)
    suggestion_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: Literal["accept", "reject", "edit"]
    local_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,128}$")
    classification: str | None = Field(default=None, min_length=1, max_length=255)
    choice: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def validate_decision(self) -> "FindingReview":
        if (self.classification is None) != (self.choice is None):
            raise ValueError("Missing classification or choice")
        if self.action == "reject":
            if self.local_id is not None or self.classification is not None:
                raise ValueError("A rejected finding has no clinical occurrence")
        elif not self.local_id:
            raise ValueError("Missing occurrence identity")
        elif self.action == "edit" and self.classification is None:
            raise ValueError("An edit requires a classification")
        elif self.action == "accept" and self.choice == "":
            raise ValueError("Cannot accept an empty choice")
        return self


class FindingReviewEvent(KnowledgeBaseIdentity):
    """Node-local annotation metadata. No document text or rendered output."""

    schema_version: Literal["1.0"] = "1.0"
    patient_examination_id: int = Field(gt=0)
    template_name: str = Field(min_length=1)
    template_hash: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")
    context_id: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")
    suggestion: FindingRecommendationIdentity
    decision: FindingReview
    proposed_choice: str | None = Field(default=None, min_length=1, max_length=255)
