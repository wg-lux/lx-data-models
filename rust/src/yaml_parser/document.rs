//! Compose one YAML document with PyYAML `SafeLoader` (YAML 1.1) semantics.
//!
//! The scanner is yaml-rust2 (YAML 1.2 syntax). Where the two specifications or
//! implementations can disagree, [`parse`] returns [`Unsupported`] instead of a
//! value and the caller falls back to PyYAML, which then produces the exact
//! historical value or error. A successful result must therefore always equal
//! what `yaml.SafeLoader` builds; anything uncertain is unsupported.

use std::collections::{HashMap, HashSet};
use std::sync::LazyLock;

use regex::Regex;
use yaml_rust2::parser::{Event, Parser};
use yaml_rust2::scanner::{Marker, Scanner, TScalarStyle, Token, TokenType};

/// The document needs the PyYAML path (an error, or a construct not handled here).
#[derive(Debug, PartialEq, Eq)]
pub struct Unsupported;

/// Signed offset of a `datetime.timezone`, or none for naive datetimes.
#[derive(Debug, Clone, PartialEq)]
pub enum TimeZone {
    Naive,
    Utc,
    /// `datetime.timezone(timedelta(minutes=...))`
    OffsetMinutes(i32),
}

/// A constructed value, mirroring the Python object `SafeLoader` would return.
#[derive(Debug, Clone, PartialEq)]
pub enum Value {
    Null,
    Bool(bool),
    Int(i128),
    /// Integer beyond `i128`; built in Python as `sign * int(digits, radix)`.
    BigInt {
        negative: bool,
        radix: u32,
        digits: String,
    },
    Float(f64),
    Str(String),
    Date {
        year: i32,
        month: u8,
        day: u8,
    },
    DateTime {
        year: i32,
        month: u8,
        day: u8,
        hour: u8,
        minute: u8,
        second: u8,
        microsecond: u32,
        tz: TimeZone,
    },
    Seq(Vec<Value>),
    /// Entries in document order; duplicate scalar keys are rejected while parsing.
    Map(Vec<(Value, Value)>),
    /// The node defining anchor `id`; it precedes every alias in document order.
    Anchored {
        id: usize,
        value: Box<Value>,
    },
    /// A reference to the same object as the completed node with anchor `id`.
    Alias(usize),
}

/// A parsed stream: `None` for an empty stream, plus 1-based `(line, column)`
/// of each item when the root is a sequence (PyYAML `node.start_mark` + 1).
#[derive(Debug, PartialEq)]
pub struct Document {
    pub root: Option<Value>,
    pub locations: Option<Vec<(usize, usize)>>,
}

// Implicit resolvers of `yaml.resolver.Resolver`, in registration order.
static BOOL: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^(?:yes|Yes|YES|no|No|NO|true|True|TRUE|false|False|FALSE|on|On|ON|off|Off|OFF)$")
        .unwrap()
});
static FLOAT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"^(?:[-+]?(?:[0-9][0-9_]*)\.[0-9_]*(?:[eE][-+][0-9]+)?",
        r"|\.[0-9][0-9_]*(?:[eE][-+][0-9]+)?",
        r"|[-+]?[0-9][0-9_]*(?::[0-5]?[0-9])+\.[0-9_]*",
        r"|[-+]?\.(?:inf|Inf|INF)",
        r"|\.(?:nan|NaN|NAN))$",
    ))
    .unwrap()
});
static INT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"^(?:[-+]?0b[0-1_]+",
        r"|[-+]?0[0-7_]+",
        r"|[-+]?(?:0|[1-9][0-9_]*)",
        r"|[-+]?0x[0-9a-fA-F_]+",
        r"|[-+]?[1-9][0-9_]*(?::[0-5]?[0-9])+)$",
    ))
    .unwrap()
});
static NULL: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^(?:~|null|Null|NULL|)$").unwrap());
static TIMESTAMP: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"^(?:[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]",
        r"|[0-9][0-9][0-9][0-9]-[0-9][0-9]?-[0-9][0-9]?",
        r"(?:[Tt]|[ \t]+)[0-9][0-9]?",
        r":[0-9][0-9]:[0-9][0-9](?:\.[0-9]*)?",
        r"(?:[ \t]*(?:Z|[-+][0-9][0-9]?(?::[0-9][0-9])?))?)$",
    ))
    .unwrap()
});
// `SafeConstructor.timestamp_regexp`
static TIMESTAMP_PARTS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"^(?P<year>[0-9][0-9][0-9][0-9])",
        r"-(?P<month>[0-9][0-9]?)",
        r"-(?P<day>[0-9][0-9]?)",
        r"(?:(?:[Tt]|[ \t]+)",
        r"(?P<hour>[0-9][0-9]?)",
        r":(?P<minute>[0-9][0-9])",
        r":(?P<second>[0-9][0-9])",
        r"(?:\.(?P<fraction>[0-9]*))?",
        r"(?:[ \t]*(?P<tz>Z|(?P<tz_sign>[-+])(?P<tz_hour>[0-9][0-9]?)",
        r"(?::(?P<tz_minute>[0-9][0-9]))?))?)?$",
    ))
    .unwrap()
});

