"""Load baseline study vocabulary or apply validated deployment and study overrides."""

from typing import Literal

from pydantic import Field

from lx_dtypes.models.contracts.study_vocabulary import (
    StudyVocabularyOverrides,
    load_study_vocabulary,
)
from lx_dtypes.models.model import StrictContractModel
from lx_dtypes.utils.study_setup_yaml import parse_setup_yaml


class StudyVocabularyDeployment(StrictContractModel):
    schema_version: Literal["1.0"]
    groups: StudyVocabularyOverrides = Field(min_length=1)


def parse_study_vocabulary_overrides(raw: str) -> StudyVocabularyOverrides:
    """Validate a bounded deployment document and check its effective choices."""
    document = StudyVocabularyDeployment.model_validate(parse_setup_yaml(raw))
    load_study_vocabulary(deployment=document.groups)
    return document.groups


__all__ = ["load_study_vocabulary", "parse_study_vocabulary_overrides"]
