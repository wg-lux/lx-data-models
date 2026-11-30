from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol, TypeVar, cast

from django.http import HttpResponse
from ninja.errors import HttpError  # type: ignore[import-untyped]

from lx_dtypes.language import DEFAULT_LANGUAGE
from lx_dtypes.models.contracts import KnowledgeBaseContract
from lx_dtypes.models.interface.KnowledgeBase import SemanticAdmissibilityError
from lx_dtypes.models.interface.ReportTemplateCompiler import ReportTemplateCompiler
from lx_dtypes.models.interface.ReportTemplateValidator import ReportTemplateValidator
from lx_dtypes.models.knowledge_base.report_template.ReportConceptCoverageBuilder import (
    build_report_concept_coverage,
)
from lx_dtypes.models.knowledge_base.report_template.ReportTemplateRuntimeValidationResponse import (
    ReportTemplateRuntimeValidationResponseDataDict,
)
from lx_dtypes.models.knowledge_base.validators.ValidatorRuntime import (
    RuntimeValidationLanguage,
)
from lx_dtypes.models.ledger.p_examination.Pydantic import PExamination

from .report_template_builder import (
    BuildReportTemplatePackageRequest,
    PublishReportTemplateResponse,
    ReportTemplateModuleLocation,
    ReportTemplatePackageResponse,
    SaveReportTemplateRequest,
    SaveReportTemplateResponse,
    build_report_template_package,
    save_report_template_definition,
    set_saved_report_template_lifecycle,
)
from .request_types import BaseRequest

F = TypeVar("F", bound=Callable[..., Any])
ReportTemplateCapability = Literal["report_template:read", "report_template:write"]


class _RouteDecorator(Protocol):
    def __call__(self, func: F, /) -> F: ...


class _TypedApi(Protocol):
    def get(self, path: str, /) -> _RouteDecorator: ...

    def post(self, path: str, /, *, response: object = ...) -> _RouteDecorator: ...

    def create_response(self, request: Any, data: Any, *, status: int) -> Any: ...


def _compile_report_template(
    kb: Any,
    template_name: str,
    *,
    mode: Literal["preview", "publish", "production"],
    language: RuntimeValidationLanguage = DEFAULT_LANGUAGE,
) -> dict[str, Any]:
    validator = ReportTemplateValidator(kb=kb, compiler=ReportTemplateCompiler(kb=kb))
    return validator.validate_and_compile(template_name, mode=mode, language=language)


def _attach_resolved_kb_identity(
    validation: Mapping[str, Any],
    *,
    module_name: str,
    version: str | None,
) -> dict[str, Any]:
    response = dict(validation)
    response["knowledge_base_module"] = module_name
    response["knowledge_base_version"] = version
    return response


def _resolved_loaded_kb_version(
    kb: KnowledgeBaseContract,
    *,
    module_name: str,
    expected_version: str,
) -> str:
    config = getattr(kb, "config", None)
    resolved_module = getattr(config, "name", None)
    resolved_version = getattr(config, "version", None)
    if resolved_module != module_name:
        raise HttpError(
            500,
            "Loaded knowledge-base module does not match the requested module.",
        )
    if not isinstance(resolved_version, str) or not resolved_version.strip():
        raise HttpError(500, "Loaded knowledge base has no version identity.")
    normalized_version = resolved_version.strip()
    if normalized_version != expected_version:
        raise HttpError(
            409,
            "Loaded knowledge-base version does not match the requested version.",
        )
    return normalized_version


def _attach_loaded_kb_identity(
    payload: Mapping[str, Any],
    *,
    kb: KnowledgeBaseContract,
    module_name: str,
    version: str,
) -> dict[str, Any]:
    return _attach_resolved_kb_identity(
        payload,
        module_name=module_name,
        version=_resolved_loaded_kb_version(
            kb,
            module_name=module_name,
            expected_version=version,
        ),
    )


