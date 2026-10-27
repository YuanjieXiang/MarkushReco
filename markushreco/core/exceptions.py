# -*- coding: utf-8 -*-
"""Domain-specific exceptions and error structures for MarkushReco.

Defines a unified, strongly-typed domain exception hierarchy along with
standard result wrapping structures for robust error observability.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Generic, Optional, TypeVar

T = TypeVar("T")


class MarkushRecoError(Exception):
    """Base root exception for all MarkushReco errors."""

    def __init__(
        self,
        message: str,
        code: str = "INTERNAL_ERROR",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r}, details={self.details!r})"

    def __str__(self) -> str:
        if self.code and self.code != "INTERNAL_ERROR":
            return f"[{self.code}] {self.message}"
        return self.message

    def to_dict(self) -> Dict[str, Any]:
        """Convert exception details to serializable dictionary."""
        return {
            "error_type": self.__class__.__name__,
            "code": self.code,
            "message": self.message,
            "details": self.details,
        }


# ==============================================================================
# Chemistry Domain Exceptions
# ==============================================================================

class ChemistryError(MarkushRecoError):
    """Base exception for chemistry domain operations."""

    def __init__(self, message: str, code: str = "CHEMISTRY_ERROR", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


class SmilesParseError(ChemistryError):
    """Raised when SMILES/CXSMILES parsing or syntax validation fails."""

    def __init__(self, message: str, code: str = "SMILES_PARSE_ERROR", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


class SanitizationError(ChemistryError):
    """Raised when RDKit molecular sanitization, valency, or aromaticity fails."""

    def __init__(self, message: str, code: str = "SANITIZATION_ERROR", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


class SubstituentResolutionError(ChemistryError):
    """Raised when substituent abbreviation expansion or OPSIN name resolution fails."""

    def __init__(self, message: str, code: str = "SUBSTITUENT_RESOLUTION_ERROR", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


# ==============================================================================
# Topology & Graph Domain Exceptions
# ==============================================================================

class TopologyError(MarkushRecoError):
    """Base exception for Markush topology inference and graph computation."""

    def __init__(self, message: str, code: str = "TOPOLOGY_ERROR", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


class PositionVariationError(TopologyError):
    """Raised when position variation group extraction, geometric matching, or validation fails."""

    def __init__(self, message: str, code: str = "POSITION_VARIATION_ERROR", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


class RepeatUnitError(TopologyError):
    """Raised when polymer/repeat unit extraction or bracket pairing fails."""

    def __init__(self, message: str, code: str = "REPEAT_UNIT_ERROR", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


class IsomorphismTimeoutError(TopologyError):
    """Raised when graph isomorphism search exceeds step or time budget."""

    def __init__(self, message: str, code: str = "ISOMORPHISM_TIMEOUT_ERROR", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


# ==============================================================================
# Pipeline & Model Exceptions
# ==============================================================================

class PipelineExecutionError(MarkushRecoError):
    """Base exception for pipeline execution stages."""

    def __init__(self, message: str, code: str = "PIPELINE_EXECUTION_ERROR", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


class ModelInferenceError(PipelineExecutionError):
    """Raised when deep learning model inference or GPU memory allocation fails."""

    def __init__(self, message: str, code: str = "MODEL_INFERENCE_ERROR", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code=code, details=details)


# ==============================================================================
# Observability & Result Wrapping Pattern
# ==============================================================================

@dataclass
class Result(Generic[T]):
    """Standard monadic result wrapper for explicit error handling."""

    value: Optional[T] = None
    error: Optional[MarkushRecoError] = None
    success: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def ok(cls, value: T, metadata: Optional[Dict[str, Any]] = None) -> Result[T]:
        """Create a successful result."""
        return cls(value=value, error=None, success=True, metadata=metadata or {})

    @classmethod
    def fail(cls, error: MarkushRecoError, metadata: Optional[Dict[str, Any]] = None) -> Result[T]:
        """Create a failed result."""
        return cls(value=None, error=error, success=False, metadata=metadata or {})

    def unwrap(self) -> T:
        """Unwrap value or raise encapsulated exception."""
        if not self.success or self.error is not None:
            raise self.error or MarkushRecoError("Unwrap called on failed result without explicit error.")
        return self.value  # type: ignore[return-value]
