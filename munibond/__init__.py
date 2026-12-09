"""Muni Bond Tool - extract price and trade-volume predictors from municipal
bond official statements, score them, and predict price and trading volume."""

__version__ = "0.1.0"

from .framework import load_framework
from .models import AnalysisResult
from .pipeline import AnalysisOptions, analyze_document, analyze_pdf

__all__ = [
    "__version__",
    "AnalysisOptions",
    "AnalysisResult",
    "analyze_pdf",
    "analyze_document",
    "load_framework",
]
