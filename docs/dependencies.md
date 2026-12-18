# Distribution dependencies

The lx_dtypes maintainers own this inventory of the source checkout.
The published 0.9.3 wheel still requires `icecream`, `python-ffmpeg`,
`scikit-learn` and several typing packages at runtime.
Check `pyproject.toml`, `uv.lock`
and `rust/Cargo.lock` when changing the distribution. The wheel column records
a universal Python wheel or a Linux x86-64 wheel compatible with CPython 3.12
in the lock. Other platforms and current publication are unverified. Licenses
summarize the installed distributions' metadata and Cargo manifests. Development
tool versions can differ from the lock. Check bundled libraries separately.

| Artifact | Open source | Wheel evidence | Model weights |
| --- | --- | --- | --- |
| lx-dtypes | Yes, MIT | Local 0.9.2 manylinux2014 x86-64 wheel for CPython 3.12, built before dependency cleanup | No model weights declared or found in the wheel |
| lx-dtypes-core | Yes, MIT | Native extension packaged with lx-dtypes | None |

## Python runtime

| Direct dependencies | Open source and license | Locked wheel |
| --- | --- | --- |
| bibtexparser 1.4.4 | Yes, LGPLv3 or BSD | Source archive only |
| django, pandas | Yes, BSD-3-Clause | Universal for Django, Linux for pandas |
| django-ninja, django-stubs-ext, openpyxl, pandera (pandas and io), platformdirs, pydantic, tomli-w | Yes, MIT | Universal |
| pyyaml | Yes, MIT | Linux |
| numpy | Yes, BSD-3-Clause, 0BSD, MIT, Zlib and CC0-1.0 | Linux |
| scipy | Yes, BSD with bundled notices | Linux |
| requests | Yes, Apache-2.0 | Universal |
| hl7 | Yes, BSD | Universal |
| defusedxml | Yes, PSF | Universal |

The statistics modules use SciPy and NumPy directly. The video test helper
calls the FFmpeg executable. It needs no Python FFmpeg wrapper. Use the base
install for consumers and add the dev extra for type checking. The Nix
expression also provides OpenCV and external tools separately.

For a Linux x86-64 CPython 3.12 base install, the 0.9.3 release lock
lists 53 dependencies and the checkout lock lists 34, excluding
lx-dtypes itself. The 19 displaced packages account for about 24.7 MiB
of compressed wheels by matching the earlier lock against local Python
wheel tags. Existing caches and shared installations can change actual
disk savings. Development installs still include the typing stack.

## Development, documentation and builds

| Direct dependencies | Open source and license | Locked wheel |
| --- | --- | --- |
| django-stubs, pandera (mypy), build, flake8, pip, pre-commit, pytest, pytest-cov, pytest-env, pytest-mypy-plugins, pytest-xdist, pyright, radon, vulture | Yes, MIT | Universal |
| linkify-it-py, myst-parser, sphinx-autodoc-typehints, sphinx-copybutton, furo | Yes, MIT | Universal |
| pandas-stubs, xlrd, pytest-django, sphinx | Yes, BSD family | Universal |
| types-pyyaml, types-defusedxml, twine | Yes, Apache-2.0 | Universal |
| pylint | Yes, GPL-2.0-or-later | Universal |
| mypy, ruff, ziglang | Yes, MIT | Linux |
| maturin | Yes, MIT or Apache-2.0 | Linux |
| opencv-python-headless | Yes, Apache-2.0 with bundled notices | Linux |

## Native dependencies

| Direct crates | Open source and license | Distribution |
| --- | --- | --- |
| num-bigint, num-rational, regex, serde, serde_json, sha2, yaml-rust2 | Yes, MIT or Apache-2.0 | Compiled into the extension |
| libc, pyo3 | Yes, MIT or Apache-2.0 | Unix and Python feature respectively |
| schemars | Yes, MIT | Compiled into the extension |
