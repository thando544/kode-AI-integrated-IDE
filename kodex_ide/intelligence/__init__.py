"""Repository Intelligence Engine — read-only structured understanding of a workspace."""
from __future__ import annotations

from .engine import RepositoryIntelligence, analyze_project, invalidate_index
from .report import render_text_report

__all__ = [
    'RepositoryIntelligence',
    'analyze_project',
    'invalidate_index',
    'render_text_report',
]
