# -*- coding: utf-8 -*-
"""Schemas and Data Models for Chemical Invariant Guards.

Defines severity classifications, invariant issue representations,
and structured validation reports for chemical invariants.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List


class InvariantSeverity(str, Enum):
    """Severity classification for chemical invariant violations."""

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


@dataclass
class InvariantIssue:
    """Detailed record of a single chemical invariant violation or anomaly."""

    code: str
    severity: InvariantSeverity
    message: str
    atom_indices: List[int] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ValidationReport:
    """Aggregated validation report holding overall status and specific invariant issues."""

    is_valid: bool
    issues: List[InvariantIssue] = field(default_factory=list)
    summary: str = ""

    def has_errors(self) -> bool:
        """Check whether the report contains any ERROR severity issues."""
        return any(issue.severity == InvariantSeverity.ERROR for issue in self.issues)

    def has_warnings(self) -> bool:
        """Check whether the report contains any WARNING severity issues."""
        return any(issue.severity == InvariantSeverity.WARNING for issue in self.issues)

    def to_dict(self) -> Dict[str, Any]:
        """Convert report to serializable dictionary representation."""
        return {
            "is_valid": self.is_valid,
            "has_errors": self.has_errors(),
            "has_warnings": self.has_warnings(),
            "issue_count": len(self.issues),
            "issues": [
                {
                    "code": it.code,
                    "severity": it.severity.value if hasattr(it.severity, "value") else str(it.severity),
                    "message": it.message,
                    "atom_indices": it.atom_indices,
                    "details": it.details,
                }
                for it in self.issues
            ],
            "summary": self.summary,
        }


__all__ = [
    "InvariantSeverity",
    "InvariantIssue",
    "ValidationReport",
]
