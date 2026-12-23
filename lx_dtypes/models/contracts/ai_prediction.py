from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

from pydantic import ConfigDict, Field, field_validator

from lx_dtypes.models.model import DtypesRootModel, FrozenContractModel

from .model_meta import _axes_triplet, _InferenceImageConfig

type JsonPath = str
type ActivationCallable = Callable[[float], float]


class AiPredictionConfigPayload(_InferenceImageConfig):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    axes: list[int] = Field(
        default_factory=lambda: [2, 0, 1], min_length=3, max_length=3
    )
    batchsize: int = Field(ge=1)
    num_workers: int = Field(ge=0)
    activation: ActivationCallable | None = None
    labels: list[str]

    @field_validator("axes", mode="before")
    @classmethod
    def _normalize_axes(cls, value: object) -> list[int]:
        return list(_axes_triplet(value))


class AiPredictionResultPayload(FrozenContractModel):
    labels: list[str]
    paths: list[JsonPath]
    predictions: list[list[float]]


class AiPredictionSequencePayload(FrozenContractModel):
    start: int
    stop: int


class AiPredictionPostProcessPayload(FrozenContractModel):
    predictions: dict[str, list[float]]
    smooth_predictions: dict[str, list[float]]
    binary_predictions: dict[str, list[bool]]
    raw_sequences: dict[str, list[AiPredictionSequencePayload]]
    filtered_sequences: dict[str, list[AiPredictionSequencePayload]]


class AiPredictionSerializablePostProcessPayload(FrozenContractModel):
    predictions: dict[str, list[float]]
    smooth_predictions: dict[str, list[float]]
    binary_predictions: dict[str, list[bool]]
    raw_sequences: dict[str, dict[str, list[int]]]
    filtered_sequences: dict[str, dict[str, list[int]]]


class VideoSegmentsPayload(DtypesRootModel[dict[str, list[tuple[int, int]]]]):
    model_config = ConfigDict(frozen=True, strict=True)

    @field_validator("root", mode="before")
    @classmethod
    def _normalize_root(
        cls, value: Mapping[str, list[tuple[object, object]]] | Mapping[object, object]
    ) -> dict[str, list[tuple[int, int]]]:
        if not isinstance(value, Mapping):
            raise ValueError(  # noqa: TRY004 - Pydantic validation failure
                "Video sequences payload must be a JSON object."
            )

        normalized: dict[str, list[tuple[int, int]]] = {}
        for label, raw_sequences in cast(Mapping[object, object], value).items():
            if not isinstance(label, str) or raw_sequences is None:
                continue
            if not isinstance(raw_sequences, list):
                raise ValueError(  # noqa: TRY004 - Pydantic validation failure
                    f"Sequences for label '{label}' must be a list of pairs."
                )
            converted: list[tuple[int, int]] = []
            for item in raw_sequences:
                if not isinstance(item, (list, tuple)) or len(item) != 2:
                    raise ValueError(
                        f"Invalid sequence entry for label '{label}': {item!r}"
                    )
                if not isinstance(item[0], int) or not isinstance(item[1], int):
                    raise ValueError(  # noqa: TRY004 - Pydantic validation failure
                        f"Sequence coordinates must be int for label '{label}': {item!r}"
                    )
                converted.append((int(item[0]), int(item[1])))
            normalized[label] = converted

        return normalized

    def as_dict(self) -> dict[str, list[tuple[int, int]]]:
        return cast(dict[str, list[tuple[int, int]]], self.model_dump(mode="python"))


def to_json_path(path: str | Path) -> JsonPath:
    return str(path)


__all__ = [
    "ActivationCallable",
    "AiPredictionConfigPayload",
    "AiPredictionPostProcessPayload",
    "AiPredictionResultPayload",
    "AiPredictionSequencePayload",
    "AiPredictionSerializablePostProcessPayload",
    "JsonPath",
    "VideoSegmentsPayload",
    "to_json_path",
]
