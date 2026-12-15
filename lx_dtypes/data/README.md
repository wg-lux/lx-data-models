# Packaged definitions

## Folder layout

```text
data/
├── README.md, structure.yml   Guide and context manifest
├── definitions.yml            Inventory of every manifest and sidecar (documents, imports nothing)
├── catalog.json               Published releases, digests and package kinds
├── terminology/               Clinical concepts, units and information sources
├── reference_data/            Application, workforce and Green Endoscopy catalogues
├── release_archive/           Earlier package releases and their dependencies
├── report_templates/          Reporting packages over terminology dependencies
├── studies/                   Portable study setup documents (datasets, cohorts, analyses)
├── vocabularies/              Host form choices and import suggestions (not KB records)
│   ├── form_choices/          Study vocabulary baseline, one file per domain
│   │   ├── patient_documents.yml
│   │   ├── cohort_rules.yml
│   │   ├── statistical_analysis.yml
│   │   └── table_import_options.yml
│   └── table_import_vocabulary.yml
├── migrations/
│   └── reference_migrations.yml   Reviewed reference-row changes per target release
└── video_masks/               Processor-specific video mask geometry
```

Only `config.yaml` manifests select knowledge-base records. Everything under
`vocabularies/` and `migrations/` is read by a dedicated loader named in the
file's first line.

## What does `release_archive/` contain?

Git tracks the whole data tree. The `lx-dtypes` version identifies the Python
distribution. Inside it, each data package has its own name and version in
`config.yaml`. The [catalog](catalog.json) lists the available releases of each
package and marks one as the default.

| What you need | Where to look |
| --- | --- |
| The default release of a package | Its folder under `terminology/`, `reference_data/` or `report_templates/` |
| An earlier release and the packages it used | `release_archive/<package>/<release>/` |
| The history of edits to a file | Git history |

For example, [EndoReg 3.0.0](reference_data/endoreg_reference/config.yaml)
loads three packages. Each has its own release, currently `1.0.0`.
They have no earlier releases to archive, so each appears only in
`reference_data/` as a default package.

A host pinned to [EndoReg 2.0.0](release_archive/endoreg_reference/2.0.0/)
still needs the old layout and matching dependencies. The installed library
can load them directly, even on a machine without a Git checkout.
Leave these copies unchanged. Follow the [release guide](../../docs/guides/terminology-releases.md)
when changing a published package.

## Where changes come from

The wheel supplies an immutable baseline for every category. A deployment
keeps its registry, site configuration and user edits outside that baseline.
Use [data_roots.py](../models/interface/data_roots.py) to look up
`CHANNEL_CATEGORIES[DataChannel.FRONTEND]` or a baseline location such as
`DataCategory.FORM_CHOICES.packaged_path()`.

| Channel | Contribution | How it takes effect |
| --- | --- | --- |
| `lx-data-models` | All nine categories in the tree above, including the two separate resources under `vocabularies/` | Install a verified wheel. Provision registered packages separately. |
| `lx-terminology-editor` | Clinical terminology and report template packages | Export a validated ZIP. The receiving host registers an exact release and selects it separately. |
| `lx-annotate` | Report template definitions, study and cohort definitions, and form choices | Save through the relevant host workflow. Publishing cohort choices distributes the saved overrides. |
| Site configuration | Pinned form choices and additional processor masks | The host supplies validated deployment inputs. Duplicate mask names fail validation. |

A channel describes where edits originate. Importing an editor ZIP through
LX-Annotate does not transfer authorship or grant activation rights. A
versioned `package_kind: study` preset exported by the editor goes through
the package workflow. The `studies/` folder holds standalone setup documents.

Only `terminology/`, `reference_data/` and `report_templates/` participate in
current package discovery. Resolve a retained release by its exact identity.
The [registry guide](../../docs/guides/terminology.md) describes the runtime copy.
For form choices, apply baseline, site and cohort edits in that order.

