#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CXSMILES, S-Table, and Markush text parser definitions."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import Any, Literal

from markushreco.eval.metrics_core.cx_utils import (
    _RE_CXSMI,
    _RE_M_SECTION,
    _RE_R_TAG,
    _RE_STABLE,
    _extract_cxsmiles_and_stable,
    _parse_m_sections,
    _parse_stable,
    _rdkit_parseable_cxsmiles,
    _sgroup_signature,
    _split_cxsmiles,
    strip_r_tags,
)

EvalProtocol = Literal["ours", "mg2"]

_PROTOCOL_ALIASES: dict[str, EvalProtocol] = {
    "strict": "ours",  # accepted alias; callers may pass either name
}

_VALID_PROTOCOLS: tuple[EvalProtocol, ...] = ("ours", "mg2")


def _normalize_protocol(protocol: str) -> EvalProtocol:
    """Canonicalize a protocol name, accepting known aliases."""
    canon = _PROTOCOL_ALIASES.get(protocol, protocol)
    if canon not in _VALID_PROTOCOLS:
        raise ValueError(f"Unknown protocol {protocol!r}; expected one of {_VALID_PROTOCOLS}")
    return canon  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Optional RDKit import.  Importing this module should still work on machines
# without RDKit; actually running MCS evaluation requires it.
# ---------------------------------------------------------------------------

_RDKIT_AVAILABLE = False
_RDKIT_IMPORT_ERROR: BaseException | None = None
rdMolDraw2D = None  # type: ignore[assignment]  # noqa: N816
try:  # pragma: no cover - exercised by CLI/environment checks
    from rdkit import Chem, DataStructs, RDLogger
    from rdkit.Chem import rdFMCS, rdmolfiles
    from rdkit.Chem.inchi import MolToInchi

    RDLogger.DisableLog("rdApp.*")  # ty: ignore[unresolved-attribute]
    _RDKIT_AVAILABLE = True

    # rdMolDraw2D needs X11 libs (libXrender) — optional on headless nodes.
    # Only used for PrepareMolForDrawing in MG2 protocol.
    with contextlib.suppress(ImportError):
        from rdkit.Chem.Draw import rdMolDraw2D
except Exception as exc:  # ImportError on normal missing installs; keep robust.
    Chem = None  # ty: ignore[invalid-assignment]
    DataStructs = None  # ty: ignore[invalid-assignment]
    rdFMCS = None  # ty: ignore[invalid-assignment]  # noqa: N816  (matches rdkit module name)
    rdmolfiles = None  # ty: ignore[invalid-assignment]
    MolToInchi = None  # ty: ignore[invalid-assignment]
    _RDKIT_IMPORT_ERROR = exc


@dataclass
class ParsedMarkush:
    """A parsed prediction or ground-truth Markush string."""

    raw: str
    cxsmiles: str = ""
    rdkit_cxsmiles: str = ""  # cxsmiles with <r>label</r> replaced by *
    stable_raw: str = ""
    stable: dict[str, list[str]] = field(default_factory=dict)
    atom_labels: dict[int, str] = field(default_factory=dict)  # RDKit atom idx -> R label
    valid: bool = False
    parse_error: str = ""


@dataclass
class SampleEvaluation:
    """Per-sample MCS evaluation result."""

    sample_id: str
    valid_pred: bool
    valid_gt: bool
    prediction_error: str = ""
    ground_truth_error: str = ""
    pred_cxsmiles: str = ""
    gt_cxsmiles: str = ""
    scores: dict[str, Any] = field(default_factory=dict)


def _require_rdkit() -> None:
    if not _RDKIT_AVAILABLE:
        extra = f" ({_RDKIT_IMPORT_ERROR})" if _RDKIT_IMPORT_ERROR else ""
        raise RuntimeError(
            "RDKit is required for MCS Markush evaluation but is not installed/importable"
            f"{extra}. Install it with `pip install rdkit` or `conda install -c conda-forge rdkit`."
        )


def _mol_from_cxsmiles(cxsmiles: str, *, sanitize: bool = True):
    """Parse a SMILES/CXSMILES string with RDKit's lenient CXSMILES settings."""
    _require_rdkit()
    if not cxsmiles:
        return None
    params = Chem.SmilesParserParams()
    params.strictCXSMILES = False
    params.sanitize = False
    params.removeHs = False
    try:
        mol = Chem.MolFromSmiles(_rdkit_parseable_cxsmiles(cxsmiles), params)
    except Exception:
        return None
    if mol is None:
        return None
    if sanitize:
        try:
            Chem.SanitizeMol(
                mol,
                sanitizeOps=Chem.SanitizeFlags.SANITIZE_ALL
                ^ Chem.SanitizeFlags.SANITIZE_KEKULIZE
                ^ Chem.SanitizeFlags.SANITIZE_FINDRADICALS,
            )
        except Exception:
            return None
    return mol


def _labels_for_inserted_wildcards(cxsmiles: str) -> dict[int, str]:
    """Map stripped-string wildcard ordinal (1-based) to the originating R label."""
    labels_by_ordinal: dict[int, str] = {}
    wildcard_count = 0
    pos = 0
    core = _split_cxsmiles(cxsmiles)[0]
    for match in _RE_R_TAG.finditer(core):
        segment = core[pos : match.start()]
        wildcard_count += segment.count("*")
        wildcard_count += 1
        labels_by_ordinal[wildcard_count] = match.group(1).strip()
        pos = match.end()
    return labels_by_ordinal


