from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Literal

from lx_dtypes.models.knowledge_base.report_template.ReportedFindings import (
    _RuntimeFindingOccurrence,
)
from lx_dtypes.models.knowledge_base.validators.ValueTypes import ValidationScalar

def validate_interval(
    lower: float,
    upper: float | None,
    lower_inclusive: bool,
    upper_inclusive: bool,
) -> None: ...
def validate_partition(
    rules: list[tuple[str, float, float | None, bool, bool]],
) -> None: ...
def classify(
    value: float,
    whole_number: bool,
    rules: list[tuple[str, float, float | None, bool, bool]],
) -> int: ...

class NumericPartition:
    def __init__(
        self,
        fields: list[tuple[float, float | None, bool, bool]],
        whole_number: bool,
    ) -> None: ...
    def classify_many(self, values: list[float]) -> list[int]: ...

def rules_digest(json: bytes) -> str: ...
def infer_package_kind(
    counts: dict[str, int],
    triggers: frozenset[str],
    groups: list[tuple[str, frozenset[str]]],
) -> tuple[str | None, str]: ...

type Clause = tuple[str, str, Sequence[object]]
type Requirement = tuple[str, str, list[str], str | None]
type Condition = tuple[list[Clause], list[Clause], list[Requirement]]
type Hint = tuple[set[str], set[str], set[str]]
type Target = tuple[str, str | None, str | None, Hint | None]

class RuntimeLedger:
    def __init__(self, occurrences: Sequence[Mapping[str, object]]) -> None: ...
    def evaluate(
        self,
        finding: str,
        operator: str,
        target: Target,
        optional: bool,
        per_occurrence: bool,
        condition_fields: Condition | None,
    ) -> tuple[int, int, list[tuple[str, int | None, list[str], list[str]]]]: ...

def evaluate_clause(
    fields: Clause,
    values: Mapping[str, Sequence[object]],
) -> bool | None: ...
def missing_report_requirements(
    references: list[Requirement],
    occurrence: Mapping[str, object],
    occurrences: Sequence[Mapping[str, object]],
) -> list[str]: ...

type DependencyStatus = tuple[str, bool]
type ExaminationIssue = tuple[str, str, list[str]]
type ExaminationResult = tuple[
    list[DependencyStatus], list[DependencyStatus], list[ExaminationIssue]
]

def evaluate_examination_dependencies(
    roots: list[str],
    definitions: dict[str, tuple[list[str], list[str]]],
    evaluate_finding: Callable[[str], bool],
) -> list[ExaminationResult]: ...

type CoverageSelector = tuple[str, str | None, str | None]
type CoverageConstraint = tuple[str, Sequence[object], float | None, float | None]
type CoverageStatus = Literal[
    "missing", "unknown", "invalid", "present", "undetermined"
]
type CoverageConcept = tuple[
    bool,
    Sequence[bool | None],
    Sequence[str],
    Sequence[str],
    CoverageSelector | None,
    CoverageConstraint,
]

def coverage_path_value(
    payload: object, path: Sequence[str]
) -> tuple[bool, object]: ...
def coverage_indexed_mappings(
    value: object,
) -> list[tuple[int, Mapping[object, object]]]: ...
def coverage_selected_values(
    payload: Mapping[str, object],
    selection: CoverageSelector,
    path: Sequence[str],
) -> list[tuple[list[str], bool, object]]: ...
def coverage_values_status(
    entries: Sequence[tuple[bool, object]],
    constraints: CoverageConstraint,
) -> CoverageStatus: ...
def coverage_concept_status(
    payload: Mapping[str, object],
    fields: CoverageConcept,
) -> tuple[CoverageStatus, list[list[str]]]: ...

type LoaderConfig = tuple[str, Path | None, list[str], list[str]]
type InitializedLoaderConfig = tuple[int, list[str] | None]
type LoaderRelation = Literal["root", "module", "dependency"]

# Paths are accepted as os.PathLike and returned as str (os.fsdecode).
def data_loader_fetch_config_yamls(input_dirs: Sequence[Path]) -> list[str]: ...
def data_loader_resolve_config_files(config_files: Sequence[Path]) -> list[str]: ...
def data_loader_preferred_config_paths(
    input_dirs: Sequence[Path],
    catalog: Sequence[LoaderConfig],
    module_name: str,
    context: LoaderConfig | None,
    relation_name: LoaderRelation,
) -> list[str]: ...
def data_loader_resolve_module_config(
    input_dirs: Sequence[Path],
    catalog: Sequence[LoaderConfig],
    module_name: str,
    context: LoaderConfig | None,
    relation_name: LoaderRelation,
) -> int: ...
def data_loader_collect_module_closure(
    input_dirs: Sequence[Path],
    catalog: Sequence[LoaderConfig],
    module_names: Sequence[str],
    context: LoaderConfig | None = None,
) -> tuple[list[tuple[str, int]], list[str]]: ...
def data_loader_initialized_config(
    input_dirs: Sequence[Path],
    catalog: Sequence[LoaderConfig],
    module_name: str,
    context: LoaderConfig | None,
    relation_name: LoaderRelation,
) -> InitializedLoaderConfig: ...
def data_loader_resolved_module_configs(
    input_dirs: Sequence[Path],
    catalog: Sequence[LoaderConfig],
    module_name: str,
) -> list[InitializedLoaderConfig]: ...
def resolve_kb_module_load_order(
    modules: Sequence[tuple[str, list[str]]],
    preferred_order: Sequence[str],
) -> list[str]: ...
def module_search_root(config_path: Path) -> str: ...
def knowledge_base_content_sha256(root: object) -> str: ...
def knowledge_base_catalog_violations(
    entries: Sequence[tuple[str, str, bool]],
) -> tuple[list[str], list[str]]: ...

