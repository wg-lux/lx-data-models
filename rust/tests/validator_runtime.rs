use std::collections::{HashMap, HashSet};
use std::convert::Infallible;

use lx_dtypes_core::models::knowledge_base::validators::validator_runtime::{
    evaluate_examinations, ClassificationInput, Clause, Condition, ExaminationDependencies,
    ExaminationIssue, Ledger, Occurrence, Operator, Requirement, Rule, Scalar, ScalarKind, Target,
    Violation,
};

fn text(value: &str) -> Scalar {
    Scalar {
        kind: ScalarKind::Text,
        text: value.into(),
        number: Ok(value.parse().ok()),
    }
}

fn present() -> Scalar {
    Scalar {
        kind: ScalarKind::Boolean(true),
        text: "True".into(),
        number: Ok(None),
    }
}

fn clause(classification: &str, comparator: &str, value: &str) -> Clause {
    Clause {
        classification: classification.into(),
        comparator: comparator.into(),
        expected: vec![text(value)],
    }
}

#[test]
fn condition_preserves_missing_data_and_matching_occurrence_indices() {
    let occurrences = [
        Occurrence {
            finding: "unrelated".into(),
            ..Occurrence::default()
        },
        Occurrence {
            finding: "polyp".into(),
            classifications: HashMap::from([("size".into(), vec![text("12.5")])]),
            ..Occurrence::default()
        },
        Occurrence {
            finding: "polyp".into(),
            classifications: HashMap::from([("size".into(), vec![text("4")])]),
            ..Occurrence::default()
        },
        Occurrence {
            finding: "polyp".into(),
            ..Occurrence::default()
        },
    ];
    let ledger = Ledger::new(occurrences);
    let mut rule = Rule {
        finding: "polyp",
        operator: Operator::Condition,
        target: Target::Intervention("resection".into()),
        optional: false,
        per_occurrence: false,
        condition: Some(Condition {
            any: vec![
                clause("size", "gte", "10"),
                clause("morphology", "eq", "flat"),
            ],
            all: vec![],
        }),
        requirements: vec![Requirement {
            kind: "finding".into(),
            name: "unrelated".into(),
            choice_names: vec![],
            classification: None,
        }],
    };
    let evaluation = ledger.evaluate(&rule).unwrap();
    assert_eq!(evaluation.matched, 3);
    assert_eq!(evaluation.triggered, 1);
    assert_eq!(
        evaluation.violations,
        [
            Violation::RequirementsMissing {
                occurrence: 0,
                references: vec![],
                classifications: vec![],
            },
            Violation::ConditionDataMissing {
                occurrence: 1,
                classifications: vec!["morphology".into()],
            },
            Violation::ConditionDataMissing {
                occurrence: 2,
                classifications: vec!["morphology".into(), "size".into()],
            },
        ]
    );

    rule.condition.as_mut().unwrap().all = vec![clause("size", "lt", "10")];
    let failed_all = ledger.evaluate(&rule).unwrap();
    assert_eq!(failed_all.triggered, 0);
    assert_eq!(failed_all.violations.len(), 2);
}

#[test]
fn descriptor_completeness_and_units_are_scoped_to_the_finding() {
    let ledger = Ledger::new([
        Occurrence {
            finding: "polyp".into(),
            classifications: HashMap::from([("size".into(), vec![text("measured"), present()])]),
            classification_units: HashMap::from([("size".into(), HashSet::from(["mm".into()]))]),
            ..Occurrence::default()
        },
        Occurrence {
            finding: "polyp".into(),
            classifications: HashMap::from([("size".into(), vec![text("not_measured")])]),
            ..Occurrence::default()
        },
        Occurrence {
            finding: "other".into(),
            classification_units: HashMap::from([("size".into(), HashSet::from(["cm".into()]))]),
            ..Occurrence::default()
        },
    ]);
    let mut rule = Rule {
        finding: "polyp",
        operator: Operator::Exists,
        target: Target::Classification(
            "size".into(),
            ClassificationInput {
                descriptor_types: HashSet::from(["numeric".into()]),
                descriptor_free_choices: HashSet::from(["not_measured".into()]),
                choice_names: HashSet::from(["measured".into(), "not_measured".into()]),
            },
        ),
        optional: true,
        per_occurrence: true,
        condition: None,
        requirements: vec![],
    };
    assert_eq!(
        ledger.evaluate(&rule).unwrap().violations,
        [Violation::TargetAbsent(Some(0))]
    );
    rule.per_occurrence = false;
    assert!(ledger.evaluate(&rule).unwrap().violations.is_empty());
    rule.target = Target::Unit {
        classification: "size".into(),
        name: "cm".into(),
    };
    assert_eq!(
        ledger.evaluate(&rule).unwrap().violations,
        [Violation::TargetAbsent(None)]
    );
}

#[test]
fn examination_dependencies_preserve_order_and_cycle_details() {
    let definitions = HashMap::from([
        (
            "root".into(),
            ExaminationDependencies {
                findings: vec!["required_finding".into()],
                examinations: vec!["child".into(), "unregistered".into()],
            },
        ),
        (
            "child".into(),
            ExaminationDependencies {
                examinations: vec!["root".into()],
                ..ExaminationDependencies::default()
            },
        ),
    ]);
    let mut looked_up = Vec::new();
    let results = evaluate_examinations(
        &["root".into(), "child".into(), "root".into()],
        &definitions,
        |finding| {
            looked_up.push(finding.to_owned());
            Ok::<_, Infallible>(false)
        },
    )
    .unwrap();
    assert_eq!(looked_up, ["required_finding"]);
    assert_eq!(results[0], results[2]);
    assert_eq!(
        results[0].issues,
        [
            ExaminationIssue::FailedFinding {
                validator: "root".into(),
                dependency: "required_finding".into(),
            },
            ExaminationIssue::FindingIssues("required_finding".into()),
            ExaminationIssue::FailedExamination {
                validator: "root".into(),
                dependency: "child".into(),
            },
            ExaminationIssue::FailedExamination {
                validator: "child".into(),
                dependency: "root".into(),
            },
            ExaminationIssue::Cycle(vec!["root".into(), "child".into(), "root".into()]),
            ExaminationIssue::FailedExamination {
                validator: "root".into(),
                dependency: "unregistered".into(),
            },
            ExaminationIssue::Unknown("unregistered".into()),
        ]
    );
}
