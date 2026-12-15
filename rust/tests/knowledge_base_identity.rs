use lx_dtypes_core::models::contracts::knowledge_base::{IdentityError, KnowledgeBaseIdentity};
use serde_json::json;

#[test]
fn identity_normalizes_whitespace_and_preserves_wire_fields() {
    let identity =
        KnowledgeBaseIdentity::new("\u{2003}report_template_examples ", " 0.1.0+local\t")
            .expect("complete identity");
    assert_eq!(identity.module_name(), "report_template_examples");
    assert_eq!(identity.version(), "0.1.0+local");
    assert_eq!(
        identity.canonical_name(),
        "report_template_examples@0.1.0+local"
    );
    assert_eq!(
        serde_json::to_value(&identity).unwrap(),
        json!({"knowledge_base_module": "report_template_examples", "knowledge_base_version": "0.1.0+local"})
    );
    assert_eq!(
        serde_json::from_value::<KnowledgeBaseIdentity>(json!({
            "knowledge_base_module": " report_template_examples ",
            "knowledge_base_version": " 0.1.0+local "
        }))
        .unwrap(),
        identity
    );
    let schema = serde_json::to_value(schemars::schema_for!(KnowledgeBaseIdentity)).unwrap();
    assert_eq!(schema["additionalProperties"], false);
    assert_eq!(
        schema["required"],
        json!(["knowledge_base_module", "knowledge_base_version"])
    );
    // Pydantic uses Unicode whitespace, which excludes the ASCII file separator.
    assert_eq!(
        KnowledgeBaseIdentity::new("\u{1c}a", "1")
            .unwrap()
            .module_name(),
        "\u{1c}a"
    );
}

#[test]
fn optional_identity_distinguishes_absent_and_incomplete_pairs() {
    assert_eq!(KnowledgeBaseIdentity::from_optional(None, None), Ok(None));
    for (module, version) in [(Some("reports"), None), (None, Some("1.0"))] {
        assert_eq!(
            KnowledgeBaseIdentity::from_optional(module, version),
            Err(IdentityError::Incomplete)
        );
    }
    assert_eq!(
        KnowledgeBaseIdentity::from_optional(Some(" "), Some("1.0")),
        Err(IdentityError::MissingModule)
    );
    assert_eq!(
        KnowledgeBaseIdentity::from_optional(Some("reports"), Some("\n")),
        Err(IdentityError::MissingVersion)
    );
}

#[test]
fn rejects_ambiguous_delimiters_before_constructing_identity() {
    assert_eq!(
        KnowledgeBaseIdentity::new("module@old", "v@new"),
        Err(IdentityError::AmbiguousModule)
    );
    assert_eq!(
        KnowledgeBaseIdentity::new("module", "v@new"),
        Err(IdentityError::AmbiguousVersion)
    );
    for fields in [
        json!({"knowledge_base_module": "module", "knowledge_base_version": "v@new"}),
        json!({"knowledge_base_module": "module", "knowledge_base_version": 1}),
        json!({"knowledge_base_module": "module", "knowledge_base_version": "v", "unexpected": true}),
        json!({"knowledge_base_module": "module"}),
    ] {
        assert!(serde_json::from_value::<KnowledgeBaseIdentity>(fields).is_err());
    }
}
