# Django Host Integration Contract

This guide defines the supported integration contract for embedding
`lx_dtypes.django.api` into a host Django application.

Use this guide when:

- you want to mount the `lx_dtypes` API in another Django project
- you need the minimum required host ORM models
- you want to know which settings and environment variables are mandatory

This is a contract document, not an internal implementation walkthrough.

## Medical records and examination alternatives

The canonical reference catalog includes `MedicationReference` and
`LabValueReference`; use the standard reference catalog loader rather than
host-specific replacement shapes. Medication ledger records and create/update
contracts carry optional timezone-aware `start_at` and `end_at`. End-only and
reversed periods are invalid; PATCH hosts must validate the merged period.
Lab normal ranges reject nonfinite or reversed bounds.

`lx_dtypes.models.contracts.examination_revision` defines complete clinical
snapshot, optional evidence selection, revision write/read and case selection
contracts. Clinical content reuses `DtypesRecordPersistencePayload`,
`PatientMedicationCreate` and `PatientLabValueCreate`. Report-only, video-only,
combined and media-free snapshots are valid shapes. Annotation coordinates pin
integer presentation timestamps and a rational stream time base to the processed
artifact hash. These contracts do not finalize records or authorize media use:
the host owns persistence, transactions, scope checks, version conflicts,
finalization and case lifecycle. EndoReg's canonical host guide is
`docs/case_graph_persistence.md` in the endoreg-db repository.

`FindingDjango` preserves the canonical finding's `text_extraction` rules during
DataDict synchronization. Apply migration `0007_findingdjango_text_extraction`
before importing findings; existing rows receive an empty rule list.

## Required Settings

The host project must configure:

- `LX_DTYPES_HOST_MODELS_MODULE`
  Python import path to a module that exports the required Django ORM models.
- `LX_DTYPES_KB_REGISTRY`
  Path to the versioned registry containing an explicit active module and
  version. Findings, classifications, templates, and validation all resolve
  through this registry. Django uses this setting first, then
  `TERMINOLOGY_ROOT/registry.json` if configured, then the environment
  variable.

The deployment account needs write access to the registry directory for uploads
and channel installs. Both store validated package files under
`terminology-packages/` alongside the registry. In the lx-annotate NixOS
deployment, the registry lives at `<encrypted data directory>/terminology/registry.json`.

Before starting Django, run the strict package-owned bootstrap boundary:

```bash
lx-dtypes-kb-registry bootstrap
```

The command reads `LX_DTYPES_KB_REGISTRY`, provisions every packaged provider
identity, selects the packaged default only when no active identity exists, and
fully loads every packaged bundle. Django startup does not silently seed or
repair registry state. Bootstrap failure must block service startup.

The registry's `active` field is a user-interface preference, not an evaluation
identity. Reporting endpoints never infer a template version from it. Clients
read the opaque `revision` returned by `GET /terminology/bundles` and must send
it as `expected_revision` when calling `POST /terminology/bundles/select`.
Selection is serialized with an inter-process lock and stale revisions return
`409`, preventing silent last-writer-wins updates. Import registers a new bundle
without changing `active`; activation is a separate compare-and-swap request.

Example:

```python
# settings.py
LX_DTYPES_HOST_MODELS_MODULE = "endoreg_db.integrations.lx_dtypes_host_models"
LX_DTYPES_KB_REGISTRY = "/var/lib/host/terminology/registry.json"
```

