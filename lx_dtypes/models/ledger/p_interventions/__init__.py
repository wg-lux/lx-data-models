from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict, Union

from .. import _django_export
from .DataDict import (
    PFindingInterventionsDataDict,
)
from .Pydantic import (
    PFindingInterventions,
)

if TYPE_CHECKING:
    from .Django import PFindingInterventionsDjango

    l_p_finding_interventions_django_lookup: LPFindingInterventionsDjangoLookupType
    type l_p_finding_interventions_django_models = PFindingInterventionsDjango


class LPFindingInterventionsDjangoLookupType(TypedDict):
    PFindingInterventions: type[PFindingInterventionsDjango]


class LPFindingInterventionsLookupType(TypedDict):
    PFindingInterventions: type[PFindingInterventions]
    PFindingInterventionsDataDict: type[PFindingInterventionsDataDict]


l_p_finding_interventions_lookup = LPFindingInterventionsLookupType(
    PFindingInterventions=PFindingInterventions,
    PFindingInterventionsDataDict=PFindingInterventionsDataDict,
)

l_p_finding_interventions_models = Union[PFindingInterventions,]
l_p_finding_interventions_ddicts = Union[PFindingInterventionsDataDict,]

__all__ = [
    "LPFindingInterventionsDjangoLookupType",
    "LPFindingInterventionsLookupType",
    "PFindingInterventions",
    "PFindingInterventionsDataDict",
    "l_p_finding_interventions_ddicts",
    "l_p_finding_interventions_django_lookup",
    "l_p_finding_interventions_django_models",
    "l_p_finding_interventions_lookup",
    "l_p_finding_interventions_models",
]


def __getattr__(name: str) -> object:
    return _django_export(
        globals(), name, PFindingInterventions, "l_p_finding_interventions"
    )
