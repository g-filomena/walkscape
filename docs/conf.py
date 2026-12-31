"""Sphinx configuration for the walkscape documentation."""

from __future__ import annotations

import sys
from pathlib import Path

# -- Path setup --------------------------------------------------------------

DOCS_DIR = Path(__file__).resolve().parent
REPO_ROOT = DOCS_DIR.parent
sys.path.insert(0, str(REPO_ROOT))

import walkscape  # noqa: E402

# -- Project information -----------------------------------------------------

project = "walkscape"
copyright = "2026, Gabriele Filomena"
author = "Gabriele Filomena"
release = walkscape.__version__
version = release
html_title = "walkscape"

# -- General configuration ---------------------------------------------------

extensions = [
    "sphinx.ext.mathjax",
    "sphinx.ext.viewcode",
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx_autodoc_typehints",
    "sphinx.ext.autosummary",
    "sphinx.ext.intersphinx",
    "sphinxcontrib.mermaid",
]

# GitHub-style anchors for Markdown headings, so in-page links such as
# ``[Principles](#1-principles)`` resolve both on GitHub and in Sphinx.
myst_heading_anchors = 3
# The diagram of the manual: GitHub draws a ``mermaid`` block by itself, Sphinx with this.
myst_fence_as_directive = {"mermaid"}

# -- Intersphinx -------------------------------------------------------------
intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "numpy": ("https://numpy.org/doc/stable", None),
    "pandas": ("https://pandas.pydata.org/docs", None),
    "geopandas": ("https://geopandas.org/en/stable", None),
    "shapely": ("https://shapely.readthedocs.io/en/stable", None),
    "networkx": ("https://networkx.org/documentation/stable", None),
    "osmnx": ("https://osmnx.readthedocs.io/en/stable", None),
    "cityImage": ("https://cityimage.readthedocs.io/en/latest", None),
}
# Do not fail the build if an inventory cannot be fetched (e.g. offline builds).
intersphinx_timeout = 10
intersphinx_disabled_reftypes = ["*"]

exclude_patterns = [
    "_build",
    "Thumbs.db",
    ".DS_Store",
]

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

# -- Options for HTML output -------------------------------------------------

html_theme = "pydata_sphinx_theme"

html_theme_options = {
    "github_url": "https://github.com/g-filomena/walkscape",
    "navigation_depth": 4,
    "show_prev_next": True,
    "show_toc_level": 2,
}

# -- Extension configuration -------------------------------------------------

autosummary_generate = True
autosummary_imported_members = False

autodoc_typehints = "none"
autodoc_member_order = "bysource"
napoleon_google_docstring = True
napoleon_numpy_docstring = True


def _skip_type_docstrings(app, what, name, obj, options, lines):
    """A constant (a dict, a tuple) has no docstring of its own: autodoc would show its type's
    (``dict.__doc__``), which is not about the constant and is not valid reStructuredText."""
    if what in ("data", "attribute") and obj.__doc__ == type(obj).__doc__:
        lines.clear()


def setup(app):
    app.connect("autodoc-process-docstring", _skip_type_docstrings)
