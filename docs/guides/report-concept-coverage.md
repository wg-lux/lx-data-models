# Authoritative Finding and Concept Coverage

Owner: lx_dtypes maintainers. This guide describes the versioned coverage
contract for clinical report templates. It is the technical reference for
template authors, backend and frontend developers, and clinical sign-off.

## Purpose and limits

For every approved reporting concept, coverage answers:

- Does the concept apply to the current examination?
- Is a value documented?
- Is the value valid according to the authorized value set?
- Which validators and payload paths support the result?

Coverage does not replace:

- clinical completeness,
- guideline adherence,
- clinical correctness of the concept matrix,
- an effectiveness or quality study.

Those statements need a separate, clinically annotated reference set and a
documented clinical sign-off.

## Authoritative data source

The authoritative result is computed on the server only, from:

1. the knowledge base that was actually loaded,
2. the identified report template,
3. the typed `PExamination` payload,
4. the runtime validators that were executed.

The validation routes return the result under `concept_coverage`:

```text
POST /report-templates/{module}/{template}/validate?version={module_version}
POST /report-templates/{module}/{template}/validate-from-ledger/{id}?version={module_version}
```

See the [HTTP API reference](../api/http.rst) for both routes. Frontends show
the server response. A local heuristic may only be used as a visibly labelled,
non-authoritative fallback for older responses.

## Identity and provenance

Every coverage result contains:

- `contract_version` (`report_concept_coverage_v1`),
- the module name, module version, and module digest,
- the template name, template version, and template digest,
- the resolver name and resolver version,
- a digest of the payload and the validator results.

An identity or digest mismatch must never be repaired automatically. The
operation must fail visibly and must not claim a clinically valid result.

## Concept metadata in a template

Every guideline-based template also publishes its versioned clinical
provenance under `guideline_references`. A reference contains a stable
guideline ID, the issuing organization, version, publication date, canonical
HTTPS address, and the statements, tables, or chapters actually used. A comment
in the YAML is not sufficient provenance, because consumers cannot check it.

```yaml
guideline_references:
  - guideline_id: AWMF-021-022
    title: S2k-Leitlinie Qualitätsanforderungen in der gastrointestinalen Endoskopie
    issuing_organization: DGVS
    version: "2.1"
    publication_date: 2025-07-01
    canonical_url: https://www.dgvs.de/.../S2k-LL-Qualitaetsanforderungen-Endoskopie-v2.1.pdf
    cited_sections:
      - Statement 2.36
      - Chapter 6.1 Colonoscopy
```

The `title` is the official title of the German guideline and stays in its
original language.

An applicable coverage concept needs at least:

```yaml
coverage_version: report_concept_coverage_v1
coverage_concepts:
  - concept_id: colon.polyp.size_mm
    label: Polyp size
    applicability_status: required
    validator_names:
      - colonoscopy_polyp_size_valid
    evidence_path:
      - patient_findings
    finding_selector:
      finding_name: colon_polyp
    concept_value_path:
      - patient_finding_classifications
      - "0"
      - patient_finding_classification_choices
      - "0"
      - classification_choice
    allowed_values:
      - "10"
      - "12"
    guideline_citations:
      - "AWMF-021-022 chapter 6.1.4: polyp classification"
```

The clinical template must define the actual value semantics. Example values
must not be adopted as a clinical value set without review.
`guideline_citations` is copied into the runtime coverage item, so consumers
can show the source directly next to the concept.

Open identifiers that cannot be enumerated must not be modelled as an
artificial `allowed_values` list. Use the closed checks
`value_constraint: non_empty_string` and
`value_constraint: non_empty_string_list` instead. They strictly check the type
and that the value is not empty; an `allowed_values` list must then not be
given as well. Numeric descriptor values use `value_constraint: number_range`
together with `numeric_min` and `numeric_max`; boolean and non-finite values
are explicitly rejected.

