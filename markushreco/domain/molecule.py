# -*- coding: utf-8 -*-
"""Unified Rich Domain Entity: MarkushMolecule.

Unifies dictionary payloads, Pydantic schemas (MolGraph), RDKit Mols, and benchmark representations.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

from markushreco.core.constants import is_markush_rgroup_label
from .helpers import normalize_entity_list, parse_topology_from_cxsmiles, recompute_pruned_cxsmiles

logger = logging.getLogger(__name__)


@dataclass
class MarkushMolecule:
    """Unified Rich Domain Entity for Markush and Generic Molecular Structures."""

    atoms: List[Dict[str, Any]] = field(default_factory=list)
    bonds: List[Dict[str, Any]] = field(default_factory=list)
    cxsmiles: str = ""
    smiles: str = ""
    repeat_units: List[Dict[str, Any]] = field(default_factory=list)
    position_variations: List[Dict[str, Any]] = field(default_factory=list)
    attachment_points: List[Dict[str, Any]] = field(default_factory=list)
    substituents: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    brackets: List[Dict[str, Any]] = field(default_factory=list)
    image_size: Optional[Tuple[int, int]] = None

    def __post_init__(self) -> None:
        """Normalize internal structures to plain dictionary representations and sync SMILES."""
        self.atoms = normalize_entity_list(self.atoms)
        self.bonds = normalize_entity_list(self.bonds)
        self.repeat_units = normalize_entity_list(self.repeat_units)
        self.position_variations = normalize_entity_list(self.position_variations)
        self.brackets = normalize_entity_list(self.brackets)
        self.attachment_points = normalize_entity_list(self.attachment_points)
        if self.cxsmiles and not self.smiles:
            self.smiles = self.cxsmiles.split("|")[0].strip() if "|" in self.cxsmiles else self.cxsmiles.strip()
        elif self.smiles and not self.cxsmiles:
            self.cxsmiles = self.smiles

    @property
    def num_atoms(self) -> int:
        """Return the number of atoms in the molecule."""
        return len(self.atoms)

    @property
    def num_bonds(self) -> int:
        """Return the number of bonds in the molecule."""
        return len(self.bonds)

    def is_markush(self) -> bool:
        """Determine whether the molecule contains Markush topological features."""
        if bool(self.position_variations) or bool(self.repeat_units) or bool(self.attachment_points) or bool(self.substituents):
            return True
        if bool(self.brackets) or (self.cxsmiles and "|" in self.cxsmiles):
            return True
        for a in self.atoms:
            if a.get("is_attachment_point") or a.get("is_attachment") or a.get("attachment_point") or a.get("is_variable"):
                return True
            sym = str(a.get("symbol") or a.get("atom_symbol") or "").strip()
            lbl = str(a.get("label") or "").strip()
            if sym in ("*", "[*]", "_AP", "[_AP]", "AP") or lbl in ("*", "[*]", "_AP", "[_AP]", "AP"):
                return True
            if is_markush_rgroup_label(sym) or is_markush_rgroup_label(lbl):
                return True
        return False

    def to_dict(self) -> Dict[str, Any]:
        """Export to standardized MolPredDict format dictionary."""
        d: Dict[str, Any] = {
            "atoms": copy.deepcopy(self.atoms), "bonds": copy.deepcopy(self.bonds),
            "smiles": self.smiles, "cxsmiles": self.cxsmiles,
            "repeat_units": copy.deepcopy(self.repeat_units),
            "position_variations": copy.deepcopy(self.position_variations),
            "attachment_points": copy.deepcopy(self.attachment_points),
            "substituents": copy.deepcopy(self.substituents),
            "confidence": self.confidence, "metadata": copy.deepcopy(self.metadata),
        }
        if self.brackets:
            d["brackets"] = copy.deepcopy(self.brackets)
        if self.image_size is not None:
            d["image_size"] = self.image_size
        return d

    def to_rdkit(self, sanitize: bool = True) -> Optional[Any]:
        """Convert to RDKit Mol object with CXSMILES and sanitization fallback."""
        smi = self.cxsmiles or self.smiles
        if not smi:
            return None
        try:
            from rdkit import Chem
            p = Chem.SmilesParserParams()
            p.strictCXSMILES, p.sanitize = False, sanitize
            mol = Chem.MolFromSmiles(smi, p)
            if mol is None:
                mol = Chem.MolFromSmiles(smi, sanitize=sanitize)
            if mol is None and "|" in smi:
                base_smi = smi.split("|")[0].strip()
                if base_smi:
                    mol = Chem.MolFromSmiles(base_smi, sanitize=sanitize)
            return mol
        except Exception as e:
            logger.debug("MarkushMolecule.to_rdkit failed for %r: %s", smi, e)
            return None

    def to_molgraph(self) -> Any:
        """Convert to markushreco.api.schema.MolGraph instance."""
        from markushreco.api.schema import MolGraph
        meta = copy.deepcopy(self.metadata)
        meta["confidence"] = self.confidence
        if self.cxsmiles: meta["cxsmiles"] = self.cxsmiles
        if self.smiles: meta["smiles"] = self.smiles
        if self.substituents: meta["substituents"] = copy.deepcopy(self.substituents)
        if self.attachment_points: meta["attachment_points"] = copy.deepcopy(self.attachment_points)
        return MolGraph.from_dict({
            "atoms": copy.deepcopy(self.atoms), "bonds": copy.deepcopy(self.bonds),
            "brackets": copy.deepcopy(self.brackets),
            "position_variations": copy.deepcopy(self.position_variations),
            "repeat_units": copy.deepcopy(self.repeat_units),
            "image_size": list(self.image_size) if self.image_size else None,
            "metadata": meta,
        })

    def to_pred(self, normalized_coords: bool = True) -> Dict[str, Any]:
        """Export molecular graph to standard prediction dictionary format."""
        return self.to_molgraph().to_pred(normalized_coords=normalized_coords)

    def to_carbon_graph(self) -> Dict[str, Any]:
        """Convert to MolRecBench CARBON topology dictionary using converter."""
        return self.to_molgraph().to_carbon_graph()

    def visualize_overlay(
        self,
        image: Union[np.ndarray, Any],
        alpha: float = 0.70,
        **kwargs: Any,
    ) -> np.ndarray:
        """Render molecular graph overlay on base image (Mode 1: build_stage_gallery Col 4)."""
        return self.to_molgraph().visualize_overlay(image, alpha=alpha, **kwargs)

    def visualize_real_coords(
        self,
        size: Tuple[int, int] = (650, 650),
        output_format: str = "pil",
        save_path: Optional[Union[str, Path]] = None,
        **kwargs: Any,
    ) -> Any:
        """Render molecule on clean white canvas preserving real coordinates (Mode 2: build_stage_gallery Col 5)."""
        return self.to_molgraph().visualize_real_coords(
            size=size, output_format=output_format, save_path=save_path, **kwargs
        )

    def visualize_standard_2d(
        self,
        size: Tuple[int, int] = (650, 650),
        output_format: str = "pil",
        save_path: Optional[Union[str, Path]] = None,
        **kwargs: Any,
    ) -> Any:
        """Render molecule in textbook standard 2D layout (Mode 3: build_stage_gallery Col 2/3)."""
        return self.to_molgraph().visualize_standard_2d(
            size=size, output_format=output_format, save_path=save_path, **kwargs
        )

    def to_molrecbench(
        self,
        image_id: str = "",
        expand_position_variations: bool = True,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Export to MolRecBench format (carbon_dict, smiles_record)."""
        from markushreco.pipeline.formatters import format_to_molrecbench
        mol_pred: Dict[str, Any] = {"atoms": copy.deepcopy(self.atoms), "bonds": copy.deepcopy(self.bonds)}
        if self.image_size:
            mol_pred["image_size"] = self.image_size
        return format_to_molrecbench(
            mol_pred=mol_pred,
            repeat_units=self.repeat_units,
            pos_variations=self.position_variations,
            attachment_points=self.attachment_points,
            image_id=image_id,
            cxsmi=self.cxsmiles or self.smiles,
            expand_position_variations=expand_position_variations,
            image_size=self.image_size,
        )

    def draw_svg(self, size: Tuple[int, int] = (400, 400)) -> str:
        """Generate high-quality SVG vector graphic depiction."""
        try:
            from markushreco.chemistry.visualization.depict_engine import render_markush_structure
            inp = self.to_dict() if (self.atoms and self.bonds) else (self.cxsmiles or self.smiles)
            if not inp:
                return ""
            return str(render_markush_structure(inp, size=size, output_format="svg"))
        except Exception:
            try:
                from markushreco.chemistry.depict import render_2d_svg
                return render_2d_svg(self.cxsmiles or self.smiles or self.to_rdkit(sanitize=False), size=size)
            except Exception:
                return ""

    def prune_placeholders(self) -> "MarkushMolecule":
        """Prune in-ring placeholder carbon atoms if position variations are present."""
        if not self.position_variations or not self.atoms:
            return copy.deepcopy(self)

        from markushreco.chemistry.variations.position_variation_prune import prune_position_variation_placeholders
        atoms_c, bonds_c = copy.deepcopy(self.atoms), copy.deepcopy(self.bonds)
        pv_c, ru_c = copy.deepcopy(self.position_variations), copy.deepcopy(self.repeat_units)
        ap_c, br_c = copy.deepcopy(self.attachment_points), copy.deepcopy(self.brackets)

        try:
            res = prune_position_variation_placeholders(
                atoms_c, bonds_c, pv_c, brackets=br_c, repeat_units=ru_c, attachment_points=ap_c,
            )
            new_atoms, new_bonds, new_pv = res[0], res[1], res[2]
            new_br = res[3] if len(res) > 3 else br_c
            new_ru = res[4] if len(res) > 4 else ru_c
        except Exception as e:
            logger.debug("prune_placeholders failed: %s; returning deepcopy", e)
            return copy.deepcopy(self)

        new_cx = recompute_pruned_cxsmiles(new_atoms, new_bonds, new_ru, new_pv, ap_c, self.cxsmiles)
        return MarkushMolecule(
            atoms=new_atoms, bonds=new_bonds, cxsmiles=new_cx or self.cxsmiles,
            smiles=new_cx.split("|")[0].strip() if "|" in new_cx else (self.smiles or new_cx),
            repeat_units=new_ru, position_variations=new_pv, attachment_points=ap_c,
            substituents=copy.deepcopy(self.substituents), confidence=self.confidence,
            metadata=copy.deepcopy(self.metadata), brackets=new_br, image_size=self.image_size,
        )

    def validate_invariants(self) -> Any:
        """Run chemical invariant validation on this molecule."""
        from markushreco.chemistry.guards import ChemicalInvariantGuard

        return ChemicalInvariantGuard().validate(self)

    def repair_invariants(self) -> "MarkushMolecule":
        """Apply heuristic chemical invariant sanitization and repair."""
        from markushreco.chemistry.guards import ChemicalInvariantGuard

        return ChemicalInvariantGuard().sanitize_and_repair(self)

    @classmethod
    def from_prediction_dict(
        cls,
        pred_dict: Dict[str, Any],
        cxsmiles: str = "",
        **kwargs: Any,
    ) -> "MarkushMolecule":
        """Construct MarkushMolecule from prediction dictionary and optional overrides."""
        atoms = kwargs.get("atoms", pred_dict.get("atoms", []))
        bonds = kwargs.get("bonds", pred_dict.get("bonds", []))
        cxsmi = cxsmiles or kwargs.get("cxsmiles", pred_dict.get("cxsmiles", ""))
        smi = kwargs.get("smiles", pred_dict.get("smiles", ""))
        ru = kwargs.get("repeat_units", pred_dict.get("repeat_units", []))
        pv = kwargs.get("position_variations", pred_dict.get("position_variations", []))
        ap = kwargs.get("attachment_points", pred_dict.get("attachment_points", []))
        subst = kwargs.get("substituents", pred_dict.get("substituents", {}))
        conf = float(kwargs.get("confidence", pred_dict.get("confidence", 1.0)))
        brackets = kwargs.get("brackets", pred_dict.get("brackets", []))
        image_size = kwargs.get("image_size", pred_dict.get("image_size", None))

        meta = dict(pred_dict.get("metadata", {}))
        meta.update(kwargs.get("metadata", {}))
        for k, v in pred_dict.items():
            if k not in (
                "atoms", "bonds", "cxsmiles", "smiles", "repeat_units",
                "position_variations", "attachment_points", "substituents",
                "confidence", "brackets", "image_size", "metadata",
            ):
                meta[k] = v

        return cls(
            atoms=copy.deepcopy(atoms), bonds=copy.deepcopy(bonds), cxsmiles=cxsmi, smiles=smi,
            repeat_units=copy.deepcopy(ru), position_variations=copy.deepcopy(pv),
            attachment_points=copy.deepcopy(ap), substituents=copy.deepcopy(subst),
            confidence=conf, metadata=meta, brackets=copy.deepcopy(brackets),
            image_size=tuple(image_size) if image_size else None,
        )

    @classmethod
    def from_molgraph(cls, graph: Any) -> "MarkushMolecule":
        """Construct MarkushMolecule directly from MolGraph schema instance."""
        g_dict = graph.to_dict() if hasattr(graph, "to_dict") else dict(graph)
        meta = dict(g_dict.get("metadata", {}))
        cxsmi = meta.pop("cxsmiles", "") or getattr(graph, "cxsmiles", "")
        smi = meta.pop("smiles", "") or getattr(graph, "smiles", "")
        conf = float(meta.pop("confidence", 1.0))
        ap = meta.pop("attachment_points", [])
        subst = meta.pop("substituents", {})

        return cls(
            atoms=g_dict.get("atoms", []), bonds=g_dict.get("bonds", []), cxsmiles=cxsmi, smiles=smi,
            repeat_units=g_dict.get("repeat_units", []), position_variations=g_dict.get("position_variations", []),
            attachment_points=ap, substituents=subst, confidence=conf, metadata=meta,
            brackets=g_dict.get("brackets", []),
            image_size=tuple(g_dict["image_size"]) if g_dict.get("image_size") else None,
        )

    @classmethod
    def from_cxsmiles(cls, cxsmiles: str, **kwargs: Any) -> "MarkushMolecule":
        """Construct MarkushMolecule from CXSMILES string."""
        cxsmi = str(cxsmiles).strip() if cxsmiles else ""
        smi = kwargs.get("smiles", "") or (cxsmi.split("|")[0].strip() if "|" in cxsmi else cxsmi)
        atoms, bonds, pv = kwargs.get("atoms", []), kwargs.get("bonds", []), kwargs.get("position_variations", [])
        if not atoms and cxsmi:
            parsed_atoms, parsed_bonds, parsed_pv = parse_topology_from_cxsmiles(cxsmi, smi)
            atoms, bonds = parsed_atoms, parsed_bonds
            if not pv: pv = parsed_pv
        elif not pv and cxsmi and "|" in cxsmi:
            _, _, parsed_pv = parse_topology_from_cxsmiles(cxsmi, smi)
            pv = parsed_pv

        return cls(
            atoms=atoms, bonds=bonds, cxsmiles=cxsmi, smiles=smi,
            repeat_units=kwargs.get("repeat_units", []), position_variations=pv,
            attachment_points=kwargs.get("attachment_points", []),
            substituents=kwargs.get("substituents", {}), confidence=float(kwargs.get("confidence", 1.0)),
            metadata=dict(kwargs.get("metadata", {})), brackets=kwargs.get("brackets", []),
            image_size=kwargs.get("image_size", None),
        )


__all__ = ["MarkushMolecule"]
