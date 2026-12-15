from hashlib import sha256

import pytest
from pydantic import TypeAdapter, ValidationError

from lx_dtypes.models.contracts.table_blocks import (
    TableBlockSelector,
    TableGroupedRecords,
    TableLayout,
)
from lx_dtypes.models.contracts.table_import import (
    TableExtractionError,
    TableMapping,
    TableRowPosition,
)


@pytest.fixture
def legacy_mapping() -> dict[str, object]:
    return {
        "mapping_id": "71d0edc2-84ac-41c5-abad-afce28c0fc88",
        "name": "Synthetic study",
        "knowledge_base": {
            "knowledge_base_module": "demo",
            "knowledge_base_version": "1.0",
        },
        "source": {"header_row": 2},
        "row_id": "ID",
        "first_name": "Given name",
        "last_name": "Family name",
        "dob": "Date of birth",
        "gender": {"value": "female"},
        "examination_date": "Date",
        "examination": {"value": "colonoscopy"},
        "findings": {
            "lesion": {
                "finding": "Finding",
                "classifications": {"size": "Size"},
            },
        },
    }


def test_legacy_mapping_keeps_its_serialized_shape(
    legacy_mapping: dict[str, object],
) -> None:
    mapping = TableMapping.model_validate(legacy_mapping)
    blob = mapping.model_dump_json()
    # Digest of the original schema 1.0 serializer on this fixture.
    assert sha256(blob.encode()).hexdigest() == (
        "70bafd54929089e002d8fdf552eb23d6653561963a21cf1c387e381fabda23f9"
    )
    assert mapping.findings["lesion"].classification_groups()[
        "size"
    ].choice.columns == ["Size"]
    assert TableMapping.model_validate_json(blob) == mapping


@pytest.mark.parametrize(
    "extension",
    [
        {"source": {"block": None}},
        {"source": {"context": []}},
        {"source": {"record_shape": {"kind": "row"}}},
        {"indications": {}},
        {"examiners": {}},
        {"findings": {"lesion": {"finding": "Finding", "interventions": {}}}},
    ],
)
def test_legacy_mapping_rejects_schema_1_1_fields(
    legacy_mapping: dict[str, object], extension: dict[str, object]
) -> None:
    with pytest.raises(ValidationError, match="require schema 1.1"):
        TableMapping.model_validate(legacy_mapping | extension)


