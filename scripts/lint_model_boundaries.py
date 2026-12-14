#!/usr/bin/env python3
"""Check shared model inheritance and reviewed contract dependency exceptions.

This is a static architecture check: it never imports application or model code.
The canonical inventory is docs/model-boundaries.yml, not a second model schema.
"""

from __future__ import annotations

import argparse
import ast
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

_RUNTIME_DEPENDENCIES = (
    "lx_dtypes.evaluation",
    "lx_dtypes.validation",
    "lx_dtypes.numeric_classification",
    "lx_dtypes.models.interface",
    "lx_dtypes.models.knowledge_base",
    "lx_dtypes.models.ledger",
    "lx_dtypes.terminology",
    "lx_dtypes.stats",
    "django",
    "ninja",
    "numpy",
    "pandas",
    "scipy",
    "torch",
    "cv2",
)


class ExtraException(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str
    policy: Literal["allow", "ignore"]
    models: list[str] = Field(min_length=1)
    reason: str = Field(min_length=1)


class DependencyException(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str
    dependencies: list[str] = Field(min_length=1)
    reason: str = Field(min_length=1)


class FrameworkAdapter(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str
    base: str
    models: list[str] = Field(min_length=1)
    reason: str = Field(min_length=1)


class BoundaryInventory(BaseModel):
    # Explanatory metadata is retained alongside the checked inventories.
    model_config = ConfigDict(extra="allow", strict=True)
    version: Literal[1]
    extra_field_exceptions: list[ExtraException]
    contract_runtime_dependencies: list[DependencyException]
    framework_adapters: list[FrameworkAdapter]


_PYDANTIC_BASES = frozenset(
    {
        "pydantic.BaseModel",
        "pydantic.main.BaseModel",
        "pydantic.RootModel",
        "pydantic.root_model.RootModel",
        "pydantic.v1.BaseModel",
        "pydantic.v1.main.BaseModel",
    }
)
_PYDANTIC_FACTORIES = frozenset({"pydantic.create_model", "pydantic.main.create_model"})
_PYDANTIC_DATACLASSES = frozenset(
    {"pydantic.dataclasses.dataclass", "pydantic.dataclasses"}
)
# Equivalent spellings are reported under the public name used by the inventory.
_FRAMEWORK_BASES = {
    "ninja.Schema": "ninja.Schema",
    "ninja.schema.Schema": "ninja.Schema",
    "ninja.ModelSchema": "ninja.ModelSchema",
    "ninja.orm.ModelSchema": "ninja.ModelSchema",
    "ninja.orm.metaclass.ModelSchema": "ninja.ModelSchema",
    "ninja.FilterSchema": "ninja.FilterSchema",
    "ninja.filter_schema.FilterSchema": "ninja.FilterSchema",
}
_EXTRA_ENUMS = frozenset({"pydantic.Extra", "pydantic.config.Extra"})
_EXTRA_POLICIES = frozenset({"allow", "ignore"})
_DYNAMIC_IMPORTS = frozenset({"importlib.import_module", "__import__"})
_SHARED_POLICY_MODULE = "lx_dtypes/models/model.py"
_CONTRACTS_PREFIX = "lx_dtypes/models/contracts/"


def _is_runtime_dependency(module: str) -> bool:
    return any(
        module == prefix or module.startswith(prefix + ".")
        for prefix in _RUNTIME_DEPENDENCIES
    )


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


class _ModuleScan(ast.NodeVisitor):
    """Collect every fact the checks need in one traversal of a module tree.

    Names are resolved after the walk so a binding is honoured wherever it
    appears in the file, without walking the tree a second time.
    """

    def __init__(self, package: str) -> None:
        self.package = package
        # Runtime bindings win over TYPE_CHECKING-only ones, which describe
        # what a type checker sees rather than the class actually inherited.
        self._runtime_bindings: dict[str, str | ast.expr] = {}
        self._static_bindings: dict[str, str | ast.expr] = {}
        self.classes: list[ast.ClassDef] = []
        self.calls: list[tuple[ast.Call, bool]] = []
        self.runtime_modules: list[str] = []
        self._runtime = True

    def _bind(self, name: str, target: str | ast.expr) -> None:
        bindings = self._runtime_bindings if self._runtime else self._static_bindings
        bindings[name] = target

    def _absolute(self, node: ast.ImportFrom) -> str:
        if not node.level:
            return node.module or ""
        parts = self.package.split(".")
        return ".".join(
            parts[: len(parts) - node.level + 1]
            + ([node.module] if node.module else [])
        )

    def visit_If(self, node: ast.If) -> None:
        negated = isinstance(node.test, ast.UnaryOp) and isinstance(
            node.test.op, ast.Not
        )
        test = node.test.operand if isinstance(node.test, ast.UnaryOp) else node.test
        if not _is_type_checking(test):
            self.generic_visit(node)
            return
        self.visit(node.test)
        outer = self._runtime
        for branch, runtime in ((node.body, negated), (node.orelse, not negated)):
            self._runtime = outer and runtime
            for child in branch:
                self.visit(child)
        self._runtime = outer

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.asname:
                self._bind(alias.asname, alias.name)
            else:
                head = alias.name.split(".", 1)[0]
                self._bind(head, head)
            if self._runtime:
                self.runtime_modules.append(alias.name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = self._absolute(node)
        for alias in node.names:
            qualified = f"{module}.{alias.name}" if module else alias.name
            if alias.name != "*":
                self._bind(alias.asname or alias.name, qualified)
            if not self._runtime:
                continue
            # Keep the module spelling when it is already a dependency so the
            # reviewed inventory stays stable; otherwise the imported name may
            # itself be the dependency (``from lx_dtypes import evaluation``).
            if _is_runtime_dependency(module) or alias.name == "*":
                self.runtime_modules.append(module)
            else:
                self.runtime_modules.append(qualified)

    def visit_Assign(self, node: ast.Assign) -> None:
        if isinstance(node.value, (ast.Name, ast.Attribute)):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self._bind(target.id, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if isinstance(node.target, ast.Name) and isinstance(
            node.value, (ast.Name, ast.Attribute)
        ):
            self._bind(node.target.id, node.value)
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.classes.append(node)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        self.calls.append((node, self._runtime))
        self.generic_visit(node)

    def qualify(self, expr: ast.expr, seen: frozenset[str] = frozenset()) -> str:
        """Return the dotted name an expression refers to, or an empty string."""
        if isinstance(expr, ast.Subscript):
            return self.qualify(expr.value, seen)
        if isinstance(expr, ast.Attribute):
            owner = self.qualify(expr.value, seen)
            return f"{owner}.{expr.attr}" if owner else ""
        if not isinstance(expr, ast.Name) or expr.id in seen:
            return ""
        target = self._runtime_bindings.get(
            expr.id, self._static_bindings.get(expr.id, expr.id)
        )
        if isinstance(target, str):
            return target
        return self.qualify(target, seen | {expr.id})


def _extra_policy(scan: _ModuleScan, value: ast.expr) -> str | None:
    if isinstance(value, ast.Constant) and value.value in _EXTRA_POLICIES:
        return str(value.value)
    if (
        isinstance(value, ast.Attribute)
        and value.attr in _EXTRA_POLICIES
        and scan.qualify(value.value) in _EXTRA_ENUMS
    ):
        return value.attr
    return None


def _config_options(value: ast.expr) -> list[tuple[str | None, ast.expr]]:
    if isinstance(value, ast.Call):
        return [(keyword.arg, keyword.value) for keyword in value.keywords]
    if isinstance(value, ast.Dict):
        return [
            (key.value, item)
            for key, item in zip(value.keys, value.values, strict=True)
            if isinstance(key, ast.Constant) and isinstance(key.value, str)
        ]
    return []


def _assigned(statement: ast.stmt, name: str) -> ast.expr | None:
    if isinstance(statement, ast.Assign) and any(
        isinstance(target, ast.Name) and target.id == name
        for target in statement.targets
    ):
        return statement.value
    if (
        isinstance(statement, ast.AnnAssign)
        and isinstance(statement.target, ast.Name)
        and statement.target.id == name
    ):
        return statement.value
    return None


def _class_extra_policies(scan: _ModuleScan, node: ast.ClassDef) -> set[str]:
    """Extra-field policies from model_config, class keywords or a legacy Config."""
    options: list[tuple[str | None, ast.expr]] = [
        (keyword.arg, keyword.value) for keyword in node.keywords
    ]
    for item in node.body:
        config = _assigned(item, "model_config")
        if config is not None:
            options.extend(_config_options(config))
        if isinstance(item, ast.ClassDef) and item.name == "Config":
            for statement in item.body:
                legacy = _assigned(statement, "extra")
                if legacy is not None:
                    options.append(("extra", legacy))
    return {
        policy
        for name, value in options
        if name == "extra" and (policy := _extra_policy(scan, value)) is not None
    }


def _constant_string(node: ast.Call) -> str | None:
    if node.args and isinstance(node.args[0], ast.Constant):
        value = node.args[0].value
        return value if isinstance(value, str) else None
    return None


def inventory(
    root: Path,
) -> tuple[
    set[str], set[tuple[str, str, str]], set[tuple[str, str]], set[tuple[str, str, str]]
]:
    unshared: set[str] = set()
    extras: set[tuple[str, str, str]] = set()
    dependencies: set[tuple[str, str]] = set()
    frameworks: set[tuple[str, str, str]] = set()
    for path in sorted((root / "lx_dtypes").rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        package = relative.removesuffix(".py").replace("/", ".").rsplit(".", 1)[0]
        scan = _ModuleScan(package)
        scan.visit(ast.parse(path.read_text(encoding="utf-8"), filename=relative))
        shared_module = relative == _SHARED_POLICY_MODULE

        for node in scan.classes:
            for base in node.bases:
                qualified = scan.qualify(base)
                if qualified in _PYDANTIC_BASES and not shared_module:
                    unshared.add(f"{relative}:{node.name}")
                if qualified in _FRAMEWORK_BASES:
                    frameworks.add((relative, node.name, _FRAMEWORK_BASES[qualified]))
            if not shared_module and any(
                scan.qualify(
                    decorator.func if isinstance(decorator, ast.Call) else decorator
                )
                in _PYDANTIC_DATACLASSES
                for decorator in node.decorator_list
            ):
                unshared.add(f"{relative}:{node.name}")
            for policy in _class_extra_policies(scan, node):
                extras.add((relative, node.name, policy))

        for call, _ in scan.calls:
            if shared_module or scan.qualify(call.func) not in _PYDANTIC_FACTORIES:
                continue
            base = next(
                (kw.value for kw in call.keywords if kw.arg == "__base__"), None
            )
            if base is None or scan.qualify(base) in _PYDANTIC_BASES:
                name = _constant_string(call) or f"<create_model:{call.lineno}>"
                unshared.add(f"{relative}:{name}")

        if not relative.startswith(_CONTRACTS_PREFIX):
            continue
        modules = list(scan.runtime_modules)
        modules.extend(
            module
            for call, runtime in scan.calls
            if runtime
            and scan.qualify(call.func) in _DYNAMIC_IMPORTS
            and (module := _constant_string(call)) is not None
        )
        dependencies.update(
            (relative, module) for module in modules if _is_runtime_dependency(module)
        )
    return unshared, extras, dependencies, frameworks


def check(root: Path, policy: BoundaryInventory) -> list[str]:
    unshared, extras, dependencies, frameworks = inventory(root)
    expected_extras = {
        (entry.path, model, entry.policy)
        for entry in policy.extra_field_exceptions
        for model in entry.models
    }
    expected_dependencies = {
        (entry.path, dependency)
        for entry in policy.contract_runtime_dependencies
        for dependency in entry.dependencies
    }
    expected_frameworks = {
        (entry.path, model, entry.base)
        for entry in policy.framework_adapters
        for model in entry.models
    }
    errors = [f"Model bypasses shared policy: {name}" for name in sorted(unshared)]
    for title, count, unique in (
        (
            "extra-field exception",
            sum(len(entry.models) for entry in policy.extra_field_exceptions),
            len(expected_extras),
        ),
        (
            "contract runtime dependency",
            sum(
                len(entry.dependencies)
                for entry in policy.contract_runtime_dependencies
            ),
            len(expected_dependencies),
        ),
        (
            "framework adapter",
            sum(len(entry.models) for entry in policy.framework_adapters),
            len(expected_frameworks),
        ),
    ):
        if count != unique:
            errors.append(f"Duplicate {title} in the reviewed inventory")
    for title, actual, expected in (
        ("extra-field exception", extras, expected_extras),
        ("contract runtime dependency", dependencies, expected_dependencies),
        ("framework adapter", frameworks, expected_frameworks),
    ):
        errors.extend(
            f"Unreviewed {title}: {item}" for item in sorted(actual - expected)
        )
        errors.extend(f"Stale {title}: {item}" for item in sorted(expected - actual))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report",
        action="store_true",
        help="Print observed exceptions without changing the reviewed inventory",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    if args.report:
        unshared, extras, dependencies, frameworks = inventory(root)
        print(
            yaml.safe_dump(
                {
                    "unshared_models": sorted(unshared),
                    "extra_field_exceptions": [list(item) for item in sorted(extras)],
                    "contract_runtime_dependencies": [
                        list(item) for item in sorted(dependencies)
                    ],
                    "framework_adapters": [list(item) for item in sorted(frameworks)],
                },
                sort_keys=False,
            )
        )
        return 0
    policy = BoundaryInventory.model_validate(
        yaml.safe_load((root / "docs/model-boundaries.yml").read_text(encoding="utf-8"))
    )
    errors = check(root, policy)
    for error in errors:
        print(error)
    if errors:
        return 1
    print(
        "Model boundaries: shared policies and reviewed dependency exceptions passed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
