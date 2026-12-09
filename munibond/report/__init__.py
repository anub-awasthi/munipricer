"""Output formats for an analysis result."""

from .console import render_console
from .csvout import write_csvs
from .html import render_html
from .markdown import render_markdown

__all__ = ["render_console", "render_markdown", "render_html", "write_csvs"]
