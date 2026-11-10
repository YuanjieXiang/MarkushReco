"""Explicit selection of the Stage-3 (document) pipeline.

Historically the document stage chose between two different implementations by
inspecting ``oxr_model.is_ready`` at runtime.  Because that flag is rewritten by
the VRAM watchdog (``smart_clean_gpu_memory`` evicts ``DOC_PARSING``/``TEXT_DET``
and may unload everything), the same page produced different regions depending
on GPU memory pressure instead of on configuration.

The pipeline is now resolved once from configuration and never switches behind
the caller's back:

* ``pipeline.doc_pipeline`` in ``configs/pipeline.yaml``, or
* ``MARKUSHRECO_DOC_PIPELINE`` (``tri`` / ``legacy``) as an override.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

DOC_PIPELINE_TRI = "tri"
DOC_PIPELINE_LEGACY = "legacy"
DOC_PIPELINE_SUPPORTED = (DOC_PIPELINE_TRI, DOC_PIPELINE_LEGACY)
DOC_PIPELINE_ENV = "MARKUSHRECO_DOC_PIPELINE"
DEFAULT_DOC_PIPELINE = DOC_PIPELINE_TRI

_CONFIG_SOURCE = "configs/pipeline.yaml (pipeline.doc_pipeline)"
_ENV_SOURCE = f"environment variable {DOC_PIPELINE_ENV}"
_DEFAULT_SOURCE = "built-in default"


class DocPipelineUnavailable(RuntimeError):
    """The explicitly selected document pipeline cannot run in this process.

    Raised instead of silently degrading to the other pipeline, so that a
    missing/dead model surfaces as a visible stage failure.
    """


class DocStageError(RuntimeError):
    """The document stage failed and must not be reported as an empty page.

    Returning ``regions: []`` for a failed page made every failure look like a
    legitimately empty page in the review UI (stage awaited review with zero
    regions), which is why the breakage was invisible for 400+ pages. Stage
    failures raise instead, so the engine marks the stage ``FAILED`` and the
    error text reaches the client.
    """


def _normalize(value: object, source: str) -> str:
    text = str(value or "").strip().lower()
    if text in DOC_PIPELINE_SUPPORTED:
        return text
    raise ValueError(
        f"Invalid document pipeline {value!r} from {source}; expected one of {DOC_PIPELINE_SUPPORTED}."
    )


def resolve_doc_pipeline() -> str:
    """Return the configured document pipeline name (``tri`` or ``legacy``)."""
    env_value = os.environ.get(DOC_PIPELINE_ENV)
    if env_value is not None and str(env_value).strip():
        return _normalize(env_value, _ENV_SOURCE)
    try:
        from markushreco.core.config import cfg

        configured = getattr(cfg.pipeline, "doc_pipeline", None)
    except Exception as exc:  # pragma: no cover - config must be importable
        log.warning("Document pipeline config unavailable (%s); using default %s.", exc, DEFAULT_DOC_PIPELINE)
        return DEFAULT_DOC_PIPELINE
    if configured is None or str(configured).strip() == "":
        return DEFAULT_DOC_PIPELINE
    return _normalize(configured, _CONFIG_SOURCE)


def describe_doc_pipeline() -> str:
    """Human readable ``<pipeline> (source: <origin>)`` used for startup logging."""
    env_value = os.environ.get(DOC_PIPELINE_ENV)
    if env_value is not None and str(env_value).strip():
        return f"{resolve_doc_pipeline()} (source: {_ENV_SOURCE})"
    try:
        from markushreco.core.config import cfg

        configured = getattr(cfg.pipeline, "doc_pipeline", None)
    except Exception as exc:  # pragma: no cover - config must be importable
        return f"{DEFAULT_DOC_PIPELINE} (source: {_DEFAULT_SOURCE}, config error: {exc})"
    if configured is None or str(configured).strip() == "":
        return f"{DEFAULT_DOC_PIPELINE} (source: {_DEFAULT_SOURCE})"
    return f"{resolve_doc_pipeline()} (source: {_CONFIG_SOURCE})"


def log_doc_pipeline_selection() -> str:
    """Log the effective document pipeline once at startup and return it."""
    selection = describe_doc_pipeline()
    log.info("[Stage3] document pipeline resolved to %s", selection)
    return selection


__all__ = [
    "DOC_PIPELINE_ENV",
    "DOC_PIPELINE_LEGACY",
    "DOC_PIPELINE_SUPPORTED",
    "DOC_PIPELINE_TRI",
    "DEFAULT_DOC_PIPELINE",
    "DocPipelineUnavailable",
    "DocStageError",
    "describe_doc_pipeline",
    "log_doc_pipeline_selection",
    "resolve_doc_pipeline",
]
