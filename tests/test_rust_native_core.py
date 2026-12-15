"""Run the native ``rust/`` Cargo test suite as part of the pytest lane.

Each Cargo test target (the library unit tests and every integration test file
under ``rust/tests``) becomes one pytest item, so ``uv run pytest`` covers the
Python and Rust suites with a single command. Deselect the native lane with
``-m "not rust"`` when testing an installed wheel without a Rust toolchain.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.rust

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
CARGO_MANIFEST = REPOSITORY_ROOT / "rust" / "Cargo.toml"
CARGO_BASE_COMMAND = ("test", "--locked", "--manifest-path", str(CARGO_MANIFEST))

INTEGRATION_TARGETS = sorted(
    path.stem for path in (CARGO_MANIFEST.parent / "tests").glob("*.rs")
)
CARGO_TARGETS: list[tuple[str, ...]] = [("--lib",)] + [
    ("--test", target) for target in INTEGRATION_TARGETS
]


def _target_id(target: tuple[str, ...]) -> str:
    return "lib" if target == ("--lib",) else target[1]


def _run_cargo(cargo: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [cargo, *CARGO_BASE_COMMAND, *arguments],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="module")
def cargo() -> str:
    """Resolve Cargo and compile every test target once for this module."""
    executable = shutil.which("cargo")
    if executable is None:
        pytest.fail(
            "cargo is required for the native test lane. Enter the devenv shell, "
            'or deselect it explicitly with -m "not rust".'
        )
    build = _run_cargo(executable, "--no-run")
    if build.returncode != 0:
        pytest.fail(f"Building the Rust tests failed:\n{build.stdout}\n{build.stderr}")
    return executable


def test_rust_targets_are_discovered() -> None:
    assert INTEGRATION_TARGETS, "No Rust integration tests found under rust/tests"


@pytest.mark.parametrize("target", CARGO_TARGETS, ids=_target_id)
def test_cargo_target(cargo: str, target: tuple[str, ...]) -> None:
    result = _run_cargo(cargo, *target)
    assert result.returncode == 0, (
        f"cargo test {' '.join(target)} failed:\n{result.stdout}\n{result.stderr}"
    )
