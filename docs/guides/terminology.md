# Terminology configuration and usage

The `lx_dtypes` maintainers own this guide to runtime terminology configuration.
For package authoring, see [Knowledge-Base Authoring](knowledge-base-authoring.md).

Terminology is addressed by a **module name and version**. The central resolver reads the registry for that identity and loads the registered resources. Application code uses `lx_dtypes.terminology.terminology_loader` rather than constructing paths to individual knowledge-base folders.

## Initialize and load terminology

Initialize the runtime registry explicitly before loading terminology for the first time:

```python
from lx_dtypes.terminology.terminology_loader import (
    active_kb_identity,
    hydrate_shipped_terminology,
    load_module_kb,
)

# Run during standalone initialization or deployment provisioning.
registry_path = hydrate_shipped_terminology()

# Resolve a complete identity and keep it for the operation.
module_name, version = active_kb_identity()
kb = load_module_kb(module_name, version=version)

print(registry_path)
print(kb.config.source_file)
```

`hydrate_shipped_terminology()` copies and registers shipped resources in writable runtime storage. Run it as an initialization operation, not inside a request handler or at module import. Later reads use the registry without automatically hydrating it.

`get_terminology_service()` only constructs and caches the configured service. It does not create the registry, copy resources, or choose an active bundle.

## Choose the storage directory

The registry file is selected by one rule. The low-level resolver
(`load_knowledge_base`), `TerminologyService` and the `lx-dtypes-kb-registry`
command all use it (`lx_dtypes.models.interface.registry_location`). The first
match wins:

| Configuration | Registry file |
| --- | --- |
| A `path` argument to `hydrate_shipped_terminology(path)` | `<path>/registry.json`, for this hydration call only |
| Django setting `LX_DTYPES_KB_REGISTRY` | That file |
| Django setting `TERMINOLOGY_ROOT` | `<TERMINOLOGY_ROOT>/registry.json` |
| Environment variable `LX_DTYPES_KB_REGISTRY` | That file |
| Nothing configured | The per-user default, `platformdirs.user_data_path("lx-dtypes", appauthor=False, ensure_exists=False) / "terminology" / "registry.json"` |

A Django setting always wins over the environment variable, so an inherited
shell variable cannot redirect a configured host. The standalone default needs
no environment variable.

The per-user default is a storage location, not a configuration:

- `TerminologyService` and `hydrate_shipped_terminology()` use it directly.
- A versioned `load_knowledge_base(module, version=...)` call reads it only
  if it already exists, and never creates it. Without it the call fails and
  names the default path.
- An unversioned `load_knowledge_base(module)` call still reads shipped data
  unless a registry is *explicitly* configured. Then it requires a version.
- `lx-dtypes-kb-registry` requires `--registry` or explicit configuration, so
  an operator command always names the registry it changes.

For a hosted application, set the directory in Django settings before initializing the API or obtaining the service:

```python
from pathlib import Path

TERMINOLOGY_ROOT = Path("/var/lib/lx-annotate/terminology")
```

The configured value must be a nonempty, absolute `str` or `Path`. Empty strings, relative paths, and unsupported types are configuration errors, not requests to use the default. `TERMINOLOGY_ROOT` names a **directory**; the service appends `registry.json`.

Inspect the effective registry location without provisioning it:

```python
from lx_dtypes.terminology.terminology_loader import get_terminology_service

print(get_terminology_service().registry_path)
```

**An explicit hydration path is not a global configuration override.** Calling `hydrate_shipped_terminology(other_root)` prepares that location but does not redirect later calls to `get_terminology_service()`, `active_kb_identity()`, or `load_module_kb()`. For application-wide use, configure `TERMINOLOGY_ROOT` before obtaining the shared service.

## Understand the source and runtime data

### Storage ownership and lifetime

Use the existing resolver and `TerminologyService` as the storage boundary. Do
not introduce another registry, copy package YAML into the checkout, or scan the
repository root to discover definitions. A broad scan can discover generated
test copies with the same module/version as the real package.

