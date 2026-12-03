"""Start and check a local lx-dtypes package."""

from __future__ import annotations

import argparse
import re
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path

from lx_dtypes.models.contracts.package_kind import PackageKind
from lx_dtypes.models.knowledge_base import KB_MODELS
from lx_dtypes.models.knowledge_base.center.center_employee_list import (
    CenterEmployeeList,
)
from lx_dtypes.models.knowledge_base.examination import Examination
from lx_dtypes.models.knowledge_base.study_preset import StudyPreset
from lx_dtypes.models.ledger.center.Pydantic import Center
from lx_dtypes.models.ledger.examiner.Pydantic import Examiner
from lx_dtypes.packages import create_package, export_package, load_package

_STARTER_RECORDS = "data/records.yml"
# Kinds with a synthetic starter; report templates need terminology to build on.
_STARTER_KINDS = (
    PackageKind.terminology,
    PackageKind.study,
    PackageKind.application_data,
)


def _start_package(directory: Path, kind: PackageKind) -> Path:
    name = re.sub(r"[^a-z0-9]+", "_", directory.absolute().name.lower()).strip("_")
    if not name:
        raise ValueError("Choose a folder name containing a letter A–Z or a digit.")
    record: KB_MODELS
    if kind is PackageKind.study:
        record = StudyPreset(
            name="example_study",
            name_de="Beispielstudie",
            name_en="Example study",
            centers=[Center(name="example_center")],
        )
    elif kind is PackageKind.application_data:
        record = CenterEmployeeList(
            name="example_staff",
            name_de="Beispielpersonal",
            name_en="Example staff",
            examiners=[
                Examiner(
                    center="example_center",
                    first_name="Example",
                    last_name="Clinician",
                )
            ],
        )
    elif kind is PackageKind.terminology:
        record = Examination(
            name="example_examination",
            name_de="Beispieluntersuchung",
            name_en="Example examination",
        )
    else:
        raise ValueError(f"No starter exists for {kind.value} packages.")
    return create_package(
        directory,
        name=name,
        version="1.0.0",
        records=[record],
        package_kind=kind,
        records_path=_STARTER_RECORDS,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create a folder with a synthetic example.")
    init.add_argument("directory", type=Path, help="New package folder.")
    init.add_argument(
        "--kind",
        choices=tuple(kind.value for kind in _STARTER_KINDS),
        default=PackageKind.terminology.value,
        help="Starter to create (default: terminology).",
    )
    check = commands.add_parser("check", help="Validate a package and its references.")
    check.add_argument(
        "path", nargs="?", type=Path, default=Path("."), help="Folder or config.yaml."
    )
    export = commands.add_parser(
        "export", help="Create a ZIP for upload or distribution."
    )
    export.add_argument("path", type=Path, help="Folder or config.yaml.")
    export.add_argument("output", type=Path, help="New ZIP file.")
    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            manifest = _start_package(args.directory, PackageKind(args.kind))
            print(
                f"Edit the synthetic example in {manifest.parent / _STARTER_RECORDS}."
            )
            command = shlex.join(["lx-dtypes-package", "check", str(manifest.parent)])
            print(f"Check your changes with {command}")
        else:
            manifest = args.path
            if manifest.name != "config.yaml":
                manifest /= "config.yaml"
            if args.command == "export":
                print(export_package(manifest, args.output))
                return 0
            kb = load_package(manifest)
            print(f"{kb.config.name}@{kb.config.version} passed package validation.")
    except FileExistsError as exc:
        print(
            f"Choose a new destination. {exc.filename or exc} already exists.",
            file=sys.stderr,
        )
        return 1
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
