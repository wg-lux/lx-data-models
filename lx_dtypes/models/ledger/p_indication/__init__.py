from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict, Union

from .. import _django_export
from .DataDict import PIndicationDataDict, SerializedPIndicationDataDict
from .Pydantic import PIndication, SerializedPIndication

if TYPE_CHECKING:
    from .Django import PIndicationDjango

    l_p_indication_django_lookup: LPIndicationDjangoLookupType
    type l_p_indication_django_models = PIndicationDjango


class LPIndicationDjangoLookupType(TypedDict):
    PIndication: type[PIndicationDjango]


class LPIndicationLookupType(TypedDict):
    PIndication: type[PIndication]
    PIndicationDataDict: type[PIndicationDataDict]
    SerializedPIndication: type[SerializedPIndication]
    SerializedPIndicationDataDict: type[SerializedPIndicationDataDict]


l_p_indication_lookup = LPIndicationLookupType(
    PIndication=PIndication,
    PIndicationDataDict=PIndicationDataDict,
    SerializedPIndication=SerializedPIndication,
    SerializedPIndicationDataDict=SerializedPIndicationDataDict,
)
l_p_indication_models = Union[PIndication,]
l_p_indication_ddicts = Union[PIndicationDataDict,]

__all__ = [
    "LPIndicationDjangoLookupType",
    "LPIndicationLookupType",
    "PIndication",
    "PIndicationDataDict",
    "SerializedPIndication",
    "SerializedPIndicationDataDict",
    "l_p_indication_ddicts",
    "l_p_indication_django_lookup",
    "l_p_indication_django_models",
    "l_p_indication_lookup",
    "l_p_indication_models",
]


def __getattr__(name: str) -> object:
    return _django_export(globals(), name, PIndication, "l_p_indication")