Use the same `LX_DTYPES_KB_REGISTRY` environment variable for the bootstrap and
[channel install](package-kinds.md#configure-and-install-from-a-channel) commands.

## Report-template discovery

`GET /terminology/report-templates` discovers published, production-ready
report templates across every registered module/version without changing the
active preference. Optional `examination` filters template summaries by the
canonical examination name. The response carries the registry `revision` and
`bundles`; each bundle exposes its exact module/version, public metadata,
`templates`, and nullable `error`. Summaries contain template name/version,
examination, and localized names. A valid concept-only package returns an empty
template list; an unavailable or invalid package returns an explicit error
without preventing discovery of usable templates in other versions. Server
filesystem paths are never part of these responses.

Clients choose a template and its supplying bundle version together, then load
it through `/report-templates/{module_name}/{template_name}?version=...` and
persist the selected identity with the examination. Template versions identify
the template definition; bundle versions identify the complete terminology
graph. A template cannot safely be applied to an arbitrary different graph.
Draft and readiness-blocked templates stay unavailable to normal reporting.

## URL Mounting

Mount the API by including `lx_dtypes.django.urls` or by exposing
`lx_dtypes.django.api.main.api.urls` directly.

Example:

```python
from django.urls import include, path

urlpatterns = [
    path("", include("lx_dtypes.django.urls")),
]
```

The shipped URL config exposes the API under `base_api/`. The
[HTTP API reference](../api/http.rst) lists every route with its parameters,
authentication, and error responses.

## Required Exported ORM Models

The module referenced by `LX_DTYPES_HOST_MODELS_MODULE` must export these names:

- `Examination`
- `Finding`
- `FindingClassification`
- `FindingClassificationChoice`
- `PatientExamination`
- `PatientFinding`
- `PatientFindingClassification`

If any required model export is missing, API import or runtime requests fail.

For state-changing patient-finding routes it must also export:

- `authenticate_request_user(request)`
  Resolves an authenticated Django session principal or validates a Bearer token.
  It must return `None` for missing or invalid credentials.
- `patient_finding_access_allowed(request, patient_finding)`
  Performs object-level authorization. It must return `False` for users without
  a center assignment and for findings outside the user's center. Staff or
  superusers may be granted cross-center access by the host policy.
- `patient_examination_access_allowed(request, patient_examination)`
  Applies the same object-level policy before a finding can be created for an
  examination.
- `patient_findings_queryset_for_request(request)`
  Returns only active findings visible to the authenticated principal. It must
  return an empty queryset for anonymous or unscoped users.

Patient-finding list, create, patch, classification and delete routes require an
authenticated principal and fail closed when the corresponding authorization
callback is absent. Foreign-center objects return 404, while list responses are
filtered to the caller's center. Deactivation records the authenticated actor
and server timestamp. Each mutation refreshes the persisted LXDM record in the
same database transaction.

## Persisted LXDM Record Contract

Hosts must treat
`lx_dtypes.models.contracts.DtypesRecordPersistencePayload` as the canonical
type for the JSON record attached to an examination. Import
`parse_dtypes_record_persistence_payload` at input and storage boundaries and
`dump_dtypes_record_persistence_payload` when writing a JSON field. Do not copy
the schema into a host serializer or maintain a reduced dictionary shape.

The contract is the complete `PExamination` ledger graph: patient and examiner
references, examination identity, knowledge-base module/version, findings,
classifications, choices and descriptors, interventions, and indications.
Unknown fields are rejected at every nested level. Host-only database IDs and
authorization data are not accepted from this payload; the host resolves those
from the authenticated request and URL-scoped examination.

Before persistence, the host must additionally verify that:

- `payload.examination` equals the host examination name;
- every finding's `patient_examination` equals the URL/model examination ID;
- knowledge-base module/version are installed and supported by the deployment.

The persistence contract is public starting with `lx-dtypes` 0.2.1. A host
using the strict contract must require `lx-dtypes>=0.2.1,<0.3`. Patch releases
may add helpers but do not add required JSON fields. A new required field,
changed field meaning, or incompatible nested shape requires a minor release;
hosts must reject unsupported versions until their adapter and backfill have
been tested.

## Required Model Contract

`lx_dtypes` does not require your models to inherit from package-owned Django
base classes. It only depends on a narrow set of fields, relations, and methods.

### `Examination`

Required:

- `id`
- `name`
- `get_available_findings()`

`get_available_findings()` must return an iterable/queryset of `Finding` objects
that are valid for that examination.

For large catalogs, request
`GET /examinations/{examination_id}/findings/?module_name=example&module_version=1.0.0&limit=100&offset=0`
under the mounted API prefix. Keep the module, version and optional
`patient_examination_id` fixed across requests. The server filters by the
knowledge base before paging in ascending finding ID order. It loads related
classifications, types, choices and supported tags in batches for the selected
page. The host still supplies the examination’s candidate findings on each call.

The page contains `count` (all permitted findings), `offset` (zero-based) and
`results`. Read `classifications` on each row. Pages omit its duplicate
`FindingClassifications` alias. Advance by the number of returned rows until
the total is reached. Restart if the count changes or IDs overlap. The limit
must be 1–200 and the offset nonnegative. Omitting both returns the original
array in host order, including the alias.

### Starting from an indication or intervention

The same examination, pinned identity and page bounds apply to
`GET /examinations/{examination_id}/indications/` and
`GET /examinations/{examination_id}/interventions/`. Without a limit each
returns an array. Indication pages use ascending host IDs. Classifications
include selectable host choices allowed by the pinned terminology. Hosts may
expose linked interventions through `expected_interventions` or `interventions`.

Interventions use canonical names as keys and sort by name. Each node lists
`findings` it can treat, `caused_findings` it may cause, and `indications` that
reference it. Only links declared for this examination contribute nodes.
Selecting a node never implies that any related finding was observed.

Report submissions can include `patient_interventions`, a list of distinct
canonical names. Omission preserves the examination ledger and an empty list
clears the selection. The host checks membership before saving the examination
and report snapshot. Finding-specific interventions and their timing remain on
the individual findings. Standalone selections do not satisfy finding-specific
requirements.

### `Finding`

Required:

- `id`
- `name`
- `description`
- `finding_classifications`

`finding_classifications` must support:

- `.all()`
- `.prefetch_related("choices", "classification_types")`
- `.filter(id=...)`

### `FindingClassification`

Required:

- `id`
- `name`
- `description`
- `classification_types`
- `choices`

`classification_types` must support `.all()`.

`choices` must support:

- `.all()`
- `.filter(id=...)`

### `FindingClassificationChoice`

Required:

- `id`
- `name`
- `description`
- `subcategories`
- `numerical_descriptors`

### `PatientExamination`

Required:

- `id`
- `knowledge_base_module` or empty value
- `knowledge_base_version` or empty value
- `examiners`
- `patient_id` or `patient.pk`
- `examination_safe` or `examination`

The effective examination object must expose:

- `name`
- `get_available_findings()`

`examiners` may be a Django relation with `.all()` or a plain list-like object.

Examination-bound catalog requests require both persisted knowledge-base fields.
Missing or partial identities return `409 knowledge-base-identity-required`,
including when the request supplies an explicit module and version. A complete
persisted identity that differs from the requested identity returns
`409 knowledge-base-identity-conflict`. Catalog reads never bind the examination
to the request identity or the registry's active selection. The host must persist
the intended identity through its validated examination/report workflow before
requesting the examination-bound catalog.

### `PatientFinding`

Required fields:

- `id`
- `patient_examination`
- `patient_examination_id`
- `finding`
- `finding_id`
- `is_active`
- `created_at`
- `updated_at`
- `deactivated_at`
- `deactivated_by`

Required manager/queryset behavior:

- `objects.filter(...)`
- `.select_related("patient_examination", "finding")`
- `.first()`
- iteration over filtered querysets

Required relations:

- `classifications`

`classifications` must support:

- `.all().delete()`
- `.filter(is_active=True)`
- `.select_related("classification", "classification_choice")`

The model should also enforce your host application's uniqueness and lifecycle
rules for active findings. `lx_dtypes` will not create those constraints for you.

### `PatientFindingClassification`

Required create fields:

- `finding`
- `classification`
- `classification_choice`
- `is_active`

Required read fields:

- `id`
- `classification`
- `classification_id`
- `classification_choice`
- `classification_choice_id`
- `subcategories`
- `numerical_descriptors`
- `is_active`

## Behavioral Assumptions

The API assumes the host application owns persistence and business rules.

Specifically:

- `PatientFinding` lifecycle is implemented by the host model.
- every patient-finding read or mutation is authenticated and host-scoped
- uniqueness of active findings per examination is enforced by the host DB/model
- `examination_safe` is preferred when present, then `examination`
- active classifications are identified with `is_active=True`
- host primary keys are stable integer-like identifiers accepted by Django ORM filtering

## What `lx_dtypes` Validates

The package validates:

- whether a requested finding is allowed for the selected examination
- whether a classification belongs to the selected finding
- whether a classification choice belongs to the selected classification
- whether those concepts are also present in the selected `lx_dtypes` knowledge-base module

The package does not validate:

- your host model migrations
- your DB constraints
- your auth model
- your custom auditing fields
- your admin integration

## EndoReg Patient Medical Ledger

`lx_dtypes.models.ledger.medical` provides typed, persistence-independent
ledger records for the patient-owned medical models in
`endoreg_db.models.medical.patient`:

- `PatientDisease`
- `PatientEvent`
- `PatientLabSample` and its nested `PatientLabValue` records
- `PatientMedication`
- `PatientMedicationSchedule` and its nested medications
- `PatientMedicalLedger`, the aggregate patient medical graph

The adapter functions accept loaded EndoReg model instances but deliberately
do not import `endoreg_db`. EndoReg remains the owner of database fields,
constraints, query planning, and lifecycle behavior; `lx_dtypes` owns only the
validated cross-repository representation.

Build the aggregate at a service boundary after loading the required
relationships:

```python
from lx_dtypes.models.ledger.medical import build_patient_medical_ledger

ledger = build_patient_medical_ledger(
    patient,
    diseases=patient.diseases.prefetch_related("classification_choices"),
    events=patient.events.select_related("event", "classification_choice"),
    lab_samples=patient.lab_samples.select_related("sample_type").prefetch_related(
        "values__lab_value",
        "values__unit",
    ),
    lab_values=patient.lab_values.select_related("lab_value", "sample", "unit"),
    medications=patient.patientmedication_set.select_related(
        "medication",
        "medication_indication",
        "unit",
    ).prefetch_related("intake_times"),
    medication_schedules=patient.patientmedicationschedule_set.prefetch_related(
        "medication__medication",
        "medication__medication_indication",
        "medication__unit",
        "medication__intake_times",
    ),
)
```

Adapters fail loudly for missing required relations, invalid dates/timestamps,
or non-JSON clinical payloads. EndoReg primary keys are retained in
`external_ids["endoreg_db"]`, and the corresponding ledger UUID is derived
deterministically from the model name and primary key. Callers must load
relations before conversion; the adapters do not issue or hide database
queries. Patient and sample links use primary keys only; patient names and
other identifying demographics are never copied into this medical ledger
graph.

## Minimal Host Module Sketch

```python
# myapp/models.py
from .medical import (
    Examination,
    Finding,
    FindingClassification,
    FindingClassificationChoice,
    PatientExamination,
    PatientFinding,
    PatientFindingClassification,
)

__all__ = [
    "Examination",
    "Finding",
    "FindingClassification",
    "FindingClassificationChoice",
    "PatientExamination",
    "PatientFinding",
    "PatientFindingClassification",
]
```

## Integration Checklist

- Set `LX_DTYPES_HOST_MODELS_MODULE`.
- Set `LX_DTYPES_KB_REGISTRY` and provision a loadable active identity.
- Export the seven required ORM model names from that module.
- Ensure `Examination.get_available_findings()` returns host `Finding` instances.
- Ensure `PatientFinding.classifications` exposes active classification rows.
- Mount `lx_dtypes.django.urls`.
- Run the API tests in your host project against your own models.

## Stability Statement

The intended stable contract is:

- settings names
- exported model names
- the required field/relation surface listed above
- URL prefix and response behavior documented by the API tests

Everything else should be treated as internal implementation detail unless
documented here.


## BMP medication persistence

Owner: lx_dtypes maintainers. The EndoReg medical-ledger service remains the
transactional writer; the adapters in this package validate and project its rows.
EndoReg migration `0109_medication_bmp` adds `pzn`, ordered `substances`, `dosing`,
`dosage_form`, `dosage_form_code`, `unit_code`, `notes`, and `bound_note`, and allows
a medication without a catalog reference (for example a PZN-only entry).

`PatientMedicationSchedule.blocks` stores the validated create-contract block
list as JSON. Medication rows contain positive `medication_id` references;
compound and free-text rows retain their typed entries inline. The existing
`medication` relation retains exactly the referenced canonical rows. Reads reject
missing, extra or foreign-patient membership. Loading order comes from the JSON
blocks, never from the many-to-many relation. Hosts must validate merged patches
and update blocks and membership within one transaction.

Legacy `dosage` and `intake_times` remain unchanged and are never interpreted as
BMP quantities. Supplying them together with nonempty BMP dosing is rejected.
Legacy schedules have null/absent `blocks`; flat `medication_ids` and aggregate
`medication_indices` writes remain supported. An explicit empty block list clears
a plan's membership without deleting medication records. Legacy and block-based
write shapes cannot be combined. Apply the host migration before enabling BMP
writes, and deploy the corresponding shared package and host service together.
