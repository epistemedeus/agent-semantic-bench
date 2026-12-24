"""OpenAPI 3.1 schema evolution and backwards-compatibility compiler."""

from .additional_props import check_strict_schemas
from .diff_engine import compare_specs
from .loader import InvalidSpecError, SchemaEvolutionError, load_spec
from .migrator import plan_migration
from .pointer import UnresolvableRefError
from .report import ChangeItem, EvolutionReport, MigrationStep, format_report_json

__all__ = [
    "ChangeItem",
    "EvolutionReport",
    "InvalidSpecError",
    "MigrationStep",
    "SchemaEvolutionError",
    "UnresolvableRefError",
    "check_strict_schemas",
    "compare_specs",
    "format_report_json",
    "load_spec",
    "plan_migration",
]
