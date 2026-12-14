"""Architecture checks run without importing the library's runtime model graph."""

from pathlib import Path

import pytest
import yaml

from scripts.lint_model_boundaries import BoundaryInventory, check, inventory
from tests.paths import REPOSITORY_ROOT


def write(root: Path, relative: str, source: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)


def policy() -> BoundaryInventory:
    return BoundaryInventory(
        version=1,
        extra_field_exceptions=[],
        contract_runtime_dependencies=[],
        framework_adapters=[],
    )


def test_repository_model_boundaries():
    document = yaml.safe_load(
        (REPOSITORY_ROOT / "docs/model-boundaries.yml").read_text()
    )
    assert check(REPOSITORY_ROOT, BoundaryInventory.model_validate(document)) == []
    assert not list((REPOSITORY_ROOT / "lx_dtypes").rglob("test_*.py"))
    assert not list((REPOSITORY_ROOT / "lx_dtypes").rglob("conftest.py"))


@pytest.mark.parametrize(
    "base, imports",
    [
        ("BaseModel", "from pydantic import BaseModel"),
        ("Model", "from pydantic import BaseModel as Model"),
        ("pyd.BaseModel", "import pydantic as pyd"),
        ("RootModel[int]", "from pydantic import RootModel"),
        ("BaseModel", "from pydantic.main import BaseModel"),
        ("RootModel[int]", "from pydantic.root_model import RootModel"),
        ("pydantic.main.BaseModel", "import pydantic.main"),
        ("pm.BaseModel", "import pydantic.main as pm"),
        ("Base", "import pydantic\nBase = pydantic.BaseModel"),
        (
            "Base",
            (
                "from typing import TypeAlias\nfrom pydantic import BaseModel\n"
                "Base: TypeAlias = BaseModel"
            ),
        ),
        ("BaseModel", "from pydantic.v1 import BaseModel"),
    ],
)
def test_direct_pydantic_bases_are_rejected(tmp_path: Path, base: str, imports: str):
    write(
        tmp_path, "lx_dtypes/other.py", f"{imports}\nclass Bypass({base}):\n    pass\n"
    )
    assert check(tmp_path, policy()) == [
        "Model bypasses shared policy: lx_dtypes/other.py:Bypass"
    ]


@pytest.mark.parametrize(
    "source",
    [
        "from pydantic import create_model\nBypass = create_model('Bypass', a=(int, 1))\n",
        "import pydantic\nBypass = pydantic.create_model('Bypass', __base__=pydantic.BaseModel)\n",
        "from pydantic.dataclasses import dataclass\n@dataclass\nclass Bypass:\n    a: int\n",
        "import pydantic.dataclasses as pdc\n@pdc.dataclass(frozen=True)\nclass Bypass:\n    a: int\n",
    ],
)
def test_equivalent_pydantic_declarations_are_rejected(tmp_path: Path, source: str):
    write(tmp_path, "lx_dtypes/other.py", source)
    assert check(tmp_path, policy()) == [
        "Model bypasses shared policy: lx_dtypes/other.py:Bypass"
    ]


@pytest.mark.parametrize(
    "source",
    [
        "from lx_dtypes.models.model import DtypesModel\nclass Shared(DtypesModel):\n    pass\n",
        (
            "from pydantic import create_model\nfrom lx_dtypes.models.model import DtypesModel\n"
            "Shared = create_model('Shared', __base__=DtypesModel)\n"
        ),
        "from dataclasses import dataclass\n@dataclass\nclass Plain:\n    a: int\n",
        (
            "from typing import TYPE_CHECKING\nfrom pydantic import BaseModel\n"
            "if TYPE_CHECKING:\n    Base = BaseModel\nelse:\n    from lx_dtypes.models.model import DtypesModel as Base\n"
            "class Shared(Base):\n    pass\n"
        ),
    ],
)
def test_shared_policy_declarations_are_accepted(tmp_path: Path, source: str):
    write(tmp_path, "lx_dtypes/other.py", source)
    assert check(tmp_path, policy()) == []


def test_shared_policy_module_may_use_pydantic_directly(tmp_path: Path):
    write(
        tmp_path,
        "lx_dtypes/models/model.py",
        "from pydantic import BaseModel\nclass DtypesModel(BaseModel):\n    pass\n",
    )
    assert check(tmp_path, policy()) == []


def test_runtime_dependencies_include_deferred_imports_but_not_annotations(
    tmp_path: Path,
):
    package = tmp_path / "lx_dtypes/models/contracts"
    package.mkdir(parents=True)
    (package / "example.py").write_text(
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n    from lx_dtypes.models.ledger import Ledger\n"
        "def evaluate():\n    from lx_dtypes.evaluation import validate_contract\n"
    )
    _, _, dependencies, _ = inventory(tmp_path)
    assert dependencies == {
        ("lx_dtypes/models/contracts/example.py", "lx_dtypes.evaluation")
    }
    assert any(
        "Unreviewed contract runtime dependency" in issue
        for issue in check(tmp_path, policy())
    )


