"""
Chemical Superatom Expansion Module
Handles expanding superatom abbreviations (e.g. Ph, Et, OMe, Boc, tBu, Ac, NO2, CF3)
into explicit subgraphs with 2D coordinates aligned to the scaffold.
"""

import logging
import math
import re
from typing import Any, Dict, List, Optional
from fastapi import APIRouter
from pydantic import BaseModel

from tools.pipeline_annotator.backend.adapters_impl.common import graph_to_smiles

router = APIRouter()
log = logging.getLogger(__name__)

from markushreco.core.constants.abbreviations import (
    COMMON_CHEM_ABBREVIATIONS,
    CSV_ABBREVIATIONS_MAP,
)

ABBR_MAP = {
    'Me': 'C', 'Et': 'CC', 'Pr': 'CCC', 'nPr': 'CCC', 'iPr': 'C(C)C',
    'Bu': 'CCCC', 'nBu': 'CCCC', 'tBu': 'C(C)(C)C', 'Ph': 'c1ccccc1',
    'Bn': 'Cc1ccccc1', 'Ac': 'C(=O)C', 'Bz': 'C(=O)c1ccccc1',
    'OMe': 'OC', 'OEt': 'OCC', 'OPr': 'OCCC',
    'OH': 'O', 'NH2': 'N', 'NO2': '[N+](=O)[O-]', 'CF3': 'C(F)(F)F',
    'CN': 'C#N',
}


def _resolve_superatom_smiles(name: Optional[str]) -> Optional[str]:
    """Match superatom symbol / abbreviation to corresponding standard SMILES fragment"""
    if not name:
        return None
    s = str(name).strip()
    if s in {"*", "_AP", "AP"} or (s.startswith("R") and (len(s) == 1 or s[1:].isdigit() or s[1:] in "abcdef")):
        return None
    if s.capitalize() in {"H", "C", "N", "O", "F", "P", "S", "Cl", "Br", "I", "B"} and s not in {"Ac", "Bn", "Bz"}:
        return None

    # 1. Look up authoritative chemical abbreviation dictionary (2,800+ entries)
    if s in CSV_ABBREVIATIONS_MAP:
        return CSV_ABBREVIATIONS_MAP[s].lstrip("*")

    # 2. Check local curated mappings
    if s in ABBR_MAP:
        return ABBR_MAP[s]
    for k, v in ABBR_MAP.items():
        if k.lower() == s.lower():
            return v

    # 3. 查阅通用化学缩写库与配体扩展
    try:
        from markushreco.chemistry.substituents.chemistry import ABBREVIATIONS
        if s in ABBREVIATIONS:
            return ABBREVIATIONS[s].smiles
        for k, sub in ABBREVIATIONS.items():
            if k.lower() == s.lower():
                return sub.smiles
    except (KeyError, AttributeError) as exc:
        log.debug("Abbreviation lookup failed for %s: %s", s, exc)
    except Exception as exc:
        log.debug("Unexpected error loading substituents.chemistry ABBREVIATIONS: %s", exc)

    try:
        from markushreco.chemistry.serialization.convert2cxsmiles import _try_expand_formula
        exp = _try_expand_formula(s)
        if exp:
            return exp
    except (ValueError, KeyError) as exc:
        log.debug("Formula expansion failed for %s: %s", s, exc)
    except Exception as exc:
        log.debug("Unexpected error expanding formula for %s: %s", s, exc)

    return None


class ExpandSuperatomsRequest(BaseModel):
    atoms: List[Dict[str, Any]]
    bonds: List[Any]
    brackets: Optional[List[Dict[str, Any]]] = None


