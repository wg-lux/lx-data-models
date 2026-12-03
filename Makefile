# Repository shortcuts. Packaging checks live in lx_dtypes.scripts.release and
# scripts/verify_wheel.py; these targets only chain the canonical commands.
#
# Release flow (mirrors endoreg-db):
#   make package      clean, build a manylinux wheel with zig + the sdist, verify
#   make pypi-upload  verify again and upload this version's artifacts with twine

SHELL := /bin/sh

VERSION := $(shell sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -n 1)

UV ?= uv
MATURIN_BIN ?= $(UV) run maturin
TWINE_BIN ?= $(UV) run twine
PYPI_DIST_DIR ?= dist
# Separate from rust/target so native development builds are not reused.
PYPI_TARGET_DIR ?= target/package-manylinux2014
PYPI_COMPATIBILITY ?= manylinux2014
# An explicit target triple keeps zig from producing an empty platform tag.
ZIG_PLATFORM ?= x86_64-unknown-linux-gnu
PYPI_MATURIN_ARGS ?=
PYPI_TWINE_ARGS ?=
PYPI_REPOSITORY ?=
PYPI_REPOSITORY_URL ?=

ARTIFACTS := $(PYPI_DIST_DIR)/lx_dtypes-$(VERSION)-*.whl $(PYPI_DIST_DIR)/lx_dtypes-$(VERSION).tar.gz

.PHONY: help package clean-package pypi-wheel pypi-sdist pypi-verify pypi-upload

help:
	@echo "Targets (version $(VERSION)):"
	@echo "  package        Clean, build manylinux wheel + sdist, verify both"
	@echo "  clean-package  Remove only this version's artifacts from $(PYPI_DIST_DIR)/"
	@echo "  pypi-wheel     Build the wheel with maturin --zig ($(PYPI_COMPATIBILITY))"
	@echo "  pypi-sdist     Build the sdist with maturin"
	@echo "  pypi-verify    Release checks, PyPI platform tags, verify_wheel.py"
	@echo "  pypi-upload    Verify, then twine upload this version's artifacts"
	@echo ""
	@echo "Variables: PYPI_COMPATIBILITY ZIG_PLATFORM PYPI_MATURIN_ARGS"
	@echo "           PYPI_TWINE_ARGS PYPI_REPOSITORY PYPI_REPOSITORY_URL"

## Build the sdist and a portable wheel that bundles the lx_dtypes._rust_core
## extension (compiled from rust/Cargo.toml with the locked Cargo.lock), then
## verify both artifacts.
package: clean-package pypi-wheel pypi-sdist pypi-verify

## Remove only this version's artifacts so verification finds exactly one
## wheel and one sdist; older wheels stay available for verify_wheel --previous.
clean-package:
	rm -f $(ARTIFACTS)

## The devenv Rust linker override (clang) takes precedence over zig's
## manylinux linker, and _PYTHON_HOST_PLATFORM forces a plain linux_x86_64
## tag that PyPI rejects; unset both for the release build only.
pypi-wheel:
	@mkdir -p $(PYPI_DIST_DIR)
	unset _PYTHON_HOST_PLATFORM CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER; \
	$(MATURIN_BIN) build --release --locked \
		--zig \
		--compatibility $(PYPI_COMPATIBILITY) \
		--target $(ZIG_PLATFORM) \
		--target-dir "$(PYPI_TARGET_DIR)" \
		--out $(PYPI_DIST_DIR) $(PYPI_MATURIN_ARGS)

pypi-sdist:
	@mkdir -p $(PYPI_DIST_DIR)
	$(MATURIN_BIN) sdist --out $(PYPI_DIST_DIR)

pypi-verify:
	$(UV) run python -m lx_dtypes.scripts.release verify
	$(UV) run python scripts/verify_wheel.py $(PYPI_DIST_DIR)/lx_dtypes-$(VERSION)-*.whl

## Uploads only this version's artifacts, never a reused dist/* directory.
pypi-upload: pypi-verify
	@set -e; \
	args="$(PYPI_TWINE_ARGS)"; \
	if [ -n "$(PYPI_REPOSITORY)" ]; then args="$$args --repository $(PYPI_REPOSITORY)"; fi; \
	if [ -n "$(PYPI_REPOSITORY_URL)" ]; then args="$$args --repository-url $(PYPI_REPOSITORY_URL)"; fi; \
	echo "$(TWINE_BIN) upload $$args $(ARTIFACTS)"; \
	$(TWINE_BIN) upload $$args $(ARTIFACTS)