@pytest.mark.parametrize(
    "source, dependency",
    [
        ("from lx_dtypes import evaluation\n", "lx_dtypes.evaluation"),
        ("from lx_dtypes.models import ledger as kb\n", "lx_dtypes.models.ledger"),
        ("from .. import interface\n", "lx_dtypes.models.interface"),
        ("from ..ledger.p_video import Pydantic\n", "lx_dtypes.models.ledger.p_video"),
        ("import lx_dtypes.stats.study as study\n", "lx_dtypes.stats.study"),
        (
            "import importlib\nimportlib.import_module('lx_dtypes.validation')\n",
            "lx_dtypes.validation",
        ),
        ("from importlib import import_module as load\nload('numpy')\n", "numpy"),
        (
            "import typing\nif not typing.TYPE_CHECKING:\n    import pandas\nelse:\n    import scipy\n",
            "pandas",
        ),
    ],
)
def test_equivalent_contract_runtime_imports_are_inventoried(
    tmp_path: Path, source: str, dependency: str
):
    write(tmp_path, "lx_dtypes/models/contracts/example.py", source)
    _, _, dependencies, _ = inventory(tmp_path)
    assert dependencies == {("lx_dtypes/models/contracts/example.py", dependency)}


def test_runtime_dependency_spelling_matches_reviewed_inventory(tmp_path: Path):
    write(
        tmp_path,
        "lx_dtypes/models/contracts/example.py",
        "from lx_dtypes.evaluation.electrical import align\n",
    )
    _, _, dependencies, _ = inventory(tmp_path)
    assert dependencies == {
        ("lx_dtypes/models/contracts/example.py", "lx_dtypes.evaluation.electrical")
    }


def test_extra_policy_and_framework_exceptions_require_review(tmp_path: Path):
    package = tmp_path / "lx_dtypes"
    package.mkdir()
    (package / "adapter.py").write_text(
        "from ninja import Schema\nfrom pydantic import ConfigDict\n"
        "class Adapter(Schema):\n    model_config = ConfigDict(extra='allow')\n"
    )
    findings = check(tmp_path, policy())
    assert any("Unreviewed extra-field exception" in finding for finding in findings)
    assert any("Unreviewed framework adapter" in finding for finding in findings)


@pytest.mark.parametrize(
    "source, policy_name",
    [
        ("class Open(Base):\n    model_config = {'extra': 'ignore'}\n", "ignore"),
        (
            (
                "from typing import ClassVar\nfrom pydantic import ConfigDict\n"
                "class Open(Base):\n    model_config: ClassVar[ConfigDict] = ConfigDict(extra='allow')\n"
            ),
            "allow",
        ),
        ("class Open(Base, extra='allow'):\n    pass\n", "allow"),
        ("class Open(Base):\n    class Config:\n        extra = 'ignore'\n", "ignore"),
        (
            (
                "from pydantic import ConfigDict, Extra\n"
                "class Open(Base):\n    model_config = ConfigDict(extra=Extra.allow)\n"
            ),
            "allow",
        ),
        (
            "import pydantic\nclass Open(Base):\n    model_config = pydantic.ConfigDict(extra=pydantic.Extra.ignore)\n",
            "ignore",
        ),
    ],
)
def test_equivalent_extra_field_policies_require_review(
    tmp_path: Path, source: str, policy_name: str
):
    write(tmp_path, "lx_dtypes/open.py", source)
    _, extras, _, _ = inventory(tmp_path)
    assert extras == {("lx_dtypes/open.py", "Open", policy_name)}


def test_closed_and_non_pydantic_configs_are_not_exceptions(tmp_path: Path):
    write(
        tmp_path,
        "lx_dtypes/closed.py",
        "class Closed(Base):\n    model_config = {'extra': 'forbid'}\n"
        "class Frame(DataFrameModel):\n    class Config:\n        coerce = True\n",
    )
    _, extras, _, _ = inventory(tmp_path)
    assert extras == set()


@pytest.mark.parametrize(
    "source, base",
    [
        ("import ninja\nclass Adapter(ninja.Schema):\n    pass\n", "ninja.Schema"),
        (
            "from ninja.schema import Schema\nclass Adapter(Schema):\n    pass\n",
            "ninja.Schema",
        ),
        (
            "from ninja import ModelSchema as MS\nclass Adapter(MS):\n    pass\n",
            "ninja.ModelSchema",
        ),
        (
            "from ninja.filter_schema import FilterSchema\nclass Adapter(FilterSchema):\n    pass\n",
            "ninja.FilterSchema",
        ),
        (
            (
                "from typing import TYPE_CHECKING\nfrom pydantic import BaseModel\n"
                "if TYPE_CHECKING:\n    Schema = BaseModel\nelse:\n    from ninja import Schema\n"
                "class Adapter(Schema):\n    pass\n"
            ),
            "ninja.Schema",
        ),
    ],
)
def test_equivalent_framework_bases_are_adapters(
    tmp_path: Path, source: str, base: str
):
    write(tmp_path, "lx_dtypes/adapter.py", source)
    unshared, _, _, frameworks = inventory(tmp_path)
    assert unshared == set()
    assert frameworks == {("lx_dtypes/adapter.py", "Adapter", base)}