/// Python `str.__getitem__(0) in chars`, for the resolver's first-character index.
fn starts_with_any(value: &str, chars: &str) -> bool {
    value
        .chars()
        .next()
        .is_some_and(|first| chars.contains(first))
}

/// The tag `Resolver.resolve` assigns to a plain, untagged scalar.
fn resolve_plain(value: &str) -> Result<&'static str, Unsupported> {
    if value.is_empty() {
        return Ok("null");
    }
    if starts_with_any(value, "yYnNtTfFoO") && BOOL.is_match(value) {
        return Ok("bool");
    }
    if starts_with_any(value, "-+0123456789.") && FLOAT.is_match(value) {
        return Ok("float");
    }
    if starts_with_any(value, "-+0123456789") && INT.is_match(value) {
        return Ok("int");
    }
    if value == "<<" || value == "=" {
        // Merge keys and the value tag have no plain SafeLoader construction here.
        return Err(Unsupported);
    }
    if starts_with_any(value, "~nN") && NULL.is_match(value) {
        return Ok("null");
    }
    if starts_with_any(value, "0123456789") && TIMESTAMP.is_match(value) {
        return Ok("timestamp");
    }
    Ok("str")
}

/// Split PyYAML's sign prefix: `(negative, rest)`.
fn split_sign(value: &str) -> (bool, &str) {
    match value.as_bytes().first() {
        Some(b'-') => (true, &value[1..]),
        Some(b'+') => (false, &value[1..]),
        _ => (false, value),
    }
}

fn radix_int(negative: bool, digits: &str, radix: u32) -> Result<Value, Unsupported> {
    if digits.is_empty() || !digits.chars().all(|c| c.is_digit(radix)) {
        return Err(Unsupported);
    }
    Ok(match i128::from_str_radix(digits, radix) {
        Ok(number) => Value::Int(if negative { -number } else { number }),
        Err(_) => Value::BigInt {
            negative,
            radix,
            digits: digits.to_owned(),
        },
    })
}

/// `SafeConstructor.construct_yaml_int`
fn construct_int(raw: &str) -> Result<Value, Unsupported> {
    let cleaned = raw.replace('_', "");
    if cleaned.is_empty() {
        return Err(Unsupported);
    }
    let (negative, value) = split_sign(&cleaned);
    if value == "0" {
        return Ok(Value::Int(0));
    }
    if let Some(digits) = value.strip_prefix("0b") {
        return radix_int(negative, digits, 2);
    }
    if let Some(digits) = value.strip_prefix("0x") {
        return radix_int(negative, digits, 16);
    }
    if value.starts_with('0') {
        return radix_int(negative, value, 8);
    }
    if value.contains(':') {
        let mut total: i128 = 0;
        let mut base: i128 = 1;
        for part in value.split(':').rev() {
            let Value::Int(digit) = radix_int(false, part, 10)? else {
                return Err(Unsupported);
            };
            total = digit
                .checked_mul(base)
                .and_then(|term| total.checked_add(term))
                .ok_or(Unsupported)?;
            base = base.checked_mul(60).ok_or(Unsupported)?;
        }
        return Ok(Value::Int(if negative { -total } else { total }));
    }
    radix_int(negative, value, 10)
}

