# Packaged definitions

## Folder layout

```text
data/
├── README.md, structure.yml   Guide and context manifest
├── definitions.yml            Inventory of every manifest and sidecar (documents, imports nothing)
├── catalog.json               Published releases, digests and package kinds
├── terminology/               Clinical concepts and host reference catalogues (KB packages)
│   └── versions/              Retained release bytes; never edit
├── report_templates/          Reporting packages over terminology dependencies
├── study_metadata/            Portable study setup documents (datasets, cohorts, analyses)
├── vocabularies/              Host form choices and import suggestions (not KB records)
│   ├── study/                 Study vocabulary baseline, one file per domain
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

## Which YAML should I edit?

Start with the change you want. The first comment in each standalone file
identifies its purpose, contract and loader. Both `.yml` and `.yaml` occur in
packages. The filename extension alone cannot tell you what gets loaded.

| Change | Source | How it loads |
| --- | --- | --- |
| Translate a dropdown or limit choices for a study | [Study vocabulary baseline](vocabularies/study/), one file per domain. Put local edits in a [deployment or cohort override](../../docs/guides/study-metadata.md#study-vocabulary). | `load_study_vocabulary` merges the fragments in a fixed order, then applies overrides by group and stored identifier. |
| Define a cohort, its eligibility or its analyses | [Study setup example](study_metadata/research.yml) and [ColoReg protocol](study_metadata/coloreg_resection.yml) | `parse_study_setup_yaml` validates a portable document with datasets and cohorts. |
| Suggest spreadsheet headers or source values | [Import suggestions](vocabularies/table_import_vocabulary.yml) | `load_table_import_vocabulary` can include terms from a selected knowledge base. The importer reviews the mapping. |
| Reconcile an existing reference row with a new release | [Migration rules](migrations/reference_migrations.yml) | `load_reference_migrations` reads reviewed changes for a target release. |
| Define findings, classification choices, units or host reference records | [Terminology packages](terminology/), including the [EndoReg reference manifest](terminology/endoreg_reference/config.yaml) | `DataLoader` follows each `config.yaml` and its dependencies. The host explicitly provisions database rows. |
| Arrange report sections or validate a finding in a template | [Report packages](report_templates/) | The manifest selects reporting records that reference terminology packages. |

For example, to change the German wording of a draft histology report, keep
`histology_draft` and override its `de` label. To add a new histology
classification, author a versioned clinical definition. See
[where each dropdown gets its values](../../docs/guides/study-metadata.md#where-dropdown-values-come-from).

## How to read the inventory

The lx-dtypes maintainers track the [package structure](../../docs/guides/dtypes-package-structure.md)
in [definitions.yml](definitions.yml). Use `resource_contracts` for the main
document families, `sidecars` for files with dedicated readers and
`source_provenance` for clinical sources and their scope. The inventory
documents ownership. Adding a path there does not import it.
[catalog.json](catalog.json) records published releases, digests and package
kinds. Retained releases under `terminology/versions/` must keep their original bytes.

Executable numeric rules are terminology contracts, even when authored for a
particular study. Report templates are a separate authoring layer. Host reference catalogues such as workforce
and sustainability definitions live under `terminology/` but are classified as
`application_data` packages in `catalog.json`; they are not cohort metadata.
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

Former `data/<package>/` paths are now `data/terminology/<package>/`.
The former `data/terminology/config.yaml` aggregator is now
`data/terminology/DGVS_Terminology/config.yaml`; its existing child packages retain
their paths. `data/study_setup/research.yml` is now
`data/study_metadata/research.yml`. In 0.9.0, `data/study_vocabulary.yml` was
split into `data/vocabularies/study/<domain>.yml`,
`data/table_import_vocabulary.yml` moved to `data/vocabularies/`, and
`data/reference_migrations.yml` moved to `data/migrations/`. Their loader
functions and merged results are unchanged. Update filesystem/resource consumers to these
paths. Public Python imports remain unchanged. Existing registry copies are not
moved automatically.

Current `coloreg`, `star_upper_gi`, `mst_3_0`, `dgvs_reporting`, and
`report_template_examples` reporting packages now live in `report_templates/`.
Their module names and versions remain loadable through the common data root.
Extracted concepts live in `terminology/<name>_terminology/` and use that module
name as provenance. Current package digests have been regenerated; historical
release bytes and digests remain unchanged. Consumers pinning current digests
or concept module names must update those references.

For lx-parser evaluation, use the current `terminology` entries in
`definitions.yml` (exclude `role: retained_release`) to select concept sources.
The `report_templates` entries select reporting sources, where only
`report_template`, `report_template_section`, `report_finding` and validator
records are allowed. A `report_finding.finding` value references terminology; it
does not define a finding. Loading a reporting package intentionally composes
its terminology dependencies, so evaluate its own selected files, not its merged
KB. Historical releases under `terminology/versions/` retain their original mixed
layout and must be excluded from a current-layout evaluation.

A package that loads is structurally supported; this does not establish clinical
approval or successful downstream database projection. For registration and
publication, follow the [authoring guide](../../docs/guides/knowledge-base-authoring.md).

## ColoReg resection study

`coloreg@0.3.0` supplies reporting template `coloreg_colonoscopy@2.0.0` for
lesion-linked resection and longitudinal follow-up. The published `0.2.0` package
and its dependency closure remain under `terminology/versions/coloreg/0.2.0/`.
The [study document](study_metadata/coloreg_resection.yml) stores the four
comparison hypotheses separately from terminology. The canonical
[endpoint and linkage specification](../../docs/guides/coloreg-resection-study.md)
explains protocol-defined primary success, denominators and host responsibilities.
The study document's `analysis_definitions` contains executable descriptive
rules for R0 and explicit draft definitions for protocol-dependent comparisons.
Dataset evaluation is an explicit host action; it reports missingness and does
not perform a statistical significance test.
