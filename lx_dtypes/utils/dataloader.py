from pathlib import Path
from typing import TYPE_CHECKING

from lx_dtypes import _rust_core
from lx_dtypes.models.interface.data_roots import default_data_roots

if TYPE_CHECKING:
    from lx_dtypes.models.interface.KnowledgeBaseConfig import (
        KnowledgeBaseConfig,
    )


def _default_dataloader_dirs_factory() -> list[Path]:
    return list(default_data_roots())


def resolve_kb_module_load_order(
    modules: dict[str, "KnowledgeBaseConfig"],
    preferred_order: list[str],
) -> list[str]:
    """Topologically sort modules while respecting preferred ordering when possible."""

    return _rust_core.resolve_kb_module_load_order(
        [(name, list(config.depends_on)) for name, config in modules.items()],
        list(preferred_order),
    )
