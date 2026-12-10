"""Bayes file generator package."""

from importlib.metadata import PackageNotFoundError, version

from .cli import run_generation
from .lhs import DesignError, extend_lhs, generate_nested_lhs, validate_lhs, validate_nested_lhs

try:
    __version__ = version("bayes-file-generator")
except PackageNotFoundError:  # pragma: no cover
    __version__ = "unknown"

__all__ = [
    "run_generation", "__version__", "DesignError", "generate_nested_lhs", "extend_lhs",
    "validate_lhs", "validate_nested_lhs",
]
