"""
Chemistry API Router
Consolidates endpoints for coordinate generation, valence watchdog,
superatom expansion, local atom re-OCR, and SMILES calculation.
"""

import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter
from pydantic import BaseModel

from markushreco.api import (
    MolGraph,
    molgraph_to_cxsmiles,
    molgraph_to_smiles,
)
from markushreco.chemistry.variations.position_variation import validate_all_position_variations

from .chem_coords import SmilesToCoordsRequest, smiles_to_coords_api, router as coords_router
from .chem_valence import (
    MARKUSH_VARS,
    TRANSITION_METALS,
    ValidateValenceRequest,
    validate_valence_api,
    router as valence_router,
)
from .chem_superatom import (
    ABBR_MAP,
    ExpandSuperatomsRequest,
    expand_superatoms_api,
    _resolve_superatom_smiles,
    router as superatom_router,
)
from .chem_ocr import ReocrAtomPatchRequest, reocr_atom_patch_api, router as ocr_router
from .chem_roi import ReRecognizeRoiRequest, re_recognize_roi, router as roi_router
from .markush import markush_expand_api, MarkushExpandRequest

router = APIRouter()
log = logging.getLogger(__name__)


class CalcSmilesRequest(BaseModel):
    atoms: List[Dict[str, Any]]
    bonds: List[Any]
    brackets: Optional[List[Dict[str, Any]]] = None
    position_variations: Optional[List[Dict[str, Any]]] = None
    repeat_units: Optional[List[Dict[str, Any]]] = None


@router.post("/api/calc-smiles")
@router.post("/api/chem/calc-smiles")
def calc_smiles(req: CalcSmilesRequest) -> Dict[str, Any]:
    validation_warning = None
    if req.position_variations:
        ok, reason = validate_all_position_variations(req.atoms, req.bonds, req.position_variations)
        if not ok:
            validation_warning = reason
            log.warning(f"Position variation validation warning: {reason}")

    if req.brackets and not req.repeat_units:
        try:
            from markushreco.chemistry.variations.bracket_matching import resolve_brackets_to_repeat_units
            req.repeat_units = resolve_brackets_to_repeat_units(
                atoms=req.atoms,
                brackets=req.brackets,
                bonds=req.bonds,
            )
        except Exception as e:
            log.warning(f"resolve_brackets_to_repeat_units in calc_smiles failed: {e}")

    try:
        graph = MolGraph.from_pred(
            pred={"atoms": req.atoms, "bonds": req.bonds},
            brackets=req.brackets,
            position_variations=req.position_variations,
            repeat_units=req.repeat_units,
        )
        cxsmi = molgraph_to_cxsmiles(graph, expand_superatoms=False)
        smi = molgraph_to_smiles(graph)
        if not smi and cxsmi:
            smi = cxsmi.split(" |")[0]
        return {
            "smiles": smi or "",
            "cxsmiles": cxsmi or smi or "",
            "warning": validation_warning,
            "repeat_units": req.repeat_units or [],
        }
    except Exception as e:
        log.warning(f"calc_smiles MolGraph conversion failed: {e}")

    try:
        from markushreco.chemistry.serialization.convert2cxsmiles import convert_to_cxsmiles
        cxsmi = convert_to_cxsmiles(
            {"atoms": req.atoms, "bonds": req.bonds},
            repeat_units=req.repeat_units or [],
            position_variations=req.position_variations or [],
            expand_superatoms=False,
        )
        smi = cxsmi.split(" |")[0] if cxsmi else ""
        return {
            "smiles": smi,
            "cxsmiles": cxsmi or smi,
            "warning": validation_warning,
            "repeat_units": req.repeat_units or [],
        }
    except Exception as e2:
        log.warning(f"calc_smiles fallback failed: {e2}")
        return {
            "smiles": "",
            "cxsmiles": "",
            "warning": validation_warning or str(e2),
            "repeat_units": req.repeat_units or [],
        }


router.include_router(coords_router)
router.include_router(valence_router)
router.include_router(superatom_router)
router.include_router(ocr_router)
router.include_router(roi_router)
