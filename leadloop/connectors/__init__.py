"""Connectors that import the output of another tool as leadloop leads."""

from .openleads import (
    OPENLEADS_COLUMNS,
    OpenleadsImportResult,
    describe_openleads_row,
    import_openleads,
    map_openleads_row,
    read_openleads_csv,
    read_openleads_text,
)

__all__ = [
    "OPENLEADS_COLUMNS",
    "OpenleadsImportResult",
    "describe_openleads_row",
    "import_openleads",
    "map_openleads_row",
    "read_openleads_csv",
    "read_openleads_text",
]