/// Python `float(text)` for the decimal forms the float resolver admits.
fn parse_float(text: &str) -> Result<f64, Unsupported> {
    let valid = !text.is_empty()
        && text
            .chars()
            .all(|c| c.is_ascii_digit() || matches!(c, '.' | 'e' | '-' | '+'))
        && text.chars().any(|c| c.is_ascii_digit());
    if !valid {
        return Err(Unsupported);
    }
    text.parse::<f64>().map_err(|_| Unsupported)
}

/// `SafeConstructor.construct_yaml_float`
fn construct_float(raw: &str) -> Result<Value, Unsupported> {
    let cleaned = raw.replace('_', "").to_lowercase();
    if cleaned.is_empty() {
        return Err(Unsupported);
    }
    let (negative, value) = split_sign(&cleaned);
    let sign = if negative { -1.0 } else { 1.0 };
    if value == ".inf" {
        return Ok(Value::Float(sign * f64::INFINITY));
    }
    if value == ".nan" {
        // `nan_value = -inf_value / inf_value`
        return Ok(Value::Float(-f64::INFINITY / f64::INFINITY));
    }
    if value.contains(':') {
        let mut total = 0.0_f64;
        let mut base = 1.0_f64;
        for part in value.split(':').rev() {
            total += parse_float(part)? * base;
            base *= 60.0;
        }
        return Ok(Value::Float(sign * total));
    }
    Ok(Value::Float(sign * parse_float(value)?))
}

fn group_number<T: std::str::FromStr>(
    captures: &regex::Captures<'_>,
    name: &str,
) -> Result<Option<T>, Unsupported> {
    match captures.name(name) {
        Some(found) if !found.as_str().is_empty() => {
            found.as_str().parse().map(Some).map_err(|_| Unsupported)
        }
        _ => Ok(None),
    }
}

/// `SafeConstructor.construct_yaml_timestamp`; range checks happen in Python.
fn construct_timestamp(raw: &str) -> Result<Value, Unsupported> {
    let captures = TIMESTAMP_PARTS.captures(raw).ok_or(Unsupported)?;
    let year = group_number(&captures, "year")?.ok_or(Unsupported)?;
    let month = group_number(&captures, "month")?.ok_or(Unsupported)?;
    let day = group_number(&captures, "day")?.ok_or(Unsupported)?;
    let Some(hour) = group_number(&captures, "hour")? else {
        return Ok(Value::Date { year, month, day });
    };
    let minute = group_number(&captures, "minute")?.ok_or(Unsupported)?;
    let second = group_number(&captures, "second")?.ok_or(Unsupported)?;
    let microsecond = match captures.name("fraction").map(|found| found.as_str()) {
        Some(fraction) if !fraction.is_empty() => {
            let mut padded: String = fraction.chars().take(6).collect();
            while padded.len() < 6 {
                padded.push('0');
            }
            padded.parse().map_err(|_| Unsupported)?
        }
        _ => 0,
    };
    let tz = if let Some(sign) = captures.name("tz_sign") {
        let hours: i32 = group_number(&captures, "tz_hour")?.ok_or(Unsupported)?;
        let minutes: i32 = group_number(&captures, "tz_minute")?.unwrap_or(0);
        let total = hours * 60 + minutes;
        TimeZone::OffsetMinutes(if sign.as_str() == "-" { -total } else { total })
    } else if captures.name("tz").is_some() {
        TimeZone::Utc
    } else {
        TimeZone::Naive
    };
    Ok(Value::DateTime {
        year,
        month,
        day,
        hour,
        minute,
        second,
        microsecond,
        tz,
    })
}

