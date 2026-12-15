"""Parity of the Rust YAML composer with PyYAML.

``lx_dtypes.utils.parser`` uses the native composer and falls back to PyYAML
when it declines a document. A native result must therefore always equal the
``SafeLoader`` value, including types, key order, float bits, shared alias
objects and the root item locations used in error messages.
"""

import datetime
import math
import struct
from pathlib import Path

import pytest
import yaml

from lx_dtypes import _rust_core
from lx_dtypes.models.interface.data_roots import package_data_root
from lx_dtypes.utils.parser import (
    _load_yaml_items_with_locations,
    _parse_yaml_document,
    _parse_yaml_document_pyyaml,
)

Shape = tuple[object, ...]


def _shape(value: object, seen: dict[int, int]) -> Shape:
    """Fingerprint a value with exact types, float bits and object sharing."""
    if isinstance(value, list | dict):
        if id(value) in seen:
            return ("ref", seen[id(value)])
        seen[id(value)] = len(seen)
    if isinstance(value, float):
        bits = "nan" if math.isnan(value) else struct.pack("d", value)
        return ("float", bits)
    if isinstance(value, list):
        return ("list", tuple(_shape(item, seen) for item in value))
    if isinstance(value, dict):
        return (
            "dict",
            tuple((_shape(k, seen), _shape(v, seen)) for k, v in value.items()),
        )
    if isinstance(value, datetime.datetime):
        return ("datetime", value.isoformat(), repr(value.tzinfo))
    return (type(value).__name__, value)


def _assert_native_matches_pyyaml(text: str) -> bool:
    """Return whether the composer handled ``text``; fail on any divergence."""
    native = _rust_core.yaml_parse_document(text)
    if native is None:
        return False
    expected = _parse_yaml_document_pyyaml(text)
    assert _shape(native[0], {}) == _shape(expected[0], {}), text
    assert native[1] == expected[1], text
    return True


NATIVE_DOCUMENTS = [
    "",
    "---\n",
    "# comment only\n",
    "- model: unit\n  name: mm\n-   model: unit\n    name: cm\n",
    "-\n  model: unit\n",
    "- k: [1, 2.5, -0.0, .inf, -.INF, .NaN, 1e3, 1.0e+3, 0x1F, 017, 0b11, 1:30]\n",
    "- k: [yes, No, on, OFF, ~, null, '', 'yes', \"1\", 09, 0o7, 1_000]\n",
    "- k: [2024-02-03, 2001-12-14t21:59:43.10-05:00, 2001-12-15 2:59:43.1Z]\n",
    "- k: 123456789012345678901234567890123456789\n",
    "- {a: 1, '1': x, 1: y, false: z}\n",
    "- k: |\n    literal\n     block\n  j: >-\n    folded\n    text\n",
    '- "esc \\x41 \\u00e9 \\U0001F600 \\N \\_ \\e \\0 \\/"\n',
    "- 'it''s'\n- multi\n  line\n\n  plain\n",
    "- &a {k: [1, 2]}\n- *a\n- {ref: *a}\n- &s scalar\n- {*s : v}\n",
    "- http://example.org/a?b=c\n- a#b\n- 'q' # comment\n",
    "{root: mapping}\n",
    "plain root scalar\n",
]

PYYAML_DOCUMENTS = [
    "- k: v\n  k: w\n",  # duplicate key error from PyYAML
    "- &a x\n- &a y\n- *a\n",  # duplicate anchor
    "- &a [*a]\n",  # recursive alias
    "- !!str 1\n",  # explicit tag
    "- {<<: {a: 1}}\n",  # merge key
    "- =\n",  # value tag
    "- a\n---\n- b\n",  # multiple documents
    "%YAML 1.1\n---\n- a\n",  # directive
    "- [http://example.org/a?b=c]\n",  # YAML 1.1 flow '?'
    "...\n",  # leading document end
    "- |\n  block root item\n",  # block scalar root item position
    "- a\n-\n",  # empty root item position
    "- ? k\n  : v\n",  # explicit key position
    "-\ta\n",  # tabs
    "- \x85\n",  # YAML 1.1 line break
    "- [1, 2]: v\n",  # unhashable key
    "- 2001-02-30\n",  # invalid date
    "- k: [unterminated\n",  # syntax error
]


@pytest.mark.parametrize("text", NATIVE_DOCUMENTS)
def test_native_documents_match_pyyaml(text: str) -> None:
    assert _assert_native_matches_pyyaml(text)


@pytest.mark.parametrize("text", PYYAML_DOCUMENTS)
def test_unsupported_documents_use_pyyaml(text: str) -> None:
    assert _rust_core.yaml_parse_document(text) is None
    try:
        expected: object = _parse_yaml_document_pyyaml(text)
    except Exception as exc:  # noqa: BLE001 - the same error must surface
        with pytest.raises(type(exc)) as raised:
            _parse_yaml_document(text)
        assert str(raised.value) == str(exc)
    else:
        assert _shape(_parse_yaml_document(text)[0], {}) == _shape(
            expected[0],  # type: ignore[index]
            {},
        )


def test_alias_objects_are_shared() -> None:
    parsed = _rust_core.yaml_parse_document("- &a {k: [1]}\n- *a\n")
    assert parsed is not None
    items = parsed[0]
    assert isinstance(items, list)
    assert items[0] is items[1]


def test_packaged_yaml_is_parsed_natively_and_identically() -> None:
    files = sorted(
        path
        for path in package_data_root().rglob("*")
        if path.suffix in {".yaml", ".yml"}
    )
    assert files
    declined = [
        path
        for path in files
        if not _assert_native_matches_pyyaml(path.read_text(encoding="utf-8"))
    ]
    assert declined == []


def test_located_items_keep_pyyaml_error_positions(tmp_path: Path) -> None:
    path = tmp_path / "items.yaml"
    path.write_text("- model: unit\n-   - not a mapping\n", encoding="utf-8")
    with pytest.raises(TypeError, match=r"items\.yaml:2:5: Each item"):
        _load_yaml_items_with_locations(path)


@pytest.mark.parametrize(
    "keys", [("yes", "true"), ("1", "0x1"), ("null", "~"), ("1", "true")]
)
def test_equal_mapping_keys_cannot_overwrite_values(keys: tuple[str, str]) -> None:
    text = f"{keys[0]}: first\n{keys[1]}: second\n"
    assert _rust_core.yaml_parse_document(text) is None
    with pytest.raises(yaml.YAMLError, match="Duplicate YAML mapping key") as error:
        _parse_yaml_document(text)
    assert "line 2" in str(error.value)
