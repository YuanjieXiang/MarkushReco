"""
RDKit Real-time Valence Watchdog Module
Validates chemical graph valence, with bypass guards for Markush variables,
attachment points, and transition/coordination metals.
"""

import logging
import re
from typing import Any, Dict, List, Optional
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()
log = logging.getLogger(__name__)

MARKUSH_VARS = {
    "*", "", "_AP", "AP", "W", "X", "Y", "Z", "Q", "A", "B", "E", "G", "M", "NU", "L",
    "AR", "HET", "HAL", "R", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12",
    "ME", "ET", "PR", "IPR", "BU", "IBU", "TBU", "PH", "BN", "AC", "BZ", "BOC", "TS", "MS", "TFS", "CBZ",
}

TRANSITION_METALS = (
    set(range(21, 31)) | set(range(39, 49)) | set(range(57, 81)) | set(range(89, 113)) | {13, 31, 49, 50, 81, 82, 83}
)


class ValidateValenceRequest(BaseModel):
    atoms: List[Dict[str, Any]]
    bonds: List[Any]
    position_variations: Optional[List[Dict[str, Any]]] = None


@router.post("/api/chem/validate-valence")
def validate_valence_api(req: ValidateValenceRequest) -> Dict[str, Any]:
    """
    RDKit Real-time Valence Watchdog:
    - Groups [W], W, _AP, X, Y, Z, Q, A, B, R1-R12 parsed as dummy atom *, exempted from valence check
    - Transition metals and coordination complexes exempted
    - 对非规范有机重原子 (如五价碳、超价氧/氮) 精准报警
    """
    try:
        from rdkit import Chem
    except ImportError as e:
        return {
            "valid": True,
            "invalid_atoms": [],
            "warnings": [{"atom_index": -1, "symbol": "", "message": f"RDKit is not installed: {e}"}],
        }

    try:
        rw = Chem.RWMol()
        pt = Chem.GetPeriodicTable()
        idx_map = {}

        for i, atom_data in enumerate(req.atoms):
            sym = str(atom_data.get("symbol") or atom_data.get("label") or "C").strip()
            charge = int(atom_data.get("charge", 0) or 0)
            sym_clean = re.sub(r"[\[\]]", "", sym).strip().upper()
            base_sym = re.sub(r"[\[\]\d\+\-\*]", "", sym).strip().upper()

            is_markush = (
                sym_clean in MARKUSH_VARS
                or base_sym in MARKUSH_VARS
                or sym_clean.startswith("R")
                or sym_clean.startswith("_AP")
                or sym_clean.startswith("AP")
                or sym.startswith("R")
                or sym.startswith("r")
                or atom_data.get("label") is not None
            )

            if is_markush:
                a = Chem.Atom("*")
            else:
                try:
                    a = Chem.Atom(sym_clean.capitalize() if len(sym_clean) <= 2 else sym_clean)
                except Exception:
                    a = Chem.Atom("*")

            try:
                a.SetFormalCharge(charge)
            except Exception:
                pass

            rd_idx = rw.AddAtom(a)
            idx_map[i] = rd_idx

        for b in req.bonds:
            if isinstance(b, (list, tuple)):
                u = int(b[0]) if len(b) > 0 else 0
                v = int(b[1]) if len(b) > 1 else 0
                b_type = int(b[2]) if len(b) > 2 else 1
            elif isinstance(b, dict):
                u = int(b.get("atom1", b.get("u", b.get("source", 0))))
                v = int(b.get("atom2", b.get("v", b.get("target", 0))))
                b_type = b.get("bond_type", b.get("type", b.get("order", 1)))
                if isinstance(b_type, str):
                    t_str = b_type.upper()
                    if "DOUB" in t_str or t_str == "2":
                        b_type = 2
                    elif "TRIP" in t_str or t_str == "3":
                        b_type = 3
                    elif "AROM" in t_str or t_str == "4":
                        b_type = 4
                    elif "WEDGE" in t_str or t_str == "5":
                        b_type = 5
                    elif "HASH" in t_str or t_str == "6":
                        b_type = 6
                    else:
                        b_type = 1
                else:
                    try:
                        b_type = int(b_type)
                    except Exception:
                        b_type = 1
            else:
                continue

            if u not in idx_map or v not in idx_map or u == v:
                continue

            rd_u = idx_map[u]
            rd_v = idx_map[v]
            if rw.GetBondBetweenAtoms(rd_u, rd_v) is not None:
                continue

            if b_type == 2:
                rd_btype = Chem.BondType.DOUBLE
            elif b_type == 3:
                rd_btype = Chem.BondType.TRIPLE
            elif b_type == 4:
                rd_btype = Chem.BondType.AROMATIC
            else:
                rd_btype = Chem.BondType.SINGLE

            try:
                rw.AddBond(rd_u, rd_v, rd_btype)
            except Exception:
                pass

            rd_u = idx_map[u]
            rd_v = idx_map[v]

        # 虚线键只给游离基团 (anchor) 算 1.0 价键，不给环上的原子算价键
        if req.position_variations:
            for pv in req.position_variations:
                if isinstance(pv, dict):
                    anchor_idx = pv.get("anchor_idx")
                    if anchor_idx is not None and anchor_idx in idx_map:
                        rd_anchor = idx_map[anchor_idx]
                        dummy_idx = rw.AddAtom(Chem.Atom("*"))
                        try:
                            rw.AddBond(rd_anchor, dummy_idx, Chem.BondType.SINGLE)
                        except Exception:
                            pass

        invalid_atoms = []
        warnings = []

        for i, atom_data in enumerate(req.atoms):
            rd_idx = idx_map.get(i)
            if rd_idx is None:
                continue
            rd_atom = rw.GetAtomWithIdx(rd_idx)
            sym = rd_atom.GetSymbol()
            if rd_atom.GetAtomicNum() == 0 or rd_atom.GetAtomicNum() in TRANSITION_METALS:
                continue

            is_invalid = False
            err_msg = ""
            try:
                rd_atom.UpdatePropertyCache(strict=True)
            except Exception as e:
                is_invalid = True
                err_msg = str(e).strip()

            if not is_invalid:
                try:
                    val_list = list(pt.GetValenceList(rd_atom.GetAtomicNum()))
                    pos_valences = [v for v in val_list if v >= 0]
                    if pos_valences:
                        contrib = sum(bond.GetValenceContrib(rd_atom) for bond in rd_atom.GetBonds())
                        max_val = max(pos_valences) + rd_atom.GetFormalCharge()
                        if contrib > max_val:
                            is_invalid = True
                            err_msg = f"Explicit valence for atom # {i} {sym}, {contrib:.0f}, is greater than permitted {max_val}"
                except Exception:
                    pass

            if is_invalid:
                invalid_atoms.append(i)
                warnings.append({
                    "atom_index": i,
                    "symbol": sym,
                    "message": err_msg or f"Atom {sym} (#{i}) valence exceeded",
                })

        return {
            "valid": len(invalid_atoms) == 0,
            "invalid_atoms": invalid_atoms,
            "warnings": warnings,
        }
    except Exception as e:
        return {
            "valid": True,
            "invalid_atoms": [],
            "warnings": [{"atom_index": -1, "symbol": "", "message": str(e)}],
        }