/// Construct a scalar and return it with its resolved tag (for duplicate-key identity).
fn construct_scalar(
    raw: String,
    style: TScalarStyle,
) -> Result<(Value, &'static str), Unsupported> {
    if style != TScalarStyle::Plain {
        return Ok((Value::Str(raw), "str"));
    }
    let tag = resolve_plain(&raw)?;
    let value = match tag {
        "null" => Value::Null,
        "bool" => Value::Bool(matches!(raw.to_lowercase().as_str(), "yes" | "true" | "on")),
        "int" => construct_int(&raw)?,
        "float" => construct_float(&raw)?,
        "timestamp" => construct_timestamp(&raw)?,
        _ => Value::Str(raw),
    };
    Ok((value, tag))
}

/// PyYAML starts an implicit document at the first token, so a stream whose
/// first token is a `...` document end marker is an error there.
fn starts_with_document_end(text: &str) -> bool {
    text.lines()
        .map(|line| line.trim_start_matches([' ', '\r']))
        .find(|line| !line.is_empty() && !line.starts_with('#'))
        .is_some_and(|line| {
            line.strip_prefix("...")
                .is_some_and(|rest| rest.is_empty() || rest.starts_with([' ', '\r']))
        })
}

/// Characters PyYAML's `Reader` rejects or whose YAML 1.1 handling differs from
/// yaml-rust2 (NEL, LS, PS and BOM line/stream handling, tabs, bare CR), and
/// directives. Such documents always use PyYAML.
fn needs_pyyaml(text: &str) -> bool {
    let mut previous = '\n';
    let mut chars = text.chars().peekable();
    while let Some(c) = chars.next() {
        let printable = matches!(c,
            '\n' | '\x20'..='\x7E' | '\u{A0}'..='\u{D7FF}' | '\u{E000}'..='\u{FFFD}' | '\u{10000}'..='\u{10FFFF}');
        let lone_cr = c == '\r' && chars.peek() != Some(&'\n');
        if (!printable && c != '\r')
            || lone_cr
            || matches!(c, '\u{2028}' | '\u{2029}' | '\u{FEFF}')
            || (c == '%' && previous == '\n')
        {
            return true;
        }
        if c != '\r' {
            previous = c;
        }
    }
    false
}

