# Structure of a valid lx-dtypes package

This is the canonical structural guide for humans and agents authoring versioned
lx-dtypes terminology packages, including endoreg-db presets. It is maintained
by the lx_dtypes maintainers. The executable example is under
`docs/examples/dtypes_packages/training_preset/`; all its records are synthetic
and must not be treated as clinical defaults.

For publishing and deployment, see [Knowledge-Base Authoring](knowledge-base-authoring.md).
For application boundaries, see [Package Boundary Guide](package_boundary.md).

## Start here: your first study package

A study preset describes how a host sets up a study. Patient observations
are entered in the host application's ledger.

1. With `lx-dtypes` installed, create a starter in a new folder:

   ```sh
   lx-dtypes-package init my_study --kind study
   ```

2. Open `my_study/data/records.yml` in a text editor. Start by changing the
   example centre's `name` under `centers`. The generated `config.yaml`
   already gives the package a name and an initial version.
3. Check your edits:

   ```sh
   lx-dtypes-package check my_study
   ```

   If a check fails, use the file and line in the message to find the edit,
   then run the same command again.
4. To use terminology shipped with lx-dtypes, name the module in
   `my_study/config.yaml` and the exact release in the preset's
   `study_metadata`:

   ```yaml
   # config.yaml
   depends_on:
   - lx_examinations
   ```

   ```yaml
   # data/records.yml, inside the study_preset record
   study_metadata:
     terminology_requirements:
     - module: lx_examinations
       version: 0.1.0
     inclusion_criteria:
     - name: colonoscopies
       concepts:
       - {module: lx_examinations, version: 0.1.0, kind: examination, name: colonoscopy}
   ```

   Then check against the shipped releases:

   ```sh
   lx-dtypes-package check my_study --shipped
   ```

   `--shipped` uses one shipped release per module: the version named in
   `terminology_requirements`, otherwise the shipped default. A version that
   is not shipped fails the check. Without the flag, a shipped dependency is
   reported as unresolved, with a hint to rerun with `--shipped`. To list the
   shipped modules and versions:

   ```sh
   python -c "from lx_dtypes.knowledge_bases import list_packaged_knowledge_bases as l; [print(k.module_name, k.version, k.package_kind, 'default' if k.default else '') for k in l()]"
   ```

   For terminology in your own folders, pass each folder with
   `--input-dir PATH` (repeatable) instead.

   To list the examination and finding names you can use with one shipped
   release, save this script as `list_concepts.py` and run
   `python list_concepts.py | head -20`. Change `module` and `version` to the
   release you need. The list includes concepts from the release's own
   dependencies, because a reference to `lx_examinations@0.1.0` may name any
   examination or finding that this release or its dependencies define. The
   full list for `lx_examinations` `0.1.0` has about one hundred lines, hence
   `head`.

   ```python
   from lx_dtypes import load_knowledge_base
   from lx_dtypes.knowledge_bases import get_packaged_knowledge_base

   module, version = "lx_examinations", "0.1.0"
   release = get_packaged_knowledge_base(module, version)
   kb = load_knowledge_base(
       module, version=version, input_dirs=[release.installed_data_root()]
   )
   for name in sorted(kb.examination):
       print("examination", name)
   for name in sorted(kb.finding):
       print("finding", name)
   ```

   For this release the output starts with `examination colonoscopy`,
   `examination endoscopic_ultrasound` and `examination ercp`, followed by
   the finding names.

Run `lx-dtypes-package init my_terminology` for a terminology example with an
examination instead, or `lx-dtypes-package init my_staff --kind application_data`
for an application-data example with a center employee list. You can generate
and check these examples locally with just the installed package.

A study package is a versioned folder of YAML definitions. It describes what
your registry study records and which terminology or validation rules apply.
Each participating centre can store the same approved package in its own
location. Package identity is its **name and version**, not its installation
path.

