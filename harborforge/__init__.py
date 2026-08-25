"""harborforge — abstract toolkit for mapping benchmark datasets to Harbor task directories."""

from importlib.metadata import PackageNotFoundError, version

from .enrichment import TaskEnrichment
from .handlers.base import DatasetHandler
from .mapper import DataMapper

try:
    __version__ = version("harborforge")
except PackageNotFoundError:
    __version__ = "0.0.0"

__all__ = ["DataMapper", "DatasetHandler", "TaskEnrichment", "__version__"]
