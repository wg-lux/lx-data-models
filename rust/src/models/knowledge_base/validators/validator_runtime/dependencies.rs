use std::collections::HashMap;

#[derive(Debug, Default)]
pub struct ExaminationDependencies {
    pub findings: Vec<String>,
    pub examinations: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ExaminationIssue {
    Cycle(Vec<String>),
    Unknown(String),
    FailedFinding {
        validator: String,
        dependency: String,
    },
    FailedExamination {
        validator: String,
        dependency: String,
    },
    FindingIssues(String),
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct ExaminationEvaluation {
    pub findings: Vec<(String, bool)>,
    pub examinations: Vec<(String, bool)>,
    pub issues: Vec<ExaminationIssue>,
}

impl ExaminationEvaluation {
    pub fn is_ok(&self) -> bool {
        self.issues.is_empty()
    }
}

struct EvaluationContext<'a, F> {
    definitions: &'a HashMap<String, ExaminationDependencies>,
    evaluate_finding: F,
    cache: HashMap<String, ExaminationEvaluation>,
    stack: Vec<String>,
}

impl<F> EvaluationContext<'_, F> {
    fn visit<E>(&mut self, name: &str) -> Result<ExaminationEvaluation, E>
    where
        F: FnMut(&str) -> Result<bool, E>,
    {
        if let Some(result) = self.cache.get(name) {
            return Ok(result.clone());
        }
        if self.stack.iter().any(|active| active == name) {
            let mut cycle = self.stack.clone();
            cycle.push(name.to_owned());
            return Ok(ExaminationEvaluation {
                issues: vec![ExaminationIssue::Cycle(cycle)],
                ..ExaminationEvaluation::default()
            });
        }

        let mut result = ExaminationEvaluation::default();
        if let Some(definition) = self.definitions.get(name) {
            self.stack.push(name.to_owned());
            for dependency in &definition.findings {
                let ok = (self.evaluate_finding)(dependency)?;
                result.findings.push((dependency.clone(), ok));
                if !ok {
                    result.issues.push(ExaminationIssue::FailedFinding {
                        validator: name.to_owned(),
                        dependency: dependency.clone(),
                    });
                    result
                        .issues
                        .push(ExaminationIssue::FindingIssues(dependency.clone()));
                }
            }
            for dependency in &definition.examinations {
                let checked = self.visit(dependency)?;
                result
                    .examinations
                    .push((dependency.clone(), checked.is_ok()));
                if !checked.is_ok() {
                    result.issues.push(ExaminationIssue::FailedExamination {
                        validator: name.to_owned(),
                        dependency: dependency.clone(),
                    });
                    result.issues.extend(checked.issues);
                }
            }
            self.stack.pop();
        } else {
            result
                .issues
                .push(ExaminationIssue::Unknown(name.to_owned()));
        }
        self.cache.insert(name.to_owned(), result.clone());
        Ok(result)
    }
}

/// Evaluate roots in template order and consult finding outcomes only when reached.
pub fn evaluate_examinations<E>(
    roots: &[String],
    definitions: &HashMap<String, ExaminationDependencies>,
    evaluate_finding: impl FnMut(&str) -> Result<bool, E>,
) -> Result<Vec<ExaminationEvaluation>, E> {
    let mut context = EvaluationContext {
        definitions,
        evaluate_finding,
        cache: HashMap::new(),
        stack: Vec::new(),
    };
    roots.iter().map(|name| context.visit(name)).collect()
}