| You want to… | Use |
| --- | --- |
| Define terminology, examinations, report templates, or validation rules | A package with `config.yaml` and selected `.yml` records |
| Store packages in a location chosen by your application | `TerminologyService` with an explicit registry path and `register_local()` |
| Upload a portable package through lx-annotate | The terminology ZIP upload workflow; selection is a separate step |
| Choose a centre and approved packages for endoreg-db | A deployment setup `.yml` document; see “Deployment setup v2” below |
| Define datasets or cohorts | A separate `StudySetupDefinition` document |
| Check patient observations without interrupting capture | The [advisory validation API](cross-layer-validation.md#advisory-validation-during-data-capture) |

### Register a package for a host application

For the study using `lx_examinations` above, build a self-contained ZIP
for the host's terminology upload.

```sh
lx-dtypes-package export my_study my_study.zip --bundle-shipped
```

`--bundle-shipped` selects the same releases as `check --shipped` and copies
the required modules and their dependencies into the ZIP. Use a new output
path outside the study folder. For a study without shipped dependencies,
omit the flag. Add `--input-dir PATH` for dependencies in your own folders.

Use `export --shipped` only when the recipient supplies the shipped releases
during validation. This smaller archive omits those releases. LX-Annotate
validates each upload in isolation, even when the site already has the exact
versions registered.

Have the study owner review the real definitions before publishing the package.
Ask the host administrator to register and select the approved version and, where
needed, project it into the application. The example below uses
`my_study@1.0.0`, the identity generated by the starter above.

With `lx-dtypes` installed in the host's Python environment, run this command,
replacing both absolute paths with your own locations:

```sh
lx-dtypes-kb-registry register-local /srv/register-study/terminology/registry.json \
  --module my_study --version 1.0.0 \
  --input-dir /srv/register-study/packages/my_study
```

The command validates the exact identity and its selected files before updating
the registry. It prints the registered identity with `is_active: false` for a
new registration and exits with status `0`. Repeating the same registration is
safe. Invalid data, missing dependencies, or an identity already registered at
another location fail with a nonzero status. Existing registrations and active
selection are preserved. Registration does **not** copy or modify your package,
create database rows, or hydrate the shipped catalogue.

For a package with dependencies, repeat `--input-dir` for their source roots,
or select one release tree containing all required modules. Avoid a broad parent
directory containing several releases of the same module. Every process using
the registry must be able to read the registered paths.

## Create, load, and validate from Python

Use `lx_dtypes.packages` for authoring against the core contracts. It uses the
same quality gate as `ok`: the runtime model registry, manifest/dependency
resolver, canonical concept graph, and report-template readiness engine.
Optional examination examples go through `assess_examination`, which parses
the ledger model and checks its terminology identity, admissibility, and
selected template rules.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from lx_dtypes.models.knowledge_base.examination import Examination
from lx_dtypes.packages import create_package, load_package, validate_package

with TemporaryDirectory() as directory:
    manifest = create_package(
        Path(directory) / "training_terminology",
        name="training_terminology",
        version="1.0.0",
        records=[Examination(
            name="training_examination",
            name_de="Schulungsuntersuchung",
            name_en="Training examination",
        )],
    )
    kb = load_package(manifest)
    result = validate_package(manifest, examinations=[{
        "patient": "synthetic_patient",
        "examination": "training_examination",
        **kb.config.knowledge_base_identity.model_dump(),
    }], language="en")
    assert result.ok
```

`create_package` writes `config.yaml` and native-list `records.yml` from registered
Pydantic models. It checks staged output before making the destination available,
cleans failed staging, and refuses existing destinations. Omit `records` to
start an empty terminology package. For reporting or study packages, create
terminology first and pass its module name through `depends_on`; dependencies
must be available in the enclosing module tree. Never mix clinical definitions
with report-template or study-preset records.

`validate_package` returns source-located authoring `issues`, the loaded
`knowledge_base`, and examination reports in input order. Authoring errors or
warnings make `ok` false and skip examination assessment. Ledger warnings retain
the advisory API's semantics; inspect each report's `issues` and
`study_evaluated`. Pass `template_name` when examples must satisfy a particular
template. No examples means no ledger assessment was performed.
`load_package` raises `PackageValidationError` with the complete `result` if
the authoring quality gate fails. These operations neither register nor activate
packages and never persist patient data.

Existing `load_knowledge_base` and `TerminologyService` APIs remain the runtime
identity and registry interfaces, including for retained legacy releases.
`load_package` is the strict authoring workflow for an explicit manifest.

### Build and transport customized packages

`build_package(destination, files, config_path="config.yaml")` accepts a mapping
of portable relative filenames to UTF-8 strings or bytes. Include all module
manifests and dependencies in the mapping; validation runs in an isolated staging
tree before publishing the new folder. This is the common boundary for editors
and report/study package builders. `create_package` remains the convenient typed
record constructor when dependencies already live in the enclosing source tree.

```python
from lx_dtypes.packages import export_package, import_package

archive = export_package(manifest, Path("/tmp/training-package.zip"))
installed_manifest = import_package(archive, Path("/srv/terminology/training-package"))
```

Export preserves internal folder layout and opaque resources and includes the
resolved dependency closure. External dependencies are copied below
`dependencies/<module>/`; manifests must use portable relative data paths.
Import accepts a `Path` or binary stream, with `config.yaml` at the ZIP root or
inside a single enclosing folder. Both operations apply the strict package
quality gate. ZIP decoding is shared with `TerminologyService`: the defaults
are 32 MiB compressed, 128 MiB unpacked, and 4096 entries. Duplicate/conflicting
paths, traversal, symlinks, and invalid packages fail before publication.
Existing destination folders and ZIP files are never replaced. These functions
do not register, activate, or persist clinical data. Exports of packages that
declare `package_kind` carry a root `lx-package.json`; imports reject a manifest
that disagrees with `config.yaml` (see [package kinds](package-kinds.md)).

Hosts owning filesystem policy can use `read_package_archive` and
`export_package_files` for validated `dict[str, bytes]` mappings, and
`package_archive_bytes` for validated ZIP bytes, then publish using their own
storage adapter. `load_registered_package(module_name, version=..., service=...)`
resolves the exact host registry identity and validates it with the registered
source roots, including dependencies in separate directories. It never switches
to shipped defaults. Registered reads reject structural and graph errors but
emit advisory authoring diagnostics as `PackageAuthoringWarning`, preserving
historical package compatibility. The create/build/import/export and explicit
`load_package` authoring workflows continue to reject all authoring warnings.
For explicit manifests whose dependencies live in separate source directories,
pass `input_dirs=[...]` to validation, loading, or export helpers; this replaces
the inferred enclosing search tree.

## Choose where packages live

There are three different locations; they need not be siblings:

| Location | Purpose | Example |
| --- | --- | --- |
| Package directory | `config.yaml` and its selected data; may be on a read-only mounted release volume | `/srv/study-releases/training_preset` |
| Registry file | Maps exact identities to package source directories | `/var/lib/study-host/terminology/registry.json` |
| Upload directory | Managed copies produced by ZIP imports, derived from the registry parent | `/var/lib/study-host/terminology/terminology-packages` |

For direct Python loading, `KnowledgeBaseConfig.from_yaml_file(path)` resolves
`data.file`, `data.dir`, `data.files`, and `data.dirs` relative to the manifest
and records its source on both the config and its data selection. Paths escaping
the package, including symlink escapes, fail during file loading. Earlier callers
that explicitly invoke `normalize_data_paths()` can continue doing so; repeating
normalization against the same manifest is safe. In-memory `model_validate()`
keeps relative paths until an explicit normalization step.

Absolute paths belong in deployment configuration and registry entries. Inside
the package manifest, use relative paths so the same release works at every
centre. Local registration is suitable for application-owned storage and mounted
release directories. ZIP import is suitable when the application should manage
the installed copy. Both use the same loader and identity checks.

For Python callers, pass one service throughout the operation:

```python
from pathlib import Path
from lx_dtypes.terminology.terminology_service import TerminologyService
from lx_dtypes.terminology.terminology_loader import load_module_kb, resolve_module_path

service = TerminologyService(
    registry_path=Path("/var/lib/study-host/terminology/registry.json"),
)
service.register_local(
    "training_preset",
    "1.0.0",
    input_dirs=[Path("/srv/study-releases/training_preset")],
)
kb = load_module_kb("training_preset", version="1.0.0", service=service)
source = resolve_module_path("training_preset", version="1.0.0", service=service)
print(kb.config.knowledge_base_identity.canonical_name, source)
```

An explicit `service=` takes precedence over the global host service: these calls
do not read `TERMINOLOGY_ROOT` or `LX_DTYPES_KB_REGISTRY`, select another registry,
or fall back to shipped data. Missing registrations and unavailable source paths
are errors. Separate services can coexist in the same process without changing
settings or environment variables. `active_kb_identity(service=service)` reads
that registry's selection; prefer explicit versions for historical examinations.

### Existing lx-annotate and endoreg-db deployments

lx-annotate sets Django's `TERMINOLOGY_ROOT` from
`endoreg_db.utils.paths.get_runtime_paths().terminology`. Endoreg-db's package
import and deployment services consume this shared terminology service. Keep
that host-owned path as the authority for the running application; do not add
a second path calculation in each importer.

Existing calls without `service=` keep using the configured host service. A
custom importer, test, or study administration utility can pass an explicit
service when it intentionally manages a different registry. To make a local
registration visible in the normal application, register it in the **same
registry file the application's service uses**. A registry in your working
directory does not configure the host. The host administrator can inspect it
with `get_terminology_service().registry_path` in the configured Django shell.

The resolver, `TerminologyService` and `lx-dtypes-kb-registry` choose the
registry with one shared rule. A host's Django `LX_DTYPES_KB_REGISTRY` or
`TERMINOLOGY_ROOT` setting wins over an `LX_DTYPES_KB_REGISTRY` environment
variable, so exporting the variable in your shell does not redirect a
configured host. See [Terminology configuration](terminology.md#choose-the-storage-directory)
for the full order, initialization, cache behavior, and shared-worker access.

## Coordinate a multi-centre release

The coordinating centre publishes one reviewed package name, version, and
content. Each participating centre registers that release at its own local
location and retains its own immutable centre key. Agree on terminology names,
required observations, units, and validation rules before deployment.

Record the package identity alongside each examination. Keep historical
versions available, and use a new package version for protocol changes. A
registry identity does not by itself prove byte-for-byte content equality:
endoreg-db deployment planning records a digest of the dependency closure in
its reviewed lock, and apply checks that content again. The local registration
command validates the source but does not pin a content digest or make the
source immutable. Use read-only release storage and the host's reviewed
deployment workflow for operational studies.

Each centre's deployment `.yml` selects the same approved package versions and
its own `site.center_key`. Paths and patient data remain local. Selecting a
package, importing reference records, creating cohorts, and granting user access
are distinct host operations. Advisory validation can highlight missing study
observations while capture continues; it does not replace structural validation
or the host's rules for finalizing records.

For the training exercise, copy this site document and change `site` for the
second centre. Keep it outside `training_preset/`, and register the package in
each centre's registry before resolving the setup. `activate: false` leaves the
active selection unchanged. This setup does not import the preset's centres or
create a dataset; use the separate host projection commands below when needed.

```{literalinclude} ../examples/dtypes_packages/training_centre.yml
:language: yaml
```

The deployment resolver produces the same package-content digest for identical
release bytes at different paths. Site settings are recorded separately in each
deployment lock. A changed package file changes the digest, even if its author
forgot to increase the package version.

## Deployment configuration and package authoring

A deployment setup document selects already registered package identities and
the site's center. A package's `config.yaml` selects the data files that define
that package. Keep these documents separate: deployment setup is not a KB record
and must not be placed inside a package's selected `data.files` or `data.dirs`.

Clinical changes belong in a new version of the owning package. Site selection
does not rename clinical concepts, rewrite historical references, or supply
arbitrary Django model names. Employee records remain optional and use the
separate contract described below. Neither document grants patient access.

The host YAML authoring guide (`docs/wiki/dataloader_yaml_authoring.md` in the
`endoreg-db` repository) owns deployment commands, database reconciliation, and
recovery procedures.
This guide owns package structure and the shared deployment document contract.

Example source files: [manifest](../examples/dtypes_packages/training_preset/config.yaml),
[preset](../examples/dtypes_packages/training_preset/data/preset.yml),
[examinations](../examples/dtypes_packages/training_preset/training_terminology/examinations.yml),
and [optional employees](../examples/dtypes_packages/training_preset/training_staff/employees.yml).

## 1. The directory contract

```text
an_authoring_root/
└── training_preset/                 # module directory
    ├── config.yaml                 # required exact discovery filename
    ├── data/
    │   └── preset.yml               # centers, genders, labels
    ├── training_terminology/        # terminology dependency bundled for portability
    │   ├── config.yaml
    │   └── examinations.yml         # ordinary clinical KB record format
    └── training_staff/              # optional application_data dependency
        ├── config.yaml
        └── employees.yml           # used only when listed in depends_on
```

Use `.yml` for new data files. **Keep `config.yaml` named exactly this way**:
the normal discovery and ZIP import paths expect it. The module directory,
`config.yaml.name`, and requested registry module identity should match.

The manifest is a YAML **mapping**. Each selected data file is a YAML **list
of records**. Records have `model` and their fields at the same level; do not
wrap them in Django fixture `fields:` or use `model: endoreg_db.center`.

Files merely placed next to the manifest are not automatically included. Select
them through `data.files` or `data.dirs`. Directory selection is recursive;
keep unrelated YAML documents outside selected directories. Relative paths are
resolved from the manifest's directory and must remain inside the module.

### Shipped terminology and report templates

The shipped data separates current concept packages under `data/terminology/`
from reporting packages under `data/report_templates/`. Reporting packages
reference concept names through terminology dependencies; they must not define
findings, classifications, choices, examinations or other clinical concepts.
`report_finding` is a reporting reference, not a `finding` definition.
The runtime loader rejects repeated `(model, name)` definitions across loaded
modules, including identical copies and transitive dependencies. Errors identify
both modules and their source YAML files; reference the existing definition
instead of overriding it. This replaces the former last-import-wins behavior.
Packages containing or transitively importing reporting records or study presets,
and packages under `report_templates/`, emit `ReportTemplateConceptWarning`
(a `UserWarning` subclass in `lx_dtypes.models.interface.KnowledgeBase`) for locally
defined clinical concepts, including every finding definition. Runtime loading
emits at most one warning per affected module. For multiple definitions, its
`definitions` tuple retains a source-located warning for every concept; the
summary's `source_file`, `line`, and `column` identify the first definition.
A single definition retains the original warning format and an empty tuple.
Package linting expands the tuple into individual diagnostics, and strict
warning filters still reject affected packages. Retained historical releases
keep their published bytes; current packages must reference terminology.
Concepts in their terminology dependencies do not trigger this warning. Conflict errors
preserve both YAML line locations and identify the terminology definition to keep
when only one of the conflicting modules is a reporting package. For conflicts
between two terminology packages, ownership requires author review. Move custom
concepts into a versioned terminology package and select it through `depends_on`;
use `lx_dtypes/data/definitions.yml` to locate the canonical guideline sources.
The inventory and historical-release exclusions are documented in
`lx_dtypes/data/README.md`. Use that inventory to
select source files for parser evaluation; merged KBs include dependencies.

## 2. The manifest

```{literalinclude} ../examples/dtypes_packages/training_preset/config.yaml
:language: yaml
```

| Field | Contract |
| --- | --- |
| `name` | Required, nonempty module identity. Prefer a stable `snake_case` identifier. |
| `version` | Required, nonempty string. Quote it; use a new version for published changes. |
| `description`, `author`, `medical_field` | Optional descriptive metadata. |
| `package_kind` | Optional: `terminology`, `report_templates`, `study` or `application_data`. Absent means unclassified; see [package kinds](package-kinds.md). |
| `data.files` | Explicit list of data files relative to the module directory. |
| `data.dirs` | Optional list of directories scanned recursively for `.yaml` and `.yml` data. |
| `modules` | Names of composed modules that the loader must resolve. |
| `depends_on` | Names of prerequisite modules, loaded before dependents. |

Keep `modules` empty; `depends_on` selects the bundled `training_terminology`
module. This keeps examination definitions separate from the study preset while
allowing the complete example to be copied or zipped as one folder. References
are module **names**, not file paths or invented `name@version` strings. For a
multi-module artifact, include the referenced modules and their manifests in
the resolved source tree. Avoid competing configurations for the same module.
The resolver checks missing dependencies, cycles, and ambiguous configurations;
request the root package with an explicit module/version identity.

## 3. Host presets: centers, genders, and labels

```{literalinclude} ../examples/dtypes_packages/training_preset/data/preset.yml
:language: yaml
```

`study_preset` is backed by `StudyPreset` in
`lx_dtypes.models.knowledge_base.study_preset`. All five collections are optional
and default to empty lists. Nested items do not need a `model` discriminator.

| Collection | Fields used by the host projection | Identity/reference rules |
| --- | --- | --- |
| `centers` | Explicit `name` using the existing ledger `Center` contract | `name` is the host's immutable `center_key`. Use that key for an existing center, not its display name. |
| `genders` | Required `name`; optional `abbreviation`, `description` | Unique natural name. Use the canonical gender names expected by the deployment. |
| `label_types` | Required `name`; optional `description` | Unique natural name. |
| `labels` | Required `name`; optional `label_type`, `description` | `label_type` references a supplied or existing label-type name. |
| `label_sets` | Required `name` and integer `version`; optional `labels`, `description` | Identity is `(name, version)`; `labels` contains supplied or existing label names. |

Use real YAML lists and integers, not comma-separated strings or quoted label-set
versions. Names must be nonempty and at most 255 characters. Duplicate natural
identities are invalid; two label sets may share a name if their versions differ.
Do not populate `centers[].examiners`; use the optional employee record below.

The preset's `study_metadata` names the terminology it uses by exact
`module` and `version` in `terminology_requirements`. The package check resolves
these names against the loaded package: each required package must be in
`depends_on` at that version, and every examination, finding, classification and
choice named by inclusion criteria, analysis definitions and text-extraction
rules must be defined in that package or its dependencies. Otherwise the check
reports `study_reference_unresolved`. See [package kinds](package-kinds.md#what-each-kind-supports).

To ship annotation display defaults, put `label_presentation` inside the
preset's `study_metadata`. Its ordered `labels` preserve canonical `name`
references while supplying optional `display_name` and `color` (`#RRGGBB`).
Ordered `scopes` group these references by expertise for presentation; they do
not define user permissions. See the executable example in
[the metadata contract](study-metadata.md).

`locked: true` makes the configured names the allowed-label whitelist when an
annotation request explicitly selects this study; an empty locked list permits
no new assignments. Study selection remains optional, existing annotations stay
visible, and requests without a study context retain their existing behavior.
Hosts must preserve this metadata during import and enforce the whitelist when
writing annotations. Package registration alone does not apply runtime settings.

The host preserves existing primary keys. It rejects ambiguous legacy matches
instead of selecting an arbitrary row. The reused ledger models expose more
fields than this host projection persists: UUIDs, tags, contact data, and other
ledger metadata are not a replacement for the explicit host identity rules.

## 4. Examinations use the existing knowledge-base schema

```{literalinclude} ../examples/dtypes_packages/training_preset/training_terminology/examinations.yml
:language: yaml
```

An examination is an ordinary `model: examination` record, not a nested field
inside `study_preset`. Its `examination_types`, `findings`, and `indications` are
lists of natural names. The host supports names of at most 100 characters for
examinations and examination types. Reuse existing clinical definitions; the
empty references here make the structural example independently importable.

**Loading a package and provisioning its complete clinical graph are different
operations.** `import_study_preset` creates examination types and examinations,
but referenced findings and indications must already exist in the host database.
It fails and rolls back the whole projection when a reference is missing. It
does not provision every clinical model just because the package contains it.

## 5. Employees are always optional

```{literalinclude} ../examples/dtypes_packages/training_preset/training_staff/employees.yml
:language: yaml
```

This is `CenterEmployeeList`, whose nested entries reuse
`lx_dtypes.models.ledger.examiner.Pydantic.Examiner` and `ExaminerDataDict`.

- `center` references the center's immutable host key, exactly matching
  `centers[].name` in this preset or an already provisioned center.
- Supply nonempty `first_name` and `last_name`, each at most 255 characters.
  The literal `unknown` is not a valid recognition name or center reference.
- A supplied `center_employee_list` must contain at least one examiner. To
  provide no employees, omit the record or leave its file unselected.
- Employees are application data and ship in their own `application_data`
  package. Package kinds stay separate: a package's own records must belong to
  its kind, so study presets and terminology packages reference employee lists
  through `depends_on` instead of defining them. Employees are never required
  for package loading or study-preset import.
- Host projection adds names to recognition lists. It neither deletes local
  names nor creates clinical examiner identities from this document.
- Without stored center-specific names, the report reader leaves overrides
  unset and lx-anonymizer uses its own configuration. Package validity alone
  does not establish anonymization quality.

To enable the example, uncomment `training_staff` in `depends_on`.
Use neutral package/record identifiers rather than embedding employee names in
those identifiers. Do not include patient records or secrets in presets.

## 6. Validate before registration or database import

From an lx-data-models checkout with its development environment activated,
lint the clinical data file:

```sh
python scripts/lint_kb_yaml.py docs/examples/dtypes_packages/training_preset/training_terminology/examinations.yml
```

The linter derives supported record kinds and aliases from the runtime registry,
including `study_preset`, `center_employee_list`, and `reference_catalog`.
Check the complete example and dependency closure with:

```sh
ok --config docs/examples/dtypes_packages/training_preset/config.yaml
```

Load the exact identity through the real resolver to validate the whole package.
This reads and validates
the package without provisioning database rows:

```sh
python - <<'PY'
from pathlib import Path
from lx_dtypes.models.interface.KnowledgeBaseResolver import load_knowledge_base

kb = load_knowledge_base(
    "training_preset",
    version="1.0.0",
    input_dirs=[Path("docs/examples/dtypes_packages").resolve()],
)
assert kb.config.name == "training_preset"
assert kb.config.version == "1.0.0"
assert "training_setup" in kb.study_preset
assert "training_examination" in kb.examination
print("Package valid; employee lists:", len(kb.center_employee_list))
PY
```

Expected employee count is `0` with the checked-in manifest, or `1` after
explicitly selecting the optional file. YAML linting alone is insufficient:
resolver validation and host reference checks cover different contracts.

For field-level schema inspection, the owning Pydantic classes expose
`model_json_schema()`: `KnowledgeBaseConfig`, `StudyPreset`,
`CenterEmployeeList`, and the existing clinical knowledge-base models. Reuse
these contracts in tooling instead of implementing another YAML schema.

## 7. Register, then project into endoreg-db

In lx-annotate/endoreg-db, the shared runtime directory is
`get_runtime_paths().terminology`, exposed as `TERMINOLOGY_ROOT`. Other callers
may provide their own service and registry as shown above. Each registry maps
an exact module and version to package locations. A package manifest must not
hardcode any of those installation paths.

Use the existing LX-Annotate terminology upload workflow for normal deployment.
A ZIP must contain `config.yaml` at its root, or a single outer module directory
containing it, plus every selected data file and required module. For this
example, ZIP the `training_preset/` directory, not the entire examples parent.
An already registered module/version is rejected by the upload service. The
current `TerminologyService.import_zip` registers the package; selecting it as
active is a separate operation. Do not infer activation from upload success.

For a local authoring registry, the existing CLI accepts:

```sh
lx-dtypes-kb-registry register-local ./kb_registry.json \
  --module training_preset --version 1.0.0 \
  --input-dir "$(pwd)/docs/examples/dtypes_packages"
```

That creates a **local authoring registry**, not the host's shared registry.
It does not copy the package. Keep its source tree available. When working with
an existing deployed registry, use its governed import workflow rather than
overwriting its JSON. An `LX_DTYPES_KB_REGISTRY` exported in your shell selects
your authoring registry only; a host configured with `TERMINOLOGY_ROOT` keeps
its own registry.

Once the exact package is registered in the host's shared terminology storage,
run these from the configured Django host (with database migrations applied):

```sh
python manage.py import_study_preset --module training_preset --module-version 1.0.0
```

To add only optional names to centers that already exist:

```sh
python manage.py import_center_employees --module training_preset --module-version 1.0.0
```

The second command succeeds with zero employee lists when none are selected.
It does not create centers. The first command can provision centers from the
preset before adding optional names. Both use explicit package identities;
neither selects an active study. The host option is `--module-version` because
Django reserves `--version` for its own version output.

## Deployment setup v2

The field contract is `DeploymentSetup` in
`lx_dtypes.models.contracts.deployment_setup` (also exported from
`lx_dtypes.models.contracts`). A deployment document is a YAML mapping with
`schema_version: '2.0'`. All keys use `snake_case`; unknown fields and
unsupported schema versions are errors. Each package role requires exactly one
[package kind](package-kinds.md):

| Field | Contract |
| --- | --- |
| `schema_version` | The quoted literal `'2.0'`. |
| `site.center_key` | Required immutable host center identity, 1–255 characters: lowercase letters, digits, underscores and hyphens, beginning with a letter or digit. |
| `site.name` | Required display name, 1–255 characters with no surrounding whitespace. |
| `reference_packages` | `application_data` packages. The host projects the resolved reference catalogue closure. |
| `terminology_packages` | `terminology` packages. |
| `report_template_packages` | `report_templates` packages, each with optional `activate` (default `false`). At most one selection in the document may activate. |
| `study_packages` | `study` packages. `activate` is not allowed. |
| `content_sha256` | Optional 64-character lowercase hexadecimal digest of the complete resolved source dependency closure. Use the digest produced by planning, not a hash of this setup file. |
| `adopt_existing` | Boolean, default `false`. Explicitly allow equivalent legacy reference rows to be adopted with preserved primary keys; never overwrite conflicting content. |

Every role is an optional list (default empty) of selections with exact
`module` and `version`, and optionally `content_sha256`. Versions are exact
strings, not range selectors. Each role can select a module only once. The same
module may appear in several roles only with matching version and digest pins.
Unknown selections fail; a missing package is never replaced by a default.
When a digest is omitted, planning resolves it into the reviewed lock artifact
(`DeploymentLock`, `schema_version: '2.0'`). Applying requires a matching lock
and checks content again.

`check_deployment_setup_kinds(setup, kind_lookup)` is the pure role check.
`kind_lookup` maps `(module, version)` to the registry's package kind
(declared, catalog or migrated) or `None`. A selection whose kind is unknown,
unclassified or different from its role raises `DeploymentKindError`; its
`problems` list every offending package as a `DeploymentKindProblem`. The check
never guesses a kind.

### Migrating v1 documents

v1 documents (`schema_version: '1.0'`, `DeploymentSetupV1`) remain readable
through `parse_any_deployment_setup`, which selects the model by
`schema_version`; `parse_deployment_setup` accepts v2 only. Convert them with
`migrate_deployment_setup_v1_to_v2(setup_v1, kind_lookup)`:

- v1 `reference_packages` stay `reference_packages`.
- Each v1 `study_packages` selection moves to the role of its package kind.
- `activate: true` is kept only when the selection becomes a
  `report_template_packages` entry; otherwise migration fails.
- An unclassified or unknown package fails migration, listing the package.
- The result is kind-checked as v2.

v1 locks (`DeploymentLockV1`) are readable through `parse_any_deployment_lock`
but are not v2 locks.

The host command exports templates directly from `lx_dtypes/setup_templates/`:
`minimal`, `coloreg`, `training`, and `green_endoscopy`. The `coloreg` template
selects `coloreg@0.3.0` under `report_template_packages`. Export one rather
than copying a second maintained schema example:

```sh
python manage.py setup_deployment template coloreg --output setup.yml
python manage.py setup_deployment schema --output deployment_setup.schema.json
```

The generated JSON Schema is the editor contract. The runtime Pydantic model
also checks invariants that require validation across fields; registry, kind
and host checks happen after schema validation. To change the site's identity,
edit the template before first import and preserve the chosen key thereafter.

`activate: false` means leave the current active selection unchanged. Activation
is registry knowledge-base selection, not clinical approval, dataset creation,
patient access, or provisioning all graph and preset records. Employees remain
separate and optional. Additional local clinical definitions require a governed
versioned package; the setup document cannot override package fields inline,
choose arbitrary filesystem/network sources, or execute code.

Run `setup_deployment validate`, then `plan`, review its generated lock, and use
`apply` as documented in the host guide. Package registration, database migrations
and registry provisioning remain explicit operations. A change to this document
contract requires a schema-version decision and coordinated host support; do not
silently reinterpret existing fields.

## Finding tags for study setup

`finding_tags` belongs to the study setup document, not to packages. See
[Finding tags for study setup](knowledge-base-authoring.md#finding-tags-for-study-setup),
which also explains how setup `finding_tags` differ from terminology `tags`.

## Complete reference catalogues

`reference_catalog` is a standard knowledge-base record for typed relational
reference definitions. It uses `ReferenceCatalogPayload` and a discriminated
`ReferenceRecord` union. The `record_type` selects an explicit shared contract;
it never names an arbitrary Django model or executable import. All fields use
snake_case, unknown fields fail validation, references use semantic names and
versioned label sets use both name and integer version.

### Start with one record and add links as needed

Ask who owns the value. A centre owns its display name. Several label sets
can share the same label, so the label needs a stable identifier of its own.

| What you are adding | What to write | Why |
| --- | --- | --- |
| A property of this record | A direct value such as `display_name: Demo North` | Changing the text affects only this record. |
| An optional relationship with no target | An explicit `null` where allowed, such as `label_type: null` | A label can exist before you decide how to group it. |
| A link within this package | An identity such as `{name: demo_start}` | The target can live in another selected file. Define it once. |
| A link to a different package | The same identity plus the owning module in `depends_on` | The loader needs that package to find the target. An installed folder alone does not declare a dependency. |

In LX Terminology Editor, **Referenzdaten in Teilen erstellen** offers
independent drafts for site data, annotations and clinical references.
You can also build the following package by hand.

**1. Start with one label.** Create `reference_data/demo_labels/config.yaml`.

```yaml
name: demo_labels
version: "1.0.0"
package_kind: application_data
data:
  files: [label.yml]
```

Save this list as `label.yml` beside the manifest. The description belongs to
this label. An optional label type can be linked later.

```yaml
- model: reference_catalog
  name: demo_labels_label
  name_de: Label
  payload:
    schema_version: "1.0"
    records:
      - record_type: label
        name: demo_start
        description: Start of the demonstration
        label_type: null
```

From the directory containing `reference_data/`, run
`lx-dtypes-package check reference_data/demo_labels`. You can stop here.

**2. Add a set when you need a group.** In the same draft, change the file
list to `files: [label.yml, label_set.yml]`. Create `label_set.yml` alongside
the label. Both files are selected by one manifest, so no additional module
is needed.

```yaml
- model: reference_catalog
  name: demo_steps_label_set
  name_de: Label-Set
  payload:
    schema_version: "1.0"
    records:
      - record_type: label_set
        name: demo_steps
        version: 1
        description: null
        labels: [{name: demo_start}]
```

The integer identifies the set version. A reference to this set uses
`{name: demo_steps, version: 1}`. The quoted package version identifies the
whole release. Run the same check again. For an already published package,
make changes in a new version.

**3. Split only when the parts should be released independently.** For example,
several teams can share `demo_labels` while choosing their own sets. Keep
the first manifest and `label.yml` as in step 1. Put `label_set.yml` in
`reference_data/demo_steps/` with this separate `config.yaml`.

```yaml
name: demo_steps
version: "1.0.0"
package_kind: application_data
depends_on: [demo_labels]
data:
  files: [label_set.yml]
```

```bash
lx-dtypes-package check reference_data/demo_steps --input-dir reference_data/demo_labels
```

Use the module name in `depends_on` and supply the exact release directory
when checking. A missing target means you should check its spelling, type and
owning release. Copying it can give two packages the same identity. Before
host import, validate all relationships through `ReferenceCatalogSnapshot`.

### Shipped reference packages

Choose the smallest package that owns the records you need. Each directory
under `lx_dtypes/data/reference_data/` has a `config.yaml` listing its inputs.
For example, add a new centre to `endoreg_host/center.yml` in a new release.
An endoscope links to that centre by name. Both are in the same package.
A separate sustainability package declares `endoreg_host` in `depends_on`
to refer to that centre without copying it.

| Package | Own records | Dependencies |
| --- | --- | --- |
| `endoreg_host@1.0.0` | 43 centre, equipment, document processing, gender and tag rows | None |
| `endoreg_annotations@1.0.0` | 66 labels, sets, label types, segmentation and model rows | None |
| `endoreg_clinical_reference@1.0.0` | 176 application rows for diseases, medications, labs, risks and related records | `lx_units` and `endoreg_information_sources` |
| `endoreg_reference@3.0.0` | No rows of its own | All three packages above |
| `endoreg_workforce@1.0.0` | 39 profession, qualification and shift definitions | None |
| `endoreg_green_endoscopy@1.1.0` | 153 sustainability definitions | `endoreg_host` and `lx_units` |

For the complete 285-row catalogue select `endoreg_reference@3.0.0` once.
Hosts pinned to `2.0.0` can keep loading that exact release with its original
dependencies. A host upgrade requires an explicit selection and a review of
the new snapshot before projection. Versions `1.0.0`, `1.1.0` and `2.0.0` remain
under `release_archive/endoreg_reference/`. The first two contain legacy clinical
copies and still fail strict package-kind lint.

Unnamed center/resource, center/waste, product/material and product/weight records
use explicitly declared composite natural keys. Quantities are content, not
identity. Never invent a synthetic `name` for a host table without that field.
The finite-number contract uses null for missing legacy product weights; it
rejects infinity and NaN in authored packages.

`coloreg@0.3.2` requests `endoreg_annotations` for snare labels. Resolved catalogues can be
exported through `KnowledgeBase.export_record_lists()["reference_catalogs"]`.
Before projection, `ReferenceCatalogSnapshot` validates the complete dependency
closure and its content digest. Duplicate identities, duplicate links and
unresolved relationships are errors. Dates and times retain their native types.

Host projection is deliberately separate from core graph projection. Historical
catalogue meanings are preserved even where newer canonical graph definitions
use the same names differently. The host refuses incompatible reuse; selecting
a newer package cannot silently rewrite an existing patient-linked definition.
See the endoreg-db dataloader guide for dry-run reconciliation, explicit legacy
adoption, projection selection and transaction semantics. New identities or
clinical changes require new package versions; changing bytes under an imported
identity is rejected.

### Migrating existing rows to a newer package during loading

EndoReg applies safe reference updates during `load_base_db_data`,
`import_reference_catalog`, and `import_clinical_reference_data`. This also
covers terminology projected as a dependency of an application package. Use
`--dry-run` to inspect pending updates and conflicts. Each successful import
records its applied field changes alongside
the immutable receipt for the exact package and projection. The receipt and
row updates commit together. Repeating the same import returns its recorded
history without replaying it. Use `--verify` to compare the stored rows against
the selected package.

The shared `reference_migration` planner classifies changes to fields that
EndoReg projects into database rows. For standalone terminology, this includes
authored German display names, descriptions and other explicitly projected
attributes. Graph-only terminology stays in the package snapshot. Identity,
relationship and other clinical meaning changes still require a dedicated
migration.

| Difference | Decision |
|---|---|
| An authored `name_de` changed | `update_display`, automatic |
| `description` absent (null, empty or `unknown`) and the package authors text | `fill_missing`, automatic |
| Exact old and new value listed in `lx_dtypes/data/migrations/reference_migrations.yml` for the target `module@version` | `declared`, automatic |
| Anything else, including overwriting or erasing existing text | `conflict` |

A conflict blocks the entire import. Add reviewed scalar corrections to
`lx_dtypes/data/migrations/reference_migrations.yml` under the new release's exact target identity.
Include the previous value, the value authored by the release, and a reason.
Leave previously released targets stable so the same migration remains
available to installations upgrading later.

For example, `endoreg_reference@1.1.0` stored `InformationSource` `unknown` with
no description, while `@2.0.0` ships `Data source is unknown.` That is a
`fill_missing` change and needs no rule.

## 8. Agent and reviewer checklist

1. Read this guide, the owning Pydantic contracts, and the intended host importer
   before generating package content. Do not guess accepted fields from model names.
2. Reuse canonical clinical names and existing ledger contracts. Keep all keys
   in `snake_case` and keep patient data out of reference packages.
3. Check the exact `config.yaml` filename, quoted package version, selected
   file paths, and module/dependency closure. Never rely on directory ordering
   to choose between incompatible definitions.
4. Check references and identities: center key, natural record names, and
   `(name, version)` for label sets. Confirm the host persists each authored
   field required by the task; successful parsing is not proof of persistence.
5. Treat employees as optional. Do not generate required empty employee records
   or change examiner hashing to accommodate a package.
6. Run lint and exact-identity loading. Verify database import, reimport,
   rollback, and reference resolution in an isolated host environment before
   using new definitions operationally.
7. Record readiness evidence in the feature tracker. Package registration,
   active-package selection, host projection, dataset/cohort setup, and clinical
   approval are separate steps.

## Common mistakes

| Symptom | Check |
| --- | --- |
| Module cannot be discovered | Manifest is `config.yaml`, identity matches, and the registry points to the package directory or containing source tree. |
| Registered package is missing in the application | Inspect `get_terminology_service().registry_path` in the host; the registration may have used a different registry. |
| Package works on one centre only | Check mounted source paths, process read permissions, exact versions, and the complete dependency closure on that centre. |
| Registry rejects an existing identity at another path | Keep the existing source available; use a governed relocation or a new version rather than silently redirecting historical data. |
| A data file has no effect | It is selected by `data.files` or included by `data.dirs`. |
| Unknown model or extra-field error | Use registered model names and flat record fields, not legacy Django fixture syntax. |
| Employee import fails | A referenced center exists or is declared in the preset; names are nonempty and not `unknown`. |
| Label-set import is invalid | Supply an integer `version` and valid label references. |
| Package loads but host import fails | Clinical references may be absent, legacy identities ambiguous, or center keys incompatible. |
| Edited installed files do not appear | Publish/register a new version instead of relying on mutation of cached package content. |
| Digest mismatch or identity conflict for a shipped release | A published release was changed in place. See the error reference in [Terminology releases](terminology-releases.md) and run `uv run python scripts/kb_catalog.py status`. |

Dataset/cohort YAML using `StudySetupDefinition` is a separate document contract.
Both cohorts and `StudyPreset` can carry validated `study_metadata` for participating
centers, age groups, exact terminology dependencies, and inclusion criteria. See
[the shared metadata contract](study-metadata.md) for fields and host evaluation
semantics. Metadata does not grant patient access or activate terminology.
Do not put it in a KB data directory or wrap it in `model: study_preset`. Follow
[Dataset and live-cohort setup templates](knowledge-base-authoring.md#dataset-and-live-cohort-setup-templates)
for that workflow.

For the ColoReg resection study, see the [endpoint and linkage specification](coloreg-resection-study.md).
Its [study document](../../lx_dtypes/data/studies/coloreg_resection.yml) uses
`StudySetupDefinition`; lesion-size filtering and longitudinal analysis remain
explicit host operations.

## Video mask data

`VideoMaskConfig` remains the coordinate contract for the image rectangle to
retain. `VideoMaskProfile` (`models.contracts.video_masks`) associates it with a
portable unique `name`, display `label`, and `device_name`. Packaged defaults
live in `lx_dtypes/data/video_masks/*.yml`; load them through
`models.interface.video_masks.load_video_mask` or `load_video_masks`.
Names, positive sizes and containment in the reference image are validated.

The loader takes an optional explicit runtime root for host-created profiles;
it never writes to package data or repairs missing definitions. Duplicate names
and unknown selections fail. Host persistence, permissions and processing jobs
remain outside lx-dtypes. Endoreg-db stores immutable runtime YAML in its shared
terminology storage and persists a complete profile snapshot with each selected
correction job. Definitions describe coordinates, not clinical validation of a
mask; labels on migrated placeholder coordinates retain their unverified status.
