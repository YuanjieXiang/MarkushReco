"""Markush Result Formatting and Packaging Module (Formatters).

Formats molecular topology (mol_pred, repeat_units, position_variations, attachment_points)
into standard target representations and payloads:
- CXSMILES string serialization
- MolRecBench-Wild benchmark formats: CARBON topology dict and SMILES records
- Exception and placeholder record generation
- Prediction cache replay
"""

from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

from markushreco.pipeline.schemas import (
    MolPredDict,
    RepeatUnitDict,
    PositionVariationDict,
    AttachmentPointDict,
    MolRecBenchCarbonDict,
    MolRecBenchSmilesRecord,
)
from markushreco.chemistry.serialization.convert2cxsmiles import convert_to_cxsmiles
from markushreco.chemistry.serialization.convert2molrecbench import mol_pred_to_carbon_dict, mol_pred_to_smiles_record
from markushreco.core.utils import pred_cache


def create_empty_carbon_dict(image_id: str) -> MolRecBenchCarbonDict:
    """Generate empty MolRecBench CARBON graph representation."""
    return {
        "id": image_id,
        "symbols": [],
        "charges": [],
        "radicals": [],
        "valences": [],
        "isotopes": [],
        "attach_points": [],
        "coords": [],
        "bonds": [],
        "brackets": [],
    }


def create_empty_smiles_record(image_id: str) -> MolRecBenchSmilesRecord:
    """Generate empty MolRecBench SMILES record representation."""
    return {"id": image_id, "smiles": ""}


def format_to_molrecbench(
    mol_pred: Optional[MolPredDict],
    repeat_units: Optional[List[RepeatUnitDict]],
    pos_variations: Optional[List[PositionVariationDict]],
    attachment_points: Optional[List[AttachmentPointDict]],
    image_id: str,
    cxsmi: str = "",
    expand_position_variations: bool = True,
    image_size: Optional[Tuple[int, int]] = None,
) -> Tuple[MolRecBenchCarbonDict, MolRecBenchSmilesRecord]:
    """Convert single-image prediction into MolRecBench format (carbon_dict, smiles_record).

    Safely falls back to empty dictionaries on exception without interrupting batch execution.
    """
    try:
        carbon_dict = mol_pred_to_carbon_dict(
            mol_pred=mol_pred,
            repeat_units=repeat_units,
            position_variations=pos_variations,
            attachment_points=attachment_points,
            image_id=image_id,
            expand_position_variations=expand_position_variations,
            image_size=image_size,
        )
        smiles_rec = mol_pred_to_smiles_record(
            cxsmi=cxsmi,
            carbon_dict=carbon_dict,
            image_id=image_id,
        )
        return carbon_dict, smiles_rec
    except Exception as conv_e:
        print(f"[WARNING] {image_id} MolRecBench format conversion failed: {conv_e}")
        return create_empty_carbon_dict(image_id), create_empty_smiles_record(image_id)


def try_build_from_cache(
    original_images: Sequence[Any],
    image_names: Optional[Sequence[str]],
    cache_dir: Optional[str],
    cache_key: Optional[str],
    expand_superatoms: bool,
    b_as_element: bool,
    expand_position_variations: bool,
    prune_placeholders: bool = True,
    connect_position_variations: bool = True,
    include_occupied_ring_atoms: bool = False,
) -> Optional[Tuple[List[MolRecBenchCarbonDict], List[MolRecBenchSmilesRecord], List[str]]]:
    """If all images match cached records, replay directly without model loading; otherwise returns None.

    Cached payloads contain final mol_pred prior to serialization;
    switches affecting only CXSMILES rendering can replay without recomputation.
    :return: (carbon_results, smiles_results, cxsmiles_results) or None
    """
    if not cache_dir or not cache_key or not image_names:
        return None
    if len(image_names) != len(original_images):
        return None

    records = []
    for img, name in zip(original_images, image_names):
        h = pred_cache.image_hash(img)
        rec = pred_cache.load_record(cache_dir, cache_key, name, img_hash=h)
        if rec is None:
            return None
        records.append(rec)

    cxsmiles_results, carbon_results, smiles_results = [], [], []
    for rec, name, img in zip(records, image_names, original_images):
        mol_pred = rec.get("mol_pred") or {}
        repeat_units = rec.get("repeat_units")
        pos_variations = rec.get("position_variations")
        attachment_points = rec.get("attachment_points")
        cxsmi = convert_to_cxsmiles(
            mol_pred, repeat_units, pos_variations,
            attachment_points=attachment_points,
            expand_superatoms=expand_superatoms,
            b_as_element=b_as_element,
            prune_placeholders=prune_placeholders,
            connect_position_variations=connect_position_variations,
            include_occupied_ring_atoms=include_occupied_ring_atoms,
        )
        _sz = (img.shape[1], img.shape[0]) if img is not None and getattr(img, "ndim", 0) >= 2 else None
        carbon_dict = mol_pred_to_carbon_dict(
            mol_pred=mol_pred, repeat_units=repeat_units, position_variations=pos_variations,
            attachment_points=attachment_points, image_id=name,
            expand_position_variations=expand_position_variations,
            image_size=_sz,
        )
        cxsmiles_results.append(cxsmi)
        carbon_results.append(carbon_dict)
        smiles_results.append(mol_pred_to_smiles_record(cxsmi=cxsmi, carbon_dict=carbon_dict, image_id=name))

    print(f"[CACHE] Hit prediction cache for {len(records)} images (key={cache_key}), bypassed model inference.")
    return carbon_results, smiles_results, cxsmiles_results


# Backward compatibility alias
_try_build_from_cache = try_build_from_cache
