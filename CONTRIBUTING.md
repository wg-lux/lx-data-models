# Contributing to lx-data-models

You can help through questions, domain feedback, documentation, examples, tests,
or code. This guide covers setup, review, and releases.

## Choose a starting point

1. Follow the [reader roadmap](docs/index.md#reader-roadmap) to explore the package.
2. Try an example with synthetic data. Report unclear steps or unexpected results
   in the [issue tracker](https://github.com/wg-lux/lx-data-models/issues).
3. Choose a small fix. For larger changes, open an issue to discuss scope and
   compatibility with maintainers.
4. Submit a focused pull request with your changes and verification results.

You can suggest a documentation correction without setting up Python. Use the
environment below to run examples, build documentation, or change code.

## Code of Conduct

Please be respectful and constructive in all interactions. The project does not
currently publish a separate code of conduct; maintainers may moderate
participation to keep the community safe and productive.

## Getting Started

1. **Fork and clone** the repository. Replace `YOUR-USERNAME` with your GitHub
   username and choose a [topic branch](BRANCHING.md#everyday-changes).

   ```bash
   git clone https://github.com/YOUR-USERNAME/lx-data-models.git
   cd lx-data-models
   git remote add upstream https://github.com/wg-lux/lx-data-models.git
   git fetch upstream
   git switch --no-track -c docs/first-example upstream/prototype
   ```

2. **Install the development environment** with Python 3.12, `uv`, Rust,
   and a C linker on Linux or macOS.

   ```bash
   uv sync --locked --extra dev
   ```

   With Nix/devenv, run `direnv allow` followed by
   `devenv tasks run agent:sync`. This explicitly installs the locked development
   and documentation dependencies. Shell entry and reload reuse the existing
   environment; sync only when no tests or workers are using it.

3. **Check your setup** from the repository root.

   ```bash
   uv run python scripts/lint_structure.py
   uv run pytest tests/test_structure.py -q -n 0
   ```

4. **Update your topic branch** as work lands on `prototype`.

   ```bash
   git fetch upstream
   git rebase upstream/prototype
   ```

## Development Workflow

- **Style**: Run `uv run ruff format --check lx_dtypes tests` and
  `uv run ruff check lx_dtypes tests`. Use 88-character lines.
- **Types**: Run `uv run pyright` for code changes.
- **Tests**: Run focused tests while developing. CI runs the full suite with a
  70% coverage threshold.
- **Docs**: Update the guides and docstrings when APIs or behavior change.
  Build changed documentation before opening a pull request.
- **Commits**: Keep each change focused and use a descriptive title.

### Native performance checks

After a locked development sync, run the benchmark on an idle machine.

```bash
uv run python scripts/benchmark_native.py --sizes 1 100 10000 --repeats 5
```

Save stdout as JSON for each build. Compare matching `median_ms` entries on
the same machine and Python version, then inspect `samples_ms` for noise.
Each sample measures a complete workload after a warmup. The script checks
catalog digests, exact clock offsets and batch equality with scalar results.
The `batch` timings include preparing the rules. The `prepared` timings reuse
one validated classifier across batches.
Use `--scalar-only` for older wheels without batch classification. Timing
differences are advisory. For graph workloads use
`uv run python scripts/benchmark_graph_resolution.py`.

### Package Boundary Rules

Use public package imports in consuming applications. Keep fixtures and example
scripts in development workflows. Write generated examples to
`temp/generated_exports/` and test output to `tmp_path`. Keep fixtures synthetic
and free of patient data, credentials, and machine-local paths.

See the [package boundary guide](docs/guides/package_boundary.md) for the full
contract. Before authoring terminology YAML, read the
[package structure guide](docs/guides/dtypes-package-structure.md).

### Changing Shipped Terminology

Published `module@version` releases in `lx_dtypes/data/` never change in place.
Check the catalog with `uv run python scripts/kb_catalog.py status`, and publish
changes with `uv run python scripts/kb_catalog.py new-version <module> <next-version>`.
See [Terminology releases](docs/guides/terminology-releases.md) for the workflow
and a reference of integrity errors.

To register the currently installed example module in a local registry, run

```bash
uv run lx-dtypes-kb-registry add-current registry.json --module report_template_examples
```

## Pre-commit Hooks (optional but recommended)

```bash
uv run pre-commit install
uv run pre-commit run --all-files
```

The hooks run Ruff, sync the lockfile and check context manifests, knowledge-base
YAML and model boundaries. Review any edits before committing. CI also runs
Pyright and pytest.

## Documentation Workflow

The development environment includes the documentation dependencies.

1. Edit the existing guide for the topic. Keep sentences short and link to
   detailed contracts instead of repeating them. Give new guides a clear owner
   and topic.
2. Build the site and check links:
   ```bash
   uv run make -C docs html
   uv run make -C docs linkcheck
   ```
3. Keep generated files under `docs/_build/` out of version control.

## Submitting Changes

1. Run the checks relevant to your change. For code changes:
   ```bash
   uv run ruff check lx_dtypes tests
   uv run pyright
   uv run pytest tests -q --cov=lx_dtypes
   ```
   For every change, validate the repository context:
   ```bash
   uv run python scripts/lint_structure.py
   ```
2. Update `CHANGELOG.md` under `Unreleased` for user-visible changes.
3. Push your branch and open a pull request against `wg-lux:prototype`. See the
   [branching strategy](BRANCHING.md).
4. Describe the problem, resulting behavior, and checks run in the PR template.
   Include any failures or checks you could not run.
5. Work with reviewers to resolve feedback.

## Release Checklist

Maturin builds the native extension from the Rust sources included in the
source distribution. Wheels include the compiled extension, `lx_dtypes/` and
the compatibility module `lx_kb_lint.py`. Packaged terminology, setup templates,
migrations and `py.typed` remain part of the library.

1. Run the quality checks above and confirm `CHANGELOG.md` describes the release.
2. Set the intended version in every release file:
   ```bash
   uv run lx-dtypes-release prepare X.Y.Z
   ```
   This updates `pyproject.toml`, `CITATION.cff` (version and
   `date-released`, today unless you pass `--release-date YYYY-MM-DD`), and
   `uv.lock`. It renames an `## [Unreleased]` section of `CHANGELOG.md` to the
   new version but never writes release notes for you. Knowledge-base module
   versions are independent and stay unchanged. Check consistency at any time
   with `uv run lx-dtypes-release check-version`; the test suite runs the same
   check.
3. Build and validate the artifacts:
   ```bash
   uv run lx-dtypes-release build
   ```
   This checks archive boundaries, migration and terminology integrity, report
   templates, and metadata. CI runs the same checks before release. Only use the
   two artifacts for the intended version; `dist/` can contain older builds.
4. Merge the reviewed release pull request into `prototype`. Wait for the
   daily promotion, or run the `Daily promotion` workflow by hand, until `main`
   contains it ([BRANCHING.md](BRANCHING.md#releases)). Tag the commit `main`
   points to with `vX.Y.Z` and push the tag. Publish its GitHub release to
   trigger the [Publish workflow](.github/workflows/publish.yml).
5. Verify the source distribution and CPython 3.12 wheels for Linux and macOS
   on x86-64 and ARM64 reached TestPyPI and PyPI. Manual runs build and check
   the artifacts with an optional TestPyPI upload.

## Need Help?

Open an issue on GitHub or contact the maintainers listed in `pyproject.toml`.
Include the step you tried, your expected result, and a synthetic example when
reporting a problem.