/// A scalar key's duplicate-check identity: PyYAML compares (resolved tag, text).
type KeyIdentity = Option<(&'static str, String)>;

enum Frame {
    Seq {
        items: Vec<Value>,
        anchor: usize,
        flow: bool,
    },
    Map {
        entries: Vec<(Value, Value)>,
        key: Option<Value>,
        seen: HashSet<(&'static str, String)>,
        anchor: usize,
        flow: bool,
    },
}

impl Frame {
    fn is_flow(&self) -> bool {
        match self {
            Frame::Seq { flow, .. } | Frame::Map { flow, .. } => *flow,
        }
    }
}

/// The deepest nesting composed natively; deeper documents use PyYAML, which
/// owns its recursion-limit behaviour.
const MAX_DEPTH: usize = 256;

/// Characters PyYAML accepts directly after an anchor or alias name.
fn ends_pyyaml_anchor(next: Option<&char>) -> bool {
    next.is_none_or(|c| " \t\r\n?:,]}%@`".contains(*c))
}

/// Anchor token marks by yaml-rust2 anchor id (`id - 1`), or `Unsupported`
/// when a name is redefined or would not scan as a PyYAML anchor or alias.
fn scan_anchors(text: &str, chars: &[char]) -> Result<Vec<Marker>, Unsupported> {
    if !text.contains('&') {
        return Ok(Vec::new());
    }
    let mut scanner = Scanner::new(text.chars());
    let mut names = HashSet::new();
    let mut marks = Vec::new();
    for Token(mark, token) in scanner.by_ref() {
        let (name, is_anchor) = match token {
            TokenType::Anchor(name) => (name, true),
            TokenType::Alias(name) => (name, false),
            _ => continue,
        };
        let valid = !name.is_empty()
            && name
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_'))
            && ends_pyyaml_anchor(chars.get(mark.index() + 1 + name.len()));
        if !valid {
            return Err(Unsupported);
        }
        if is_anchor {
            // PyYAML's composer rejects a redefined anchor; yaml-rust2 rebinds it.
            if !names.insert(name) {
                return Err(Unsupported);
            }
            marks.push(mark);
        }
    }
    if scanner.get_error().is_some() {
        return Err(Unsupported);
    }
    Ok(marks)
}

struct Composer {
    chars: Vec<char>,
    stack: Vec<Frame>,
    root: Option<Value>,
    locations: Option<Vec<(usize, usize)>>,
    /// A root item block mapping whose location is its first key's position.
    pending_mapping_location: bool,
    /// `&` marks by anchor id - 1; PyYAML starts an anchored node there.
    anchor_marks: Vec<Marker>,
    /// Key identities of completed anchored nodes by anchor id.
    completed: HashMap<usize, KeyIdentity>,
}

impl Composer {
    /// Attach a completed node to its parent, rejecting duplicate scalar keys.
    fn attach(&mut self, value: Value, identity: KeyIdentity) -> Result<(), Unsupported> {
        match self.stack.last_mut() {
            None => {
                if self.root.is_some() {
                    return Err(Unsupported);
                }
                self.root = Some(value);
            }
            Some(Frame::Seq { items, .. }) => items.push(value),
            Some(Frame::Map {
                entries, key, seen, ..
            }) => match key.take() {
                None => {
                    if identity.is_some_and(|identity| !seen.insert(identity)) {
                        return Err(Unsupported);
                    }
                    *key = Some(value);
                }
                Some(previous_key) => entries.push((previous_key, value)),
            },
        }
        Ok(())
    }

    /// Wrap a completed anchored node so Python shares one object per anchor.
    fn complete(
        &mut self,
        value: Value,
        anchor: usize,
        identity: KeyIdentity,
    ) -> Result<(), Unsupported> {
        if anchor == 0 {
            return self.attach(value, identity);
        }
        self.completed.insert(anchor, identity.clone());
        self.attach(
            Value::Anchored {
                id: anchor,
                value: Box::new(value),
            },
            identity,
        )
    }

    fn anchor_mark(&self, anchor: usize) -> Result<Marker, Unsupported> {
        self.anchor_marks
            .get(anchor.wrapping_sub(1))
            .copied()
            .ok_or(Unsupported)
    }

    fn is_flow_collection(&self, mark: Marker) -> bool {
        matches!(self.chars.get(mark.index()), Some('[' | '{'))
    }

    fn in_flow_context(&self) -> bool {
        self.stack.last().is_some_and(Frame::is_flow)
    }

    fn is_root_item(&self) -> bool {
        self.stack.len() == 1 && matches!(self.stack.first(), Some(Frame::Seq { .. }))
    }

    /// PyYAML starts a block mapping at its first key, yaml-rust2 at the first
    /// `:`. Use the key's mark when it is a simple implicit key, which follows
    /// only indentation and `-` entry indicators on its line.
    fn resolve_pending_location(&mut self, event: &Event, mark: Marker) -> Result<(), Unsupported> {
        if !self.pending_mapping_location {
            return Ok(());
        }
        self.pending_mapping_location = false;
        let Event::Scalar(raw, style, 0, None) = event else {
            return Err(Unsupported);
        };
        let empty_key = raw.is_empty() && *style == TScalarStyle::Plain;
        // An implicit first key directly follows the `-` item indicator; an
        // explicit `?` key (or a comment) in between keeps PyYAML positions.
        let previous = self.chars[..mark.index()]
            .iter()
            .rev()
            .find(|c| !matches!(c, ' ' | '\n' | '\r'));
        if empty_key || previous != Some(&'-') {
            return Err(Unsupported);
        }
        self.push_location(mark);
        Ok(())
    }

    fn push_location(&mut self, mark: Marker) {
        if let Some(locations) = self.locations.as_mut() {
            // yaml-rust2 lines are 1-based and columns 0-based character offsets.
            locations.push((mark.line(), mark.col() + 1));
        }
    }

    /// Record a root sequence item's start: its anchor when it has one.
    fn record_location(&mut self, mark: Marker, anchor: usize) -> Result<(), Unsupported> {
        if self.is_root_item() {
            let start = if anchor == 0 {
                mark
            } else {
                self.anchor_mark(anchor)?
            };
            self.push_location(start);
        }
        Ok(())
    }

    fn open(&mut self, frame: Frame, mark: Marker) -> Result<(), Unsupported> {
        if self.stack.len() >= MAX_DEPTH {
            return Err(Unsupported);
        }
        let (is_map, anchor) = match &frame {
            Frame::Seq { anchor, .. } => (false, *anchor),
            Frame::Map { anchor, .. } => (true, *anchor),
        };
        let block_mapping = is_map && !frame.is_flow();
        if block_mapping && anchor == 0 && self.is_root_item() {
            self.pending_mapping_location = true;
        } else {
            self.record_location(mark, anchor)?;
        }
        if self.stack.is_empty() && !is_map {
            self.locations = Some(Vec::new());
        }
        self.stack.push(frame);
        Ok(())
    }
}

/// Compose and construct a single YAML document like `SafeLoader.get_single_node`
/// followed by duplicate-key rejection and `construct_document`.
pub fn parse(text: &str) -> Result<Document, Unsupported> {
    if needs_pyyaml(text) || starts_with_document_end(text) {
        return Err(Unsupported);
    }
    let chars: Vec<char> = text.chars().collect();
    let anchor_marks = scan_anchors(text, &chars)?;
    let mut parser = Parser::new_from_str(text);
    let mut composer = Composer {
        chars,
        stack: Vec::new(),
        root: None,
        locations: None,
        pending_mapping_location: false,
        anchor_marks,
        completed: HashMap::new(),
    };
    let mut documents = 0;
    loop {
        let (event, mark) = parser.next_token().map_err(|_| Unsupported)?;
        composer.resolve_pending_location(&event, mark)?;
        match event {
            Event::StreamStart | Event::Nothing | Event::DocumentEnd => {}
            Event::StreamEnd => break,
            Event::DocumentStart => {
                documents += 1;
                if documents > 1 {
                    // get_single_node rejects multi-document streams.
                    return Err(Unsupported);
                }
            }
            // Explicit tags keep PyYAML semantics.
            Event::Scalar(_, _, _, Some(_))
            | Event::SequenceStart(_, Some(_))
            | Event::MappingStart(_, Some(_)) => return Err(Unsupported),
            Event::Alias(id) => {
                // Unknown, or still open (a recursive structure): use PyYAML.
                let identity = composer.completed.get(&id).cloned().ok_or(Unsupported)?;
                composer.record_location(mark, id)?;
                composer.attach(Value::Alias(id), identity)?;
            }
            Event::Scalar(raw, style, anchor, None) => {
                // Block scalars and empty plain items have different start marks.
                let located_elsewhere =
                    matches!(style, TScalarStyle::Literal | TScalarStyle::Folded)
                        || (style == TScalarStyle::Plain && raw.is_empty());
                if (located_elsewhere && anchor == 0 && composer.is_root_item())
                    || (style == TScalarStyle::Plain
                        && composer.in_flow_context()
                        && raw.contains('?'))
                {
                    // yaml-rust2 starts block scalars at their content, PyYAML
                    // at the indicator; YAML 1.1 ends flow plain scalars at `?`.
                    return Err(Unsupported);
                }
                composer.record_location(mark, anchor)?;
                let identity_text = raw.clone();
                let (value, tag) = construct_scalar(raw, style)?;
                composer.complete(value, anchor, Some((tag, identity_text)))?;
            }
            Event::SequenceStart(anchor, None) => composer.open(
                Frame::Seq {
                    items: Vec::new(),
                    anchor,
                    flow: composer.is_flow_collection(mark),
                },
                mark,
            )?,
            Event::MappingStart(anchor, None) => composer.open(
                Frame::Map {
                    entries: Vec::new(),
                    key: None,
                    seen: HashSet::new(),
                    anchor,
                    flow: composer.is_flow_collection(mark),
                },
                mark,
            )?,
            Event::SequenceEnd | Event::MappingEnd => {
                let (value, anchor) = match composer.stack.pop() {
                    Some(Frame::Seq { items, anchor, .. }) => (Value::Seq(items), anchor),
                    Some(Frame::Map {
                        entries,
                        key: None,
                        anchor,
                        ..
                    }) => (Value::Map(entries), anchor),
                    _ => return Err(Unsupported),
                };
                composer.complete(value, anchor, None)?;
            }
        }
    }
    if !composer.stack.is_empty() {
        return Err(Unsupported);
    }
    let locations = match composer.root {
        Some(Value::Seq(_)) => composer.locations,
        _ => None,
    };
    Ok(Document {
        root: composer.root,
        locations,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn root(text: &str) -> Value {
        parse(text).unwrap().root.unwrap()
    }

    #[test]
    fn shares_anchored_nodes_and_locates_them_at_the_anchor() {
        let document = parse("- a: 1\n-   &x\n  b: 2\n- *x\n- {k: &y v, *y : w}\n").unwrap();
        assert_eq!(
            document.locations,
            Some(vec![(1, 3), (2, 5), (2, 5), (5, 3)])
        );
        let Some(Value::Seq(items)) = document.root else {
            panic!()
        };
        assert!(matches!(items[1], Value::Anchored { id: 1, .. }));
        assert_eq!(items[2], Value::Alias(1));
        assert_eq!(parse("- {k: &y v, *y : w, v: z}\n"), Err(Unsupported));
    }

    #[test]
    fn resolves_yaml_11_scalars() {
        assert_eq!(root("yes"), Value::Bool(true));
        assert_eq!(root("Off"), Value::Bool(false));
        assert_eq!(root("~"), Value::Null);
        assert_eq!(root("0o17"), Value::Str("0o17".into()));
        assert_eq!(root("017"), Value::Int(15));
        assert_eq!(root("-0x_1F"), Value::Int(-31));
        assert_eq!(root("1:30"), Value::Int(90));
        assert_eq!(root("1e3"), Value::Str("1e3".into()));
        assert_eq!(root("1.5e+3"), Value::Float(1500.0));
        assert_eq!(root("'1'"), Value::Str("1".into()));
        assert_eq!(
            root("2024-02-03"),
            Value::Date {
                year: 2024,
                month: 2,
                day: 3
            }
        );
    }

    #[test]
    fn reports_item_locations_and_rejects_duplicates() {
        let document = parse("- model: a\n  x: 1\n-   model: b\n").unwrap();
        assert_eq!(document.locations, Some(vec![(1, 3), (3, 5)]));
        assert_eq!(parse("- a: 1\n  a: 2\n"), Err(Unsupported));
        assert_eq!(parse("- &x a\n- &x b\n"), Err(Unsupported));
        assert_eq!(parse("- &x [*x]\n"), Err(Unsupported));
        assert_eq!(parse("- &x.y a\n"), Err(Unsupported));
        assert_eq!(parse("- [http://x?q=1]\n"), Err(Unsupported));
        assert_eq!(parse("# c\n...\n"), Err(Unsupported));
        assert_eq!(parse("- |\n  text\n"), Err(Unsupported));
        assert!(parse("- k: |\n    text\n").is_ok());
        assert!(parse("- http://x?q=1\n").is_ok());
        assert_eq!(parse("- a\n-\n"), Err(Unsupported));
        assert_eq!(parse("- ? k\n  : v\n"), Err(Unsupported));
        assert_eq!(parse("-\n  # c\n  k: v\n"), Err(Unsupported));
        assert_eq!(parse("-\n  k: v\n").unwrap().locations, Some(vec![(2, 3)]));
        assert_eq!(parse("a\n---\nb\n"), Err(Unsupported));
        assert_eq!(
            parse("").unwrap(),
            Document {
                root: None,
                locations: None
            }
        );
    }
}