class ArchiveMembers:
    def __init__(
        self, entry_count: int, max_files: int, max_unpacked_bytes: int
    ) -> None: ...
    @property
    def remaining(self) -> int: ...
    def add_entry(
        self, raw: str, directory: bool, symlink: bool, declared_size: int
    ) -> str | None: ...
    def charge(self, bytes: int) -> None: ...

def archive_member_path(raw: str) -> str: ...
def archive_root_prefix(names: list[str]) -> str | None: ...
def archive_manifest_mismatches(
    declared: tuple[object, object, object], expected: tuple[str, str, str]
) -> list[str]: ...
def tick_clock_seconds(
    ticks: int, time_base_num: int, time_base_den: int
) -> tuple[int, int]: ...
def examination_clock_seconds(
    days: int, seconds: int, microseconds: int
) -> tuple[int, int]: ...
def clock_offset_seconds(
    target: tuple[int, int], reference: tuple[int, int]
) -> tuple[int, int]: ...
def validate_segment_timeline_order(
    recording: bool,
    first_frame: int,
    last_frame: int,
    first_timestamp: int,
    last_timestamp: int,
) -> None: ...
def validate_segment_recording_mapping(verified: bool, has_recording: bool) -> None: ...
def validate_pts_clock_reference(
    timestamp: int,
    numerator: int,
    denominator: int,
    coordinates: tuple[int, int, int, int] | None,
) -> None: ...
def validate_time_offset_clocks(
    reference: tuple[str, str, tuple[int, int] | None],
    target: tuple[str, str, tuple[int, int] | None],
    video_clock_ids: set[str],
) -> None: ...

type ReportSectionStructure = tuple[str, bool, list[tuple[str, str | None]], list[str]]
type ReportSectionReference = tuple[str, bool, ReportSectionStructure | None]

def validate_report_template_structure(
    template_name: str,
    references: list[ReportSectionReference],
    findings: Mapping[str, object],
) -> list[tuple[str, Literal["error", "warning"], str, str, dict[str, str]]]: ...
def yaml_parse_document(
    raw_text: str,
) -> tuple[object, tuple[tuple[int, int], ...] | None] | None: ...
def fhir_reference_index(aliases: Sequence[Sequence[str]]) -> list[tuple[str, int]]: ...
def fhir_validate_clinical_links(
    entries: Sequence[int],
    targets: Mapping[str, int],
    resources: Mapping[int, tuple[str, str | None, list[str]]],
) -> None: ...
def fhir_is_valid_kvnr(value: str) -> bool: ...
def fhir_is_valid_pzn(value: str) -> bool: ...
def finding_as_str_list(value: object) -> list[str]: ...
def normalize_finding_identifier(value: object) -> str: ...
def normalize_finding_interventions(value: object) -> list[str]: ...
def normalize_finding_classifications(
    value: object,
) -> tuple[dict[str, list[ValidationScalar]], dict[str, list[str]]]: ...
def normalize_reported_findings(
    payload: Sequence[Mapping[str, object]] | None,
) -> list[_RuntimeFindingOccurrence]: ...
def fhir_validate_observation_values(
    component: bool,
    has_components: bool,
    extra_fields: Sequence[str],
    has_absent_reason: bool,
    value_fields: Sequence[bool],
) -> None: ...
def validate_knowledge_base_identity_segments(
    module_name: str, version: str
) -> None: ...
def validate_knowledge_base_identity_presence(
    has_module: bool, has_version: bool
) -> None: ...

type ReportGraphSection = tuple[str, str, list[str], list[tuple[str, list[str]]]]
type ReportGraphNode = tuple[
    str, str, str, list[str | None], tuple[str | None, int | None, str | None]
]
type ReportGraphEdge = tuple[str, str, str, float | None]

def build_report_template_property_graph(
    name: str,
    examination: str,
    validators: list[str],
    sections: list[ReportGraphSection | None],
) -> list[tuple[ReportGraphNode | None, ReportGraphEdge | None]]: ...
