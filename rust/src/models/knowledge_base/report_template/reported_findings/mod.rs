//! Shared normalization for reported finding occurrences.

use std::borrow::Cow;
use std::collections::HashMap;

#[cfg(feature = "python")]
pub(crate) mod python;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Null,
    Text,
    Number,
    Mapping,
    List,
    Other,
}

/// Operations on an incoming ledger value. A host supplies its scalar and
/// container semantics so normalization can preserve existing value identity.
pub trait Value: Clone {
    type Error;
    type RecursionGuard;

    fn enter_identifier(&self) -> Result<Self::RecursionGuard, Self::Error>;
    fn is_null(&self) -> bool;

    fn kind(&self) -> Result<Kind, Self::Error>;
    fn enum_value(&self) -> Result<Option<Self>, Self::Error>;
    fn string(&self, strip: bool) -> Result<String, Self::Error>;
    fn is_empty_string_or_null(&self) -> Result<bool, Self::Error>;
    fn is_sequence(&self) -> Result<bool, Self::Error>;
    fn is_truthy(&self) -> Result<bool, Self::Error>;
    fn elements(&self) -> Result<impl Iterator<Item = Result<Self, Self::Error>>, Self::Error>;
    fn entries(&self) -> Result<impl Iterator<Item = Entry<Self>>, Self::Error>;
    fn contains(&self, key: &str) -> Result<bool, Self::Error>;
    fn get(&self, key: &str) -> Result<Self, Self::Error>;
    fn text(&self, value: String) -> Self;
    fn present(&self) -> Self;
}

pub type Entry<V> = Result<(V, V), <V as Value>::Error>;

/// Ordered buckets match the insertion order exposed by the existing API.
pub type Buckets<T> = Vec<(String, Vec<T>)>;

#[derive(Default)]
struct BucketBuilder<T> {
    indices: HashMap<String, usize>,
    values: Buckets<T>,
}

impl<T> BucketBuilder<T> {
    fn bucket(&mut self, name: String) -> &mut Vec<T> {
        let index = *self.indices.entry(name.clone()).or_insert_with(|| {
            let index = self.values.len();
            self.values.push((name, Vec::new()));
            index
        });
        &mut self.values[index].1
    }

    fn merge_overrides(&mut self, other: Self) {
        for (name, values) in other.values {
            *self.bucket(name) = values;
        }
    }
}

pub struct Classifications<V> {
    pub values: Buckets<V>,
    pub units: Buckets<String>,
}

pub struct RuntimeFindingOccurrence<V> {
    pub finding: String,
    pub classifications: Classifications<V>,
    pub interventions: Vec<String>,
}

pub fn normalize_identifier<V: Value>(value: &V) -> Result<String, V::Error> {
    const KEYS: [&str; 6] = ["name", "key", "slug", "id", "pk", "value"];

    // Hold host recursion guards as we visit children, without consuming Rust stack.
    enum Pending<'a, V: Value> {
        Visit(Cow<'a, V>),
        MapKeys {
            value: Cow<'a, V>,
            next: usize,
            guard: V::RecursionGuard,
        },
        Leave(V::RecursionGuard),
    }

    let mut pending = vec![Pending::Visit(Cow::Borrowed(value))];
    while let Some(task) = pending.pop() {
        match task {
            Pending::Visit(value) => {
                let guard = value.enter_identifier()?;
                if value.is_null() {
                    continue;
                }
                if let Some(member) = value.enum_value()? {
                    pending.push(Pending::Leave(guard));
                    pending.push(Pending::Visit(Cow::Owned(member)));
                    continue;
                }
                let kind = value.kind()?;
                if kind == Kind::Mapping {
                    pending.push(Pending::MapKeys {
                        value,
                        next: 0,
                        guard,
                    });
                    continue;
                }
                let token = value.string(kind != Kind::Number)?;
                if !token.is_empty() {
                    return Ok(token);
                }
            }
            Pending::MapKeys { value, next, guard } => {
                for (index, key) in KEYS.iter().enumerate().skip(next) {
                    if value.contains(key)? {
                        let child = value.get(key)?;
                        pending.push(Pending::MapKeys {
                            value,
                            next: index + 1,
                            guard,
                        });
                        pending.push(Pending::Visit(Cow::Owned(child)));
                        break;
                    }
                }
            }
            Pending::Leave(guard) => drop(guard),
        }
    }
    Ok(String::new())
}

