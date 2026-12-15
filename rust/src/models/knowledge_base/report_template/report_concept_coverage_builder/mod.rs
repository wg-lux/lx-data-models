//! Determine validation status from report-template rules and ledger evidence.

mod evidence;
#[cfg(feature = "python")]
pub(crate) mod python;

pub use evidence::{
    indexed_mappings, path_value, selected_finding_values, Evidence, FindingSelector, Value,
};

#[derive(
    Clone, Copy, Debug, PartialEq, Eq, serde::Deserialize, serde::Serialize, schemars::JsonSchema,
)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Missing,
    Unknown,
    Invalid,
    Present,
    Undetermined,
}

pub enum Constraint<V> {
    Allowed(Vec<V>),
    NonEmptyText,
    NonEmptyTextList,
    NumberRange { min: Option<f64>, max: Option<f64> },
}

pub struct Concept<V> {
    pub not_applicable: bool,
    pub validators: Vec<Option<bool>>,
    pub evidence_path: Vec<String>,
    pub value_path: Vec<String>,
    pub selector: Option<FindingSelector>,
    pub constraint: Constraint<V>,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Coverage {
    pub status: Status,
    pub evidence_paths: Vec<Vec<String>>,
}

fn every_item<V: Value>(
    items: impl Iterator<Item = Result<V, V::Error>>,
    mut predicate: impl FnMut(V) -> Result<bool, V::Error>,
) -> Result<bool, V::Error> {
    let mut found = false;
    for item in items {
        if !predicate(item?)? {
            return Ok(false);
        }
        found = true;
    }
    Ok(found)
}

impl<V: Value> Constraint<V> {
    fn matches(&self, value: &V) -> Result<Option<bool>, V::Error> {
        Ok(match self {
            Self::Allowed(allowed) => {
                let matches_any = |value: &V| {
                    for candidate in allowed {
                        if value.strict_equal(candidate)? {
                            return Ok(true);
                        }
                    }
                    Ok(false)
                };
                if let Some(items) = value.list()? {
                    Some(every_item(items, |item| matches_any(&item))?)
                } else if value.is_opaque()? {
                    None
                } else {
                    Some(matches_any(value)?)
                }
            }
            Self::NonEmptyText => Some(value.non_empty_text()?),
            Self::NonEmptyTextList => Some(match value.list()? {
                Some(items) => every_item(items, |item| item.non_empty_text())?,
                None => false,
            }),
            Self::NumberRange { min, max } => Some(
                value.is_finite_number()?
                    && match (min, max) {
                        (Some(min), Some(max)) => value.in_range(*min, *max)?,
                        _ => false,
                    },
            ),
        })
    }
}

pub fn values_status<V: Value>(
    values: &[Option<V>],
    constraint: &Constraint<V>,
) -> Result<Status, V::Error> {
    if values.is_empty() {
        return Ok(Status::Missing);
    }
    if values
        .iter()
        .any(|value| value.as_ref().is_none_or(Value::is_null))
    {
        return Ok(Status::Unknown);
    }

    let mut invalid = false;
    let mut unknown = false;
    for value in values.iter().flatten() {
        match constraint.matches(value)? {
            Some(valid) => invalid |= !valid,
            None => unknown = true,
        }
    }
    Ok(if unknown {
        Status::Unknown
    } else if invalid {
        Status::Invalid
    } else {
        Status::Present
    })
}

pub fn concept_coverage<V: Value + Clone>(
    payload: V,
    concept: Concept<V>,
) -> Result<Coverage, V::Error> {
    let with_path = |status| Coverage {
        status,
        evidence_paths: vec![concept.evidence_path.clone()],
    };
    if concept.not_applicable {
        return Ok(with_path(Status::Undetermined));
    }
    if concept.validators.contains(&None) {
        return Ok(with_path(Status::Unknown));
    }
    if let Some(selector) = &concept.selector {
        let (evidence_paths, values): (Vec<_>, Vec<_>) =
            selected_finding_values(&payload, selector, &concept.value_path)?
                .into_iter()
                .map(|item| (item.path, item.value))
                .unzip();
        return Ok(Coverage {
            status: values_status(&values, &concept.constraint)?,
            evidence_paths,
        });
    }
    if path_value(payload.clone(), &concept.evidence_path)?.is_none() {
        return Ok(with_path(Status::Missing));
    }
    if concept.validators.contains(&Some(false)) {
        return Ok(with_path(Status::Invalid));
    }
    Ok(with_path(values_status(
        &[path_value(payload, &concept.value_path)?],
        &concept.constraint,
    )?))
}
