# lx-data-models

[![PyPI](https://img.shields.io/pypi/v/lx-dtypes.svg)](https://pypi.org/project/lx-dtypes/)
[![Python](https://img.shields.io/pypi/pyversions/lx-dtypes.svg)](https://pypi.org/project/lx-dtypes/)
[![CI](https://github.com/wg-lux/lx-data-models/actions/workflows/ci.yml/badge.svg)](https://github.com/wg-lux/lx-data-models/actions/workflows/ci.yml)
[![Documentation](https://github.com/wg-lux/lx-data-models/actions/workflows/docs.yml/badge.svg)](https://github.com/wg-lux/lx-data-models/actions/workflows/docs.yml)
[![codecov](https://codecov.io/github/wg-lux/lx-data-models/graph/badge.svg?token=132HVE8KSF)](https://codecov.io/github/wg-lux/lx-data-models)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

`lx-dtypes` provides typed models for clinical research data. It checks data
against study rules and versioned medical terminology. Applications can collect
validation findings during data capture and validate records before storage or
exchange. The package also supports FHIR conversion and Django integration.

> [!IMPORTANT]
> This project is research software. It is not a medical device and must not be
> used as the sole basis for clinical decisions.

## Highlights

- Reusable models for terminology, patient records, reports, and host integration.
- Shared model policies and an explicit contract/evaluation boundary.
- Versioned YAML knowledge bases with deterministic loading.
- Report-template checks for structure, coverage, and captured data.
- FHIR clinical data and terminology conversion.
- Type, test, and documentation checks in CI.

The package is in **alpha**. We aim to keep public imports stable. Releases
before `1.0` may include documented breaking changes.

## Installation

Use CPython 3.12. If you're working on the repository, start with the
[development setup](CONTRIBUTING.md#getting-started). To try the published
package on Linux or macOS, create a virtual environment in a new directory.

Check the [PyPI files](https://pypi.org/project/lx-dtypes/#files) for a wheel
that matches your platform. For example, [0.9.3](https://pypi.org/project/lx-dtypes/0.9.3/#files)
has a manylinux x86-64 wheel and a source archive. When pip builds from source,
install Rust, Cargo and a C linker first.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install lx-dtypes
```

## Quick start

Create a local package of definitions from a working example:

```sh
lx-dtypes-package init my_terminology
# Edit my_terminology/data/records.yml in a text editor.
lx-dtypes-package check my_terminology
```

The check prints the package name and version followed by
`passed package validation.` To create a study preset with an example centre,
validate it and export a ZIP, run these commands in the same directory.

```sh
lx-dtypes-package init my_study --kind study
lx-dtypes-package check my_study --shipped
lx-dtypes-package export my_study my_study.zip --bundle-shipped
```

`--shipped` resolves dependencies from the installed catalog.
`--bundle-shipped` includes the required releases in the ZIP. See the
[first-package guide](docs/guides/dtypes-package-structure.md#start-here-your-first-study-package)
for editing and registration.

### Validate a study setup in Python

Validate a study setup without raising for invalid input. A study setup is a
standalone YAML document that defines the datasets and cohorts of one research
project; see
[Dataset and live-cohort setup templates](docs/guides/knowledge-base-authoring.md#dataset-and-live-cohort-setup-templates).

```python
from lx_dtypes.models.contracts.study_setup import StudySetupDefinition
from lx_dtypes.evaluation import validate_contract

result = validate_contract(
    StudySetupDefinition, {"schema_version": "1.0"}, language="en"
)
for issue in result.report.issues:
    print(issue.code, issue.path, issue.message)
# contract.missing ('definition_id',) A required field is missing.
# contract.missing ('definition_version',) A required field is missing.

# result.value contains the typed model only when the contract is valid.
```

Validation messages are German by default; pass `language="en"` for English.
Issue codes and paths do not depend on the language. See
[message language](docs/guides/cross-layer-validation.md#advisory-validation-during-data-capture).

For ledger data, `assess_examination(knowledge_base, payload,
template_name="...")` checks terminology provenance and applies the selected
template's study rules. Findings are advisory; the host decides when to require
correction. See the [cross-layer validation guide](docs/guides/cross-layer-validation.md)
for error codes, evaluation status, and strict persistence boundaries.

### Load a shipped knowledge base

```python
from lx_dtypes import load_knowledge_base

knowledge_base = load_knowledge_base("report_template_examples")

print(knowledge_base.config.knowledge_base_identity)
print(sorted(knowledge_base.report_template))
```

### Optional host deployment

Registry-backed deployments require an exact module version. The
[knowledge-base authoring guide](docs/guides/knowledge-base-authoring.md)
explains versioning and deployment.

Provision the packaged catalog before starting a registry-backed host:

```bash
export LX_DTYPES_KB_REGISTRY=/var/lib/my-host/terminology/registry.json
lx-dtypes-kb-registry bootstrap
```

The command exits nonzero if the registry is invalid or a packaged identity
cannot load. Hosts must treat that failure as a startup blocker.

## Documentation

Follow the [reader roadmap](docs/index.md#reader-roadmap) from the model overview
to a working example, then choose terminology, reporting, or application
integration. You can start with the topic that fits your work.

From a [development checkout](CONTRIBUTING.md#documentation-workflow) with
the documentation dependencies installed, build the local site with
`uv run make -C docs html` and open `docs/_build/html/index.html`.

## Development

Questions, documentation fixes, synthetic examples, and code changes are useful
ways to contribute. Start with [CONTRIBUTING.md](CONTRIBUTING.md) for setup,
checks, and pull requests. See [CHANGELOG.md](CHANGELOG.md) for release notes
and [SECURITY.md](SECURITY.md) for vulnerability reporting. Maintainers can
follow the [release checklist](CONTRIBUTING.md#release-checklist) to run the
[publish workflow](.github/workflows/publish.yml).

For scoped repository navigation, start at [structure.yml](structure.yml) and
follow the [agent context guide](docs/agent_context.md).

## License and citation

Distributed under the [MIT License](LICENSE). If you use `lx-dtypes` in
published work, cite the project using [CITATION.cff](CITATION.cff).