def test_block_mapping_preserves_grouping_and_named_clinical_fields(
    legacy_mapping: dict[str, object],
) -> None:
    mapping = TableMapping.model_validate(
        legacy_mapping
        | {
            "schema_version": "1.1",
            "source": {
                "block": {"anchor": "B5", "header_rows": 2, "last_row": 20},
                "context": [{"anchor": "B2"}],
                "record_shape": {"kind": "grouped", "key": ["ID"]},
            },
            "first_name": "kv:Given name",
            "findings": {
                "lesion": {
                    "finding": "Finding",
                    "interventions": {"treatment": "Therapy / Procedure"},
                },
            },
            "indications": {
                "reason": {
                    "indication": "Indication",
                    "classifications": {
                        "reason_type": {
                            "choice": "Reason",
                            "descriptors": {
                                "severity": {
                                    "column": "Score",
                                    "value_type": "integer",
                                },
                            },
                        },
                    },
                },
            },
            "examiners": {"primary": "Examiner"},
        }
    )
    assert mapping.source.block is not None
    assert mapping.source.block.anchor == "B5"
    assert isinstance(mapping.source.record_shape, TableGroupedRecords)
    assert mapping.source.record_shape.key == ["ID"]
    assert mapping.first_name.columns == ["kv:Given name"]
    assert mapping.findings["lesion"].interventions["treatment"].columns == [
        "Therapy / Procedure",
    ]
    assert (
        mapping.indications["reason"]
        .classification_groups()["reason_type"]
        .descriptors["severity"]
        .value_type
        == "integer"
    )
    assert mapping.examiners["primary"].columns == ["Examiner"]
    assert TableMapping.model_validate_json(mapping.model_dump_json()) == mapping


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ({}, "requires source.block"),
        ({"block": {"anchor": "B4"}, "header_row": 2}, "select the header"),
        ({"block": {"anchor": "B4"}, "context": [{"anchor": "B4"}]}, "must differ"),
        (
            {
                "block": {"anchor": "B4"},
                "context": [{"anchor": "A1"}, {"anchor": "A1"}],
            },
            "must be unique",
        ),
        (
            {"block": {"anchor": "B4", "range": "B4:K20"}},
            "Extra inputs are not permitted",
        ),
        (
            {
                "block": {"anchor": "B4"},
                "record_shape": {"kind": "grouped", "key": ["ID", "ID"]},
            },
            "Group keys must be nonempty and unique",
        ),
    ],
)
def test_block_mapping_rejects_ambiguous_source(
    legacy_mapping: dict[str, object], source: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        TableMapping.model_validate(
            legacy_mapping | {"schema_version": "1.1", "source": source}
        )


def test_transposed_selector_uses_physical_last_row_and_column_diagnostics() -> None:
    assert (
        TableBlockSelector(
            anchor="C10", header_rows=2, orientation="columns", last_row=10
        ).last_row
        == 10
    )
    with pytest.raises(ValidationError, match="first data row"):
        TableBlockSelector(anchor="C10", header_rows=2, last_row=10)
    adapter = TypeAdapter(TableRowPosition)
    assert adapter.validate_python("AA") == "AA"
    assert adapter.validate_python(10) == 10
    assert str(TableExtractionError("AA", "row_id", "required_value_missing")) == (
        "Column AA, field row_id: required_value_missing"
    )
    assert str(TableExtractionError(10, "row_id", "required_value_missing")) == (
        "Row 10, field row_id: required_value_missing"
    )


def test_layout_validates_only_table_column_value_requests() -> None:
    table_id = "tb_0123456789abcdef"
    context_id = "tb_fedcba9876543210"
    context: dict[str, object] = {
        "id": context_id,
        "range": "A1:B1",
        "kind": "key_value",
        "keys": ["Given name"],
        "reasons": ["key_value_pairs"],
    }
    table: dict[str, object] = {
        "id": table_id,
        "range": "A3:B7",
        "kind": "table",
        "header_rows": 1,
        "columns": [
            {
                "key": "Finding #1",
                "header_path": ["Finding"],
                "source_column": "A",
                "value_kind": "text",
                "filled": 4,
                "distinct": 1,
            },
            {
                "key": "Finding #2",
                "header_path": ["Finding"],
                "source_column": "B",
                "value_kind": "text",
                "filled": 4,
                "distinct": 1,
            },
        ],
        "reasons": ["header_distinct_text"],
    }
    values = {
        "block_id": table_id,
        "key": "Finding #2",
        "values": ["synthetic"],
        "truncated": False,
    }
    assert TableLayout.model_validate({"blocks": [context, table]}).values == []
    payload = {"blocks": [context, table], "values": [values]}
    layout = TableLayout.model_validate(payload)
    assert TableLayout.model_validate_json(layout.model_dump_json()) == layout
    assert layout.blocks[0].keys == ["Given name"]
    assert [column.key for column in layout.blocks[1].columns] == [
        "Finding #1",
        "Finding #2",
    ]
    for update in ({"block_id": context_id, "key": "kv:Given name"}, {"key": "Other"}):
        with pytest.raises(ValidationError, match="must name a listed table column"):
            TableLayout.model_validate(payload | {"values": [values | update]})
    for sensitive_field in ("content", "data", "text", "value"):
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            TableLayout.model_validate(
                {"blocks": [context | {sensitive_field: "placeholder"}, table]}
            )
