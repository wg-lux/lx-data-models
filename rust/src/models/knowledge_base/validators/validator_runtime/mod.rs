//! Report-template rule evaluation against normalized ledger occurrences
//! (`lx_dtypes/models/knowledge_base/validators/ValidatorRuntime.py`).

mod condition;
mod dependencies;
mod ledger;
#[cfg(feature = "python")]
pub(crate) mod python;

pub use condition::{Classifications, Clause, Condition, NumericOverflow, Scalar, ScalarKind};
pub use dependencies::{
    evaluate_examinations, ExaminationDependencies, ExaminationEvaluation, ExaminationIssue,
};
pub use ledger::{
    ClassificationInput, Evaluation, Ledger, Occurrence, Operator, Requirement, Rule, Target,
    Violation,
};
