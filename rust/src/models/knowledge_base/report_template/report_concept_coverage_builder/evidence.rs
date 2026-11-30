//! Navigation over the host's ledger values without copying the ledger.

pub trait Value: Sized {
    type Error;

    fn is_null(&self) -> bool;
    fn is_mapping(&self) -> Result<bool, Self::Error>;
    fn key(&self, key: &str) -> Result<Option<Self>, Self::Error>;
    fn sequence(
        &self,
    ) -> Result<Option<impl Iterator<Item = Result<Self, Self::Error>>>, Self::Error>;
    fn index(&self, index: &str) -> Result<Option<Self>, Self::Error>;
    fn list(&self) -> Result<Option<impl Iterator<Item = Result<Self, Self::Error>>>, Self::Error>;
    fn equals_text(&self, text: &str) -> Result<bool, Self::Error>;
    fn non_empty_text(&self) -> Result<bool, Self::Error>;
    fn is_opaque(&self) -> Result<bool, Self::Error>;
    fn strict_equal(&self, other: &Self) -> Result<bool, Self::Error>;
    fn is_finite_number(&self) -> Result<bool, Self::Error>;
    fn in_range(&self, min: f64, max: f64) -> Result<bool, Self::Error>;
}

pub fn path_value<V: Value>(mut value: V, path: &[String]) -> Result<Option<V>, V::Error> {
    for segment in path {
        let next = if value.is_mapping()? {
            value.key(segment)?
        } else {
            value.index(segment)?
        };
        let Some(next) = next else {
            return Ok(None);
        };
        value = next;
    }
    Ok(Some(value))
}

pub fn indexed_mappings<V: Value>(value: V) -> Result<Vec<(usize, V)>, V::Error> {
    let mut indexed = Vec::new();
    if let Some(items) = value.sequence()? {
        for (index, item) in items.enumerate() {
            let item = item?;
            if item.is_mapping()? {
                indexed.push((index, item));
            }
        }
    }
    Ok(indexed)
}

pub struct FindingSelector {
    pub finding: String,
    pub classification: Option<String>,
    pub choice: Option<String>,
}

pub struct Evidence<V> {
    pub path: Vec<String>,
    pub value: Option<V>,
}

pub fn selected_finding_values<V: Value>(
    payload: &V,
    selector: &FindingSelector,
    path: &[String],
) -> Result<Vec<Evidence<V>>, V::Error> {
    const FINDINGS: &str = "patient_findings";
    const CLASSES: &str = "patient_finding_classifications";
    const CHOICES: &str = "patient_finding_classification_choices";
    let mut selected = Vec::new();
    let Some(findings) = payload.key(FINDINGS)? else {
        return Ok(selected);
    };
    let default_choice_path = [String::from("classification_choice")];
    for (index, finding) in indexed_mappings(findings)? {
        if !key_matches(&finding, "finding", &selector.finding)? {
            continue;
        }

        let mut finding_path = vec![FINDINGS.to_owned(), index.to_string()];
        let Some(classification) = selector
            .classification
            .as_deref()
            .filter(|name| !name.is_empty())
        else {
            selected.push(Evidence {
                path: finding_path,
                value: path_value(finding, path)?,
            });
            continue;
        };

        finding_path.push(CLASSES.to_owned());
        let count_before = selected.len();
        if let Some(classes) = finding.key(CLASSES)? {
            for (i, class) in indexed_mappings(classes)? {
                let Some(choices) = class.key(CHOICES)? else {
                    continue;
                };
                for (j, choice) in indexed_mappings(choices)? {
                    if !key_matches(&choice, "classification", classification)? {
                        continue;
                    }
                    if let Some(name) = &selector.choice {
                        if !key_matches(&choice, "classification_choice", name)? {
                            continue;
                        }
                    }
                    let mut choice_path = finding_path.clone();
                    choice_path.extend([i.to_string(), CHOICES.to_owned(), j.to_string()]);
                    let choice_value_path = if path.is_empty() {
                        &default_choice_path
                    } else {
                        path
                    };
                    selected.push(Evidence {
                        path: choice_path,
                        value: path_value(choice, choice_value_path)?,
                    });
                }
            }
        }
        if selected.len() == count_before {
            selected.push(Evidence {
                path: finding_path,
                value: None,
            });
        }
    }
    Ok(selected)
}

fn key_matches<V: Value>(value: &V, key: &str, expected: &str) -> Result<bool, V::Error> {
    match value.key(key)? {
        Some(value) => value.equals_text(expected),
        None => Ok(false),
    }
}
