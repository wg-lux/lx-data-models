# Study documents and shared study metadata

Start here if you are setting up a study. The first section shows which
documents describe a study and where each one is explained.

Owner: lx_dtypes maintainers. This guide owns the `StudyMetadata` contract
(`lx_dtypes.models.contracts.study_metadata.StudyMetadata`): its fields, its
validation, and how hosts evaluate it.

## Study documents at a glance

Several documents describe a study. The main distinction is between reusable
terminology and study-specific configuration. Terminology packages own the
clinical concepts, such as examinations and findings, and are reused by many
studies. Study presets, setups and cohorts do not define concepts. They only
*reference* concepts by exact `module@version`, so a study keeps meaning the
same thing when a newer terminology release appears.

| Document | What it is for | Where it lives | Versioning and terminology pins | Owning guide |
| --- | --- | --- | --- | --- |
| `StudyPreset` | Describes how a host sets up a registry study: centres, labels, and the study's terminology. | Record in a `study`-kind package | Versioned with its package (name and version). Lists exact terminology in `study_metadata`; each listed release must be reachable through the package's `depends_on`. | [First study package](dtypes-package-structure.md#start-here-your-first-study-package), [Package kinds](package-kinds.md) |
| `StudyMetadata` (`study_metadata`) | Shared protocol details: participating centres, age groups, inclusion criteria, label display, and analyses. | Block inside a preset, a saved cohort, or a setup cohort; never on its own | Versioned with the document that contains it. `terminology_requirements` names exact `module` and `version`. | This page: [Fields](#fields) |
| `StudySetupDefinition` | Defines the image/video datasets and saved live cohorts of one research project. | Standalone YAML document | `definition_version` identifies the revision, and the setup digest identifies its content. Each cohort pins terminology through its `study_metadata`. | [Dataset and live-cohort setup templates](knowledge-base-authoring.md#dataset-and-live-cohort-setup-templates) |
| `StudyExchangeBundle` | Moves study evidence between hubs or into an Excel workbook: definitions, collected observations, and assessments. | Exchange payload (canonical JSON or workbook) | Contains current and historical definitions and the exact package snapshots they were evaluated with. | [Study exchange](cross-layer-validation.md#study-exchange-and-researcher-spreadsheets) |
| Deployment setup v2 | Chooses one host site's centre and its approved packages. Owned by the host (endoreg-db). | Standalone YAML document for the host | `schema_version: '2.0'`; exact `module` and `version` for each package, optionally pinned by a dependency-closure digest. | [Deployment setup v2](dtypes-package-structure.md#deployment-setup-v2) |
| Configured study inference | Statistical tests and regression for a saved cohort. | `analysis_definitions` inside `study_metadata` | Versioned with the containing setup; each analysis names an exact `module` and `version` that must also appear in `terminology_requirements`. Results carry an analysis digest. | [Configured study inference](study-inference.md) |

## Where metadata is used

Three documents carry `study_metadata`:

- `StudyPreset.study_metadata` in `lx_dtypes.models.knowledge_base.study_preset`
- `CohortDefinitionFields.study_metadata` in `lx_dtypes.models.contracts.cohort_definition`
- each entry of `StudySetupDefinition.cohorts` in `lx_dtypes.models.contracts.study_setup`

## Boundaries

- `lx-dtypes` validates structure and declared references. Hosts resolve
  terminology and evaluate patient eligibility.
- A `StudyPreset` remains a knowledge-base record. A `StudySetupDefinition`
  remains a separate, portable configuration document.
- Metadata never grants center access, imports patient data, activates
  packages, or chooses host filesystem paths.

## Fields

| Field | Identity | Contents and validation |
| --- | --- | --- |
| `vocabulary` | group and `value` | Optional [study vocabulary](#study-vocabulary) edits for form controls. |
| `label_presentation` | — | Optional annotation label display configuration. See [Label presentation](#label-presentation). |
| `participating_centers` | `center_key` | Stable center key and human-readable name. Duplicate keys are rejected. |
| `age_groups` | `name` | Integer `minimum_age` and optional `maximum_age`, inclusive, between 0 and 150. Reversed bounds, duplicate names, booleans, and numeric strings are rejected. |
| `terminology_requirements` | `module`, `version` | Exact package identities. Several versions of the same module are permitted. |
| `inclusion_criteria` | `name` | A named criterion with an optional description and one or more concept references. |

Each inclusion-criterion concept reference has the fields `module`, `version`,
`kind`, and `name`. `kind` is `examination` or `finding`. Every concept must
name a declared terminology requirement, and duplicate references are
rejected.

## Where dropdown values come from

| Control in LX-Annotate | Source of the choices | What controls availability |
| --- | --- | --- |
| Document type during PDF review | The `document_type` group supplies German and English labels for `DocumentType` identifiers. | Review accepts draft and final reports and histology reports. A study can narrow that set. An observed type such as `referral` can still appear in a cohort filter or on a historical record. |
| Gender in patient forms and table mapping | The `gender` group supplies names and aliases. The host matches identifiers to local gender rows. | A patient or table selection needs exactly one matching database row. A new cohort option alone cannot create a global reference record. |
| Gender in anonymization review | The same vocabulary resolves an input such as `d` to `other` and displays **Divers** in German. | Review can use baseline entries before a patient exists. An additional cohort identifier needs a local row. `unknown` remains a separate choice. |
| Analysis methods, rule operators, roles and import formats | Named groups such as `inference_method`, `operator`, `role` and `date_format` | Each control must use values supported by its typed contract. Required defaults remain selectable. |
| Findings, examinations, classifications and their clinical choices | The selected terminology package and its dependencies | The exact release and applicable clinical relationships determine the available terms. |
| Annotation labels and scopes | Provisioned labels and versioned label sets, with study presentation in `study_metadata.label_presentation` | The study can change display names, colours and scope membership while preserving label identity. |
| Centres, existing examinations and spreadsheet columns | Authorized host records or the inspected source file | The actual records or columns must exist. Vocabulary edits cannot supply their IDs or grant access. |

The [spreadsheet vocabulary](../../lx_dtypes/data/vocabularies/table_import_vocabulary.yml)
helps propose mappings. In the study table assistant, gender spellings and date
formats come from the effective study vocabulary. Review the proposed mapping
before importing rows.

## Study vocabulary

The packaged [study vocabulary](../../lx_dtypes/data/vocabularies/study/) supplies
German and English labels before study assignment. It is split by domain:
[patient and document choices](../../lx_dtypes/data/vocabularies/study/patient_documents.yml),
[cohort rules](../../lx_dtypes/data/vocabularies/study/cohort_rules.yml),
[statistical analysis](../../lx_dtypes/data/vocabularies/study/statistical_analysis.yml)
and [spreadsheet import options](../../lx_dtypes/data/vocabularies/study/table_import_options.yml).
Each group and its required defaults live in exactly one file;
`load_study_vocabulary` merges them in a fixed order into one effective
vocabulary, so overrides still address a group by name. The application stores each
option’s `value`. The current `endoreg_reference@2.0.0` catalogue supplies gender
identifiers. The loader reads gender spellings from the verified
`endoreg_reference@1.1.0` release, which contains the alias records.
Document types follow the `DocumentType` contract. Historical types can be
displayed even when PDF validation does not accept them.

### Keeping studies comparable

Two centres can call `report_final` **Finaler Befund** and **Abschlussbericht**
and still group records by the same identifier. A centre may also need to
recognize a local spreadsheet code, while a protocol may allow only final
reports. Apply a site-wide change at deployment and keep a protocol restriction
with its cohort. A shared baseline lets reviewers inspect just those differences.

Hiding drafts during review leaves earlier records and cohort membership
unchanged. If the analysis must exclude drafts, specify that rule in the cohort
definition. Before pooling data, compare eligibility rules, terminology versions,
available choices and alias mappings. Keep the deployed vocabulary digest, if
used, alongside the study revision and package versions. The study document
contains its own edits and inherits the receiving host's defaults.

### Applying overrides

To change the default labels for a deployment, provide a separate YAML document
to `lx_dtypes.models.interface.study_vocabulary.parse_study_vocabulary_overrides`.
The host owns the file location and permissions.

```yaml
schema_version: '1.0'
groups:
  document_type:
    - {value: report_final, de: Abschlussbericht}
```

Use `study_metadata.vocabulary` to change individual fields for a cohort.
The next fragment belongs inside one entry of `cohorts` in a study setup.
An omitted field retains its inherited value. An explicit alias list replaces
the inherited list. Each gender or validation tag absent from the packaged
defaults needs both labels in the study, even if a deployment has already added
that choice. This lets another host validate the study independently.

```yaml
study_metadata:
  vocabulary:
    document_type:
      - {value: report_final, de: Studienabschlussbericht}
      - {value: report_draft, selectable: false}
    gender:
      - {value: other, de: Divers, aliases: [d, divers, diverse, x]}
```

With both examples applied, a German reviewer sees **Studienabschlussbericht**
for `report_final` in that cohort and **Abschlussbericht** elsewhere on the site.
Both save `report_final`. Removing the cohort edit restores the site wording.

Call `load_study_vocabulary(metadata.vocabulary, deployment=deployment)` to
apply the deployment layer first and the study layer last. The result is a
separate object. Use `resolve` for selectable identifiers and `label` for
display, including historical records. The loader rejects unknown groups,
ambiguous aliases, changes that disable required defaults and attempts to enable
display-only values. Only `gender` and `validation_tag` accept additional
identifiers. Gender identifiers begin with a lowercase ASCII letter and contain
up to 255 lowercase letters, digits, underscores or hyphens. The host still
checks local reference availability and access to patient records.

## Resolving terminology references

Parsing setup YAML checks the declared package identities without loading a
registry. Package lint resolves a preset against its declared dependencies.
A [study exchange bundle](cross-layer-validation.md#study-exchange-and-researcher-spreadsheets)
performs the same concept checks for current cohorts and for historical cohort
definitions (the definitions as they were when data was collected, which may
differ from the cohort as edited today), using the included package snapshots.
A name in another version or a different concept category cannot satisfy a
reference.

A text extraction rule must target a finding declared in the same version
as an inclusion concept or analysis unit. For a classification rule, the
classification and its selected choice must both exist in that package or its
dependencies, and the choice must belong to the classification.

## Authoring shorthands

The parser accepts three shorthands. Serialization always emits the canonical
long form, so a shorthand document and its long-form equivalent have the same
[setup digest and analysis digest](knowledge-base-authoring.md#setup-digest-and-analysis-digest)
(`content_sha256` and `analysis_digest`). You can always write the long form.

| Shorthand | Canonical meaning |
| --- | --- |
| Omit both `module` and `version` on a concept, analysis definition, or text-extraction rule while exactly one `terminology_requirements` entry exists | The entry uses that requirement's identity. With several requirements, every entry must be explicit. |
| A rule given as one predicate mapping, or as a list of predicates | `{mode: all, predicates: [...]}`. Use the long form for `mode: any`. |
| A `label_presentation.labels` entry given as a bare name | `{name: <label>}` with no display overrides. |

The [study reporting setup](../examples/study_metadata/study_reporting.yml)
uses all rule and identity shorthands and is validated by the test suite.

## Label presentation

`label_presentation` configures how annotation labels are displayed for a
study. When it is absent or `null`, hosts show the unscoped label catalog.

- `labels` is an ordered list of canonical label `name` references, each with
  an optional `display_name` and a six-digit hex `color`.
- `scopes` is an ordered list of presentation groups for different levels of
  expertise. Each scope has a unique `name`, a `display_name`, and an ordered
  list of `labels` that must reference configured labels.
- `locked: true` makes the configured label names the allowed-label whitelist
  for requests explicitly scoped to this study. An empty locked list allows no
  new label assignments.

The following example is validated by the test suite:

```{literalinclude} ../examples/study_metadata/label_presentation.yml
:language: yaml
```

Label presentation never changes identities or permissions:

- Display names and colors never change canonical annotation or prediction
  identities.
- Scopes organize presentation. They are not roles and do not grant
  authorization.
- Selecting a study is optional. Unscoped annotation is unchanged, and
  existing annotations remain visible.
- Hosts enforce the whitelist when labels are assigned, resolve references
  against their own catalog, and keep their access checks.

## Host evaluation

Hosts such as lx-annotate evaluate metadata as follows:

| Aspect | Rule |
| --- | --- |
| Criteria | All criteria are required. Concept references inside one criterion are alternatives. |
| Terminology version | Use the module and version recorded on the examination, never the currently active terminology inferred from a name. |
| Finding evidence | An active `PatientFinding` that belongs to the same examination. |
| Age | Completed years at examination start, from the stored birth date. A missing date fails an age constraint. |
| Age groups | Alternative inclusive ranges. A February 29 birthday is reached on March 1 in non-leap years. |
| Centers | Restrict the patient-center scope the user is already authorized for to the participating keys. |
| Dependencies | Saving and previewing require all declared packages and concepts to resolve locally. |

## Compatibility

- Metadata is optional for existing cohorts and presets. Empty metadata adds
  no eligibility restrictions.
- Portable documents are parsed by
  `lx_dtypes.utils.study_setup_yaml.parse_study_setup_yaml`.
- Consumers must install a version that contains this contract. Older parsers
  reject the new fields.
- Host importers must explicitly preserve and evaluate this metadata before
  claiming operational compatibility.
