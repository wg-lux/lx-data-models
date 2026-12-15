"""Versioned authoring projection of the findings validator condition."""

import json
from typing import ClassVar, Literal, get_args

from pydantic import ConfigDict, Field

from lx_dtypes.language import LanguageCode
from lx_dtypes.models.model import DtypesModel

type ValidationScalar = str | int | float | bool
FindingsValidatorComparatorLiteral = Literal[
    "eq",
    "ne",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "not_in",
]


OPERANDS: dict[
    FindingsValidatorComparatorLiteral, Literal["scalar", "number", "list"]
] = {
    "eq": "scalar",
    "ne": "scalar",
    "gt": "number",
    "gte": "number",
    "lt": "number",
    "lte": "number",
    "in": "list",
    "not_in": "list",
}
LANGUAGES = {
    "de": {
        "start": "Wenn",
        "then": "ist, dann verlange",
        "or": "oder",
        "and": "und",
        "comparisons": {
            "eq": "gleich",
            "ne": "ungleich",
            "gt": "größer als",
            "gte": "größer oder gleich",
            "lt": "kleiner als",
            "lte": "kleiner oder gleich",
            "in": "einer der Werte",
            "not_in": "keiner der Werte",
        },
    },
    "en": {
        "start": "If",
        "then": "then require",
        "or": "or",
        "and": "and",
        "comparisons": {
            "eq": "is equal to",
            "ne": "is not equal to",
            "gt": "is greater than",
            "gte": "is greater than or equal to",
            "lt": "is less than",
            "lte": "is less than or equal to",
            "in": "is one of",
            "not_in": "is none of",
        },
    },
}


class ReportTemplateBuilderValidatorCondition(DtypesModel):
    classification: str = ""
    comparator: FindingsValidatorComparatorLiteral = "eq"
    value: ValidationScalar | None = None
    values: list[ValidationScalar] = Field(default_factory=list)
    then_requires: list[str] = Field(default_factory=list)
    contract_version: ClassVar[str] = "report_condition_v1"
    model_config = ConfigDict(allow_inf_nan=False)

    def to_condition(self) -> dict[str, object]:
        """Compile a complete editor row before passing it to FindingsValidatorQuery."""
        names = [name.strip() for name in self.then_requires if name.strip()]
        if not names or len(set(names)) != len(names):
            raise ValueError(
                "Conditional rules require distinct non-empty required classifications."
            )
        kind = OPERANDS[self.comparator]
        operands = self.values if kind == "list" and self.values else [self.value]
        if not self.classification.strip() or any(
            v is None or isinstance(v, str) and not v.strip() for v in operands
        ):
            raise ValueError(
                "Conditional rules require a classification and a non-empty comparison value."
            )
        if kind == "number" and type(self.value) not in (int, float):
            raise ValueError("Numeric comparisons require a number.")
        if kind != "list" and self.values:
            raise ValueError("Scalar comparisons cannot include a list.")
        clause: dict[str, object] = {
            "classification": self.classification.strip(),
            "comparator": self.comparator,
        }
        if kind == "list":
            clause["values"] = operands
        else:
            clause["value"] = self.value
        return {
            "any": [clause],
            "then_requires": [
                {"kind": "classification", "name": name} for name in names
            ],
        }


def editor_contract() -> str:
    if set(LANGUAGES) != set(get_args(LanguageCode)) or set(OPERANDS) != set(
        get_args(FindingsValidatorComparatorLiteral)
    ):
        raise ValueError("Incomplete report condition contract")
    for language in LANGUAGES.values():
        if set(language["comparisons"]) != set(OPERANDS):
            raise ValueError("Incomplete comparison translations")
    return json.dumps(
        {
            "version": ReportTemplateBuilderValidatorCondition.contract_version,
            "operands": OPERANDS,
            "languages": LANGUAGES,
        },
        ensure_ascii=False,
        indent=2,
    )


if __name__ == "__main__":
    print(editor_contract())
