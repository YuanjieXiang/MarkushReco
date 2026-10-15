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

log = logging.getLogger(__name__)


def calculate_mol_props(mol_or_smiles: Union[str, Chem.Mol, None]) -> Dict[str, Any]:
    """计算分子的标准化学性质（分子式、分子量、规范 SMILES 等）。"""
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
    params = Chem.SmilesParserParams()
    params.strictCXSMILES = False
    params.sanitize = False
    params.removeHs = False
    mol = None
    try:
        mol = Chem.MolFromSmiles(s, params)
    except Exception:
        mol = None
    if mol is None and "|" in s:
        clean_smi = re.sub(r"\|.*?\|", "", s).strip()
        try:
            mol = Chem.MolFromSmiles(clean_smi, params) if clean_smi else None
        except Exception:
            mol = None
    if mol is not None:
        for atom in mol.GetAtoms():
            if atom.HasProp("atomLabel"):
                lbl = atom.GetProp("atomLabel").strip()
                if lbl in ("_AP", "[_AP]", "AP", "[*]", "*"):
                    atom.ClearProp("atomLabel")
                elif lbl.startswith("[") and lbl.endswith("]"):
                    atom.SetProp("atomLabel", lbl[1:-1].strip())
        try:
            Chem.SanitizeMol(mol)
        except Exception:
            try:
                Chem.SanitizeMol(
                    mol,
                    sanitizeOps=Chem.SANITIZE_ALL ^ Chem.SANITIZE_KEKULIZE ^ Chem.SANITIZE_SETAROMATICITY,
                )
            except Exception:
                pass
    return mol


def render_2d_svg(
    mol_or_smiles: Union[str, Chem.Mol, None],
    size: Tuple[int, int] = (300, 300),
    clear_background: bool = True,
) -> str:
    """生成整洁清晰的 2D 矢量 SVG 结构图（保留超原子与取代基标签及已有预测坐标）。"""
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