def register_report_template_routes(
    api: _TypedApi,
    *,
    load_module_kb: Callable[..., KnowledgeBaseContract],
    clear_kb_caches: Callable[[], None],
    resolve_builder_module_location: Callable[[str, str], ReportTemplateModuleLocation],
    resolve_payload_kb_identity: Callable[[str, PExamination], tuple[str, str]],
    orm_models: Callable[[], dict[str, Any]],
    build_p_examination_payload_from_host_ledger: Callable[..., PExamination],
    persist_patient_examination_dtypes_record: Callable[
        [object, PExamination], dict[str, Any]
    ]
    | None = None,
    authenticate_request_user: Callable[[BaseRequest], Any | None],
    report_template_access_allowed: Callable[[object, ReportTemplateCapability], bool],
) -> None:
    def require_builder_access(
        request: BaseRequest, capability: ReportTemplateCapability
    ) -> None:
        actor = authenticate_request_user(request)
        if actor is None:
            raise HttpError(401, "Authentication is required.")
        if not report_template_access_allowed(actor, capability):
            raise HttpError(
                403,
                f"{capability} access is required for report-template builder routes.",
            )

    def require_version(version: str) -> str:
        resolved = version.strip()
        if not resolved:
            raise HttpError(400, "An explicit knowledge-base version is required.")
        return resolved

    @api.post("/report-templates/builder/package")
    def export_report_template_package(
        request: BaseRequest, payload: BuildReportTemplatePackageRequest
    ) -> ReportTemplatePackageResponse:
        """Build a downloadable knowledge-base package from report-template builder input.

        The response contains the generated ``config.yaml``, report-template YAML,
        and validator YAML as strings. Nothing is written to disk.

        Authentication: requires the ``report_template:write`` capability.

        Errors: ``401`` without credentials, ``403`` without the capability,
        ``400`` if the builder input cannot form a valid package.
        """
        require_builder_access(request, "report_template:write")
        try:
            return build_report_template_package(payload)
        except ValueError as exc:
            raise HttpError(400, str(exc)) from exc

    @api.post("/report-templates/builder/templates")
    def save_report_template(
        request: BaseRequest,
        payload: SaveReportTemplateRequest,
    ) -> SaveReportTemplateResponse:
        """Save a new draft report template into a knowledge-base module.

        The template is written as YAML into the module identified by
        ``module_name`` and ``module_version``, then compiled in preview mode. The
        response includes the written file and the template's readiness summary.
        New templates are saved as drafts; publish them separately.

        Authentication: requires the ``report_template:write`` capability.

        Errors: ``401``/``403`` for missing credentials or capability, ``400`` for
        an invalid template or missing version, ``409`` if the template file
        already exists.
        """
        require_builder_access(request, "report_template:write")
        module_name = payload.module_name.strip()
        module_version = require_version(payload.module_version)
        location = resolve_builder_module_location(module_name, module_version)
        try:
            saved = save_report_template_definition(
                payload,
                resolved_version=location.version,
                modules_root=location.modules_root,
            )
        except FileExistsError as exc:
            raise HttpError(409, str(exc)) from exc
        except ValueError as exc:
            raise HttpError(400, str(exc)) from exc

        clear_kb_caches()
        kb = load_module_kb(saved.module_name, version=location.version)
        _resolved_loaded_kb_version(
            kb,
            module_name=saved.module_name,
            expected_version=location.version,
        )
        compiled = _compile_report_template(kb, saved.template_name, mode="preview")
        saved.readiness = compiled["summary"].model_dump(mode="json")
        return saved

    @api.get("/report-templates/by-examination/{module_name}/{examination_name}")
    def report_templates_by_examination(
        request: BaseRequest, module_name: str, examination_name: str, version: str
    ) -> list[dict[str, Any]]:
        """List the published report templates for one examination.

        Only templates whose lifecycle status is ``published`` and that pass
        production compilation are returned. Each entry carries the resolved
        knowledge-base module and version. No authentication is required.

        Errors: ``400`` if ``version`` is empty.
        """
        del request
        version = require_version(version)
        kb = load_module_kb(module_name, version=version)
        resolved_version = _resolved_loaded_kb_version(
            kb,
            module_name=module_name,
            expected_version=version,
        )
        matches: list[dict[str, Any]] = []
        for template_name, template in cast(
            Mapping[str, Any], kb.report_template
        ).items():
            template = cast(Any, template)
            if template.examination != examination_name:
                continue
            if kb.get_report_template_lifecycle_status(template_name) != "published":
                continue
            compiled = _compile_report_template(kb, template_name, mode="production")
            if not compiled["summary"].can_publish:
                continue
            matches.append(
                _attach_resolved_kb_identity(
                    kb.export_report_template(template_name),
                    module_name=module_name,
                    version=resolved_version,
                )
            )
        return matches

    @api.get(
        "/report-templates/builder/by-examination/{module_name}/{examination_name}"
    )
    def builder_report_templates_by_examination(
        request: BaseRequest, module_name: str, examination_name: str, version: str
    ) -> list[dict[str, Any]]:
        """List all report templates for one examination, including drafts.

        Returns builder preview exports, which include draft templates and their
        readiness information.

        Authentication: requires the ``report_template:read`` capability.

        Errors: ``401``/``403`` for missing credentials or capability, ``400`` if
        ``version`` is empty.
        """
        require_builder_access(request, "report_template:read")
        version = require_version(version)
        kb = load_module_kb(module_name, version=version)
        resolved_version = _resolved_loaded_kb_version(
            kb,
            module_name=module_name,
            expected_version=version,
        )
        matches: list[dict[str, Any]] = []
        for template_name, template in cast(
            Mapping[str, Any], kb.report_template
        ).items():
            template = cast(Any, template)
            if template.examination != examination_name:
                continue
            matches.append(
                _attach_resolved_kb_identity(
                    kb.export_report_template_preview(template_name),
                    module_name=module_name,
                    version=resolved_version,
                )
            )
        return matches

    @api.get("/report-templates/{module_name}/{template_name}")
    def report_template_by_name(
        request: BaseRequest, module_name: str, template_name: str, version: str
    ) -> dict[str, Any]:
        """Return one published report template.

        The template is resolved from the exact ``module_name`` and ``version``
        and returned with its knowledge-base identity. No authentication is
        required.

        Errors: ``400`` if ``version`` is empty, ``404`` if no published template
        has this name.
        """
        del request
        kb = load_module_kb(module_name, version=require_version(version))
        try:
            return _attach_loaded_kb_identity(
                kb.export_report_template(template_name),
                kb=kb,
                module_name=module_name,
                version=require_version(version),
            )
        except KeyError as exc:
            raise HttpError(
                404,
                f"Published report template '{template_name}' not found in module '{module_name}'.",
            ) from exc

    @api.get("/report-templates/{module_name}/{template_name}/preview")
    def preview_report_template_by_name(
        request: BaseRequest, module_name: str, template_name: str, version: str
    ) -> dict[str, Any]:
        """Return the builder preview of one report template, including drafts.

        Authentication: requires the ``report_template:read`` capability.

        Errors: ``401``/``403`` for missing credentials or capability, ``400`` if
        ``version`` is empty, ``404`` if the template does not exist.
        """
        require_builder_access(request, "report_template:read")
        kb = load_module_kb(module_name, version=require_version(version))
        try:
            return _attach_loaded_kb_identity(
                kb.export_report_template_preview(template_name),
                kb=kb,
                module_name=module_name,
                version=require_version(version),
            )
        except KeyError as exc:
            raise HttpError(
                404,
                f"Report template '{template_name}' not found in module '{module_name}'.",
            ) from exc

    @api.post(
        "/report-templates/builder/templates/{module_name}/{template_name}/publish"
    )
    def publish_report_template(
        request: BaseRequest, module_name: str, template_name: str, version: str
    ) -> PublishReportTemplateResponse:
        """Publish a draft report template.

        The template is compiled in publish mode first. Publishing is refused while
        the readiness summary reports blocking issues. On success the stored
        lifecycle status becomes ``published`` and the response includes the
        production readiness summary.

        Authentication: requires the ``report_template:write`` capability.

        Errors: ``401``/``403`` for missing credentials or capability, ``400`` if
        ``version`` is empty, ``404`` if the template does not exist, ``409`` if
        blocking issues remain.
        """
        require_builder_access(request, "report_template:write")
        version = require_version(version)
        location = resolve_builder_module_location(module_name, version)
        kb = load_module_kb(module_name, version=location.version)
        _resolved_loaded_kb_version(
            kb,
            module_name=module_name,
            expected_version=version,
        )
        try:
            compiled = _compile_report_template(kb, template_name, mode="publish")
        except KeyError as exc:
            raise HttpError(
                404,
                f"Report template '{template_name}' not found in module '{module_name}'.",
            ) from exc

        summary = compiled["summary"]
        if not summary.can_publish:
            raise HttpError(
                409,
                f"Report template '{template_name}' cannot be published until blocking issues are resolved.",
            )

        response = set_saved_report_template_lifecycle(
            module_name=module_name,
            module_version=version,
            template_name=template_name,
            lifecycle_status="published",
            modules_root=location.modules_root,
        )
        clear_kb_caches()
        refreshed_kb = load_module_kb(module_name, version=location.version)
        _resolved_loaded_kb_version(
            refreshed_kb,
            module_name=module_name,
            expected_version=version,
        )
        refreshed = _compile_report_template(
            refreshed_kb, template_name, mode="production"
        )
        response.readiness = refreshed["summary"].model_dump(mode="json")
        return response

    @api.post(
        "/report-templates/builder/templates/{module_name}/{template_name}/unpublish"
    )
    def unpublish_report_template(
        request: BaseRequest, module_name: str, template_name: str, version: str
    ) -> PublishReportTemplateResponse:
        """Return a published report template to draft status.

        Draft templates are no longer offered by the published listing routes.

        Authentication: requires the ``report_template:write`` capability.

        Errors: ``401``/``403`` for missing credentials or capability, ``400`` if
        ``version`` is empty, ``404`` if the template does not exist.
        """
        require_builder_access(request, "report_template:write")
        version = require_version(version)
        location = resolve_builder_module_location(module_name, version)
        kb = load_module_kb(module_name, version=location.version)
        _resolved_loaded_kb_version(
            kb,
            module_name=module_name,
            expected_version=version,
        )
        if template_name not in kb.report_template:
            raise HttpError(
                404,
                f"Report template '{template_name}' not found in module '{module_name}'.",
            )

        response = set_saved_report_template_lifecycle(
            module_name=module_name,
            module_version=version,
            template_name=template_name,
            lifecycle_status="draft",
            modules_root=location.modules_root,
        )
        clear_kb_caches()
        refreshed_kb = load_module_kb(module_name, version=location.version)
        _resolved_loaded_kb_version(
            refreshed_kb,
            module_name=module_name,
            expected_version=version,
        )
        refreshed = _compile_report_template(
            refreshed_kb, template_name, mode="preview"
        )
        response.readiness = refreshed["summary"].model_dump(mode="json")
        return response

    @api.post(
        "/report-templates/{module_name}/{template_name}/validate",
        response=ReportTemplateRuntimeValidationResponseDataDict,
    )
    def validate_report_template_runtime(
        request: BaseRequest,
        module_name: str,
        template_name: str,
        version: str,
        payload: PExamination,
        language: RuntimeValidationLanguage = DEFAULT_LANGUAGE,
    ) -> HttpResponse:
        """Validate a patient examination against a report template's rules.

        The request body is a complete ``PExamination``. Its knowledge-base module
        and version must match the route and the ``version`` query parameter. The
        response contains the result of every template validator and a
        ``concept_coverage`` section. Findings are advisory and nothing is
        persisted. No authentication is required.

        Errors: ``404`` if no published template has this name, ``409`` if the
        payload's knowledge-base identity differs from the request, ``422`` if the
        payload is not admissible for the knowledge base.
        """
        resolved_module_name, resolved_version = resolve_payload_kb_identity(
            module_name, payload
        )
        if resolved_version != require_version(version):
            raise HttpError(
                409, "Payload knowledge-base version does not match request version."
            )
        kb = load_module_kb(resolved_module_name, version=resolved_version)
        _resolved_loaded_kb_version(
            kb,
            module_name=resolved_module_name,
            expected_version=resolved_version,
        )
        try:
            template_export = kb.export_report_template(template_name)
            validation = kb.evaluate_report_template_validators(
                template_name,
                p_examination=payload,
                language=language,
            )
            response = _attach_resolved_kb_identity(
                validation,
                module_name=resolved_module_name,
                version=resolved_version,
            )
            response["concept_coverage"] = build_report_concept_coverage(
                kb=cast(Any, kb),
                requested_template_name=template_name,
                template_export=template_export,
                p_examination=payload,
                validation=validation,
            ).model_dump(mode="json")
            return api.create_response(request, response, status=200)
        except SemanticAdmissibilityError as exc:
            raise HttpError(422, str(exc)) from exc
        except ValueError as exc:
            raise HttpError(422, str(exc)) from exc
        except KeyError as exc:
            raise HttpError(
                404,
                f"Published report template '{template_name}' not found in module '{module_name}'.",
            ) from exc

    @api.get("/patient-examinations/{patient_examination_id}/dtypes-record/")
    def get_patient_examination_dtypes_record(
        request: BaseRequest,
        patient_examination_id: int,
    ) -> dict[str, Any]:
        """Return the persisted LXDM record of a patient examination.

        Returns an empty object if the examination has no record yet.

        This route performs no authentication or authorization itself. Hosts that
        mount it must restrict access to the examination.

        Errors: ``404`` if the patient examination does not exist.
        """
        del request
        patient_examination_model = orm_models()["PatientExamination"]
        patient_examination = patient_examination_model.objects.filter(
            id=patient_examination_id
        ).first()
        if not patient_examination:
            raise HttpError(
                404,
                f"PatientExamination '{patient_examination_id}' not found.",
            )
        record = getattr(patient_examination, "dtypes_record", None)
        if not isinstance(record, dict):
            return {}
        return cast(dict[str, Any], record)

    @api.post("/patient-examinations/{patient_examination_id}/dtypes-record/")
    def persist_patient_examination_dtypes_record_route(
        request: BaseRequest,
        patient_examination_id: int,
        payload: PExamination,
    ) -> dict[str, Any]:
        """Replace the persisted LXDM record of a patient examination.

        The request body is a complete ``PExamination``. Persistence is delegated
        to the host's ``persist_patient_examination_dtypes_record`` callback.

        This route performs no authentication or authorization itself. Hosts that
        mount it must restrict access to the examination.

        Errors: ``404`` if the patient examination does not exist, ``422`` if the
        host rejects the record, ``501`` if the host has not configured
        persistence.
        """
        del request
        patient_examination_model = orm_models()["PatientExamination"]
        patient_examination = patient_examination_model.objects.filter(
            id=patient_examination_id
        ).first()
        if not patient_examination:
            raise HttpError(
                404,
                f"PatientExamination '{patient_examination_id}' not found.",
            )
        if persist_patient_examination_dtypes_record is None:
            raise HttpError(501, "dtypes record persistence is not configured.")
        try:
            return persist_patient_examination_dtypes_record(
                patient_examination,
                payload,
            )
        except ValueError as exc:
            raise HttpError(422, str(exc)) from exc

    @api.post(
        "/report-templates/{module_name}/{template_name}/validate-from-ledger/{patient_examination_id}",
        response=ReportTemplateRuntimeValidationResponseDataDict,
    )
    def validate_report_template_runtime_from_ledger(
        request: BaseRequest,
        module_name: str,
        template_name: str,
        patient_examination_id: int,
        version: str,
        language: RuntimeValidationLanguage = DEFAULT_LANGUAGE,
    ) -> HttpResponse:
        """Validate a stored patient examination against a report template's rules.

        Like the ``validate`` route, but the ``PExamination`` is built from the
        host's ledger records for ``patient_examination_id`` instead of being sent
        in the request. Nothing is persisted.

        This route performs no authentication or authorization itself. Hosts that
        mount it must restrict access to the examination.

        Errors: ``404`` if the examination or published template does not exist,
        ``409`` if the ledger's knowledge-base version differs from ``version``,
        ``422`` if the ledger cannot be converted or is not admissible.
        """
        patient_examination_model = orm_models()["PatientExamination"]
        patient_examination = patient_examination_model.objects.filter(
            id=patient_examination_id
        ).first()
        if not patient_examination:
            raise HttpError(
                404,
                f"PatientExamination '{patient_examination_id}' not found.",
            )

        try:
            payload = build_p_examination_payload_from_host_ledger(
                patient_examination, route_module_name=module_name
            )
        except ValueError as exc:
            raise HttpError(422, str(exc)) from exc

        resolved_module_name, resolved_version = resolve_payload_kb_identity(
            module_name, payload
        )
        if resolved_version != require_version(version):
            raise HttpError(
                409, "Ledger knowledge-base version does not match request version."
            )
        kb = load_module_kb(resolved_module_name, version=resolved_version)
        _resolved_loaded_kb_version(
            kb,
            module_name=resolved_module_name,
            expected_version=resolved_version,
        )
        try:
            template_export = kb.export_report_template(template_name)
            validation = kb.evaluate_report_template_validators(
                template_name,
                p_examination=payload,
                language=language,
            )
            response = _attach_resolved_kb_identity(
                validation,
                module_name=resolved_module_name,
                version=resolved_version,
            )
            response["concept_coverage"] = build_report_concept_coverage(
                kb=cast(Any, kb),
                requested_template_name=template_name,
                template_export=template_export,
                p_examination=payload,
                validation=validation,
            ).model_dump(mode="json")
            return api.create_response(request, response, status=200)
        except SemanticAdmissibilityError as exc:
            raise HttpError(422, str(exc)) from exc
        except ValueError as exc:
            raise HttpError(422, str(exc)) from exc
        except KeyError as exc:
            raise HttpError(
                404,
                f"Published report template '{template_name}' not found in module '{module_name}'.",
            ) from exc

    @api.get("/report-templates/{module_name}/{template_name}/validate-definition")
    def validate_report_template_definition(
        request: BaseRequest,
        module_name: str,
        template_name: str,
        version: str,
        language: RuntimeValidationLanguage = DEFAULT_LANGUAGE,
    ) -> dict[str, Any]:
        """Check a report template definition and return its readiness summary.

        Compiles the template in preview mode without patient data. Use this to
        find blocking issues before publishing.

        Authentication: requires the ``report_template:read`` capability.

        Errors: ``401``/``403`` for missing credentials or capability, ``400`` if
        ``version`` is empty, ``404`` if the template does not exist.
        """
        require_builder_access(request, "report_template:read")
        version = require_version(version)
        kb = load_module_kb(module_name, version=version)
        _resolved_loaded_kb_version(
            kb,
            module_name=module_name,
            expected_version=version,
        )
        if template_name not in kb.report_template:
            raise HttpError(
                404,
                f"Report template '{template_name}' not found in module '{module_name}'.",
            )
        try:
            compiled = _compile_report_template(
                kb, template_name, mode="preview", language=language
            )
        except KeyError as exc:
            raise HttpError(
                404,
                f"Report template '{template_name}' not found in module '{module_name}'.",
            ) from exc
        return cast(dict[str, Any], compiled["summary"].model_dump(mode="json"))

    @api.post("/validators/{module_name}/{validator_kind}/{validator_name}/validate")
    def validate_single_validator_runtime(
        request: BaseRequest,
        module_name: str,
        validator_kind: str,
        validator_name: str,
        version: str,
        payload: PExamination,
        language: RuntimeValidationLanguage = DEFAULT_LANGUAGE,
    ) -> dict[str, Any]:
        """Evaluate one named validator against a patient examination.

        ``validator_kind`` is one of ``findings_validator``,
        ``classification_validator``, ``intervention_validator``,
        ``unit_validator``, or ``examination_validator``. The request body is a
        complete ``PExamination`` whose knowledge-base identity must match the
        request. Nothing is persisted. No authentication is required.

        Errors: ``404`` for an unknown validator kind or name, ``409`` if the
        payload's knowledge-base identity differs from the request, ``422`` if the
        payload is not admissible.
        """
        del request
        resolved_module_name, resolved_version = resolve_payload_kb_identity(
            module_name, payload
        )
        if resolved_version != require_version(version):
            raise HttpError(
                409, "Payload knowledge-base version does not match request version."
            )
        kb = load_module_kb(resolved_module_name, version=resolved_version)
        _resolved_loaded_kb_version(
            kb,
            module_name=resolved_module_name,
            expected_version=resolved_version,
        )

        if validator_kind == "findings_validator":
            if validator_name not in kb.findings_validator:
                raise HttpError(404, f"Unknown findings validator '{validator_name}'.")
            try:
                validation = kb.evaluate_findings_validator(
                    validator_name,
                    p_examination=payload,
                    language=language,
                )
                return _attach_resolved_kb_identity(
                    validation,
                    module_name=resolved_module_name,
                    version=resolved_version,
                )
            except SemanticAdmissibilityError as exc:
                raise HttpError(422, str(exc)) from exc

        if validator_kind == "classification_validator":
            if validator_name not in kb.classification_validator:
                raise HttpError(
                    404, f"Unknown classification validator '{validator_name}'."
                )
            try:
                validation = kb.evaluate_classification_validator(
                    validator_name,
                    p_examination=payload,
                    language=language,
                )
                return _attach_resolved_kb_identity(
                    validation,
                    module_name=resolved_module_name,
                    version=resolved_version,
                )
            except SemanticAdmissibilityError as exc:
                raise HttpError(422, str(exc)) from exc

        if validator_kind == "intervention_validator":
            if validator_name not in kb.intervention_validator:
                raise HttpError(
                    404, f"Unknown intervention validator '{validator_name}'."
                )
            try:
                validation = kb.evaluate_intervention_validator(
                    validator_name,
                    p_examination=payload,
                    language=language,
                )
                return _attach_resolved_kb_identity(
                    validation,
                    module_name=resolved_module_name,
                    version=resolved_version,
                )
            except SemanticAdmissibilityError as exc:
                raise HttpError(422, str(exc)) from exc

        if validator_kind == "unit_validator":
            if validator_name not in kb.unit_validator:
                raise HttpError(404, f"Unknown unit validator '{validator_name}'.")
            try:
                validation = kb.evaluate_unit_validator(
                    validator_name,
                    p_examination=payload,
                    language=language,
                )
                return _attach_resolved_kb_identity(
                    validation,
                    module_name=resolved_module_name,
                    version=resolved_version,
                )
            except SemanticAdmissibilityError as exc:
                raise HttpError(422, str(exc)) from exc

        if validator_kind == "examination_validator":
            if validator_name not in kb.examination_validator:
                raise HttpError(
                    404, f"Unknown examination validator '{validator_name}'."
                )
            try:
                validation = kb.evaluate_examination_validator(
                    validator_name,
                    p_examination=payload,
                    language=language,
                )
                return _attach_resolved_kb_identity(
                    validation,
                    module_name=resolved_module_name,
                    version=resolved_version,
                )
            except SemanticAdmissibilityError as exc:
                raise HttpError(422, str(exc)) from exc

        raise HttpError(404, f"Unknown validator kind '{validator_kind}'.")
