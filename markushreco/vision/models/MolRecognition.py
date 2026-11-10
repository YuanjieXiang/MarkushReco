"""Molecular Structure Recognition Models (OCSR).

Architecture:
- BaseRecognitionModel: Abstract base class defining the OCSR contract (in markushreco.vision.models.common).
- MolScribeMarkushEngine: Production engine specialized for MolScribe / Swin-Transformer (fine-tuned for Markush).
- MolRecognition: Facade factory delegating to registered recognition engines (defaults to MolScribeMarkushEngine).
"""

import logging
import sys
import threading
from pathlib import Path
from typing import Dict, Any, List, Union, Optional

import numpy as np
import torch
from PIL import Image

from .common import BaseRecognitionModel, ModelConfig
from .registry import register_recognition_model, get_recognition_model_cls

logger = logging.getLogger(__name__)
_MOL_REC_LOCK = threading.RLock()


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
            with _MOL_REC_LOCK:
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

        # 1. 查找已知手性中心 (优先使用模型原生预测带 '@' 的原子，如 [C@H], [C@@])
        chiral_centers = {i for i, a in enumerate(atoms) if '@' in str(a.get('atom_symbol', ''))}

        # 兜底：若原子符号未标注 '@'，通过 RDKit 拓扑候选手性中心识别
        if not chiral_centers:
            try:
                from rdkit import Chem
                mol_tmp = Chem.RWMol()
                for a in atoms:
                    sym = str(a.get('atom_symbol', 'C')).strip('[]')
                    mol_tmp.AddAtom(Chem.Atom(sym if sym in ('C', 'N', 'O', 'S', 'P', 'F', 'Cl', 'Br', 'I') else 'C'))
                order_map = {
                    1: Chem.BondType.SINGLE,
                    2: Chem.BondType.DOUBLE,
                    3: Chem.BondType.TRIPLE,
                    4: Chem.BondType.AROMATIC,
                }
                for b in bonds:
                    ep = b.get('endpoint_atoms')
                    if ep and len(ep) >= 2:
                        u, v = int(ep[0]), int(ep[1])
                        if 0 <= u < len(atoms) and 0 <= v < len(atoms) and u != v and mol_tmp.GetBondBetweenAtoms(u, v) is None:
                            order = b.get('order') or b.get('type') or 1
                            if isinstance(order, str):
                                order = 2 if 'double' in order else (3 if 'triple' in order else 1)
                            btype = order_map.get(order, Chem.BondType.SINGLE)
                            mol_tmp.AddBond(u, v, btype)
                Chem.SanitizeMol(mol_tmp, sanitizeOps=Chem.SANITIZE_ALL ^ Chem.SANITIZE_KEKULIZE ^ Chem.SANITIZE_SETAROMATICITY)
                centers = Chem.FindMolChiralCenters(mol_tmp, includeUnassigned=True)
                chiral_centers = {idx for idx, _ in centers}
            except Exception as e:
                logger.debug("Topological chiral center detection fallback skipped: %s", e)

        # 2. 统计节点度数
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
                            # 若手性中心在 v 端且 u 不是手性中心，说明反向，需调整尖端为 v (endpoint 0) 并恢复真实键型
                            flip = False
                            if v in chiral_centers and u not in chiral_centers:
                                flip = True
                            elif not chiral_centers and degrees.get(v, 0) > degrees.get(u, 0) and degrees.get(u, 0) <= 1:
                                flip = True

                            if flip:
                                b_copy['endpoint_atoms'] = tuple((v, u)) if isinstance(ep, tuple) else [v, u]
                                if 'u' in b_copy:
                                    b_copy['u'] = v
                                if 'v' in b_copy:
                                    b_copy['v'] = u
                                if 'atom1' in b_copy:
                                    b_copy['atom1'] = v
                                if 'atom2' in b_copy:
                                    b_copy['atom2'] = u
                                # 仅在反向读取时同步翻转互补键型 (11 - bondStereo)
                                if 'solid' in btype or btype == 'wedge':
                                    b_copy['bond_type'] = 'dashed wedge'
                                    if 'type' in b_copy:
                                        b_copy['type'] = 6
                                    if 'order' in b_copy:
                                        b_copy['order'] = 6
                                else:
                                    b_copy['bond_type'] = 'solid wedge'
                                    if 'type' in b_copy:
                                        b_copy['type'] = 5
                                    if 'order' in b_copy:
                                        b_copy['order'] = 5
                    except Exception as e:
                        logger.debug("Stereo bond orientation skipped: %s", e)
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