//! Structural diagnostics for report templates, independent of Pydantic and locale.

mod projection;

pub use projection::{
    build_property_graph, GraphOperation, NodeMetadata, SectionProjection, TemplateProjection,
};

use std::collections::{BTreeMap, HashSet};

#[cfg(feature = "python")]
pub(crate) mod python;

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct SectionReference {
    pub name: String,
    /// The catalogue contains the reference, even if its value cannot be inspected.
    pub declared: bool,
    pub section: Option<Section>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Section {
    pub kind: String,
    pub has_findings: bool,
    pub fields: Vec<Field>,
    /// Resolved names, in authored order. Retain empty names for diagnostics.
    pub finding_names: Vec<String>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Field {
    /// Key after the host's whitespace normalization.
    pub key: String,
    pub source: Option<String>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Severity {
    Error,
    Warning,
}

impl Severity {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Error => "error",
            Self::Warning => "warning",
        }
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Diagnostic {
    pub code: &'static str,
    pub severity: Severity,
    pub node_id: String,
    pub message_key: &'static str,
    pub arguments: BTreeMap<&'static str, String>,
}

impl Diagnostic {
    fn new<const N: usize>(
        code: &'static str,
        severity: Severity,
        node_id: &str,
        message_key: &'static str,
        arguments: [(&'static str, &str); N],
    ) -> Self {
        Self {
            code,
            severity,
            node_id: node_id.to_owned(),
            message_key,
            arguments: arguments
                .into_iter()
                .map(|(key, value)| (key, value.to_owned()))
                .collect(),
        }
    }
}

fn expected_field_kind(key: &str) -> Option<&'static str> {
    match key {
        "name"
        | "date_of_birth"
        | "examination_date"
        | "examiner"
        | "assisting_personnel"
        | "device_identification"
        | "relevant_images"
        | "patient_birth_date"
        | "patient_gender"
        | "patient_age"
        | "patient_identifier"
        | "patient_id"
        | "center"
        | "indication" => Some("patient_data"),
        "medications" => Some("medications"),
        "previous_examinations"
        | "previous_examination_count"
        | "prior_findings_summary"
        | "previous_interventions"
        | "previous_histology_summary" => Some("history"),
        _ => None,
    }
}

fn validate_section_fields(
    diagnostics: &mut Vec<Diagnostic>,
    section_name: &str,
    section_id: &str,
    section: &Section,
) {
    use Severity::{Error, Warning};

    let kind = section.kind.as_str();
    let mut seen = HashSet::new();
    for field in &section.fields {
        let key = field.key.as_str();
        if key.is_empty() {
            diagnostics.push(Diagnostic::new(
                "invalid_section_field",
                Error,
                section_id,
                "structure_invalid_section_field",
                [("section", section_name)],
            ));
            continue;
        }

        if !seen.insert(key) {
            diagnostics.push(Diagnostic::new(
                "duplicate_section_field",
                Warning,
                section_id,
                "structure_duplicate_section_field",
                [("section", section_name), ("field_key", key)],
            ));
        }

        match expected_field_kind(key) {
            None => diagnostics.push(Diagnostic::new(
                "unknown_section_field_key",
                Warning,
                section_id,
                "structure_unknown_section_field_key",
                [("section", section_name), ("field_key", key)],
            )),
            Some(expected) if expected != kind => diagnostics.push(Diagnostic::new(
                "section_field_kind_mismatch",
                Warning,
                section_id,
                "structure_section_field_kind_mismatch",
                [
                    ("field_key", key),
                    ("expected_kind", expected),
                    ("section_kind", kind),
                ],
            )),
            _ => {}
        }

        match (kind, field.source.as_deref()) {
            ("history", Some(source @ ("patient" | "patient_examination"))) => {
                diagnostics.push(Diagnostic::new(
                    "section_field_source_mismatch",
                    Warning,
                    section_id,
                    "structure_history_field_source_mismatch",
                    [
                        ("field_key", key),
                        ("section", section_name),
                        ("field_source", source),
                    ],
                ));
            }
            ("patient_data" | "medications", Some("history")) => {
                diagnostics.push(Diagnostic::new(
                    "section_field_source_mismatch",
                    Warning,
                    section_id,
                    "structure_field_history_source_mismatch",
                    [
                        ("field_key", key),
                        ("section", section_name),
                        ("section_kind", kind),
                    ],
                ));
            }
            _ => {}
        }
    }
}

/// Inspect references and authored sections in the order used for published diagnostics.
///
/// The caller resolves aliases and performs catalogue membership checks, so this
/// function can use an existing indexed catalogue without copying its records.
pub fn validate_structure<E>(
    template_name: &str,
    references: &[SectionReference],
    mut contains_finding: impl FnMut(&str) -> Result<bool, E>,
) -> Result<Vec<Diagnostic>, E> {
    use Severity::{Error, Warning};

    let template_id = format!("template:{template_name}");
    let mut diagnostics = Vec::new();
    let mut distinct_sections = HashSet::new();
    for reference in references {
        let section_name = reference.name.as_str();
        distinct_sections.insert(section_name);
        if !reference.declared {
            diagnostics.push(Diagnostic::new(
                "missing_section",
                Error,
                &format!("section:{section_name}"),
                "structure_missing_section",
                [("template", template_name), ("section", section_name)],
            ));
        }
    }
    if distinct_sections.len() != references.len() {
        diagnostics.push(Diagnostic::new(
            "duplicate_section_reference",
            Warning,
            &template_id,
            "structure_duplicate_section_reference",
            [("template", template_name)],
        ));
    }
    if references.is_empty() {
        diagnostics.push(Diagnostic::new(
            "empty_template_sections",
            Warning,
            &template_id,
            "structure_empty_template_sections",
            [("template", template_name)],
        ));
    }

    for reference in references {
        let Some(section) = &reference.section else {
            continue;
        };
        let section_name = reference.name.as_str();
        let section_id = format!("section:{section_name}");
        let kind = section.kind.as_str();
        let supports_findings = matches!(kind, "findings" | "medications");

        if kind == "findings" && !section.has_findings {
            diagnostics.push(Diagnostic::new(
                "empty_section_findings",
                Warning,
                &section_id,
                "structure_empty_section_findings",
                [("section", section_name)],
            ));
        }
        if !supports_findings && section.has_findings {
            diagnostics.push(Diagnostic::new(
                "non_finding_section_has_findings",
                Warning,
                &section_id,
                "structure_non_finding_section_has_findings",
                [("section", section_name), ("section_kind", kind)],
            ));
        }
        if kind == "findings" && !section.fields.is_empty() {
            diagnostics.push(Diagnostic::new(
                "findings_section_has_fields",
                Warning,
                &section_id,
                "structure_findings_section_has_fields",
                [("section", section_name)],
            ));
        }

        validate_section_fields(&mut diagnostics, section_name, &section_id, section);

        if supports_findings {
            for finding in &section.finding_names {
                if finding.is_empty() {
                    diagnostics.push(Diagnostic::new(
                        "invalid_finding_reference",
                        Error,
                        &section_id,
                        "structure_invalid_finding_reference",
                        [("section", section_name)],
                    ));
                } else if !contains_finding(finding)? {
                    diagnostics.push(Diagnostic::new(
                        "unknown_finding_reference",
                        Warning,
                        &format!("finding:{finding}"),
                        "structure_unknown_finding_reference",
                        [("finding", finding), ("template", template_name)],
                    ));
                }
            }
        }
    }
    Ok(diagnostics)
}