| Storage | Owner and loading mechanism | Lifetime and cleanup |
| --- | --- | --- |
| `lx_dtypes/data/` | Shipped definitions selected through the packaged catalogue; read-only to runtime callers. | Versioned release input; never scratch space. |
| `<terminology-root>/registry.json`, `shipped/`, `terminology-packages/` | Persistent `TerminologyService` storage, selected explicitly or through the configured root. | Back up registry and referenced source trees together. Keep historical versions needed by stored records; never remove as cache. |
| External registered package directories | `register_local(..., input_dirs=[...])` records absolute source paths without copying them. | Caller owns durability; retain them while the registry references them. |
| Remote download cache | `LX_DTYPES_REMOTE_CACHE_ROOT`, otherwise the user cache directory; explicit remote registry sources only. | Rebuildable from a pinned commit while the source is available. Evict only with readers stopped and a recovery plan for offline use. Never use it for edited definitions. |
| Pytest `tmp_path` and process-scoped test exports | Test-owned isolated registries and generated files. | Automatically cleaned according to pytest retention or at normal interpreter shutdown. |
| Repository `temp/` | Deliberately retained exports and compact audit evidence. Never an implicit loading source. | Ignored by Git and excluded from releases. Delete reproducible output after verification; preserve requested deliverables until handed off. |

Provision once into durable runtime storage, then load through the same service
using an exact module/version. Reading a registry must not create directories,
hydrate packages, or silently fall back to another source. Missing storage is an
error. Editing and ZIP import use their existing validated runtime workflows;
loading packaged data remains independent of the working directory.

Repository cleanup only covers disposable authoring output. It must not follow
registry references and delete their targets. There is intentionally no
age-based garbage collector for registered knowledge bases: timestamps cannot
prove that a historical examination no longer needs a version.

`temp/`, checkout-local `storage/`, and `docs/_build/` are excluded from both
release formats. `lx-dtypes-release build` also checks the resulting archives,
including symlink entries, and rejects these directories before release
validation. Git ignore rules do not untrack existing entries; remove accidental
scratch additions from the index before committing.

Hydration reads the data directory belonging to the imported `lx_dtypes` package. When the package is imported from a `./lx-data-models` checkout, the source is `./lx-data-models/lx_dtypes/data`. An installed package uses its own data directory. The source is not selected from the process's current working directory.

The runtime directory has this layout:

```text
<terminology-root>/
    registry.json
    shipped/
        <source-tree-digest>/
            origin.json
            data/
                catalog.json
                terminology/<module>/config.yaml
                reference_data/<module>/config.yaml
                report_templates/<module>/config.yaml
                release_archive/<module>/<version>/...
    terminology-packages/
        ...
```

New registry copies contain the catalogue, current package trees and retained
releases. The source digest covers these files. Standalone study documents,
form choices, spreadsheet suggestions, migration rules and video masks stay
with their own loaders. The {download}`resource guide <../../lx_dtypes/data/README.md>`
lists each resource and its deployment channels.
Editing a cohort does not rewrite a registered package. Older working copies
can contain additional files and remain in place. Resolve the actual input
roots from registry entries instead of constructing paths from module names.

**The source and runtime directory must not overlap:** neither may equal or contain the other. Shipped package data is the initialization source, not the writable application directory.

Hydration validates the catalog identities and content for entries it needs to seed, publishes a copied tree, and registers its filesystem locations. Repeated hydration preserves existing runtime filesystem entries, edited copies, and the active selection. An initially empty registry receives the shipped default active identity. A populated registry without an active selection is not automatically assigned one.

`lx-dtypes-kb-registry bootstrap` also accepts these hydrated registrations.
It checks the published tree's origin marker, original catalog, and registered
source path, then validates the registered knowledge base. It preserves local
edits and the active identity, even when a newer wheel ships different content.
Missing or inconsistent hydration metadata and invalid module identities fail
startup; deleting the registry or replacing editable copies is not a recovery
step.

The source-tree digest identifies the original shipped tree. It is not a guarantee that an editable runtime copy still has those original contents.

## Load active or explicitly versioned knowledge bases

Use a complete identity throughout each request or operation:

```python
from lx_dtypes.terminology.terminology_loader import (
    active_kb_identity,
    load_module_kb,
)

module_name, version = active_kb_identity()
kb = load_module_kb(module_name, version=version)
core_concepts = kb.export_core_concepts()
```

`active_kb_identity()` reads the registry's current selection. Keep the returned tuple for the operation instead of resolving the active selection separately in each serializer or nested helper.

