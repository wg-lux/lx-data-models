use std::convert::Infallible;

use lx_dtypes_core::models::knowledge_base::report_template::report_concept_coverage_builder::{
    concept_coverage, Concept, Constraint, FindingSelector, Status, Value,
};

#[derive(Clone, PartialEq)]
enum Node {
    Null,
    Text(&'static str),
    List(Vec<Node>),
    Object(Vec<(&'static str, Node)>),
}

impl Value for Node {
    type Error = Infallible;

    fn is_null(&self) -> bool {
        matches!(self, Self::Null)
    }

    fn is_mapping(&self) -> Result<bool, Self::Error> {
        Ok(matches!(self, Self::Object(_)))
    }

    fn key(&self, key: &str) -> Result<Option<Self>, Self::Error> {
        Ok(match self {
            Self::Object(entries) => entries
                .iter()
                .find(|(name, _)| *name == key)
                .map(|(_, value)| value.clone()),
            _ => None,
        })
    }

    fn sequence(
        &self,
    ) -> Result<Option<impl Iterator<Item = Result<Self, Self::Error>>>, Self::Error> {
        self.list()
    }

    fn index(&self, index: &str) -> Result<Option<Self>, Self::Error> {
        Ok(match (self, index.parse::<usize>()) {
            (Self::List(values), Ok(index)) => values.get(index).cloned(),
            _ => None,
        })
    }

    fn list(&self) -> Result<Option<impl Iterator<Item = Result<Self, Self::Error>>>, Self::Error> {
        Ok(match self {
            Self::List(values) => Some(values.iter().cloned().map(Ok)),
            _ => None,
        })
    }

    fn equals_text(&self, text: &str) -> Result<bool, Self::Error> {
        Ok(matches!(self, Self::Text(value) if *value == text))
    }

    fn non_empty_text(&self) -> Result<bool, Self::Error> {
        Ok(matches!(self, Self::Text(value) if !value.trim().is_empty()))
    }

    fn is_opaque(&self) -> Result<bool, Self::Error> {
        self.is_mapping()
    }

    fn strict_equal(&self, other: &Self) -> Result<bool, Self::Error> {
        Ok(self == other)
    }

    fn is_finite_number(&self) -> Result<bool, Self::Error> {
        Ok(false)
    }

    fn in_range(&self, _: f64, _: f64) -> Result<bool, Self::Error> {
        Ok(false)
    }
}

#[test]
fn selector_retains_original_indices_and_unknown_takes_precedence() {
    let finding = |value| Node::Object(vec![("finding", Node::Text("polyp")), ("value", value)]);
    let result = concept_coverage(
        Node::Object(vec![(
            "patient_findings",
            Node::List(vec![
                Node::Null,
                finding(Node::Text("invalid")),
                finding(Node::Null),
            ]),
        )]),
        Concept {
            not_applicable: false,
            validators: vec![Some(false)],
            evidence_path: vec!["patient_findings".into()],
            value_path: vec!["value".into()],
            selector: Some(FindingSelector {
                finding: "polyp".into(),
                classification: None,
                choice: None,
            }),
            constraint: Constraint::Allowed(vec![Node::Text("allowed")]),
        },
    )
    .unwrap();
    assert_eq!(result.status, Status::Unknown);
    assert_eq!(
        result.evidence_paths,
        [vec!["patient_findings", "1"], vec!["patient_findings", "2"]]
    );
}

#[test]
fn direct_evidence_has_explicit_status_precedence() {
    let base = |not_applicable, validators| Concept {
        not_applicable,
        validators,
        evidence_path: vec!["required_field".into()],
        value_path: vec!["required_field".into()],
        selector: None,
        constraint: Constraint::NonEmptyText,
    };
    let missing = Node::Object(vec![]);
    let found = Node::Object(vec![("required_field", Node::Text("entered"))]);
    for (payload, input, expected) in [
        (
            missing.clone(),
            base(true, vec![None]),
            Status::Undetermined,
        ),
        (missing.clone(), base(false, vec![None]), Status::Unknown),
        (missing, base(false, vec![Some(false)]), Status::Missing),
        (
            found.clone(),
            base(false, vec![Some(false)]),
            Status::Invalid,
        ),
        (found, base(false, vec![Some(true)]), Status::Present),
    ] {
        let coverage = concept_coverage(payload, input).unwrap();
        assert_eq!(coverage.status, expected);
        assert_eq!(coverage.evidence_paths, [vec!["required_field"]]);
    }
}
