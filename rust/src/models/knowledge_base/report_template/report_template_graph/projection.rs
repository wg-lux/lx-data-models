//! Ordered property graph operations for a template with resolved finding aliases.

#[derive(Debug)]
pub struct TemplateProjection {
    pub name: String,
    pub examination: String,
    pub validators: Vec<String>,
    pub sections: Vec<Option<SectionProjection>>,
}

#[derive(Debug)]
pub struct SectionProjection {
    pub name: String,
    pub kind: String,
    pub types: Vec<Option<String>>,
    pub field_keys: Vec<String>,
    pub findings: Vec<(String, Vec<String>)>,
}

#[derive(Debug, PartialEq)]
pub enum GraphOperation {
    Node {
        id: String,
        kind: &'static str,
        name: String,
        token_parts: Vec<Option<String>>,
        metadata: NodeMetadata,
    },
    Edge {
        source: String,
        target: String,
        kind: &'static str,
        weight: Option<f64>,
    },
}

#[derive(Debug, PartialEq, Eq)]
pub enum NodeMetadata {
    Template {
        examination: String,
    },
    Section {
        position: usize,
        section_kind: String,
    },
    None,
}

fn node_id(kind: &str, name: &str) -> String {
    format!("{kind}:{name}")
}

fn simple_node(kind: &'static str, name: &str) -> GraphOperation {
    GraphOperation::Node {
        id: node_id(kind, name),
        kind,
        name: name.to_owned(),
        token_parts: vec![Some(name.to_owned())],
        metadata: NodeMetadata::None,
    }
}

fn edge(source: &str, target: &str, kind: &'static str, weight: Option<f64>) -> GraphOperation {
    GraphOperation::Edge {
        source: source.to_owned(),
        target: target.to_owned(),
        kind,
        weight,
    }
}

fn relationship_weight(count: usize) -> Option<f64> {
    Some(1.0 / count.max(1) as f64)
}

/// Produce graph mutations in authored order, including repeated node and edge events.
///
/// Hosts may tokenize nodes or attach metadata before retaining the first
/// occurrence of each node ID.
pub fn build_property_graph(template: TemplateProjection) -> Vec<GraphOperation> {
    let template_id = node_id("template", &template.name);
    let mut operations = vec![GraphOperation::Node {
        id: template_id.clone(),
        kind: "template",
        token_parts: [
            Some(template.name.clone()),
            Some(template.examination.clone()),
        ]
        .into_iter()
        .chain(template.validators.iter().cloned().map(Some))
        .collect(),
        name: template.name,
        metadata: NodeMetadata::Template {
            examination: template.examination,
        },
    }];

    let mut previous_section = None::<String>;
    for (position, section) in template.sections.into_iter().enumerate() {
        let Some(section) = section else { continue };
        let section_id = node_id("section", &section.name);
        let token_parts = [Some(section.name.clone())]
            .into_iter()
            .chain(section.types)
            .chain([Some(section.kind.clone())])
            .chain(section.field_keys.iter().cloned().map(Some))
            .collect();
        operations.push(GraphOperation::Node {
            id: section_id.clone(),
            kind: "section",
            name: section.name,
            token_parts,
            metadata: NodeMetadata::Section {
                position,
                section_kind: section.kind.clone(),
            },
        });
        operations.push(edge(&template_id, &section_id, "template_to_section", None));
        if let Some(previous) = &previous_section {
            operations.push(edge(previous, &section_id, "section_sequence", None));
        }

        let field_relationship = match section.kind.as_str() {
            "patient_data" | "medications" => Some(("patient_field", "section_to_patient_field")),
            "history" => Some(("history_field", "section_to_history_field")),
            _ => None,
        };
        if let Some((node_kind, edge_kind)) = field_relationship {
            let weight = relationship_weight(section.field_keys.len());
            for field_key in section.field_keys.iter().filter(|key| !key.is_empty()) {
                operations.push(simple_node(node_kind, field_key));
                operations.push(edge(
                    &section_id,
                    &node_id(node_kind, field_key),
                    edge_kind,
                    weight,
                ));
            }
        }

        let finding_weight = relationship_weight(section.findings.len());
        for (finding, classifications) in section.findings {
            if finding.is_empty() {
                continue;
            }
            let finding_id = node_id("finding", &finding);
            operations.push(simple_node("finding", &finding));
            operations.push(edge(
                &section_id,
                &finding_id,
                "section_to_finding",
                finding_weight,
            ));

            let classification_weight = relationship_weight(classifications.len());
            for classification in classifications {
                operations.push(simple_node("classification", &classification));
                operations.push(edge(
                    &finding_id,
                    &node_id("classification", &classification),
                    "finding_to_classification",
                    classification_weight,
                ));
            }
        }
        previous_section = Some(section_id);
    }

    for validator in template.validators {
        operations.push(simple_node("validator", &validator));
        operations.push(edge(
            &template_id,
            &node_id("validator", &validator),
            "template_to_validator",
            Some(0.4),
        ));
    }
    operations
}
