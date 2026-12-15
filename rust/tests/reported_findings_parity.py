"""Compare Rust finding normalization with the upstream Python implementation."""

from __future__ import annotations

import argparse
import importlib.util
import runpy
import sys
from collections import UserDict
from enum import Enum, StrEnum
from pathlib import Path
from types import ModuleType


class Alias(Enum):
    VALUE = "  enum name  "


class TextAlias(StrEnum):
    VALUE = "  enum text  "


def native_module(path: Path | None) -> ModuleType:
    if path is None:
        from lx_dtypes import _rust_core

        return _rust_core

    spec = importlib.util.spec_from_file_location("lx_dtypes._rust_core", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def verify(upstream_source: Path, extension: Path | None) -> None:
    oracle = runpy.run_path(
        str(
            upstream_source
            / "lx_dtypes/models/knowledge_base/report_template/ReportedFindings.py"
        )
    )
    rust = native_module(extension)
    opaque = object()
    alias_values = [
        None,
        "",
        "   ",
        Alias.VALUE,
        TextAlias.VALUE,
        2**128,
        23.5,
        False,
        UserDict({"name": "  ", "slug": Alias.VALUE}),
        {"other": "unused"},
        {"value": {"id": 9}},
        [Alias.VALUE, 2, "", {"id": 1}],
        range(3),
        opaque,
    ]
    classifications = [
        None,
        {" key ": [opaque, None, 2**128], "key": 7, "severity": None},
        [
            {
                "classification": " severity ",
                "value": [None, Alias.VALUE, {"id": 8}, {"other": True}],
                "unit": " mm ",
            },
            {
                "classification": None,
                "name": " severity ",
                "classificationChoice": "moderate",
                "unit_name": "cm",
            },
            {"key": "empty", "values": []},
            {"key": "marker", "values": (1, 2)},
            {"classification": "", "name": "must not fall back", "value": 1},
            {"classification": "marker", "value": None, "choice": "ignored"},
            "standalone marker",
        ],
    ]
    interventions = [
        *alias_values,
        [
            {"intervention": None, "name": Alias.VALUE},
            {"intervention": "primary", "name": "ignored"},
            {"value": 1},
            "  coagulation ",
            None,
        ],
    ]
    finding_payloads = [
        None,
        [],
        [
            22,
            {},
            {"finding": "", "name": None},
            UserDict(
                {
                    "finding": "   ",
                    "name": " lesion ",
                    "classifications": classifications[-1],
                    "classification_units": {
                        "severity": ["override", None, "override"],
                        " separate ": ["second"],
                        "empty": [],
                    },
                    "interventions": interventions[-1],
                }
            ),
            {"finding": Alias.VALUE, "classifications": classifications[1]},
            {"finding": "lesion", "classifications": []},
        ],
    ]
    cases = [
        ("_as_str_list", rust.finding_as_str_list, alias_values),
        ("_normalize_identifier", rust.normalize_finding_identifier, alias_values),
        (
            "_normalize_classifications",
            rust.normalize_finding_classifications,
            classifications,
        ),
        (
            "_normalize_interventions",
            rust.normalize_finding_interventions,
            interventions,
        ),
        (
            "_normalize_reported_findings",
            rust.normalize_reported_findings,
            finding_payloads,
        ),
    ]
    for name, native, inputs in cases:
        python = oracle[name]
        for value in inputs:
            expected, actual = python(value), native(value)
            assert expected == actual, (name, value, expected, actual)

    normalized = rust.normalize_reported_findings(finding_payloads[-1])
    assert list(normalized[0]["classification_units"]) == ["severity", "separate"]
    assert normalized[1]["classifications"]["key"][0] is opaque
    assert rust.finding_as_str_list(TextAlias.VALUE)[0] is TextAlias.VALUE

    cyclic: dict[str, object] = {}
    cyclic["name"] = cyclic
    for normalize in (
        oracle["_normalize_identifier"],
        rust.normalize_finding_identifier,
    ):
        try:
            normalize(cyclic)
        except RecursionError:
            pass
        else:
            raise AssertionError("Cyclic identifier should raise RecursionError")

    print(
        f"{sum(len(values) for _, _, values in cases)} finding-normalization cases match upstream."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("--extension", type=Path)
    args = parser.parse_args()
    verify(args.upstream, args.extension)
