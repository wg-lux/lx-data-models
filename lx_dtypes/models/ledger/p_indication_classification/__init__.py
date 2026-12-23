from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict, Union

from .. import _django_export
from .DataDict import (
    PIndicationClassificationDataDict,
    SerializedPIndicationClassificationDataDict,
)
from .Pydantic import PIndicationClassification

if TYPE_CHECKING:
    from .Django import PIndicationClassificationDjango

    l_p_indication_classification_django_lookup: (
        LPIndicationClassificationDjangoLookupType
    )
    type l_p_indication_classification_django_models = PIndicationClassificationDjango


class LPIndicationClassificationDjangoLookupType(TypedDict):
    PIndicationClassification: type[PIndicationClassificationDjango]


class LPIndicationClassificationLookupType(TypedDict):
    PIndicationClassification: type[PIndicationClassification]
    PIndicationClassificationDataDict: type[PIndicationClassificationDataDict]
    SerializedPIndicationClassificationDataDict: type[
        SerializedPIndicationClassificationDataDict
    ]


l_p_indication_classification_lookup = LPIndicationClassificationLookupType(
    PIndicationClassification=PIndicationClassification,
    PIndicationClassificationDataDict=PIndicationClassificationDataDict,
    SerializedPIndicationClassificationDataDict=(
        SerializedPIndicationClassificationDataDict
    ),
)
l_p_indication_classification_models = Union[PIndicationClassification]
l_p_indication_classification_ddicts = Union[
    PIndicationClassificationDataDict,
    SerializedPIndicationClassificationDataDict,
]

__all__ = [
    "LPIndicationClassificationDjangoLookupType",
    "LPIndicationClassificationLookupType",
    "PIndicationClassification",
    "PIndicationClassificationDataDict",
    "SerializedPIndicationClassificationDataDict",
    "l_p_indication_classification_ddicts",
    "l_p_indication_classification_django_lookup",
    "l_p_indication_classification_django_models",
    "l_p_indication_classification_lookup",
    "l_p_indication_classification_models",
]


def __getattr__(name: str) -> object:
    return _django_export(
        globals(), name, PIndicationClassification, "l_p_indication_classification"
    )
