//! PyO3 binding for localized report-template structure diagnostics.

use std::collections::BTreeMap;

use pyo3::prelude::*;

use super::{
    build_property_graph, validate_structure, Diagnostic, Field, GraphOperation, NodeMetadata,
    Section, SectionProjection, SectionReference, TemplateProjection,
};

type FieldInput = (String, Option<String>);
type SectionInput = (String, bool, Vec<FieldInput>, Vec<String>);
type ReferenceInput = (String, bool, Option<SectionInput>);
type IssueOutput = (
    &'static str,
    &'static str,
    String,
    &'static str,
    BTreeMap<&'static str, String>,
);

#[pyfunction]
fn validate_report_template_structure(
    template_name: &str,
    references: Vec<ReferenceInput>,
    findings: &Bound<'_, PyAny>,
) -> PyResult<Vec<IssueOutput>> {
    let references: Vec<_> = references
        .into_iter()
        .map(|(name, declared, section)| SectionReference {
            name,
            declared,
            section: section.map(|(kind, has_findings, fields, finding_names)| Section {
                kind,
                has_findings,
                fields: fields
                    .into_iter()
                    .map(|(key, source)| Field { key, source })
                    .collect(),
                finding_names,
            }),
        })
        .collect();
    Ok(
        validate_structure(template_name, &references, |name| findings.contains(name))?
            .into_iter()
            .map(
                |Diagnostic {
                     code,
                     severity,
                     node_id,
                     message_key,
                     arguments,
                 }| { (code, severity.as_str(), node_id, message_key, arguments) },
            )
            .collect(),
    )
}

type ProjectionInput = (String, String, Vec<String>, Vec<(String, Vec<String>)>);
type NodeMetadataOutput = (Option<String>, Option<usize>, Option<String>);
type NodeOutput = (
    String,
    &'static str,
    String,
    Vec<Option<String>>,
    NodeMetadataOutput,
);
type EdgeOutput = (String, String, &'static str, Option<f64>);
type ProjectionOutput = (Option<NodeOutput>, Option<EdgeOutput>);

#[pyfunction]
fn build_report_template_property_graph(
    name: String,
    examination: String,
    validators: Vec<String>,
    sections: Vec<Option<ProjectionInput>>,
) -> Vec<ProjectionOutput> {
    let sections = sections
        .into_iter()
        .map(|section| {
            section.map(|(name, kind, field_keys, findings)| SectionProjection {
                name,
                kind,
                types: Vec::new(),
                field_keys,
                findings,
            })
        })
        .collect();
    build_property_graph(TemplateProjection {
        name,
        examination,
        validators,
        sections,
    })
    .into_iter()
    .map(|operation| match operation {
        GraphOperation::Node {
            id,
            kind,
            name,
            token_parts,
            metadata,
        } => {
            let metadata = match metadata {
                NodeMetadata::Template { examination } => (Some(examination), None, None),
                NodeMetadata::Section {
                    position,
                    section_kind,
                } => (None, Some(position), Some(section_kind)),
                NodeMetadata::None => (None, None, None),
            };
            (Some((id, kind, name, token_parts, metadata)), None)
        }
        GraphOperation::Edge {
            source,
            target,
            kind,
            weight,
        } => (None, Some((source, target, kind, weight))),
    })
    .collect()
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(
        build_report_template_property_graph,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        validate_report_template_structure,
        module
    )?)
}