pub fn as_str_list<V: Value>(value: &V) -> Result<Vec<V>, V::Error> {
    if value.is_empty_string_or_null()? {
        return Ok(Vec::new());
    }
    if value.kind()? == Kind::Text {
        return Ok(vec![value.clone()]);
    }
    let mut result = Vec::new();
    let mut add_identifier = |item: &V| {
        let token = normalize_identifier(item)?;
        if !token.is_empty() {
            result.push(item.text(token));
        }
        Ok(())
    };
    if value.is_sequence()? {
        for item in value.elements()? {
            add_identifier(&item?)?;
        }
    } else {
        add_identifier(value)?;
    }
    Ok(result)
}

fn push_non_empty(result: &mut Vec<String>, token: String) {
    if !token.is_empty() {
        result.push(token);
    }
}

fn first_identifier<V: Value>(value: &V, keys: &[&str]) -> Result<String, V::Error> {
    for key in keys {
        let token = normalize_identifier(&value.get(key)?)?;
        if !token.is_empty() {
            return Ok(token);
        }
    }
    Ok(String::new())
}

fn intervention_name<V: Value>(value: &V) -> Result<String, V::Error> {
    if value.kind()? == Kind::Mapping {
        first_identifier(value, &["intervention", "name"])
    } else {
        normalize_identifier(value)
    }
}

pub fn normalize_interventions<V: Value>(raw: &V) -> Result<Vec<String>, V::Error> {
    let mut result = Vec::new();
    if raw.kind()? == Kind::List {
        for value in raw.elements()? {
            push_non_empty(&mut result, intervention_name(&value?)?);
        }
    } else {
        push_non_empty(&mut result, intervention_name(raw)?);
    }
    Ok(result)
}

fn coerce_scalar<V: Value>(value: V) -> Result<Option<V>, V::Error> {
    Ok(match value.kind()? {
        Kind::Null => None,
        Kind::Text | Kind::Number => Some(value),
        Kind::Mapping => {
            let token = normalize_identifier(&value)?;
            (!token.is_empty()).then(|| value.text(token))
        }
        _ => Some(value.text(value.string(false)?)),
    })
}

fn add_mapping_value<V: Value>(
    values: &mut BucketBuilder<V>,
    field: &V,
    value: V,
) -> Result<(), V::Error> {
    let name = normalize_identifier(field)?;
    if name.is_empty() {
        return Ok(());
    }
    let bucket = values.bucket(name);
    if value.kind()? == Kind::List {
        // Mapping form historically passes the payload's values through unchanged.
        for item in value.elements()? {
            bucket.push(item?);
        }
    } else if value.is_null() {
        bucket.push(value.present());
    } else {
        bucket.push(value);
    }
    Ok(())
}

fn coerce_value<V: Value>(value: V) -> Result<Vec<V>, V::Error> {
    if value.kind()? == Kind::List {
        let mut result = Vec::new();
        for item in value.elements()? {
            result.extend(coerce_scalar(item?)?);
        }
        return Ok(result);
    }
    let present = value.present();
    Ok(vec![coerce_scalar(value)?.unwrap_or(present)])
}

fn add_unit<V: Value>(
    units: &mut BucketBuilder<String>,
    field: &V,
    unit: String,
) -> Result<(), V::Error> {
    let name = normalize_identifier(field)?;
    if !name.is_empty() && !unit.is_empty() {
        units.bucket(name).push(unit);
    }
    Ok(())
}

