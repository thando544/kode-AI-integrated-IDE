"""Shared data shapes for repository intelligence. All analysis stays read-only."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Verification = Literal['verified', 'inferred', 'unknown']
EvidenceScope = Literal[
    'production', 'test', 'fixture', 'documentation', 'tooling', 'generated', 'unknown',
]
FileKind = Literal[
    'source', 'test', 'config', 'manifest', 'documentation', 'migration',
    'build', 'deployment', 'asset', 'generated', 'secret', 'binary', 'other',
]


@dataclass(frozen=True)
class Evidence:
    path: str
    start_line: int | None = None
    end_line: int | None = None
    excerpt: str = ''
    status: Verification = 'verified'
    scope: EvidenceScope = 'unknown'
    method: str = ''
    note: str = ''

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v not in (None, '')}


@dataclass
class Finding:
    title: str
    detail: str
    status: Verification
    evidence: list[Evidence] = field(default_factory=list)
    category: str = ''
    finding_type: str = ''
    evidence_scope: EvidenceScope = 'unknown'
    detection_method: str = ''

    def to_dict(self) -> dict[str, Any]:
        return {
            'title': self.title,
            'detail': self.detail,
            'status': self.status,
            'category': self.category,
            'finding_type': self.finding_type or self.category or 'finding',
            'evidence_scope': self.evidence_scope,
            'detection_method': self.detection_method,
            'evidence': [item.to_dict() for item in self.evidence],
        }


@dataclass
class FileRecord:
    path: str
    kind: FileKind
    language: str | None
    bytes: int
    mtime_ns: int
    fingerprint: str
    scope: EvidenceScope = 'unknown'
    lines: int | None = None
    skipped_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        return {k: v for k, v in data.items() if v is not None}


@dataclass
class Relationship:
    source: str
    target: str
    kind: str
    status: Verification
    evidence: list[Evidence] = field(default_factory=list)
    evidence_scope: EvidenceScope = 'unknown'

    def to_dict(self) -> dict[str, Any]:
        return {
            'source': self.source,
            'target': self.target,
            'kind': self.kind,
            'status': self.status,
            'evidence_scope': self.evidence_scope,
            'evidence': [item.to_dict() for item in self.evidence],
        }
