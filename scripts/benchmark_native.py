"""Measure checked workloads on an installed lx-dtypes build. Emit JSON on stdout."""

import argparse
import json
import platform
from collections.abc import Callable
from fractions import Fraction
from importlib.metadata import version
from pathlib import Path
from statistics import median
from timeit import repeat

from lx_dtypes.evaluation import numeric
from lx_dtypes.knowledge_bases import (
    get_packaged_knowledge_base,
    knowledge_base_content_sha256,
    list_packaged_knowledge_bases,
)
from lx_dtypes.models.contracts.numeric_classification import NumericMeasurement
from lx_dtypes.models.contracts.time import PtsTimestamp, TimeOffset


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[1, 100, 10_000])
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument(
        "--scalar-only",
        action="store_true",
        help="Support builds predating batch classification",
    )
    args = parser.parse_args()
    if args.repeats < 1 or any(size < 1 or size > 100_000 for size in args.sizes):
        parser.error("use positive repeats and sizes from 1 to 100000")

    timings: dict[str, list[float]] = {}

    def measure[T](
        name: str, operation: Callable[[], T], expected: T | None = None, loops: int = 1
    ) -> T:
        result = operation()
        if expected is not None and result != expected:
            raise ValueError(f"{name} produced unexpected results")
        seconds = repeat(operation, number=loops, repeat=args.repeats)
        timings[name] = [s * 1_000 / loops for s in seconds]
        return result

    catalog = list_packaged_knowledge_bases()
    roots = [item.resource_directory() for item in catalog]
    measure(
        "catalog_digests",
        lambda: [knowledge_base_content_sha256(root) for root in roots],
        [item.content_sha256 for item in catalog],
    )

    package = get_packaged_knowledge_base("polyp_size_category", "2.0.0")
    directory = package.resource_directory()
    if not isinstance(directory, Path):
        raise ValueError("use an unpacked wheel or an editable installation")
    rules = numeric.read_rules(directory / "numeric_rules.yml")
    start = PtsTimestamp(
        clock_id="video", ticks=1, time_base_num=1, time_base_den=90000
    )
    classifier = None if args.scalar_only else numeric.NumericClassifier(rules)
    for count in args.sizes:
        offsets = [
            TimeOffset(reference=start, target=start.model_copy(update={"ticks": i}))
            for i in range(count)
        ]
        measure(
            f"offsets/{count}",
            lambda: [offset.offset_seconds for offset in offsets],
            [Fraction(i - 1, 90000) for i in range(count)],
            max(1, 1000 // count),
        )
        measurements = [
            NumericMeasurement(
                observation_id=str(i),
                source_knowledge_base=rules.knowledge_base,
                descriptor=rules.input_descriptor,
                value=float(1 + i % 25),
                unit=rules.unit,
            )
            for i in range(count)
        ]

        loops = max(1, 100 // count)
        expected = measure(
            f"scalar/{count}",
            lambda: [numeric.classify_measurement(m, rules) for m in measurements],
            loops=loops,
        )
        if classifier is not None:
            measure(
                f"batch/{count}",
                lambda: numeric.classify_measurements(measurements, rules),
                expected,
                loops,
            )
            measure(
                f"prepared/{count}",
                lambda: classifier.classify_many(measurements),
                expected,
                loops,
            )

    print(
        json.dumps(
            {
                "lx_dtypes": version("lx-dtypes"),
                "python": platform.python_version(),
                "platform": platform.platform(),
                "catalog_size": len(roots),
                "median_ms": {
                    name: median(samples) for name, samples in timings.items()
                },
                "samples_ms": timings,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