@router.post("/api/chem/expand-superatoms")
def expand_superatoms_api(req: ExpandSuperatomsRequest) -> Dict[str, Any]:
    """确认识别无误后展开超原子接口：展开超原子为显式子图并返回更新后的原子与键"""
    try:
        from rdkit import Chem
        from rdkit.Chem import rdDepictor
    except ImportError as e:
        return {"success": False, "error": f"RDKit is not installed: {e}"}

    atoms = req.atoms or []
    bonds = req.bonds or []
    brackets = req.brackets or []

    std_bonds = []
    for bi, b in enumerate(bonds):
        if isinstance(b, dict):
            u = int(b.get("atom1", b.get("u", b.get("source", 0))))
            v = int(b.get("atom2", b.get("v", b.get("target", 0))))
            t = b.get("bond_type", b.get("type", b.get("order", 1)))
            try:
                t = int(t)
            except (ValueError, TypeError):
                t = 1
        elif isinstance(b, (list, tuple)) and len(b) >= 2:
            u, v = int(b[0]), int(b[1])
            t = int(b[2]) if len(b) > 2 else 1
        else:
            continue
        std_bonds.append({"u": u, "v": v, "type": t})

    adj = {i: [] for i in range(len(atoms))}
    for b in std_bonds:
        u, v = b["u"], b["v"]
        if u in adj:
            adj[u].append((v, b["type"]))
        if v in adj:
            adj[v].append((u, b["type"]))

    superatom_smiles_map = {}
    for i, a in enumerate(atoms):
        lab = a.get("label")
        sym = a.get("symbol")
        smi = _resolve_superatom_smiles(lab) if lab else None
        if not smi and sym and sym != "*":
            smi = _resolve_superatom_smiles(sym)
        if smi:
            superatom_smiles_map[i] = smi

    if not superatom_smiles_map:
        smi = graph_to_smiles(atoms, std_bonds, brackets)
        return {
            "success": True,
            "atoms": atoms,
            "bonds": [
                {
                    "id": i, "u": b["u"], "v": b["v"], "atom1": b["u"], "atom2": b["v"],
                    "type": b["type"], "order": b["type"], "bond_type": b["type"],
                }
                for i, b in enumerate(std_bonds)
            ],
            "smiles": re.sub(r"\|.*\|", "", smi).strip(),
            "cxsmiles": smi,
        }

    expanded_atoms = []
    expanded_bonds = []
    orig_to_new_anchor = {}

    for i, a in enumerate(atoms):
        if i not in superatom_smiles_map:
            new_id = len(expanded_atoms)
            orig_to_new_anchor[i] = new_id
            expanded_atoms.append({
                "id": new_id, "x": float(a.get("x", 0.0)), "y": float(a.get("y", 0.0)),
                "symbol": a.get("symbol", "C"), "label": a.get("label", None),
                "charge": int(a.get("charge", 0)),
            })
        else:
            smi = superatom_smiles_map[i]
            m = Chem.MolFromSmiles(smi) or Chem.MolFromSmarts(smi)
            if m is None:
                new_id = len(expanded_atoms)
                orig_to_new_anchor[i] = new_id
                expanded_atoms.append({
                    "id": new_id, "x": float(a.get("x", 0.0)), "y": float(a.get("y", 0.0)),
                    "symbol": a.get("symbol", "*"), "label": a.get("label", None),
                    "charge": int(a.get("charge", 0)),
                })
                continue

            rdDepictor.Compute2DCoords(m)
            conf = m.GetConformer()
            M = m.GetNumAtoms()
            x_S = float(a.get("x", 0.0))
            y_S = float(a.get("y", 0.0))

            dx, dy = 45.0, 0.0
            if adj.get(i):
                first_nb_idx = adj[i][0][0]
                if 0 <= first_nb_idx < len(atoms):
                    nb_x = float(atoms[first_nb_idx].get("x", 0.0))
                    nb_y = float(atoms[first_nb_idx].get("y", 0.0))
                    v_dx, v_dy = x_S - nb_x, y_S - nb_y
                    if math.hypot(v_dx, v_dy) > 1e-3:
                        dx, dy = v_dx, v_dy

            sub_pts = []
            for k in range(M):
                p = conf.GetAtomPosition(k)
                sub_pts.append([float(p.x), -float(p.y)])

            b_lens = [
                math.hypot(
                    sub_pts[b.GetBeginAtomIdx()][0] - sub_pts[b.GetEndAtomIdx()][0],
                    sub_pts[b.GetBeginAtomIdx()][1] - sub_pts[b.GetEndAtomIdx()][1],
                )
                for b in m.GetBonds()
            ]
            if b_lens and sum(b_lens) > 1e-4:
                scale = 45.0 / (sum(b_lens) / len(b_lens))
                sub_pts = [[p[0] * scale, p[1] * scale] for p in sub_pts]

            r_pts = [[p[0] - sub_pts[0][0], p[1] - sub_pts[0][1]] for p in sub_pts]
            if M > 1:
                cx = sum(p[0] for p in r_pts[1:]) / (M - 1)
                cy = sum(p[1] for p in r_pts[1:]) / (M - 1)
                delta_theta = math.atan2(dy, dx) - math.atan2(cy, cx)
            else:
                delta_theta = 0.0

            final_pts = []
            for rx, ry in r_pts:
                rx_rot = rx * math.cos(delta_theta) - ry * math.sin(delta_theta)
                ry_rot = rx * math.sin(delta_theta) + ry * math.cos(delta_theta)
                final_pts.append([round(x_S + rx_rot, 2), round(y_S + ry_rot, 2)])

            frag_map = {}
            for k in range(M):
                atm = m.GetAtomWithIdx(k)
                new_atom_id = len(expanded_atoms)
                frag_map[k] = new_atom_id
                if k == 0:
                    orig_to_new_anchor[i] = new_atom_id
                expanded_atoms.append({
                    "id": new_atom_id, "x": final_pts[k][0], "y": final_pts[k][1],
                    "symbol": atm.GetSymbol(), "label": None, "charge": atm.GetFormalCharge(),
                })

            for b in m.GetBonds():
                u_f = frag_map[b.GetBeginAtomIdx()]
                v_f = frag_map[b.GetEndAtomIdx()]
                rd_t = b.GetBondType()
                if rd_t == Chem.BondType.DOUBLE:
                    order = 2
                elif rd_t == Chem.BondType.TRIPLE:
                    order = 3
                elif rd_t == Chem.BondType.AROMATIC:
                    order = 4
                else:
                    order = 1
                expanded_bonds.append({"u": u_f, "v": v_f, "type": order})

    for b in std_bonds:
        u_old, v_old = b["u"], b["v"]
        if u_old in orig_to_new_anchor and v_old in orig_to_new_anchor:
            expanded_bonds.append({
                "u": orig_to_new_anchor[u_old],
                "v": orig_to_new_anchor[v_old],
                "type": b["type"],
            })

    formatted_bonds = []
    for bi, b in enumerate(expanded_bonds):
        formatted_bonds.append({
            "id": bi, "u": b["u"], "v": b["v"],
            "atom1": b["u"], "atom2": b["v"],
            "type": b["type"], "order": b["type"], "bond_type": b["type"],
        })

    cxsmi = graph_to_smiles(expanded_atoms, formatted_bonds, brackets)
    smi = re.sub(r"\|.*\|", "", cxsmi).strip()
    return {
        "success": True,
        "atoms": expanded_atoms,
        "bonds": formatted_bonds,
        "smiles": smi,
        "cxsmiles": cxsmi,
    }