Use a `finding_selector` for repeated findings. The builder checks every
matching instance in stable payload order and returns the concrete
`evidence_paths`. A valid first match must not hide a later invalid one.

A `classification_choice` may only be given together with a
`classification_name`. A `not_applicable` concept needs no value path, but it
must have a clinically justified `applicability_reason`.

## Status semantics

Each coverage item has an applicability status, set by the template, and a
validation status, computed at runtime.

| Validation status | Meaning |
| --- | --- |
| `present` | A value is present, explicitly allowed, and all associated validators succeeded. |
| `missing` | No matching finding or instance was found. |
| `unknown` | The value or its context cannot be resolved, or a referenced validator returned no result. No positive statement is allowed. |
| `invalid` | A value is present but not allowed, or a validator failed. |
| `undetermined` | The concept is `not_applicable` under an approved rule, so it is not evaluated. |

`present` must never be derived from a lexical finding name alone or from the
mere existence of a JSON path. Missing units or unresolved synonyms must not
silently count as valid.

## Assisted reporting across specialties

A host can use the same Python review loop for any template with a coverage
matrix. Each specialty owns its concept IDs, labels, selectors, value sets and
approval process. For synthetic radiology and pathology examples, see
`tests/fixtures/lx_dtypes/report_review.yml`. These fragments exercise the
coverage builder and have no clinical approval.

After each draft edit, revalidate the examination. Keep the active template
identity and latest evidence digest with that draft revision. When displaying
a cached response, supply those independently retained values. Copying them
from the cached response itself would defeat the check.

```python
from lx_dtypes import ReportConceptCoverage

coverage = ReportConceptCoverage.model_validate_json(coverage_json)
for item in coverage.review_items(
    expected_identity=active_template_identity,
    expected_evidence_digest=current_evidence_digest,
):
    print(item.concept_id, item.label, item.review_action, item.evidence_paths)
```

The method returns the original items in template order. Use the primary
`evidence_path` when `evidence_paths` is empty. For repeated findings the
paths identify the evaluated occurrences. An aggregate error does not imply
that every occurrence failed.

| Action | Suggested host behavior |
| --- | --- |
| `request_entry` | Ask for the missing required entry. Never infer a negative answer. |
| `review_value` | Show the recorded value and associated validation issues for review. |
| `resolve_evidence` | Check unresolved evidence or a missing validator result before making a claim. |
| `check_applicability` | Resolve unknown applicability or check the rule for an unresolved conditional concept before requesting data. |

Present concepts with known applicability and explicitly excluded concepts
produce no prompt. An empty result only means there are no open coverage
prompts. Show other validator issues separately and retain human sign-off.
The action is a Python property and adds no fields to the v1 JSON response.

Review rejects empty coverage and stale identity or evidence. Concept IDs
must be unique. The builder also rejects conflicting examination or template
names when supplied, and each returned validator must have a boolean `ok`.

## Versioned process evidence and terminology

The workflow supports specialty-defined profiles. The maintained reporting
content is for GI endoscopy. Examples for other fields exercise the contracts
only. A profile owner must arrange clinical review of terminology, mappings,
measurement definitions, applicability rules and templates for each release.

Use `lx_dtypes.models.contracts.process_evidence.ProcessProfile` for the
host-selected definition. Its system URI and version identify the local
concept space. Configure allowed parent kinds, coded value sets, measurement
types and allowed units. A root permits a null parent. The same hierarchy
can describe a study with series or a specimen with blocks and slides.
External identifiers are keyed by namespace URI. Hosts must authorize those
references independently. The contract does not retrieve images or interpret
staging or laterality.

Use stable template concept IDs in `bindings`. Each equivalent external coding
has a system URI, exact version and code. Hosts supply an independent release
index keyed by (system URI, version), with the permitted codes as values.
Load reviewed releases under the applicable licences. No SNOMED CT, LOINC,
ICD, RadLex or UCUM distribution is included. Membership checks cannot
establish clinical equivalence.

