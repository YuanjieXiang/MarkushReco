"""Molecular Structure Recognition Models (OCSR).

Architecture:
- BaseRecognitionModel: Abstract base class defining the OCSR contract (in markushreco.vision.models.common).
- MolScribeMarkushEngine: Production engine specialized for MolScribe / Swin-Transformer (fine-tuned for Markush).
- MolRecognition: Facade factory delegating to registered recognition engines (defaults to MolScribeMarkushEngine).
"""

import logging
import sys
from pathlib import Path
from typing import Dict, Any, List, Union, Optional

import numpy as np
import torch
from PIL import Image

from .common import BaseRecognitionModel, ModelConfig
from .registry import register_recognition_model, get_recognition_model_cls

logger = logging.getLogger(__name__)


from markushreco.vision.adapters.molscribe import (
    adapt_molscribe_prediction,
    cropwhite_box,
    undo_crop_white,
)

# Backward-compatible aliases
_cropwhite_box = cropwhite_box
_undo_crop_white = undo_crop_white


@register_recognition_model("molscribe", "molscribe_markush")
class MolScribeMarkushEngine(BaseRecognitionModel):
    """Dedicated Markush molecular topology recognition engine (MolScribe / Swin-Transformer).

    Natively predicts connection points [*], attachment points, and pixel-accurate atom-bond topology.
    """

    DEFAULT_PAD = 5

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        self.model = None

    @classmethod
    def load_model(cls, config: ModelConfig) -> "MolScribeMarkushEngine":
        instance = cls(config)
        try:
            from molscribe import MolScribe
        except ImportError:
            from markushreco.core.utils.dependency_resolver import ensure_molscribe_available
            ensure_molscribe_available(required=True)
            from molscribe import MolScribe

        device_obj = torch.device(config.device)
        logger.info("Loading MolScribe-Markush model from %s on %s...", config.model_path, config.device)
        instance.model = MolScribe(config.model_path, device_obj)
        instance.is_ready = True
        logger.info("MolScribe-Markush loaded successfully.")
        return instance

    def predict(self, images: List[Union[str, Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        super().predict(images)
        if not images:
            return []

        batch_size = kwargs.pop('batch_size', 16)
        bond_masks = kwargs.pop('bond_masks', None)

        text_anchors = kwargs.pop('text_anchors', None)

        processed_images = [self._preprocess(img) for img in images]

        predict_kwargs = dict(batch_size=batch_size, **kwargs)
        predict_kwargs["return_atoms_bonds"] = True

        use_amp = bool(
            getattr(self.config, "use_fp16", False)
            and torch.cuda.is_available()
            and "cuda" in str(self.config.device).lower()
        )

        try:
            with torch.cuda.amp.autocast(enabled=use_amp):
                results = self.model.predict_images(processed_images, **predict_kwargs)
        except Exception as e:
            logger.error("MolScribe prediction error: %s", e)
            return [{'atoms': [], 'bonds': [], 'smiles': '', 'error': str(e)} for _ in images]

        # Backbone alignment (if bond_masks provided)
        if bond_masks is not None:
            try:
                from markushreco.chemistry.normalizers.skeleton_aligner import SkeletonAligner
                aligner = SkeletonAligner(num_samples_per_bond=10)
                for i, output in enumerate(results):
                    atoms = output.get('atoms', [])
                    bonds = output.get('bonds', [])
                    current_mask = bond_masks[i]
                    current_anchors = text_anchors[i] if text_anchors else None
                    try:
                        results[i]['atoms'] = aligner.align(atoms, bonds, current_mask, text_anchors=current_anchors)
                    except Exception as align_e:
                        logger.warning("SkeletonAlign failed for image %d: %s", i, align_e)
                        results[i]['atoms'] = atoms
            except ImportError:
                logger.debug("SkeletonAligner not available. Skipping skeleton alignment.")

        # Clean isolated fragment atoms
        for i, output in enumerate(results):
            results[i] = self.clean_isolated_fragments(output)

        # Fix stereobond direction (chiral carbon as source) and reverse-generate consistent SMILES
        for i, output in enumerate(results):
            results[i] = self.align_stereo_bonds_and_smiles(output)

        # Unified MolScribe adapter and postprocessing pipeline
        for i, output in enumerate(results):
            results[i] = adapt_molscribe_prediction(
                output,
                img_rgb=processed_images[i] if bond_masks is None else None,
                pad=self.DEFAULT_PAD,
            )

        return results

    @staticmethod
    def align_stereo_bonds_and_smiles(output: Dict[str, Any]) -> Dict[str, Any]:
        """Correct stereobond direction (chiral carbon as tip) and generate self-consistent chiral SMILES."""
        atoms = output.get('atoms', [])
        bonds = output.get('bonds', [])
        if not atoms or not bonds:
            return output

        # 1. Compute node degrees
        degrees: Dict[int, int] = {}
        for b in bonds:
            for ep in b.get('endpoint_atoms', ()):
                try:
                    ep_int = int(ep)
                    degrees[ep_int] = degrees.get(ep_int, 0) + 1
                except (TypeError, ValueError) as e:
                    logger.debug("Endpoint parsing skipped for %r: %s", ep, e)

        has_stereo = False
        new_bonds = []
        for b in bonds:
            b_copy = dict(b)
            btype = str(b.get('bond_type', 'single')).lower()
            if 'wedge' in btype or 'hash' in btype:
                has_stereo = True
                ep = b.get('endpoint_atoms')
                if ep and len(ep) >= 2:
                    try:
                        u, v = int(ep[0]), int(ep[1])
                        if 0 <= u < len(atoms) and 0 <= v < len(atoms):
                            sym_u = str(atoms[u].get('atom_symbol', '')).strip('[]')
                            sym_v = str(atoms[v].get('atom_symbol', '')).strip('[]')
                            u_is_c = (sym_u in ('C', 'c'))
                            v_is_c = (sym_v in ('C', 'c'))
                            deg_u = degrees.get(u, 0)
                            deg_v = degrees.get(v, 0)

                            # Determine if chiral center is at v (rather than current source u):
                            # (1) u is heteroatom and v is carbon
                            # (2) both are carbon, but u is low-degree terminal and v is high-degree backbone carbon
                            flip = False
                            if not u_is_c and v_is_c:
                                flip = True
                            elif u_is_c and v_is_c and deg_v > deg_u and deg_u <= 1:
                                flip = True

                            if flip:
                                b_copy['endpoint_atoms'] = (v, u)
                                # Invert bond type on source swap (complementary 11 - bondStereo reading)
                                if 'solid' in btype or btype == 'wedge':
                                    b_copy['bond_type'] = 'dashed wedge'
                                else:
                                    b_copy['bond_type'] = 'solid wedge'
                    except Exception as e:
                        logger.debug("Stereo bond inversion skipped: %s", e)
            new_bonds.append(b_copy)

        output['bonds'] = new_bonds

        # 2. If stereobonds present, reverse-generate self-consistent chiral SMILES
        if has_stereo:
            try:
                recon_smi = MolScribeMarkushEngine._graph_to_stereo_smiles(atoms, new_bonds)
                if recon_smi:
                    output['smiles'] = recon_smi
            except Exception as e:
                logger.debug("Failed to reconstruct stereo smiles from graph: %s", e)

        return output

    @staticmethod
    def _graph_to_stereo_smiles(atoms: List[Dict[str, Any]], bonds: List[Dict[str, Any]]) -> str:
        """Deterministically generate chiral SMILES from corrected graph (atoms + coords + directed bonds)."""
        from rdkit import Chem

        mol = Chem.RWMol()
        for a in atoms:
            sym = str(a.get('atom_symbol', 'C'))
            if sym in ('*', 'R', '_AP') or sym.startswith('R') or sym.startswith('['):
                atom = Chem.Atom('*')
                atom.SetProp('atomLabel', sym)
            else:
                try:
                    atom = Chem.Atom(sym)
                except Exception:
                    atom = Chem.Atom('*')
                    atom.SetProp('atomLabel', sym)
            mol.AddAtom(atom)

        conf = Chem.Conformer(len(atoms))
        for i, a in enumerate(atoms):
            conf.SetAtomPosition(i, (float(a.get('x', 0.0)) * 10.0, (1.0 - float(a.get('y', 0.0))) * 10.0, 0.0))
        mol.AddConformer(conf)

        for b in bonds:
            ep = b.get('endpoint_atoms')
            if not ep or len(ep) < 2:
                continue
            u, v = int(ep[0]), int(ep[1])
            if u < 0 or v < 0 or u >= len(atoms) or v >= len(atoms) or u == v:
                continue
            btype = str(b.get('bond_type', 'single')).lower()
            if btype == 'double':
                mol.AddBond(u, v, Chem.BondType.DOUBLE)
            elif btype == 'triple':
                mol.AddBond(u, v, Chem.BondType.TRIPLE)
            elif btype == 'aromatic':
                mol.AddBond(u, v, Chem.BondType.AROMATIC)
            else:
                mol.AddBond(u, v, Chem.BondType.SINGLE)
                b_obj = mol.GetBondBetweenAtoms(u, v)
                if b_obj is not None:
                    if 'solid' in btype or btype == 'wedge':
                        b_obj.SetBondDir(Chem.BondDir.BEGINWEDGE)
                    elif 'dash' in btype or 'hash' in btype:
                        b_obj.SetBondDir(Chem.BondDir.BEGINDASH)

        Chem.SanitizeMol(mol, sanitizeOps=Chem.SANITIZE_ALL ^ Chem.SANITIZE_KEKULIZE ^ Chem.SANITIZE_SETAROMATICITY)
        Chem.AssignChiralTypesFromBondDirs(mol)
        Chem.AssignStereochemistry(mol, force=True)
        return Chem.MolToSmiles(mol)

    def release(self):
        if hasattr(self, 'model') and self.model is not None:
            del self.model
            self.model = None
        super().release()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


class MolRecognition(BaseRecognitionModel):
    """Unified molecular structure recognition facade factory (MolRecognition).

    Follows dependency inversion and factory patterns:
    Callers invoke MolRecognition.load_model(config); internally dispatches
    via registry to concrete BaseRecognitionModel subclass (defaults to MolScribeMarkushEngine).
    """

    @classmethod
    def load_model(cls, config: ModelConfig) -> BaseRecognitionModel:
        model_name = (config.model_name or "molscribe").lower()
        engine_cls = get_recognition_model_cls(model_name)
        if engine_cls is None:
            logger.warning(
                "Recognition engine '%s' not registered, falling back to MolScribeMarkushEngine",
                model_name,
            )
            engine_cls = MolScribeMarkushEngine
        return engine_cls.load_model(config)

    def predict(self, images: List[Union[str, Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        raise NotImplementedError("MolRecognition is a factory facade; obtain concrete engine via load_model().")


# Export commonly used concrete engine classes
MolScribeMarkush = MolScribeMarkushEngine