fn get_classification_name<V: Value>(item: &V) -> Result<V, V::Error> {
    let mut field = item.get("classification")?;
    for key in ["name", "key"] {
        if field.kind()? != Kind::Null {
            break;
        }
        field = item.get(key)?;
    }
    Ok(field)
}

fn get_classification_value<V: Value>(item: &V) -> Result<Option<V>, V::Error> {
    for key in [
        "value",
        "classification_choice",
        "classificationChoice",
        "choice",
    ] {
        if item.contains(key)? {
            return item.get(key).map(Some);
        }
    }
    if item.contains("values")? {
        let values = item.get("values")?;
        if values.kind()? == Kind::List {
            return Ok(Some(values));
        }
    }
    Ok(None)
}

fn normalize_classification_buckets<V: Value>(
    raw: &V,
) -> Result<(BucketBuilder<V>, BucketBuilder<String>), V::Error> {
    let mut values = BucketBuilder {
        indices: HashMap::new(),
        values: Vec::new(),
    };
    let mut units = BucketBuilder::default();
    match raw.kind()? {
        Kind::Mapping => {
            for entry in raw.entries()? {
                let (name, value) = entry?;
                add_mapping_value(&mut values, &name, value)?;
            }
        }
        Kind::List => {
            for item in raw.elements()? {
                let item = item?;
                if item.kind()? == Kind::Mapping {
                    let field = get_classification_name(&item)?;
                    let value = get_classification_value(&item)?.unwrap_or_else(|| item.present());
                    let value = coerce_value(value)?;
                    let name = normalize_identifier(&field)?;
                    if !name.is_empty() {
                        values.bucket(name).extend(value);
                    }
                    let unit =
                        first_identifier(&item, &["unit", "unit_name", "classification_unit"])?;
                    add_unit(&mut units, &field, unit)?;
                } else {
                    add_mapping_value(&mut values, &item, item.present())?;
                }
            }
        }
        _ => {}
    }
    Ok((values, units))
}

pub fn normalize_classifications<V: Value>(raw: &V) -> Result<Classifications<V>, V::Error> {
    let (values, units) = normalize_classification_buckets(raw)?;
    Ok(Classifications {
        values: values.values,
        units: units.values,
    })
}

fn normalize_explicit_units<V: Value>(raw: &V) -> Result<BucketBuilder<String>, V::Error> {
    let mut units = BucketBuilder::default();
    if raw.kind()? == Kind::Mapping {
        for entry in raw.entries()? {
            let (field, value) = entry?;
            if value.kind()? == Kind::List {
                for item in value.elements()? {
                    add_unit(&mut units, &field, normalize_identifier(&item?)?)?;
                }
            } else {
                add_unit(&mut units, &field, normalize_identifier(&value)?)?;
            }
        }
    }
    Ok(units)
}

pub fn normalize_reported_findings<V: Value>(
    payload: &V,
) -> Result<Vec<RuntimeFindingOccurrence<V>>, V::Error> {
    let mut occurrences = Vec::new();
    if !payload.is_truthy()? {
        return Ok(occurrences);
    }
    for item in payload.elements()? {
        let item = item?;
        if item.kind()? != Kind::Mapping {
            continue;
        }
        let finding = first_identifier(&item, &["finding", "name"])?;
        if finding.is_empty() {
            continue;
        }
        let (values, mut units) = normalize_classification_buckets(&item.get("classifications")?)?;
        units.merge_overrides(normalize_explicit_units(
            &item.get("classification_units")?,
        )?);
        occurrences.push(RuntimeFindingOccurrence {
            finding,
            classifications: Classifications {
                values: values.values,
                units: units.values,
            },
            interventions: normalize_interventions(&item.get("interventions")?)?,
        });
    }
    Ok(occurrences)
}
