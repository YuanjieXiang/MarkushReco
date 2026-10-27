#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CXSMILES and substituent table extraction and formatting utilities."""

from __future__ import annotations

from typing import Any
import logging
logger = logging.getLogger(__name__)
from markushreco.eval import common

# Regex constants preserved as thin aliases for common module definitions
_RE_CXSMI = common.RE_CXSMI
_RE_STABLE = common.RE_STABLE
_RE_R_TAG = common.RE_R_TAG
_RE_M_SECTION = common.RE_M_SECTION


def _extract_cxsmiles_and_stable(raw: str) -> tuple[str, str]:
    """Extract the ``<cxsmi>`` and ``<stable>`` payloads from an output string."""
    return common.extract_cxsmiles_and_stable(raw, require_wrapper=False)


def strip_r_tags(cxsmiles: str) -> str:
    """Replace every local ``<r>LABEL</r>`` marker with a wildcard atom ``*``."""
    return common.strip_r_tags(cxsmiles)


def _split_cxsmiles(cxsmiles: str) -> tuple[str, str]:
    """Return ``(SMILES core, CX extension)`` using the first ``|`` delimiter."""
    return common.split_cxsmiles(cxsmiles, strip_trailing_pipe=True)


def _rdkit_parseable_cxsmiles(cxsmiles: str) -> str:
    """Return CXSMILES in RDKit's expected ``SMILES |...|`` form."""
    core, ext = _split_cxsmiles(cxsmiles)
    return f"{core} |{ext}|" if ext else core


def _parse_stable(stable_raw: str) -> dict[str, list[str]]:
    """Parse ``R0:alt1<n>alt2<ns>R1:alt`` into ``{label: [alts...]}``."""
    return common.parse_stable(stable_raw, permissive=True)


def _parse_m_sections(cxsmiles: str) -> list[dict[str, Any]]:
    """Parse CXSMILES positional-variation ``m:connector:ring.ring`` sections."""
    _, ext = _split_cxsmiles(cxsmiles)
    sections: list[dict[str, Any]] = []
    for match in _RE_M_SECTION.finditer(ext):
        connector = int(match.group(1))
        ring_atoms = [int(tok) for tok in match.group(2).split(".") if tok != ""]
        sections.append({"atom_connector": connector, "ring_atoms": ring_atoms})
    return sections


def _sgroup_signature(sgroup: Any, *, protocol: str = "ours") -> dict[str, str]:
    """Comparable non-index SGroup properties."""
    from .parser import _normalize_protocol

    protocol = _normalize_protocol(protocol)
    props: dict[str, str] = {}
    if protocol == "mg2":
        try:
            if sgroup.HasProp("LABEL"):
                props["LABEL"] = sgroup.GetProp("LABEL")
        except Exception as e:
            logger.debug("Failed reading sgroup LABEL property: %s", e)
        return props
    try:
        prop_names = list(sgroup.GetPropNames())
    except Exception:
        prop_names = []
    for name in prop_names:
        if name == "index":
            continue
        try:
            props[name] = sgroup.GetProp(name)
        except Exception:
            continue
    return props