### Adding a resource

Declare its disjoint relative path in [`DataCategory`](../models/data_categories.py),
document its loader in
`definitions.yml` and add it to the relevant authoring channels. A standalone
resource needs a dedicated reader. For a new current package folder, also
declare its `PackageKind` in `PACKAGE_KINDS` and mirror the folder in the native
resolver at `rust/src/models/interface/data_roots.rs`. Run
`tests/unit/lx_dtypes/test_data_definition_layout.py` to check coverage,
native search scope and release isolation.

## Which YAML should I edit?

Start with the change you want. The first comment in each standalone file
identifies its purpose, contract and loader. Both `.yml` and `.yaml` occur in
packages. The filename extension alone cannot tell you what gets loaded.

| Change | Source | How it loads |
| --- | --- | --- |
| Translate a dropdown or limit choices for a study | [Study vocabulary baseline](vocabularies/form_choices/), one file per domain. Put local edits in a [deployment or cohort override](../../docs/guides/study-metadata.md#study-vocabulary). | `load_study_vocabulary` merges the fragments in a fixed order, then applies overrides by group and stored identifier. |
| Define a cohort, its eligibility or its analyses | [Study setup example](studies/research.yml) and [ColoReg protocol](studies/coloreg_resection.yml) | `parse_study_setup_yaml` validates a portable document with datasets and cohorts. |
| Suggest spreadsheet headers or source values | [Import suggestions](vocabularies/table_import_vocabulary.yml) | `load_table_import_vocabulary` can include terms from a selected knowledge base. The importer reviews the mapping. |
| Reconcile an existing reference row with a new release | [Migration rules](migrations/reference_migrations.yml) | `load_reference_migrations` reads reviewed changes for a target release. |
| Define findings, classification choices or units | [Terminology packages](terminology/) | `DataLoader` follows the selected `config.yaml` and its dependencies. |
| Provision host reference rows | [Application catalogues](reference_data/), including the [EndoReg reference manifest](reference_data/endoreg_reference/config.yaml) | The host imports a registered module and version explicitly. |
| Arrange report sections or validate a finding in a template | [Report packages](report_templates/) | The manifest selects reporting records that reference terminology packages. |

For example, to change the German wording of a draft histology report, keep
`histology_draft` and override its `de` label. To add a new histology
classification, author a versioned clinical definition. See
[where each dropdown gets its values](../../docs/guides/study-metadata.md#where-dropdown-values-come-from).

### EndoReg reference data

Use [host records](reference_data/endoreg_host/) for centres and equipment,
[annotations](reference_data/endoreg_annotations/) for labels and models, and
[clinical application records](reference_data/endoreg_clinical_reference/)
for lab values, diseases and medications. Each record type has its own file.
The [combined manifest](reference_data/endoreg_reference/config.yaml) loads
all three through dependencies. Keep definitions in their owning package.
See [package selection and pins](../../docs/guides/dtypes-package-structure.md#shipped-reference-packages).

## How to read the inventory

The lx-dtypes maintainers track the [package structure](../../docs/guides/dtypes-package-structure.md)
in [definitions.yml](definitions.yml). Use `resource_contracts` for the main
document families, `sidecars` for files with dedicated readers and
`source_provenance` for clinical sources and their scope. The inventory
documents ownership. Adding a path there does not import it.
[catalog.json](catalog.json) records published releases, digests and package
kinds. Retained releases under `release_archive/` must keep their original bytes.

Executable numeric rules are terminology contracts, even when authored for a
particular study. Report templates are a separate authoring layer. Host
reference catalogues such as workforce and sustainability definitions live
under `reference_data/`. Their package kind in `catalog.json` is `application_data`.
Annotation mappings and numeric rules are separate sidecars, not ordinary KB lists.
Study metadata must not be added to a terminology manifest's selected data files.
No participating centres, age limits or eligibility rules should be inferred from
clinical concept names; these require an authored study protocol.

`lx_utils_units` is a compatibility composition of `lx_units` and `lx_unit_types`.
The 41 formerly duplicated unit definitions are now owned only by `lx_units`;
references keep their existing names, but unit provenance is `lx_units` and the
wrapper also exposes that package's newer units. Retained release bundles keep
their original definitions. Current working-tree catalog digests reflect these
authoring changes; deployed immutable packages must not be overwritten in place.

Legacy CSV exports have moved to `demo-data/legacy_exports/`; they are not packaged
reference definitions. Unfinished authoring examples live under `demo-data/drafts/`.
Log scaffolding lives under `tests/fixtures/lx_dtypes/logs/`.

## Path migration

Paths are relative to `lx_dtypes/data/`. For the 0.9.1 layout, update
filesystem consumers using this table. The public Python imports and merged
form choices remain unchanged. Existing registry copies stay in place.

| Former location | Current location |
| --- | --- |
| Clinical packages at `<package>/` | `terminology/<package>/` |
| `terminology/config.yaml` | `terminology/DGVS_Terminology/config.yaml`. Child packages retain their paths. |
| `terminology/endoreg_reference/`, `terminology/endoreg_workforce/`, `terminology/endoreg_green_endoscopy/` | `reference_data/<package>/` |
| `terminology/versions/` or `versions/` | `release_archive/` |
| `study_setup/research.yml` and later `study_metadata/*.yml` | `studies/*.yml` |
| `study_vocabulary.yml` | Four files in `vocabularies/form_choices/` |
| `table_import_vocabulary.yml` | `vocabularies/table_import_vocabulary.yml` |
| `reference_migrations.yml` | `migrations/reference_migrations.yml` |

Current `coloreg`, `star_upper_gi`, `mst_3_0`, `dgvs_reporting`, and
`report_template_examples` reporting packages now live in `report_templates/`.
Their module names and versions remain loadable through the common data root.
Extracted concepts live in `terminology/<name>_terminology/` and use that module
name as provenance. Current package digests have been regenerated; historical
release bytes and digests remain unchanged. Consumers pinning current digests
or concept module names must update those references.

For lx-parser evaluation, use the current `terminology` entries in
`definitions.yml` to select concept sources. Exclude the `release_archive` section.
The `report_templates` entries select reporting sources, where only
`report_template`, `report_template_section`, `report_finding` and validator
records are allowed. A `report_finding.finding` value references terminology; it
does not define a finding. Loading a reporting package intentionally composes
its terminology dependencies, so evaluate its own selected files, not its merged
KB. Historical releases under `release_archive/` retain their original mixed
layout and must be excluded from a current-layout evaluation.

A package that loads is structurally supported; this does not establish clinical
approval or successful downstream database projection. For registration and
publication, follow the [authoring guide](../../docs/guides/knowledge-base-authoring.md).

## ColoReg resection study

The current report package `coloreg@0.3.2` depends directly on `endoreg_annotations`
for the snare labels used by its annotation mapping. `coloreg_terminology@0.3.1`
loads without host catalogues. The legacy mapping remains with the archived
`coloreg@0.1.0` release.

The study protocol still pins `coloreg@0.3.0`, which supplies reporting template `coloreg_colonoscopy@2.0.0` for
lesion-linked resection and longitudinal follow-up. The published `0.2.0` package
and its dependency closure remain under `release_archive/coloreg/0.2.0/`.
The [study document](studies/coloreg_resection.yml) stores the four
comparison hypotheses separately from terminology. The canonical
[endpoint and linkage specification](../../docs/guides/coloreg-resection-study.md)
explains protocol-defined primary success, denominators and host responsibilities.
The study document's `analysis_definitions` contains executable descriptive
rules for R0 and explicit draft definitions for protocol-dependent comparisons.
Dataset evaluation is an explicit host action; it reports missingness and does
not perform a statistical significance test.
