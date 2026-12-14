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
| `label_presentation` | — | Optional annotation label display configuration. See [Label presentation](#label-presentation). |
| `participating_centers` | `center_key` | Stable center key and human-readable name. Duplicate keys are rejected. |
| `age_groups` | `name` | Integer `minimum_age` and optional `maximum_age`, inclusive, between 0 and 150. Reversed bounds, duplicate names, booleans, and numeric strings are rejected. |
| `terminology_requirements` | `module`, `version` | Exact package identities. Several versions of the same module are permitted. |
| `inclusion_criteria` | `name` | A named criterion with an optional description and one or more concept references. |

Each inclusion-criterion concept reference has the fields `module`, `version`,
`kind`, and `name`. `kind` is `examination` or `finding`. Every concept must
name a declared terminology requirement, and duplicate references are
rejected.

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