`ConceptMap.from_profile(profile, releases)` exports a draft FHIR R4 ConceptMap.
Use `ConceptMap.model_validate_json(data).import_bindings(profile, concept_ids,
releases)` to return a new profile with the replacement bindings. Supply
source IDs from the local catalogue. The supported subset requires versioned
groups and equivalent targets. Unsupported fields and relationships fail
validation. Import does not grant approval.

### Measurements and validation

`PExamination.process_evidence` carries a `process_evidence_v1` document.
Its nodes have stable local IDs, optional parents and typed attributes.
Quantities include a finite number, measurement type and versioned UCUM
coding. Optional lower and upper reference bounds use that same unit.
Legacy records omit the field. The JSON persistence boundary checks shape
and hierarchy. Before accepting or interpreting evidence, validate against
the independently selected profile and releases.

```python
from lx_dtypes.models.contracts.process_evidence import ProcessRule
from lx_dtypes.models.knowledge_base.validators.ValidatorRuntime import (
    evaluate_process_rule,
)

evidence = profile.validate_evidence(payload, releases)
rule = ProcessRule.model_validate(rule_document)
results = evaluate_process_rule(profile, rule, evidence, releases)
```

The rule pins the profile, version and node kind. Its condition uses the
builder fields classification, comparator, value or values, and then_requires.
A measurement rule also pins a unit. Results map each matching node ID to
missing attributes. An empty tuple means no outstanding requirement for
that node. None means unresolved evidence, including a different unit.
An empty mapping means no matching occurrence. No conversion, rounding,
tolerance, clinical inference or sign-off is performed. Legacy finding
values have no independent unit evidence. Keep unit-dependent coverage
unknown unless the host explicitly validates the matching evidence.

### Authoring contract

The builder compiles a single ordered comparison with one or more required
classifications into the existing findings validator query. Regenerate the
frontend snapshot from the same package revision with
`python -m lx_dtypes.models.contracts.report_rules` and compare stdout with
`frontend/src/components/Reporting/reportRuleContract.json` in lx-annotate.
The snapshot defines the operand kinds and German and English phrases for
`report_condition_v1`. Localized labels are presentation only. Persist
identifiers and typed values. The ordinary builder payload does not carry
the profile or measurement unit. A host using process rules must provide
that context separately.

See `tests/unit/lx_dtypes/models/contracts/test_process_evidence.py` for
executable examples.

## Fail-closed rules

The runtime rejects a template with `422` when, among other things:

- `coverage_version` is missing or not supported,
- `coverage_concepts` is missing or empty, or stable concept IDs are missing,
- an applicable rule has no value path or selector,
- there are neither allowed values nor a matching typed value check,
- the validator response is malformed or lists a validator twice,
- the template identity does not match the route.

This is intentional. A template without a clinically authorized coverage matrix
is not ready for production and must not return a seemingly complete result.

A referenced validator that returns no result does not reject the template;
the affected concept is reported as `unknown`.

## Review and approval

Before clinical approval, at least the following are required:

1. Clinically annotated positive, negative, not-applicable, and invalid cases.
2. Tests for missing, unknown, and unresolved values.
3. Tests for several instances of the same finding type.
4. Evidence of the module and template version and digest.
5. Reproducible evidence paths and validator results.
6. Separate review of technical coverage and clinical completeness.
7. Documented clinical approval of value sets, rules, and units.

## Implementation

In this repository:

- Contract: `lx_dtypes/models/knowledge_base/report_template/ReportConceptCoverage.py`
- Template metadata: `ReportTemplateCoverage.py`
- Runtime builder: `ReportConceptCoverageBuilder.py`
- API: `lx_dtypes/django/api/report_template_routes.py`

In lx-annotate:

- Frontend contract: `frontend/src/types/reportTemplate.ts`
- Frontend display: `frontend/src/views/reporting/ReportingShell.vue`
