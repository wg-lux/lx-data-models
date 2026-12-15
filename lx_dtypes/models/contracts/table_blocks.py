"""Table layout and block selection contracts for format-neutral table imports.

Schema 1.1 of :class:`lx_dtypes.models.contracts.table_import.TableMapping`
uses ``block``, ``context`` and ``record_shape`` to select the source data.
Version 1.0 mappings select one table whose header is ``TableSource.header_row``.

Two directions:

* :class:`TableLayout` is what a host returns when it inspects an uploaded
  document. By default it contains sheets, detected blocks and column profiles.
  Only explicitly requested columns may include distinct cell values in
  ``values``. Treat those results as potentially identifying data. Layouts
  exclude title and note text and the values of key-value blocks.
* :class:`TableBlockSelector`, :class:`TableContextBlock` and
  :class:`TableRecordShape` are what a researcher stores in a mapping after
  confirming a block. Selectors use the header anchor, not detected ranges, so a
  later export with more rows still resolves.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from lx_dtypes.models.model import FrozenContractModel

A1_CELL_PATTERN = r"^[A-Z]{1,3}[1-9][0-9]{0,6}$"
A1_RANGE_PATTERN = r"^[A-Z]{1,3}[1-9][0-9]{0,6}(?::[A-Z]{1,3}[1-9][0-9]{0,6})?$"
COLUMN_LETTER_PATTERN = r"^[A-Z]{1,3}$"
MAX_HEADER_ROWS = 3
MAX_A1_ROW = 9_999_999

A1Cell = Annotated[str, Field(pattern=A1_CELL_PATTERN)]
A1Range = Annotated[str, Field(pattern=A1_RANGE_PATTERN)]

TableBlockKind = Literal["table", "key_value", "title", "notes"]
TableOrientation = Literal["rows", "columns"]
TableValueKind = Literal[
    "empty", "text", "integer", "number", "boolean", "date", "datetime", "mixed"
]
TableDetectionCode = Literal[
    "single_cell_text",
    "merged_title",
    "key_value_pairs",
    "key_colon_suffix",
    "header_distinct_text",
    "header_merged_groups",
    "header_type_contrast",
    "no_header_detected",
    "continuation_merged",
    "sparse_trailing_rows",
    "transposed_layout",
]

_A1_PARTS = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$")


def a1_column_index(letters: str) -> int:
    """Zero-based column index of ``A``..``ZZZ``."""
    if re.fullmatch(COLUMN_LETTER_PATTERN, letters) is None:
        raise ValueError("Column letters must be A to ZZZ")
    index = 0
    for letter in letters:
        index = index * 26 + (ord(letter) - ord("A") + 1)
    return index - 1


def a1_cell_position(cell: str) -> tuple[int, int]:
    """One-based row and zero-based column of an A1 cell reference."""
    match = _A1_PARTS.fullmatch(cell)
    if match is None:
        raise ValueError("Cell references use A1 notation")
    return int(match.group(2)), a1_column_index(match.group(1))


def _ordered_range(value: str) -> None:
    start, _, end = value.partition(":")
    if end:
        top, left = a1_cell_position(start)
        bottom, right = a1_cell_position(end)
        if bottom < top or right < left:
            raise ValueError("Ranges run from the top-left to the bottom-right cell")


class TableLayoutSheet(FrozenContractModel):
    name: str = Field(min_length=1, max_length=255)
    used_range: A1Range | None = None

    @model_validator(mode="after")
    def ordered_used_range(self) -> Self:
        if self.used_range is not None:
            _ordered_range(self.used_range)
        return self


class TableLayoutColumn(FrozenContractModel):
    """``key`` is the exact text a mapping references in ``TableColumn.columns``."""

    key: str = Field(min_length=1)
    header_path: list[str] = Field(default_factory=list, max_length=MAX_HEADER_ROWS)
    source_column: str = Field(pattern=COLUMN_LETTER_PATTERN)
    value_kind: TableValueKind
    filled: int = Field(ge=0)
    distinct: int = Field(ge=0)
    distinct_truncated: bool = False

    @model_validator(mode="after")
    def consistent_counts(self) -> Self:
        if self.distinct > self.filled:
            raise ValueError("Distinct count must not exceed the filled count")
        return self


class TableLayoutBlock(FrozenContractModel):
    """One detected region. A proposal only; mappings store a selector."""

    id: str = Field(pattern=r"^tb_[0-9a-f]{16}$")
    sheet: str | None = Field(default=None, min_length=1, max_length=255)
    range: A1Range
    kind: TableBlockKind
    header_rows: int = Field(default=0, ge=0, le=MAX_HEADER_ROWS)
    orientation_hint: TableOrientation = "rows"
    columns: list[TableLayoutColumn] = Field(default_factory=list)
    keys: list[str] = Field(default_factory=list)
    reasons: list[TableDetectionCode] = Field(min_length=1)

    @model_validator(mode="after")
    def kind_specific_fields(self) -> Self:
        _ordered_range(self.range)
        if self.kind != "table" and (self.header_rows or self.columns):
            raise ValueError("Only table blocks have header rows and columns")
        if self.kind == "table" and not self.columns:
            raise ValueError("Table blocks list their columns")
        if self.kind != "key_value" and self.keys:
            raise ValueError("Only key-value blocks list keys")
        if self.kind == "key_value" and not self.keys:
            raise ValueError("Key-value blocks list their keys")
        if len({column.key for column in self.columns}) != len(self.columns):
            raise ValueError("Column keys must be unique within a block")
        if len(set(self.keys)) != len(self.keys) or any(
            not key.strip() for key in self.keys
        ):
            raise ValueError("Keys must be nonempty and unique within a block")
        return self


class TableLayoutValues(FrozenContractModel):
    """Distinct values of one column the researcher explicitly requested."""

    block_id: str = Field(pattern=r"^tb_[0-9a-f]{16}$")
    key: str = Field(min_length=1)
    values: list[str]
    truncated: bool


class TableLayout(FrozenContractModel):
    """Inspection result for one sheet of an uploaded document."""

    schema_version: Literal["1.0"] = "1.0"
    sheets: list[TableLayoutSheet] = Field(default_factory=list)
    sheet: str | None = None
    sheet_required: bool = False
    blocks: list[TableLayoutBlock] = Field(default_factory=list)
    values: list[TableLayoutValues] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent_blocks(self) -> Self:
        if self.sheet_required and (self.blocks or self.values):
            raise ValueError("A required sheet selection precedes block detection")
        names = [sheet.name for sheet in self.sheets]
        if len(set(names)) != len(names):
            raise ValueError("Sheet names must be unique")
        if self.sheet is not None and self.sheet not in names:
            raise ValueError("The inspected sheet must be listed")
        if any(block.sheet != self.sheet for block in self.blocks):
            raise ValueError("Blocks belong to the inspected sheet")
        identifiers = {block.id: block for block in self.blocks}
        if len(identifiers) != len(self.blocks):
            raise ValueError("Block identifiers must be unique")
        if len({(entry.block_id, entry.key) for entry in self.values}) != len(
            self.values
        ):
            raise ValueError("Requested table columns must be unique")
        for entry in self.values:
            block = identifiers.get(entry.block_id)
            if block is None or entry.key not in {
                column.key for column in block.columns
            }:
                raise ValueError("Requested values must name a listed table column")
        return self


class TableBlockSelector(FrozenContractModel):
    """Selects one table by the top-left cell of its header."""

    anchor: A1Cell
    header_rows: int = Field(default=1, ge=0, le=MAX_HEADER_ROWS)
    last_row: int | None = Field(default=None, ge=1, le=MAX_A1_ROW)
    orientation: TableOrientation = "rows"

    @model_validator(mode="after")
    def rows_follow_anchor(self) -> Self:
        row, _ = a1_cell_position(self.anchor)
        first_data_row = row + self.header_rows if self.orientation == "rows" else row
        if self.last_row is not None and self.last_row < first_data_row:
            raise ValueError("last_row must include at least the first data row")
        return self


class TableContextBlock(FrozenContractModel):
    """A key-value block whose values apply to every record as ``kv:<key>``."""

    anchor: A1Cell


class TableRowRecords(FrozenContractModel):
    kind: Literal["row"] = "row"


class TableGroupedRecords(FrozenContractModel):
    """Contiguous rows sharing the key columns form one record (long format)."""

    kind: Literal["grouped"]
    key: list[str] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def distinct_keys(self) -> Self:
        if len(set(self.key)) != len(self.key) or any(
            not name.strip() for name in self.key
        ):
            raise ValueError("Group keys must be nonempty and unique")
        return self


TableRecordShape = Annotated[
    TableRowRecords | TableGroupedRecords, Field(discriminator="kind")
]
