"""
Chemical 2D Coordinates Generation & Normalization Module
Handles converting SMILES strings into 2D coordinates scaled and centered for canvas depiction.
"""

import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()
log = logging.getLogger(__name__)


class SmilesToCoordsRequest(BaseModel):
    smiles: str


@router.post("/api/chem/smiles-to-coords")
def smiles_to_coords_api(req: SmilesToCoordsRequest) -> Dict[str, Any]:
    try:
        from rdkit import Chem
        from rdkit.Chem import rdDepictor
    except ImportError as e:
        return {"success": False, "error": f"RDKit is not installed: {e}"}

    raw_smiles = req.smiles.strip() if req.smiles else ""
    if not raw_smiles:
        return {"success": False, "error": "Empty SMILES string"}

    try:
        mol = Chem.MolFromSmiles(raw_smiles)
        if mol is None:
            mol = Chem.MolFromSmarts(raw_smiles)
        if mol is None:
            return {"success": False, "error": f"Failed to parse SMILES: {raw_smiles}"}

        rdDepictor.Compute2DCoords(mol)
        conf = mol.GetConformer()

        raw_atoms = []
        for i in range(mol.GetNumAtoms()):
            a = mol.GetAtomWithIdx(i)
            pos = conf.GetAtomPosition(i)
            raw_atoms.append({
                "id": i,
                "symbol": a.GetSymbol(),
                "x": float(pos.x),
                "y": -float(pos.y),
                "charge": a.GetFormalCharge(),
            })

        bonds = []
        bond_lengths = []
        for b in mol.GetBonds():
            rd_type = b.GetBondType()
            if rd_type == Chem.BondType.DOUBLE:
                b_type = 2
            elif rd_type == Chem.BondType.TRIPLE:
                b_type = 3
            elif rd_type == Chem.BondType.AROMATIC:
                b_type = 4
            else:
                b_type = 1

            b_dir = b.GetBondDir()
            if b_dir == Chem.BondDir.BEGINWEDGE:
                b_type = 5
            elif b_dir == Chem.BondDir.BEGINDASH:
                b_type = 6

            u = b.GetBeginAtomIdx()
            v = b.GetEndAtomIdx()
            bonds.append({"atom1": u, "atom2": v, "bond_type": b_type})
            dx = raw_atoms[u]["x"] - raw_atoms[v]["x"]
            dy = raw_atoms[u]["y"] - raw_atoms[v]["y"]
            bond_lengths.append((dx * dx + dy * dy) ** 0.5)

        avg_len = sum(bond_lengths) / len(bond_lengths) if bond_lengths else 1.0
        target_len = 45.0
        scale = target_len / avg_len if avg_len > 1e-4 else 1.0

        for a in raw_atoms:
            a["x"] *= scale
            a["y"] *= scale

        if raw_atoms:
            min_x = min(a["x"] for a in raw_atoms)
            max_x = max(a["x"] for a in raw_atoms)
            min_y = min(a["y"] for a in raw_atoms)
            max_y = max(a["y"] for a in raw_atoms)
            cx = (min_x + max_x) / 2.0
            cy = (min_y + max_y) / 2.0
            for a in raw_atoms:
                a["x"] = round(a["x"] - cx + 400.0, 2)
                a["y"] = round(a["y"] - cy + 300.0, 2)

        return {
            "success": True,
            "atoms": raw_atoms,
            "bonds": bonds,
            "molecule": {
                "atoms": raw_atoms,
                "bonds": bonds,
                "smiles": req.smiles,
            },
        }
    except Exception as e:
        return {"success": False, "error": str(e)}
