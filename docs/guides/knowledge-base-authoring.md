# Knowledge-Base Authoring

This guide is the recommended path for authoring and publishing `lx-dtypes`
knowledge-base modules in this monorepo.

It ties together three parts of the workflow:

1. author the YAML bundle with `lx-terminology-editor`
2. lint and review the generated module in `lx-data-models`
3. publish the module as a Nix-packaged knowledge base and app bundle

## Read This First

If you want to change a dropdown, first
[identify its source](study-metadata.md#where-dropdown-values-come-from).
Use a vocabulary override for local wording and a new terminology release
for a change in clinical meaning.

For the exact folder layout and complete preset, examination, and optional
employee examples, start with [Structure of a valid lx-dtypes package](dtypes-package-structure.md).
The same schema applies to humans, coding agents, and editor-generated packages.

Use these documents in this order:

1. `lx-terminology-editor/README.md`
2. `docs/guides/knowledge-base-authoring.md`
3. `docs/guides/kb-yaml-linting.md`

## Core Terms

- knowledge base: a versioned collection of YAML modules that `lx-dtypes` can load
- module: one publishable folder containing `config.yaml` plus one or more data files
- registry: a JSON file mapping `module -> version` to typed `provider` or
  `filesystem` source descriptors
- authoring bundle: the editable YAML structure produced by `lx-terminology-editor`
- packaged kb: the Nix derivation that installs a module and emits a registry JSON
- app bundle: the Python package plus packaged KB, wrapped with `LX_DTYPES_KB_REGISTRY`

When `LX_DTYPES_KB_REGISTRY` is configured, runtime resolution is fail-closed:
callers must request an explicit `module@version`, and that exact identity must
exist in the registry. The resolver validates the selected artifact's root
`config.yaml` against the requested identity and never substitutes another
registered version, checkout, or example data. A registered provider may
resolve an immutable resource from the installed wheel, while explicit
`input_dirs` remain available for authoring, imports, and deployment-owned
filesystem artifacts.

Every referenced `modules` and `depends_on` entry is resolved transitively from
the selected artifact before it is accepted. Missing dependencies, conflicting
versions, and ambiguous root `config.yaml` candidates are typed load errors;
input-directory ordering is not a package-selection mechanism.

Filesystem-source `input_dirs` may also contain an HTTPS GitHub tree URL ending in the
module directory, for example:

```json
{
  "modules": {
    "star_upper_gi": {
      "0.1.1": {
        "sources": [{
          "kind": "filesystem",
          "input_dirs": [
            "https://github.com/wg-lux/lx-data-models/tree/main/lx_dtypes/data/report_templates/star_upper_gi"
          ]
        }]
      }
    }
  }
}
```

`lx-dtypes` downloads the repository archive into
`LX_DTYPES_REMOTE_CACHE_ROOT` (or the user cache directory), validates the
archive paths and size, and passes the materialized parent directory to the
existing YAML loader. Cache writes use the audited `endoreg_db` filesystem
adapter supplied by the `lx-annotate` host. Only HTTPS `github.com` tree URLs
are accepted. For reproducible deployments, use a commit SHA as the tree ref
rather than a mutable branch name.

## Storage Topology and Runtime Resolution

`lx-dtypes` separates:

- **Registry storage (`registry.json`)**: which module/version identities map to
  stable provider identities or deployment-owned physical roots.
- **Module internals (`config.yaml` + `data/*`)**: what each KB version contains.

Built-in wheel content is registered by provider and digest. The runtime
resolves its installation path; do not persist a resolved `site-packages`,
virtual-environment, or Nix-store wheel path:

```json
{
  "modules": {
    "star_upper_gi": {
      "0.1.1": {
        "sources": [{
          "kind": "provider",
          "provider": "lx_dtypes.builtin",
          "content_sha256": "<64-character catalog digest>"
        }]
      }
    }
  },
  "active": {
    "module_name": "star_upper_gi",
    "version": "0.1.1"
  }
}
```

### Startup bootstrap and migration

- Before Django starts, the deployment runs `lx-dtypes-kb-registry bootstrap`.
- The CLI requires `--registry` or explicit configuration (`LX_DTYPES_KB_REGISTRY`,
  or a Django `TERMINOLOGY_ROOT`) and fails closed when none is configured. It
  never falls back to the per-user default registry.
- If the configured registry file is missing, empty, or has no active selection,
  bootstrap registers packaged provider descriptors and activates the
  configured/default packaged identity.
- Every package-catalog identity is fully loaded the first time bootstrap sees
  it. A successful validation writes a receipt to `validation-receipts.json`
  next to the registry (mode `0600`). Later runs skip an identity whose
  registry entry, input files and lx-dtypes version produce the same digest,
  so restarts do not repeat full validation.
- Any change to those inputs, a new lx-dtypes release, an unreadable receipts
  file, or a remote data root re-validates. A failed validation removes the
  receipt before the error is raised, so the next run validates it again.
  `--verify` validates every identity regardless of receipts. Hydrated-copy
  integrity checks run on every bootstrap and are never skipped.
- The JSON result lists the identities that were `validated` and `reused`.
- A stale active built-in provider or legacy installed-wheel filesystem entry
  is atomically migrated to the matching current catalog identity.
- Active custom/imported filesystem identities are preserved. Resolution never
  silently chooses the first registered module or another version.
- Django application import performs no implicit registry mutation; deployment
  ordering and bootstrap failures remain visible to the service manager.

For example:

```bash
export LX_DTYPES_KB_REGISTRY=/var/lib/my-host/terminology/registry.json
lx-dtypes-kb-registry bootstrap --module star_upper_gi
python -m django migrate --noinput
```

### Import flow: from KB ZIP upload to `config.yaml`

The backend import endpoint is `POST /terminology/bundles/import`.

1. `TerminologyService.import_zip` parses the ZIP and normalizes a single-root
   ZIP layout.
2. It reads root `config.yaml` for `name`, `version`, and optional `medical_field`.
3. It uses `<registry parent>/terminology-packages` as its managed import root.
4. It validates the complete staged package and moves it into an identity-derived
   destination beneath that root. Consumers resolve the location through the registry.
5. It registers a typed `filesystem` source without changing the active selection.
   Selecting the active package is a separate operation. Existing identities
   are rejected rather than overwritten by ZIP import.

Because paths are now registry-driven, moving a KB version directory changes only
registry state; `config.yaml` remains stable and local.

### `config.yaml` path normalization model

`DataLoader` builds a knowledge base for authoring and validation. It follows
the selected module's `depends_on` and `modules` references and reads records
selected by their manifests. At runtime the registry-aware resolver selects
an exact module and version. The host separately provisions reference rows.

Keep the standalone resources in the [data inventory](../../lx_dtypes/data/definitions.yml)
outside `data.files` and `data.dirs`. The study vocabulary, spreadsheet
suggestions and reference migration rules each have a dedicated reader.
Import [study setups](#dataset-and-live-cohort-setup-templates) separately.

`DataLoader` discovers `config.yaml` from the resolved `input_dirs`, loads each
candidate, then calls `KnowledgeBaseConfig.normalize_data_paths(config_file)`.

- `data.dirs` and `data.files` are always resolved against
  `config_file.parent`.
- Internal paths therefore stay portable across absolute moves of the KB directory.

In practice this means `registry.json` is the location layer, while `config.yaml`
is the composition layer.

## Recommended Workflow

### 1. Author the Bundle in `lx-terminology-editor`

From the monorepo root:

```bash
cd lx-terminology-editor
direnv allow
devenv shell
python server.py
```

Then open `http://localhost:4173`.

The editor is the preferred authoring surface for terminology content. It can:

- edit bundle metadata and terminology modules
- generate `config.yaml` plus `data/*.yaml`
- run the browser-packaged `lx-data-models` KB linter through **Paket prüfen**
- export the complete bundle through **ZIP zur Veröffentlichung herunterladen**

The editor is a static browser application. It does not write a `.published/`
directory, update `kb_registry.json`, or activate runtime terminology. The ZIP is
the authoring handoff artifact.

### 2. Publish Through LX-Annotate

Import the exported ZIP in the LX-Annotate reporting or terminology settings UI.
The frontend submits each ZIP sequentially as multipart field `file` to:

```text
POST /dtypes-api/terminology/bundles/import
```

The server strips the editor ZIP's single outer directory, reads the root
`config.yaml`, validates the full module graph, installs the artifact, writes a
filesystem source to the governed registry. Select the active identity separately.
An existing module/version is rejected instead of overwritten.

The successful identity is immediately addressable through the stable graph API:

```text
GET /dtypes-api/knowledge-bases/{module}/{version}/graph
GET /dtypes-api/knowledge-bases/{module}/{version}/examinations/{name}/reporting-context
```

Those routes and the `knowledge_base_graph_v1` response contract are the
integration boundary used by the LX-Annotate reporting frontend.

For a local CLI-only prototype, extract the ZIP so its package directory sits
under one data root, register that root, and smoke-test the exact identity:

```bash
lx-dtypes-kb-registry add ./kb_registry.json \
  --module my_module \
  --version 1.0.0 \
  --input-dir /path/to/extracted-parent
export LX_DTYPES_KB_REGISTRY="$PWD/kb_registry.json"
lx-dtypes-prototype-kb-smoke --module my_module --version 1.0.0
```

This keeps both supported handoffs deterministic because:

- editor-generated and hand-written artifacts use the same package schema
- `lx_dtypes` resolves the module through the normal versioned registry path
- the requested module and version are explicit and deterministic

### 3. Package an Approved Module in `lx-data-models`

Once the bundle is approved, extract and copy the module into the module source
tree used by `lx-data-models`.

The current Nix example package in `package.nix` packages:

```text
lx_dtypes/data/report_templates/star_upper_gi/
```

That means the module folder name is currently part of the packaging contract.

Important naming rule:

- the module folder name is the source of truth for the packaged module name

In the current package definition:

- `kbSource = ./lx_dtypes/data/report_templates/star_upper_gi;`
- `kbModuleName = builtins.baseNameOf (toString kbSource);`
- the Nix package name is derived from that folder name

If you change the published module name, update the packaged source folder to match.

### 4. Lint the YAML Before Packaging

Run the KB linter against the module config or data directory:

```bash
python scripts/lint_kb_yaml.py --config lx_dtypes/data/report_templates/star_upper_gi/config.yaml
```

or:

```bash
python scripts/lint_kb_yaml.py lx_dtypes/data/report_templates/star_upper_gi
```

Use strict mode when you want authoring governance checks as part of CI:

```bash
python scripts/lint_kb_yaml.py \
  --config lx_dtypes/data/report_templates/star_upper_gi/config.yaml \
  --strict-aliases \
  --strict-mixed-styles \
  --fail-on-warnings
```

See `docs/guides/kb-yaml-linting.md` for the full linting behavior.

### 5. Package the KB with Nix

`lx-data-models` exposes three Nix outputs:

- Python package: `packages.lx-dtypes`
- packaged knowledge base: `packages.star-endoscopy-kb`
- deployable app bundle: `packages.lx-dtypes-app`

The current flake wiring lives in:

- `flake.nix`
- `package.nix`
- `app-package.nix`
- `devenv.nix`

Useful commands:

```bash
nix build .#star-endoscopy-kb
nix build .#lx-dtypes-app
devenv eval outputs
```

`devenv eval outputs` is the most reliable way to inspect the current split
outputs when `devenv build` shows cached summaries.

## What Nix Publication Produces

The KB derivation installs two things:

- the module payload under `$out/share/lx-dtypes/knowledge-bases/<module-name>/`
- a registry file under `$out/share/lx-dtypes/registries/<module-name>.json`

The registry looks like this:

```json
{
  "modules": {
    "star_upper_gi": {
      "0.1.0": {
        "input_dirs": [
          "/nix/store/.../share/lx-dtypes/knowledge-bases"
        ]
      }
    }
  }
}
```

That is the handoff point between authoring and consumption: downstream tools do
not need to know your authoring workspace, only the packaged registry path.

## App Bundle vs Standalone KB

Use the standalone KB when another process already has the Python package and
only needs the terminology module plus registry.

Use the app bundle when you want one deployable output containing:

- the `lx-dtypes` Python package
- the packaged knowledge base
- wrapped CLIs with `LX_DTYPES_KB_REGISTRY` pointing at the bundled registry

That wrapping happens in `app-package.nix`.

## Testing the Published Module

The repository includes a Nix test for packaged module resolution in
`tests/nix/module_resolution_test.nix`.

Run:

```bash
nix run .#nixtests
```

This verifies that:

- the packaged registry JSON is installed
- the registry resolves the packaged module root
- the app bundle ships the bundled KB registry

## Practical Authoring Rules

- Prefer editing module content through `lx-terminology-editor`.
- Keep the module folder name stable and intentional, because the current Nix package derives its module identity from that folder.
- Lint before packaging.
- Never edit a published release in place; publish changes with `scripts/kb_catalog.py new-version` (see [Terminology releases](terminology-releases.md)).
- Treat the editor ZIP as an authoring handoff, not as an active runtime artifact.
- Treat the registry entry written by the validated LX-Annotate import as the deployed filesystem handoff.
- Treat the Nix-installed registry JSON as the deployable handoff artifact.

## Reproduce and maintain versioned numeric classifications

Owner: **lx_dtypes maintainers**. This section is the canonical workflow for
the classification-versioning demonstration and the historical STAR and MST
artifacts it relies on.

### Run the example

From the repository root, after installing the development environment:

```bash
export LX_DTYPES_KB_REGISTRY="$PWD/temp/generated_exports/classification_versioning/registry.json"
uv run python -m lx_dtypes.scripts.kb_registry bootstrap
uv run python -m lx_dtypes.models.interface.examples.demo_classification_versioning \
  --measurements demo-data/classification_versioning/measurements.yml
```

Bootstrap provisions all catalog versions into this separate demo registry. It
does not select a new classification scheme for existing patient records.
An active release that is still in the catalog is preserved, including a
nondefault historical release. Missing versions fail explicitly.

The example verifies expected results before writing
`temp/generated_exports/classification_versioning/table4.csv` and `results.yml`.
The CSV compares the five synthetic measurements 4, 6, 8, 15 and 22 mm. The YAML
contains ten interpretations with the complete source measurement, source KB
identity, interpretation KB identity, classification, choice and rule digest.
Repeating the command produces the same result content. Use `--output-dir` to
choose another generated-output location; use `--help` for arguments.

### Understand the boundaries

```text
NumericMeasurement: original value + unit + descriptor + source identity
       │
       ├── polyp_size_category@1.0.0 → derived choice + rule digest
       └── polyp_size_category@2.0.0 → derived choice + rule digest
```

Both releases declare `name: polyp_size_category`. A directory label does not
define clinical identity. `load_numeric_classification()` uses the existing
registry/resolver and `DataLoader` to load the exact identity, then validates
the associated `numeric_rules.yml` against its classification choices and unit.
The two knowledge bases remain separate because their names overlap. Do not
import them into one collection or overwrite an examination's original KB
identity when computing a later interpretation.

For a single batch, call `classify_measurements(measurements, rules)`. For
repeated batches, prepare one classifier per rule release so the interval
partition and rule digest are computed once.

```python
from lx_dtypes.numeric_classification import NumericClassifier

classifier = NumericClassifier(rules)
for measurements in batches:
    results = classifier.classify_many(measurements)
```

Both batch APIs preserve input order and reject the entire batch if a
measurement is invalid. By default, the measurement's source module and version
must match the rules. To interpret a measurement from another release, pass
`source_kb=source_kb` to `classify_measurement`, `classify_measurements`, or
`classify_many`. This checks the original identity, descriptor, unit and bounds
against the supplied source KB and keeps that identity in the result.

Version 1 is an **illustrative binary comparator**, not a historical ESGE release.
Version 2 implements whole-number size groups described in the
[ESGE 2024 guideline](https://www.esge.com/assets/downloads/pdfs/guidelines/2024_a-2304-3219.pdf).
It computes size groups only. Treatment depends on additional clinical context;
an upper-GI measurement is not evidence that a colorectal treatment rule applies.
The 8 mm polyp in the existing STAR ledger is used in the preservation test.
The existing 6 mm ledger finding is a diverticulum; Table 4 uses a separate,
explicitly synthetic five-measurement fixture.

| Input | 1.0.0 | 2.0.0 |
|---|---|---|
| 5 mm | `size_le_5` | `size_le_5` |
| 6 or 9 mm | `size_gt_5` | `size_6_9` |
| 10 or 19 mm | `size_gt_5` | `size_10_19` |
| 20 mm | `size_gt_5` | `size_ge_20` |
| 5.5 mm | `size_gt_5` | rejected; whole numbers required |
| zero, negative, nonfinite, boolean or string input | rejected | rejected |

No implicit rounding, unit conversion or guessing is performed. A future
continuous interpretation must publish its fractional policy explicitly under
a new version; do not silently fill gaps between integer guideline labels.

### Author a release in YAML

The current/default bundle is `lx_dtypes/data/terminology/polyp_size_category/`. Its historical
release lives at
`lx_dtypes/data/release_archive/polyp_size_category/1.0.0/polyp_size_category/`.
Each release has these files:

| File | Purpose |
|---|---|
| `config.yaml` | Stable logical name, release version and data file selection |
| `data.yml` | Canonical classification, permitted choices and unit |
| `numeric_rules.yml` | Strict executable numeric partition bound to that release |

Keep the discovery filename `config.yaml`. Data payloads support both `.yaml`
and `.yml`; files referenced both explicitly and through a directory are loaded
once. The rules sidecar is **not** a KB record list, so do not include it in
`data.files` or put it inside a directory selected by `data.dirs`.

An excerpt from the legacy rules is:

```yaml
schema_version: 1
knowledge_base:
  knowledge_base_module: polyp_size_category
  knowledge_base_version: 1.0.0
classification: polyp_size_category
input_descriptor: length_mm_descriptor
unit: millimeter
resolution: continuous
source: Illustrative binary comparator; not a historical guideline release.
rules:
  - choice: size_le_5
    lower: 0.0
    upper: 5.0
    lower_inclusive: false
    upper_inclusive: true
  - choice: size_gt_5
    lower: 5.0
    upper: null
    lower_inclusive: false
    upper_inclusive: false
```

The strict schema rejects unknown fields, duplicate mapping keys, nonfinite
bounds, duplicate choices, empty/reversed intervals, gaps and overlaps. Rules
are ordered and cover a domain from a finite lower bound to infinity; the last
upper bound must be `null`. Every shared endpoint belongs to exactly one rule.
This first schema intentionally does not represent multidimensional clinical
decision rules or domains with an upper limit.

For a new release, follow [Terminology releases](terminology-releases.md). In
short:

1. Run `uv run python scripts/kb_catalog.py new-version polyp_size_category <next-version>`.
   It retains the previous bundle bytes and dependencies, sets `version` in
   `config.yaml` and updates the catalog and bundle pins.
2. Set the same version in the rules sidecar (the tool lists files that still
   mention the old version). Use new choice names when their meanings change;
   preserve names for unchanged meanings.
3. Edit the clinical definitions and rule boundaries together. Keep citations
   and applicability precise. Update the synthetic expected-result fixture when
   intentionally extending the comparison. Then run
   `uv run python scripts/kb_catalog.py refresh-digest polyp_size_category`.
4. Register the new artifact for authoring using `kb-registry add` with an
   `--input-dir` scoped to that release root. Broad roots containing several
   versions of the same module are not a version-selection mechanism.
5. Bootstrap a separate test registry, run the example and the checks below,
   and review the clinical changes independently of structural validity.

The source STAR snapshot uses the supported opaque version string
`0.1.1.post1` to identify a repair of the old demo; the resolver compares exact
strings and does not sort releases. It includes scoped `lx_units@0.1.0.post1`.
Its digest covers those nested unit files. The existing operational STAR
`0.1.2` remains the default.

### Validate before publication

```bash
uv run python scripts/lint_kb_yaml.py --config lx_dtypes/data/terminology/polyp_size_category/config.yaml
uv run pytest tests/unit/lx_dtypes/models/interface/test_classification_versioning.py \
  tests/unit/lx_dtypes/models/interface/test_mst_3_0.py \
  tests/unit/lx_dtypes/test_knowledge_base_registry_bootstrap.py -q
uv run pyright
uv run pytest -q
uv run make -C docs html
uv run make -C docs linkcheck
```

The KB linter checks the selected concept files. The versioning tests separately
validate the rules sidecar, real ledger preservation, boundaries, identity
mismatches, unavailable versions and strict inputs. MST reconciliation verifies
the earlier MST additions byte-for-byte against the existing source prefixes and validates
the full core graph. These checks establish software consistency, not a complete
independent audit against every clinical source table.

### Historical STAR and MST artifacts

The historical `demo-data/star_upper_gi` is retained unchanged as evidence; new
examples should resolve a catalog artifact. Its 22 findings, 21 classifications
and 71 choices contain dangling references. The repaired release retains the
findings and classifications, adds the eight referenced mucosal choices, fixes
two descriptor references and corrects the scoped millimeter unit. It therefore
has **79 choices**, three descriptors and 41 units. Do not describe the original
71-choice artifact as having passed full referential validation.

The repaired snapshot retains 22 authoring-lint warnings for missing finding
descriptions inherited from the demo. It is a reproducibility artifact, not an
updated clinical reporting interface. These warnings do not affect core-reference
validation or the numeric comparison; the operational STAR default remains 0.1.2.

Before the Excel import, the MST 3.0 artifact had 357 findings, 39
classifications, 285 choices, 142 indications, 40 interventions and 12
examinations. Those counts describe that artifact, not complete structured
coverage of MST. A targeted check against section 7.3 of the
[MST 3.0 PDF](https://www.worldendo.org/assets-craft/pdf/resources/mst-3-0.pdf)
covered actions and outcomes only; that section contains no severity table.
The Excel workbook contains an explicit five-level `Adv event severity` sheet,
and the importer below uses that sheet as its severity source.

### Reproduce the MST 3.0 Excel import

This section is the canonical importer guide, maintained by the lx-dtypes
maintainers. `scripts/import_mst_excel.py` reconciles the repository's
`mst30_tables(1).xls` with the existing MST package. Per the package owner's
request, the identity remains **`mst_3_0@3.0.0`** and its terminology dependency
remains **`mst_3_0_terminology@3.0.0`**; existing concept names are retained.
The package bytes and catalog digests change. Hosts that have already imported
this identity must explicitly reconcile/reprovision it under their own integrity
policy; the importer does not alter registries, databases, or deployed packages.

```bash
uv sync --extra dev --locked
uv run --extra dev python scripts/import_mst_excel.py
uv run --extra dev python scripts/import_mst_excel.py --check
uv run --extra dev pytest tests/unit/lx_dtypes/models/interface/test_mst_3_0.py -q
uv run --extra dev ok --config lx_dtypes/data/report_templates/mst_3_0/config.yaml
```

The reviewed mapping specification is `scripts/mst/import.yml`. Its workbook
SHA-256 and expected cell labels must match before import. A different workbook
fails rather than using approximate label matching. Existing identifiers and
translations come from the existing YAML records; `bindings` explicitly relate
Excel cells to those identifiers, including spelling variants. Repeated values
and equivalent attributes share definitions. Only changed baseline records are
rewritten; unrelated files and comments are retained. Generated additions use
`data/82_excel_attributes.yml`.

The importer validates the complete staged dependency closure and exports every
report before writing. It refreshes only the two MST catalog digests. `--check`
performs the same validation and fails if generated files or those digests are
stale, without writing. `excel_source.yml`, beside the terminology manifest,
records the workbook cells, attribute provenance and interpretation decisions;
it is evidence outside the manifest's selected `data/` records.

The corrected package includes finding-specific categorical values, EUS
lesion-specific attributes, allowed anatomical sites and location modifiers,
indication qualifiers, descriptor-backed Prague C/M measurements, and all five
workbook severity levels. Procedure attributes use 32 companion findings linked
to the existing interventions, because the intervention contract does not own
classifications. Reports expose these optional detail findings as well as their
existing summary fields. Original generic classifications remain available for
identifier compatibility; workbook-derived fields use the corrected value sets.

There are 389 findings, 293 classifications and 546 choices after reconciliation.
The 82 ordinary and 121 EUS anatomical sites, 142 indications, 228 diagnoses and
40 intervention identities are retained. Tests check workbook semantics and
report inputs in addition to these inventory counts.

Source limitations and interpretation decisions are explicit:

- EUS lesion-specific matrices override the general attribute lists. For
  example, `linear` occurs only in the lesion-specific shape list.
- Papillary output `None` and `Mucin` occur in different sheets; both are retained.
  Papillary value restrictions conditional on major/minor papilla and Paris/Japan conditional relationships remain source
  constraints, not automatic cross-field validators. Finding-to-organ matrices
  restrict the generated location choices; report inputs additionally intersect
  those sites with the procedure-to-organ matrix.
- Terms absent from an organ matrix receive no invented organ applicability.
  T/N staging uses text inputs because Excel provides no staging enumeration.
- The severity table omits exactly three hospitalization nights. The importer
  preserves its literal outcome descriptions and never infers a severity score.
- Shared anatomy modifier columns are interpreted as blocks, with separate
  biliary duct scopes and a dedicated EUS lymph-node station number. Numeric
  EUS cyst dimensions use millimeters consistently with the sheet's size header.
- Existing German labels are preserved. Newly imported English source labels
  are also used in the German display field pending reviewed translations.

This is terminology and reporting support; it does not establish clinical
approval or downstream host persistence of every new field.

## Dataset and live-cohort setup templates

A study setup (`StudySetupDefinition`) is a standalone YAML document that
defines the image/video datasets and saved live cohorts of one research project.
It is not a knowledge-base record: it only references exact `module@version`
concepts from installed packages. See
[Study documents at a glance](study-metadata.md#study-documents-at-a-glance)
for how it relates to study presets, exchange bundles, and deployment setups.

The packaged [`research.yml`](../../lx_dtypes/data/studies/research.yml)
defines image/video datasets and saved live cohort definitions. It is a separate
versioned contract from clinical knowledge-base bundles.

Validate without database access:

```python
from importlib.resources import files
from lx_dtypes.utils.study_setup_yaml import parse_study_setup_yaml
from lx_dtypes.models.contracts.study_setup import StudySetupDefinition

raw = files("lx_dtypes").joinpath("data/studies/research.yml").read_text()
setup = parse_study_setup_yaml(raw)
schema = StudySetupDefinition.model_json_schema()
```

Use quoted dates (`'2026-01-01'`), native booleans (`false`), snake_case keys,
and stable `definition_id` values. `schema_version` selects the contract;
`definition_version` identifies the authored document revision. Display names
are editable labels, never reference keys. Dataset and cohort identifiers must
be unique across the document; `dataset_refs` resolve only to its dataset
definitions. Several cohorts can share datasets. Every cohort requires a
nonblank hypothesis. Cohort inputs share the same Pydantic contracts as the
lx-annotate saved-cohort HTTP interface; dates must use YYYY-MM-DD.

The parser rejects unknown fields, duplicate keys, aliases, merge keys,
unsupported tags, incompatible dataset/model combinations and dangling references.
Limits are 1 MiB UTF-8, 32 nesting levels, 50,000 parser events and 500 definitions
of each kind. Hosts must bound reads before calling the parser. JSON Schema is
available through `model_json_schema()`; cross-reference and date-range rules
also require the Pydantic validator. Do not log raw validation inputs.

Definitions contain no patient records, ownership, permissions, credentials or
host paths. Empty dataset selection means the current authorized examination
scope. Membership is evaluated against current authorized records; `limit` only
bounds the preview. Creating a definition is separate from attaching annotations,
selecting an active dataset, training, or taking a reviewed export snapshot.
`load_base_db_data` remains the clinical/operational bootstrap entry point.
Validation does not provision database rows. Authorized dry-run/import, immutable
owner-scoped provenance and concurrency protection are separate host requirements
tracked in the feature YAML; this parser does not provide those operations.

For numeric variable configuration, hypothesis tests and regression in saved study
setup, see [Configured study inference](study-inference.md).

### Setup digest and analysis digest

The **setup digest** is the `content_sha256` property of a parsed
`StudySetupDefinition`. It is a SHA-256 hash, written as 64 lowercase
hexadecimal characters, of the document's canonical JSON form: the validated
model serialized with sorted keys and no extra whitespace.

- YAML comments, formatting, key order and the
  [authoring shorthands](study-metadata.md#authoring-shorthands) do not change
  the digest. Any change to content does, including a display name.
- Empty optional blocks are dropped before hashing: an absent or empty
  `finding_tags`, and, in each cohort's `study_metadata`, empty
  `analysis_definitions`, `text_extraction`, `classification_text_extraction`
  and `label_presentation`. A document imported before these fields existed
  therefore keeps its original digest.

Hosts use the setup digest as the identity of the imported content. The import
result (`StudySetupImportResult`) reports it. endoreg-db stores it on an
immutable import receipt, one per owner, `definition_id` and
`definition_version`, and rejects a receipt whose definition no longer hashes
to the recorded digest. Changed content therefore needs a new
`definition_version`.

The **analysis digest** identifies one statistical analysis, not a whole setup.
`lx_dtypes.stats.evaluate_study_dataset` returns it as `analysis_digest` in its
result: `sha256:` followed by the SHA-256 hash of the canonical JSON of the
`StudyAnalysisDefinition` that was evaluated. A result can thus be traced back
to the exact analysis configuration that produced it. See
[Dataset study statistics](cross-layer-validation.md#dataset-study-statistics).

`content_sha256` names three different digests in this project. Check which
document you are reading:

| Where | What it hashes |
| --- | --- |
| Terminology release catalog | The YAML files of one packaged release. See [Terminology releases](terminology-releases.md#concepts). |
| Deployment setup v2 | The complete resolved package dependency closure, produced by planning. See [Deployment setup v2](dtypes-package-structure.md#deployment-setup-v2). |
| `StudySetupDefinition` | The setup document's own canonical content, as described above. |

### Finding tags for study setup

Put reusable search terms in the terminology finding’s `tags` list. Use
`finding_tags` in a portable study setup for additional assignments to findings
already installed on the host. There is no need to repeat package tags here.
The mapping sits alongside `datasets` and `cohorts`. Each canonical finding
name maps to a nonempty list of unique tags of up to 100 characters each.
Omitting the mapping and writing `finding_tags: {}` give the same
[setup digest](#setup-digest-and-analysis-digest).

```yaml
finding_tags:
  hip_replacement_surgery: [study_history]
```

The host checks finding names and vocabulary permissions during validation
and dry runs. Import records these assignments as system-supplied study
configuration. Replaying the same version preserves existing assignments.

For example, the `lx_findings/former_events/surgery.yaml` terminology records
already supply `event`. Register a new package version when changing those records.

During clinical reference import, the host links those names to its shared
finding vocabulary with source `system`. Authorized users can add an association
with source `human` to the same finding, including for a tag already supplied
by the system. The first human assignment retains its author. These are
definition-level labels. Training an NER model on text spans also requires
example text, offsets, and reviewed entity labels.

## Related Guides

- [Terminology releases](terminology-releases.md): versioning, integrity errors and `scripts/kb_catalog.py`
- [KB YAML linting](kb-yaml-linting.md)
- [Terminology](terminology.md)
- [Structure of a valid lx-dtypes package](dtypes-package-structure.md)
- [Study documents and shared study metadata](study-metadata.md): study documents at a glance
