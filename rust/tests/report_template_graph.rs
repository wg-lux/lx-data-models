use std::convert::Infallible;

use lx_dtypes_core::models::knowledge_base::report_template::report_template_graph::{
    validate_structure, Diagnostic, Field, Section, SectionReference, Severity,
};

fn reference(
    name: &str,
    kind: &str,
    fields: &[(&str, Option<&str>)],
    findings: &[&str],
) -> SectionReference {
    SectionReference {
        name: name.to_owned(),
        declared: true,
        section: Some(Section {
            kind: kind.to_owned(),
            has_findings: !findings.is_empty(),
            fields: fields
                .iter()
                .map(|(key, source)| Field {
                    key: (*key).to_owned(),
                    source: source.map(str::to_owned),
                })
                .collect(),
            finding_names: findings.iter().map(|name| (*name).to_owned()).collect(),
        }),
    }
}

fn codes(diagnostics: &[Diagnostic]) -> Vec<&'static str> {
    diagnostics.iter().map(|item| item.code).collect()
}

#[test]
fn reports_missing_and_duplicate_references_before_section_diagnostics() {
    let section = reference(
        "findings",
        "findings",
        &[("", None), ("unknown_field", None), ("unknown_field", None)],
        &["", "registered", "missing"],
    );
    let mut membership_checks = Vec::new();
    let diagnostics = validate_structure(
        "example",
        &[
            SectionReference {
                name: "absent".to_owned(),
                declared: false,
                section: None,
            },
            SectionReference {
                name: "declared_without_value".to_owned(),
                declared: true,
                section: None,
            },
            section.clone(),
            section,
        ],
        |name| {
            membership_checks.push(name.to_owned());
            Ok::<_, Infallible>(name == "registered")
        },
    )
    .unwrap();

    let section_codes = [
        "findings_section_has_fields",
        "invalid_section_field",
        "unknown_section_field_key",
        "duplicate_section_field",
        "unknown_section_field_key",
        "invalid_finding_reference",
        "unknown_finding_reference",
    ];
    assert_eq!(
        codes(&diagnostics),
        ["missing_section", "duplicate_section_reference"]
            .into_iter()
            .chain(section_codes)
            .chain(section_codes)
            .collect::<Vec<_>>()
    );
    assert_eq!(diagnostics[0].severity, Severity::Error);
    assert_eq!(diagnostics[0].node_id, "section:absent");
    assert_eq!(diagnostics[0].arguments["template"], "example");
    assert_eq!(diagnostics[1].node_id, "template:example");
    assert_eq!(diagnostics[8].node_id, "finding:missing");
    assert_eq!(diagnostics[8].severity, Severity::Warning);
    assert_eq!(
        membership_checks,
        ["registered", "missing", "registered", "missing"]
    );
}

#[test]
fn preserves_distinct_source_messages_and_medication_finding_rules() {
    let diagnostics = validate_structure(
        "example",
        &[
            reference(
                "patient",
                "patient_data",
                &[
                    ("name", Some("patient")),
                    ("previous_examinations", Some("history")),
                ],
                &["ignored"],
            ),
            reference(
                "history",
                "history",
                &[("previous_examinations", Some("patient_examination"))],
                &[],
            ),
            reference(
                "meds",
                "medications",
                &[("medications", Some("patient"))],
                &["medication"],
            ),
            reference("empty", "findings", &[], &[]),
        ],
        |finding| Ok::<_, Infallible>(finding == "medication"),
    )
    .unwrap();

    assert_eq!(
        codes(&diagnostics),
        [
            "non_finding_section_has_findings",
            "section_field_kind_mismatch",
            "section_field_source_mismatch",
            "section_field_source_mismatch",
            "empty_section_findings",
        ]
    );
    assert_eq!(diagnostics[1].arguments["expected_kind"], "history");
    assert_eq!(
        diagnostics[2].message_key,
        "structure_field_history_source_mismatch"
    );
    assert_eq!(
        diagnostics[3].message_key,
        "structure_history_field_source_mismatch"
    );
    assert_eq!(
        diagnostics[3].arguments["field_source"],
        "patient_examination"
    );
    assert!(diagnostics
        .iter()
        .all(|item| item.severity == Severity::Warning));
}

#[test]
fn empty_templates_warn_and_catalogue_errors_are_returned() {
    let empty = validate_structure("empty", &[], |_| Ok::<_, Infallible>(false)).unwrap();
    assert_eq!(codes(&empty), ["empty_template_sections"]);
    assert_eq!(empty[0].severity, Severity::Warning);

    let error = validate_structure(
        "example",
        &[reference("section", "medications", &[], &["medication"])],
        |_| Err("catalogue lookup failed"),
    );
    assert_eq!(error, Err("catalogue lookup failed"));
}

#[test]
fn projects_authored_order_weights_and_duplicate_node_events() {
    use lx_dtypes_core::models::knowledge_base::report_template::report_template_graph::{
        build_property_graph, GraphOperation, NodeMetadata, SectionProjection, TemplateProjection,
    };

    let section = || SectionProjection {
        name: "section".into(),
        kind: "medications".into(),
        types: vec![Some("type".into())],
        field_keys: vec!["medications".into(), "".into()],
        findings: vec![
            ("".into(), vec![]),
            (
                "medication".into(),
                vec!["strength".into(), "frequency".into()],
            ),
        ],
    };
    let operations = build_property_graph(TemplateProjection {
        name: "example".into(),
        examination: "exam".into(),
        validators: vec!["rule".into()],
        sections: vec![None, Some(section()), Some(section())],
    });
    let sections: Vec<_> = operations
        .iter()
        .filter_map(|operation| match operation {
            GraphOperation::Node {
                id,
                token_parts,
                metadata: NodeMetadata::Section { position, .. },
                ..
            } => Some((id.as_str(), token_parts.clone(), *position)),
            _ => None,
        })
        .collect();
    assert_eq!(sections.len(), 2);
    assert_eq!(sections[0].0, "section:section");
    assert_eq!(sections[1].0, "section:section");
    assert_eq!([sections[0].2, sections[1].2], [1, 2]);
    assert_eq!(
        sections[0].1,
        ["section", "type", "medications", "medications", ""].map(|part| Some(part.to_owned()))
    );
    let edges: Vec<_> = operations
        .iter()
        .filter_map(|operation| match operation {
            GraphOperation::Edge {
                source,
                target,
                kind,
                weight,
            } => Some((source.as_str(), target.as_str(), *kind, *weight)),
            _ => None,
        })
        .collect();
    assert_eq!(
        edges[0],
        (
            "template:example",
            "section:section",
            "template_to_section",
            None
        )
    );
    assert_eq!(
        edges[1],
        (
            "section:section",
            "patient_field:medications",
            "section_to_patient_field",
            Some(0.5)
        )
    );
    assert_eq!(
        edges[2],
        (
            "section:section",
            "finding:medication",
            "section_to_finding",
            Some(0.5)
        )
    );
    assert_eq!(
        edges[3],
        (
            "finding:medication",
            "classification:strength",
            "finding_to_classification",
            Some(0.5)
        )
    );
    assert_eq!(
        edges[6],
        (
            "section:section",
            "section:section",
            "section_sequence",
            None
        )
    );
    assert_eq!(
        edges.last().copied(),
        Some((
            "template:example",
            "validator:rule",
            "template_to_validator",
            Some(0.4)
        ))
    );
}