def _tag_labels_by_atom_index(
    rdkit_cxsmiles: str, labels_by_ordinal: dict[int, str]
) -> dict[int, str]:
    """Assign local ``<r>`` labels to inserted wildcard atom indices."""
    if not labels_by_ordinal or not _RDKIT_AVAILABLE:
        return {}
    mol = _mol_from_cxsmiles(rdkit_cxsmiles)
    if mol is None:
        return {}
    wildcard_indices = [atom.GetIdx() for atom in mol.GetAtoms() if atom.GetAtomicNum() == 0]
    labels: dict[int, str] = {}
    for ordinal, label in labels_by_ordinal.items():
        if 1 <= ordinal <= len(wildcard_indices):
            labels[wildcard_indices[ordinal - 1]] = label
    return labels


def _rdkit_atom_labels(mol: Any, explicit_labels: dict[int, str] | None = None) -> dict[int, str]:
    """Collect R-group labels from explicit tag maps and RDKit atom properties."""
    labels: dict[int, str] = dict(explicit_labels or {})
    if mol is None:
        return labels
    for atom in mol.GetAtoms():
        idx = atom.GetIdx()
        if idx in labels:
            continue
        if atom.HasProp("atomLabel"):
            labels[idx] = atom.GetProp("atomLabel")
        elif atom.HasProp("molFileAlias"):
            labels[idx] = atom.GetProp("molFileAlias")
        elif atom.GetAtomicNum() == 0 and atom.GetIsotope():
            labels[idx] = str(atom.GetIsotope())
        elif atom.GetAtomicNum() == 18:
            labels[idx] = "Ar"
    return labels


def parse_markush_text(raw: Any, *, strict: bool = False) -> ParsedMarkush:
    """Parse local Markush XML or a bare CXSMILES string."""
    parsed = ParsedMarkush(raw="" if raw is None else str(raw))
    if not isinstance(raw, str) or not raw.strip():
        parsed.parse_error = "empty or non-string Markush value"
        return parsed

    raw = raw.strip()
    cxsmiles, stable_raw = _extract_cxsmiles_and_stable(raw)
    if not cxsmiles:
        if strict:
            parsed.parse_error = "missing <cxsmi>...</cxsmi> section"
            return parsed
        # Lenient fallback for bare cxsmiles_opt fields.
        if "<markush" in raw.lower() or "<cxsmi" in raw.lower():
            parsed.parse_error = "malformed Markush XML/CXSMILES wrapper"
            return parsed
        cxsmiles = raw

    labels_by_ordinal = _labels_for_inserted_wildcards(cxsmiles)
    rdkit_cxsmiles = strip_r_tags(cxsmiles)

    parsed.cxsmiles = cxsmiles
    parsed.rdkit_cxsmiles = rdkit_cxsmiles
    parsed.stable_raw = stable_raw
    parsed.stable = _parse_stable(stable_raw)
    parsed.atom_labels = _tag_labels_by_atom_index(rdkit_cxsmiles, labels_by_ordinal)
    parsed.valid = True
    return parsed


def _prediction_text_from_entry(entry: dict[str, Any]) -> str:
    for key in ("prediction", "pred", "output", "cxsmiles_opt", "annotation"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value
        if value is not None and not isinstance(value, str):
            text = str(value).strip()
            if text:
                return text
    return ""


def _ground_truth_text_from_entry(entry: dict[str, Any]) -> str:
    """Prefer clean ``cxsmiles_opt`` but preserve ``<stable>`` from annotation."""
    cxsmiles = entry.get("cxsmiles_opt")
    annotation = entry.get("annotation", "")
    if isinstance(cxsmiles, str) and cxsmiles.strip():
        _, stable_raw = _extract_cxsmiles_and_stable(
            annotation if isinstance(annotation, str) else ""
        )
        return f"<markush><cxsmi>{cxsmiles.strip()}</cxsmi><stable>{stable_raw}</stable></markush>"
    if isinstance(annotation, str) and annotation.strip():
        return annotation
    return ""


__all__ = [
    "EvalProtocol",
    "ParsedMarkush",
    "SampleEvaluation",
    "_PROTOCOL_ALIASES",
    "_VALID_PROTOCOLS",
    "_normalize_protocol",
    "_RDKIT_AVAILABLE",
    "_RDKIT_IMPORT_ERROR",
    "rdMolDraw2D",
    "Chem",
    "DataStructs",
    "rdFMCS",
    "rdmolfiles",
    "MolToInchi",
    "_require_rdkit",
    "_RE_CXSMI",
    "_RE_STABLE",
    "_RE_R_TAG",
    "_RE_M_SECTION",
    "_extract_cxsmiles_and_stable",
    "strip_r_tags",
    "_split_cxsmiles",
    "_rdkit_parseable_cxsmiles",
    "_parse_stable",
    "_mol_from_cxsmiles",
    "_labels_for_inserted_wildcards",
    "_tag_labels_by_atom_index",
    "_rdkit_atom_labels",
    "parse_markush_text",
    "_prediction_text_from_entry",
    "_ground_truth_text_from_entry",
    "_parse_m_sections",
    "_sgroup_signature",
]
