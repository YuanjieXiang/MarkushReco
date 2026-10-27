# -*- coding: utf-8 -*-
"""Unified 2D Molecular SVG Rendering and Property Calculation.

Provides standard 2D vector depiction and molecular weight/formula calculations,
decoupling presentation and cheminformatics properties from API facades.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from rdkit import Chem
from rdkit.Chem import Descriptors, rdDepictor, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D

# Enable CoordGen globally
rdDepictor.SetPreferCoordGen(True)

log = logging.getLogger(__name__)


def calculate_mol_props(mol_or_smiles: Union[str, Chem.Mol, None]) -> Dict[str, Any]:
    """Calculate standard molecular properties (formula, molecular weight, canonical SMILES, etc.)."""
    if mol_or_smiles is None:
        return {
            "valid": False,
            "smiles": "",
            "formula": "",
            "molecular_formula": "",
            "mw": 0.0,
            "molecular_weight": 0.0,
            "mol": None,
        }

    try:
        if isinstance(mol_or_smiles, str):
            clean_smi = re.sub(r"\|.*?\|", "", mol_or_smiles).strip()
            mol = Chem.MolFromSmiles(clean_smi) if clean_smi else None
            if mol is None and mol_or_smiles:
                mol = Chem.MolFromSmiles(mol_or_smiles)
        else:
            mol = mol_or_smiles

        if mol is None:
            raw_smi = str(mol_or_smiles) if isinstance(mol_or_smiles, str) else ""
            return {
                "valid": False,
                "smiles": raw_smi,
                "formula": "",
                "molecular_formula": "",
                "mw": 0.0,
                "molecular_weight": 0.0,
                "mol": None,
            }

        can_smi = Chem.MolToSmiles(mol)
        mw = round(float(Descriptors.MolWt(mol)), 4)
        formula = rdMolDescriptors.CalcMolFormula(mol)
        return {
            "valid": True,
            "smiles": can_smi,
            "formula": formula,
            "molecular_formula": formula,
            "mw": mw,
            "molecular_weight": mw,
            "mol": mol,
        }
    except Exception as e:
        log.debug("calculate_mol_props failed: %s", e)
        raw_smi = str(mol_or_smiles) if isinstance(mol_or_smiles, str) else ""
        return {
            "valid": False,
            "smiles": raw_smi,
            "formula": "",
            "molecular_formula": "",
            "mw": 0.0,
            "molecular_weight": 0.0,
            "mol": None,
        }


def _parse_cx_or_smiles(smi: str) -> Optional[Chem.Mol]:
    """Parse CXSMILES or SMILES while preserving atomLabel and SubstanceGroups for depiction."""
    if not smi or not isinstance(smi, str):
        return None
    s = smi.strip()
    if not s:
        return None

    import json
    cx_labels: List[str] = []
    has_cx = "|" in s
    if has_cx:
        m_lbl = re.search(r"\$([^$]*)\$", s)
        if m_lbl:
            cx_labels = [x.strip() for x in m_lbl.group(1).split(";")]

    clean_smi = re.sub(r"\|.*?\|", "", s).strip() if has_cx else s
    params = Chem.SmilesParserParams()
    params.strictCXSMILES = False
    params.sanitize = False
    params.removeHs = False

    mol = None
    if clean_smi:
        try:
            mol = Chem.MolFromSmiles(clean_smi, params)
        except Exception:
            mol = None

    if mol is None:
        try:
            mol = Chem.MolFromSmiles(s, params)
        except Exception:
            mol = None

    if mol is not None:
        mol.SetProp("_raw_cxsmiles", s)
        if cx_labels:
            for idx, lbl in enumerate(cx_labels):
                if idx < mol.GetNumAtoms():
                    cl = lbl.strip()
                    if cl and cl not in ("_AP", "[_AP]", "AP", "[*]", "*"):
                        if cl.startswith("[") and cl.endswith("]"):
                            cl = cl[1:-1].strip()
                        mol.GetAtomWithIdx(idx).SetProp("atomLabel", cl)
        else:
            for atom in mol.GetAtoms():
                if atom.HasProp("atomLabel"):
                    lbl = atom.GetProp("atomLabel").strip()
                    if lbl.startswith(",") or "|" in lbl or "\x00" in lbl:
                        atom.ClearProp("atomLabel")
                    elif lbl in ("_AP", "[_AP]", "AP", "[*]", "*"):
                        atom.ClearProp("atomLabel")
                    elif lbl.startswith("[") and lbl.endswith("]"):
                        atom.SetProp("atomLabel", lbl[1:-1].strip())

        if has_cx:
            ext = s.split("|")[1]
            pos_vars = []
            for m in re.finditer(r"\bm:(\d+):([0-9.]+)", ext):
                try:
                    anc_i = int(m.group(1))
                    cand_list = [int(x) for x in m.group(2).split(".") if x.strip().isdigit() and int(x) != anc_i]
                    if cand_list:
                        lbl = ""
                        if anc_i < len(cx_labels) and cx_labels[anc_i]:
                            lbl = cx_labels[anc_i].strip("[] ")
                        elif anc_i < mol.GetNumAtoms() and mol.GetAtomWithIdx(anc_i).HasProp("atomLabel"):
                            lbl = mol.GetAtomWithIdx(anc_i).GetProp("atomLabel")
                        pos_vars.append({"anchor_idx": anc_i, "ring_atoms": cand_list, "label": lbl})
                except (ValueError, IndexError) as e:
                    log.debug("Failed parsing CXSMILES position variation token %r: %s", m.group(0), e)
                except Exception as e:
                    log.debug("Unexpected error parsing position variation token %r: %s", m.group(0), e)
            if pos_vars:
                mol.SetProp("_markush_pos_vars", json.dumps(pos_vars))

        try:
            Chem.SanitizeMol(mol)
        except Exception as e:
            log.debug("Full sanitization failed (%s), attempting partial sanitization...", e)
            try:
                Chem.SanitizeMol(
                    mol,
                    sanitizeOps=Chem.SANITIZE_ALL ^ Chem.SANITIZE_KEKULIZE ^ Chem.SANITIZE_SETAROMATICITY,
                )
            except Exception as e2:
                log.debug("Partial sanitization also failed: %s; keeping unsanitized mol", e2)
    return mol


def render_2d_svg(
    mol_or_smiles: Union[str, Chem.Mol, None],
    size: Tuple[int, int] = (300, 300),
    clear_background: bool = True,
) -> str:
    """Generate clean 2D vector SVG depiction (preserving superatom/substituent labels and predicted coordinates)."""
    if mol_or_smiles is None:
        return ""

    try:
        if isinstance(mol_or_smiles, str):
            mol = _parse_cx_or_smiles(mol_or_smiles)
        else:
            mol = mol_or_smiles

        if mol is None:
            return ""

        mol_copy = Chem.Mol(mol)
        if mol_copy.GetNumConformers() == 0:
            rdDepictor.Compute2DCoords(mol_copy)
        drawer = rdMolDraw2D.MolDraw2DSVG(int(size[0]), int(size[1]))
        if clear_background:
            opts = drawer.drawOptions()
            opts.clearBackground = True
            opts.setBackgroundColour((1.0, 1.0, 1.0, 1.0))
        drawer.DrawMolecule(mol_copy)
        drawer.FinishDrawing()
        return drawer.GetDrawingText()
    except Exception as e:
        log.debug("SVG generation failed: %s", e)
        return ""


__all__ = [
    "calculate_mol_props",
    "render_2d_svg",
]
