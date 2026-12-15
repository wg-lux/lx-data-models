from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

import yaml
from pydantic import ValidationError

from lx_dtypes import _rust_core
from lx_dtypes.factories.literals import str_unknown_factory
from lx_dtypes.models.knowledge_base import (
    KB_MODEL_NAMES_ORDERED,
    KB_MODELS,
    knowledge_base_models_lookup,
)

MODEL_NAME_ALIASES: dict[str, str] = {
    "finding_validator": "findings_validator",
}


CLINICAL_CONCEPT_MODELS = frozenset(
    {
        "reference_catalog",
        "unit",
        "unit_type",
        "classification",
        "classification_type",
        "classification_choice",
        "classification_choice_descriptor",
        "intervention",
        "intervention_type",
        "finding",
        "finding_type",
        "indication",
        "indication_type",
        "examination",
        "examination_type",
    }
)


@dataclass(frozen=True)
class ParsedYamlObject:
    parsed_object: KB_MODELS
    model_name_raw: str
    model_name: str
    source_file: Path
    line: int
    column: int


@dataclass(frozen=True)
class _YamlItemWithLocation:
    item: dict[str, Any]
    line: int
    column: int


def snake_to_camel(snake_str: str) -> str:
    components = snake_str.split("_")
    return "".join(x.title() for x in components)


def camel_to_snake(camel_str: str) -> str:
    snake_str = ""
    for char in camel_str:
        if char.isupper():
            if snake_str:
                snake_str += "_"
            snake_str += char.lower()
        else:
            snake_str += char
    return snake_str


def normalize_model_name(model_name: str) -> str:
    return MODEL_NAME_ALIASES.get(model_name, model_name)


def _yaml_error_with_location(file_path: Path, exc: yaml.YAMLError) -> ValueError:
    problem_mark = getattr(exc, "problem_mark", None)
    if problem_mark is not None:
        line = int(problem_mark.line) + 1
        column = int(problem_mark.column) + 1
        return ValueError(f"{file_path}:{line}:{column}: {exc}")
    return ValueError(f"{file_path}:1:1: {exc}")


def _reject_duplicate_keys(
    node: yaml.Node, visited: set[int], loader: yaml.SafeLoader
) -> None:
    # Aliases may share nodes or form cycles.
    if id(node) in visited:
        return
    visited.add(id(node))
    if isinstance(node, yaml.MappingNode):
        seen: set[object] = set()
        for key, value in node.value:
            if isinstance(key, yaml.ScalarNode):
                identity = (
                    (key.tag, key.value)
                    if key.tag in {"tag:yaml.org,2002:merge", "tag:yaml.org,2002:value"}
                    else loader.construct_object(key)
                )
                if identity in seen:
                    raise yaml.constructor.ConstructorError(
                        "while constructing a mapping",
                        node.start_mark,
                        f"Duplicate YAML mapping key '{key.value}'",
                        key.start_mark,
                    )
                seen.add(identity)
            _reject_duplicate_keys(key, visited, loader)
            _reject_duplicate_keys(value, visited, loader)
    elif isinstance(node, yaml.SequenceNode):
        for child in node.value:
            _reject_duplicate_keys(child, visited, loader)


def _parse_yaml_document(
    raw_text: str,
) -> tuple[object, tuple[tuple[int, int], ...] | None]:
    """Return the ``SafeLoader`` value and root sequence item locations.

    The Rust composer in :mod:`lx_dtypes._rust_core` handles ordinary documents.
    It declines invalid YAML, duplicate keys or anchors, explicit tags, merge
    keys and other constructs outside its subset, which PyYAML then parses
    with the historical values and error messages.
    """
    parsed = _rust_core.yaml_parse_document(raw_text)
    if parsed is not None:
        return parsed
    return _parse_yaml_document_pyyaml(raw_text)


def _parse_yaml_document_pyyaml(
    raw_text: str,
) -> tuple[object, tuple[tuple[int, int], ...] | None]:
    loader = yaml.SafeLoader(raw_text)
    try:
        composed = loader.get_single_node()
        if composed is None:
            return None, None
        _reject_duplicate_keys(composed, set(), loader)
        locations = None
        if isinstance(composed, yaml.SequenceNode):
            locations = tuple(
                (int(node.start_mark.line) + 1, int(node.start_mark.column) + 1)
                for node in composed.value
            )
        return loader.construct_document(composed), locations
    finally:
        loader.dispose()


_parse_yaml_document_cached = lru_cache(maxsize=256)(_parse_yaml_document)


