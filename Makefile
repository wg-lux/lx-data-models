# Repository shortcuts. Packaging logic lives in lx_dtypes.scripts.release and
# scripts/verify_wheel.py; these targets only chain the canonical commands.

VERSION := $(shell sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -n 1)

.PHONY: package clean-package

## Build the sdist and a wheel that bundles the lx_dtypes._rust_core extension
## (compiled by maturin from rust/Cargo.toml with the locked Cargo.lock), then
## verify both artifacts the same way CI does.
package: clean-package
	MATURIN_PEP517_ARGS=--locked uv run python -m lx_dtypes.scripts.release build
	uv run python scripts/verify_wheel.py dist/lx_dtypes-$(VERSION)-*.whl

## Remove only this version's artifacts so release build finds exactly one
## wheel and one sdist; older wheels stay available for verify_wheel --previous.
clean-package:
	rm -f dist/lx_dtypes-$(VERSION)-*.whl dist/lx_dtypes-$(VERSION).tar.gz
