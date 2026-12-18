from pathlib import Path

from pytest import fixture

from tests.paths import PACKAGE_ROOT

DATA_ROOT = PACKAGE_ROOT / "data"
LOG_DIR = Path(__file__).resolve().parents[2] / "logs"
YAML_REPOSITORY_DIRS = [
    DATA_ROOT,
]

SAMPLE_KNOWLEDGE_BASE_NAME = "lx_knowledge_base"


@fixture(scope="session")
def yaml_repo_dirs() -> list[Path]:
    return YAML_REPOSITORY_DIRS


@fixture(scope="session")
def log_dir() -> Path:
    return LOG_DIR


@fixture(scope="session")
def sample_information_source_yaml_filepath() -> Path:
    """
    Provide the filesystem path to the sample information source YAML file.

    Returns:
        Path: Path to "./lx_dtypes/data/terminology/information_source_data/data/unknown.yaml".
    """
    return (
        DATA_ROOT / "terminology" / "information_source_data" / "data" / "unknown.yaml"
    )


@fixture(scope="session")
def sample_citations_yaml_filepath() -> Path:
    """
    Provide the filesystem path to the sample citations YAML file used by tests.

    Returns:
        Path: Path pointing to "./lx_dtypes/data/terminology/citations/data/sample_references.yaml"
    """
    return DATA_ROOT / "terminology" / "citations" / "data" / "sample_references.yaml"


@fixture(scope="session")
def sample_examinations_yaml_filepath() -> Path:
    """
    Provide the Path to the sample examinations YAML file for colonoscopy.

    Returns:
        Path to the colonoscopy sample examinations YAML file.
    """
    return DATA_ROOT / "terminology" / "lx_examinations" / "data" / "colonoscopy.yaml"


@fixture(scope="session")
def sample_examination_types_yaml_filepath() -> Path:
    """
    Provide the filesystem path to the sample examination types YAML file.

    Returns:
        Path: Path to the sample examination types YAML file at
        "./lx_dtypes/data/terminology/lx_examinations/data/examination_types.yaml".
    """
    return (
        DATA_ROOT
        / "terminology"
        / "lx_examinations"
        / "data"
        / "examination_types.yaml"
    )


@fixture(scope="session")
def sample_indications_yaml_filepath() -> Path:
    """
    Path to the sample colonoscopy indications YAML file.

    Returns:
        Path: Filesystem path to "lx_dtypes/data/terminology/lx_indications/data/colonoscopy_indications.yaml".
    """
    return (
        DATA_ROOT
        / "terminology"
        / "lx_indications"
        / "data"
        / "colonoscopy_indications.yaml"
    )


@fixture(scope="session")
def sample_interventions_yaml_filepath() -> Path:
    """
    Provide the filesystem path to the sample interventions YAML used by tests.

    Returns:
        Path: Path to the sample interventions YAML file at "./lx_dtypes/data/terminology/lx_interventions/data/00_generic_endoscopy_ablation.yaml"
    """
    return (
        DATA_ROOT
        / "terminology"
        / "lx_interventions"
        / "data"
        / "00_generic_endoscopy_ablation.yaml"
    )


@fixture(scope="session")
def sample_findings_yaml_filepath() -> Path:
    """
    Path to the sample findings YAML file for colonoscopy observations.

    Returns:
        Path: Path to "./lx_dtypes/data/terminology/lx_findings/data/02_colonoscopy_observation.yaml".
    """
    return (
        DATA_ROOT
        / "terminology"
        / "lx_findings"
        / "data"
        / "02_colonoscopy_observation.yaml"
    )


@fixture(scope="session")
def sample_classifications_yaml_filepath() -> Path:
    """
    Provide the Path to the sample classifications YAML file for colonoscopy polyp data.

    Returns:
        filepath (Path): Path to "./lx_dtypes/data/terminology/lx_classifications/data/02_colonoscopy_polyp.yaml".
    """
    return (
        DATA_ROOT
        / "terminology"
        / "lx_classifications"
        / "data"
        / "02_colonoscopy_polyp.yaml"
    )


@fixture(scope="session")
def sample_classification_choices_yaml_filepath() -> Path:
    """
    Return the Path to the sample classification choices YAML file for colonoscopy polyp morphology.

    Returns:
        path (Path): Path pointing to "./lx_dtypes/data/terminology/lx_classification_choices/data/02_colonoscopy_polyp_morphology.yaml".
    """
    return (
        DATA_ROOT
        / "terminology"
        / "lx_classification_choices"
        / "data"
        / "02_colonoscopy_polyp_morphology.yaml"
    )