def _load_yaml_items_with_locations(file_path: Path) -> list[_YamlItemWithLocation]:
    raw_text = file_path.read_text(encoding="utf-8")
    try:
        # Shared dependency files can be parsed once per distinct content.
        # Give each caller its own values and leave large documents out of the cache.
        if len(raw_text) <= 128 * 1024:
            loaded, locations = _parse_yaml_document_cached(raw_text)
            loaded = deepcopy(loaded)
        else:
            loaded, locations = _parse_yaml_document(raw_text)
    except yaml.YAMLError as exc:
        raise _yaml_error_with_location(file_path, exc) from exc

    if loaded is None:
        return []
    if not isinstance(loaded, list) or locations is None:
        raise TypeError(f"{file_path}:1:1: YAML file must contain a list of objects.")

    located_items: list[_YamlItemWithLocation] = []
    for index, raw_item in enumerate(loaded):
        line, column = locations[index] if index < len(locations) else (1, 1)
        if not isinstance(raw_item, dict):
            raise TypeError(
                f"{file_path}:{line}:{column}: Each item in the list must be a dictionary."
            )
        located_items.append(
            _YamlItemWithLocation(item=dict(raw_item), line=line, column=column)
        )
    return located_items


def parse_shallow_object(
    file_path: Path,
    kb_module_name: str = str_unknown_factory(),
    *,
    strict_model_aliases: bool = False,
) -> list[KB_MODELS]:
    """
    This method parses YAML files and returns a List of KnowledgeBase models.
    This is achieved by matching for string keys and filling the List with the fitting models.
    Input:
        - File Path
        - KnowledgeBase module name (optional will be inferred in case of default string literal "unknown".)
    Output:
        - List filled with KnowledgeBase models. Possible models in the list:
        Classification, ClassificationChoice, ClassificationChoiceDescriptor,
        Examination, Finding, FindingType, Indication, IndicationType, Intervention, InterventionType, Unit, UnitType,
        InformationSource, InformationSourceType, Citation
    """

    return [
        parsed_entry.parsed_object
        for parsed_entry in parse_shallow_object_with_meta(
            file_path,
            kb_module_name=kb_module_name,
            strict_model_aliases=strict_model_aliases,
        )
    ]


def parse_shallow_object_with_meta(
    file_path: Path,
    kb_module_name: str = str_unknown_factory(),
    *,
    strict_model_aliases: bool = False,
) -> list[ParsedYamlObject]:
    if not file_path.exists() or not file_path.is_file():
        raise ValueError(
            f"The provided path {file_path} does not exist or is not a file."
        )

    if file_path.suffix not in {".yaml", ".yml"}:
        raise ValueError(f"{file_path}:1:1: File must be a YAML file.")

    located_items = _load_yaml_items_with_locations(file_path)
    results: list[ParsedYamlObject] = []

    for located_item in located_items:
        item = dict(located_item.item)
        target_model_name_raw = item.get("model")
        if not isinstance(target_model_name_raw, str) or target_model_name_raw == "":
            raise ValueError(
                f"{file_path}:{located_item.line}:{located_item.column}: "
                "Each item must have a non-empty string 'model' field."
            )

        target_model_name = normalize_model_name(target_model_name_raw)
        if strict_model_aliases and target_model_name != target_model_name_raw:
            raise ValueError(
                f"{file_path}:{located_item.line}:{located_item.column}: "
                f"Model alias '{target_model_name_raw}' is deprecated; "
                f"use '{target_model_name}'."
            )

        target_model_name_camel = snake_to_camel(target_model_name)
        if target_model_name_camel not in KB_MODEL_NAMES_ORDERED:
            raise ValueError(
                f"{file_path}:{located_item.line}:{located_item.column}: "
                f"Unknown model name '{target_model_name_camel}'."
            )

        if target_model_name_camel not in knowledge_base_models_lookup:
            raise ValueError(
                f"{file_path}:{located_item.line}:{located_item.column}: "
                f"Unknown model type '{target_model_name_camel}'."
            )

        _TargetModel = knowledge_base_models_lookup.get(target_model_name_camel)
        TargetModel = cast(type[KB_MODELS], _TargetModel)

        item.pop("model")
        item["kb_module_name"] = kb_module_name
        item["source_file"] = file_path
        try:
            parsed_object = TargetModel.model_validate(item)
        except ValidationError as exc:
            errors = exc.errors(include_url=False)
            first_error: dict[str, Any] = (
                dict(errors[0]) if errors else {"loc": (), "msg": "Validation error"}
            )
            err_loc = ".".join(str(part) for part in first_error.get("loc", ()))
            err_msg = str(first_error.get("msg", "Validation error"))
            err_detail = f" [{err_loc}] {err_msg}" if err_loc else f" {err_msg}"
            raise ValueError(
                f"{file_path}:{located_item.line}:{located_item.column}: "
                f"Invalid '{target_model_name}' entry.{err_detail}"
            ) from exc

        results.append(
            ParsedYamlObject(
                parsed_object=parsed_object,
                model_name_raw=target_model_name_raw,
                model_name=target_model_name,
                source_file=file_path,
                line=located_item.line,
                column=located_item.column,
            )
        )
    return results
