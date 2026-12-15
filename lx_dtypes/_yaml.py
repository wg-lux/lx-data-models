"""Legacy import path for the standalone Rust YAML composer."""

from ._rust_core import yaml_parse_document as _parse_document

__all__ = ["parse_document"]


def parse_document(
    raw_text: str,
) -> tuple[object, tuple[tuple[int, int], ...] | None] | None:
    """Parse a SafeLoader-compatible document or return None for PyYAML."""
    return _parse_document(raw_text)