For an existing examination or another persisted record, load its stored module and version instead. Both values must be present; a missing persisted identity must not be replaced by the current active selection.

The version argument is optional only for the active module. `load_module_kb(module_name)` uses the active version if `module_name` matches the active module; otherwise it raises `TerminologyError`. It does not choose the newest version of an arbitrary module. An explicit version requests exactly that registered identity, independently of which bundle is active.

The root fallback only selects a storage directory. It does not silently replace a missing registry, unknown version, or invalid bundle with package data.

## Review a managed selection

A Django host that configures `LX_DTYPES_HOST_MODELS_MODULE` supplies
`require_terminology_review(module, version)` in that module. The shared service
calls it on a change of active identity under the registry writer lock, after
checking the expected revision and loading the candidate. A missing hook or
a `ValueError` leaves the active registry, caches and selection callbacks
untouched and reports HTTP 409. A pending review belongs to the host. Once
approved, retry selection against the current registry revision. Approval
alone never switches the active release.

Explicitly constructed `TerminologyService` instances accept a
`review_selection` callback. Use the shared service in managed hosts so
selection consistently observes the host approval policy.

## Resolve a module directory for the report builder

Use the central path resolver when an operation genuinely needs a filesystem directory:

```python
from lx_dtypes.terminology.terminology_loader import (
    active_kb_identity,
    resolve_module_path,
)

module_name, version = active_kb_identity()
module_path = resolve_module_path(
    module_name,
    version=version,
    for_write=True,
)
```

The result is the directory containing the resolved module's `config.yaml`, not the overall terminology root. The resolver checks the loaded identity and source file. `for_write=True` rejects directories inside the shipped package data; editing requires a hydrated or imported runtime copy.

This check does not grant filesystem permissions or application authorization. Perform edits through the report-builder workflow and preserve its validation and cache-handling requirements.

## Use an isolated registry directly

For tests or utilities that need an independent location without changing application configuration, construct a service with an explicit **registry file path**:

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from lx_dtypes.terminology.terminology_service import TerminologyService

with TemporaryDirectory(prefix="lx-dtypes-terminology-") as directory:
    service = TerminologyService(
        registry_path=Path(directory) / "registry.json",
    )
    service.provision()

    identity = service.active_identity()
    if identity is None:
        raise RuntimeError("The test registry has no active terminology.")

    kb = service.load(*identity)
    # Complete operations using this registry inside the context.
```

Use this service consistently for the isolated operation. The shared helpers
`active_kb_identity`, `load_module_kb`, and `resolve_module_path` accept the
keyword argument `service=service`. When supplied, they use only that service's
registry. Calls without it continue to use the application-configured or
standalone default service.

For a caller-owned release directory, `service.register_local(module_name,
version, input_dirs=[absolute_source_path])` validates and registers the exact
package without copying files, hydrating shipped data, or selecting an active
bundle. It preserves existing registrations and rejects identity collisions.
See the [study package guide](dtypes-package-structure.md) for the CLI workflow,
storage layout, and multi-centre deployment responsibilities.

API tests must configure their test root before importing modules that register routes and capture a service. Clearing `get_terminology_service.cache_clear()` allows a later factory call to read changed settings, but does not replace a service already retained by a route.

Bundle listings include `package_kind` (`null` when unclassified). ZIP uploads
with an `lx-package.json` that disagrees with `config.yaml` are rejected with
HTTP 400. Install published releases from named sources with
`lx-dtypes-kb-registry install-channel`. See the
[package channel configuration](package-kinds.md#configure-and-install-from-a-channel).

## Runtime behaviour and errors

The shared factory caches service configuration, not the active identity. All processes intended to share terminology must use the same registry and have access to its registered resources. A matching path string on separate filesystems is not shared storage.

Knowledge-base and route caches are separate from the service factory. Same-version resource edits require the applicable cache invalidation in each affected worker or a restart. Reading the active identity again does not invalidate cached knowledge-base contents.

Invalid root configuration raises `ImproperlyConfigured`. Registry and bundle operations report `TerminologyError`; for example, `active_kb_identity()` reports an error when no active identity exists. Let the application's terminology error handler preserve the service's status and message. Provision a missing registry explicitly, and correct invalid identities or resource locations rather than silently loading a different bundle.
