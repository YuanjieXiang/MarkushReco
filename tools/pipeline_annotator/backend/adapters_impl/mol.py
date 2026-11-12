"""Molecular Structure Recognition (OCSR) Adapter. Decoupled and powered by markushreco.api."""

from __future__ import annotations
import copy
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import cv2
import numpy as np

from markushreco.api import MolGraph, mark_crop_px, molgraph_to_cxsmiles, molgraph_to_smiles
from markushreco.chemistry.variations import frequency_variation, position_variation
from markushreco.chemistry.variations.fragment_filter import filter_noise_fragments as _filter_noise_fragments
from markushreco.core.constants import COMMON_CHEM_ABBREVIATIONS
from markushreco.pipeline.document.assembler import extract_r_symbols_from_cxsmiles
from markushreco.chemistry.variations.substituent_variation import apply_substituent_variations
from markushreco.pipeline.markush_pipeline import (
    _fix_ocsr_nc_misrecognition, _match_attach_polygons_to_terminal_carbons, _process_subscript_ocr,
)
from markushreco.chemistry.normalizers.pred_normalize import normalize_prediction
from .common import normalize_atom_dict
from .mol_batch import (
    execute_mol_batch, parse_bracket_and_attach_annotations, predict_scaffold_with_retries, unpad_atoms,
)
from ..gpu_memory import clean_gpu_memory

log = logging.getLogger(__name__)


def classify_molecule_role(m: Dict[str, Any]) -> str:
    """根据化学图特征精确区分三种结构角色：scaffold (母核骨架)、substituent (取代基) 或 general (一般结构)。"""
    atoms = m.get("atoms", [])
    cx = str(m.get("cxsmiles", "") or m.get("smiles", "") or "")

    # 1. 最高优先级：检查是否存在 Markush 结构 (取代基字符变量 / 重复次数异变 / 位置变异)
    has_markush = False
    for a in atoms:
        sym = str(a.get("symbol", "") or "").strip()
        lab = str(a.get("label", "") or "").strip()
        clean_sym = sym.strip("[]").strip()
        clean_lab = lab.strip("[]").strip()
        if a.get("is_r_group"):
            has_markush = True
            break
        if clean_sym in ("R", "X", "Y", "Z", "A", "B", "W", "Q", "Ar", "Het"):
            has_markush = True
            break
        if clean_lab and clean_lab not in COMMON_CHEM_ABBREVIATIONS and re.search(
            r'^(R\d*[a-z]?|X\d*|Y\d*|Z\d*|Ar\d*|Het\d*|Q\d*|W\d*|V\d*|[RXYZ]\'?)$', clean_lab, re.IGNORECASE
        ):
            has_markush = True
            break

    if not has_markush and cx:
        if extract_r_symbols_from_cxsmiles(cx):
            has_markush = True
    if not has_markush:
        if m.get("position_variations") and len(m["position_variations"]) > 0:
            has_markush = True
        elif any(b.get("type") in ("frequency", "repeat") or b.get("subscript") for b in m.get("brackets", [])):
            has_markush = True
        elif ",m:" in cx or "Sg:" in cx:
            has_markush = True
    if has_markush:
        return "scaffold"

    # 2. 次优先级：检查是否为取代基结构 (符号为 * 且 (Label 为 _AP / * 或无 Label))
    has_ap = False
    if atoms:
        for a in atoms:
            sym = str(a.get("symbol", "") or a.get("atom_symbol", "") or "").strip()
            lab = str(a.get("label", "") or a.get("text", "") or "").strip()
            clean_lab = lab.strip("[]").strip()
            if sym in ("*", "[*]"):
                if not clean_lab or clean_lab.upper() in ("*", "_AP", "AP") or re.match(r'^_?AP\d*$', clean_lab, re.IGNORECASE):
                    has_ap = True
                    break
            elif sym.upper() in ("_AP", "AP") or clean_lab.upper() in ("*", "_AP", "AP") or re.match(r'^_?AP\d*$', clean_lab, re.IGNORECASE):
                has_ap = True
                break
            elif a.get("is_attachment_point") or a.get("attachment_point"):
                if not clean_lab or clean_lab.upper() in ("*", "_AP", "AP") or re.match(r'^_?AP\d*$', clean_lab, re.IGNORECASE):
                    has_ap = True
                    break
    elif cx:
        if re.search(r'(?:_AP|\$attach|atomLabel:_AP|\|\*\|)', cx, re.IGNORECASE):
            has_ap = True

    if has_ap:
        heavy_count = sum(1 for a in atoms if str(a.get("symbol", "") or a.get("atom_symbol", "") or "").strip("[]") not in ("*", "H", "_AP", "AP", ""))
        if heavy_count < 15:
            return "substituent"
        return "general"
    return "general"


def _assign_scaffold_roles(mols: List[Dict[str, Any]]) -> None:
    """根据化学图特征精确分配三种角色：scaffold (母核骨架)、substituent (取代基结构) 或 general (一般结构)"""
    if not mols:
        return
    for m in mols:
        if m.get("role") and m.get("is_confirmed"):
            m["is_scaffold"] = (m["role"] == "scaffold")
            continue
        role = classify_molecule_role(m)
        m["role"] = role
        m["is_scaffold"] = (role == "scaffold")


class MolAdapter:
    """分子结构识别 (OCSR) 适配器 (基于 markushreco.api 解耦实现)"""

    def __init__(self):
        pass

    _unpad_atoms = staticmethod(unpad_atoms)

    def _predict_scaffold_with_retries(self, mol_rec: Any, crop_img: np.ndarray) -> Tuple[Dict[str, Any], str]:
        return predict_scaffold_with_retries(mol_rec, crop_img)

    def run(self, task_dir: Path, separator_data: Dict[str, Any]) -> Dict[str, Any]:
        results = self.run_batch([{"task_dir": task_dir, "separator_data": separator_data}])
        return results[0] if results else {
            "molecules": [], "is_confirmed": False, "has_scaffold": False,
            "status": "success", "warning": None,
        }

    def run_batch(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """真正工业级批处理接口：聚合多任务所有选区切片，单次批量调用 OCSR 与检测模型"""
        results = execute_mol_batch(items, self._postprocess_single_crop, self._predict_scaffold_with_retries)
        for res in results:
            _assign_scaffold_roles(res.get("molecules", []))
            has_scaff = any(m.get("is_scaffold") or m.get("role") == "scaffold" for m in res.get("molecules", []))
            res["has_scaffold"] = has_scaff
            if any(bool(m.get("atoms")) for m in res.get("molecules", [])) and res.get("status") == "failed":
                res["status"] = "success"
                res["warning"] = None
        return results

    def _postprocess_single_crop(
        self,
        crop_img: np.ndarray,
        crop_path: str,
        box: Dict[str, Any],
        idx: int,
        pred: Dict[str, Any],
        attempt_log: str,
        bracket_dets: Any,
        attach_dets: Any,
        text_dets: Any,
        unified_detector: Any,
        text_recognizer: Any,
    ) -> Dict[str, Any]:
        ch, cw = crop_img.shape[:2]
        brackets, pair_info, attach_polys = parse_bracket_and_attach_annotations(bracket_dets, attach_dets)

        # 核心质量闸门：骨架未识别出任何原子，绝不允许伪装成预测完成！
        atoms_raw = pred.get("atoms", [])
        if not atoms_raw:
            warn_msg = (
                f"Molecular crop ({Path(crop_path).name}) failed to extract chemical atoms (0 atoms, attempts: {attempt_log}). "
                f"Even with {len(brackets)} bracket(s) detected, it cannot be considered a valid molecule."
            )
            log.warning(f"MolAdapter: {warn_msg}")
            orig_bx = box.get("bbox")
            safe_bx = orig_bx if (isinstance(orig_bx, list) and len(orig_bx) == 4 and (orig_bx[2] > orig_bx[0] or orig_bx[3] > orig_bx[1])) else [0, 0, cw, ch]
            return {
                "mol_id": box.get("label", f"MOL_{idx:02d}"),
                "crop_path": crop_path,
                "bbox": safe_bx,
                "crop_box": safe_bx,
                "atoms": [],
                "bonds": [],
                "brackets": brackets,
                "position_variations": [],
                "smiles": "",
                "cxsmiles": "",
                "score": 0.0,
                "status": "failed_no_atoms",
                "has_scaffold": False,
                "warning": warn_msg,
                "role": "scaffold",
                "is_scaffold": False,
            }

        try:
            mol_pred, _ = normalize_prediction(
                copy.deepcopy(pred), image_shape=(ch, cw), dedup=True, normalize_h=True, normalize_chiral=True
            )
            mol_pred = _fix_ocsr_nc_misrecognition(mol_pred)

            # 1. 提取位置可变片段 (保证 candidate_atoms 稳定非空)
            pos_variations = position_variation.extract_position_variations(crop_img, mol_pred)

            # 2. 噪声片段过滤 (同步重映射可变基团索引)
            mol_pred, pos_variations, _ = _filter_noise_fragments(mol_pred, pos_variations)

            # 3. 提取重复单元
            repeat_units = frequency_variation.extract_repeat_units(
                crop_img, mol_pred, pair_info, position_variations=pos_variations
            )
            # 4. 括号下标 OCR
            repeat_units = _process_subscript_ocr(
                crop_img, pair_info, repeat_units, text_recognizer, early_ocr_map=None
            )
            # 5. 取代基 OCR 修正
            if unified_detector and text_recognizer:
                mol_pred, _ = apply_substituent_variations(
                    crop_img, mol_pred, unified_detector, text_recognizer,
                    return_debug=True, repeat_units=repeat_units,
                    position_variations=pos_variations, repair_mode="competitive",
                    text_det_result=text_dets,
                )
            # 6. 附着点匹配
            attachment_points = _match_attach_polygons_to_terminal_carbons(
                polygons=attach_polys, mol_pred=mol_pred, image_shape=(ch, cw)
            )
            for ap in attachment_points:
                a_idx = ap.get("atom_idx")
                if a_idx is not None and a_idx < len(mol_pred.get("atoms", [])):
                    if not mol_pred["atoms"][a_idx].get("ocr_overridden"):
                        mol_pred["atoms"][a_idx]["atom_symbol"] = "*"
                        mol_pred["atoms"][a_idx]["label"] = "_AP"
                        mol_pred["atoms"][a_idx]["attachment_point"] = True
            for a_item in mol_pred.get("atoms", []):
                s_val = str(a_item.get("atom_symbol", a_item.get("symbol", "")) or "").strip()
                l_val = str(a_item.get("label", "") or "").strip()
                if (s_val in ("*", "[*]", "_AP", "[_AP]") and (not l_val or l_val in ("*", "[*]", "_AP", "[_AP]", "AP"))) or l_val in ("*", "[*]", "_AP", "[_AP]"):
                    a_item["atom_symbol"] = "*"
                    a_item["symbol"] = "*"
                    a_item["label"] = "_AP"
                    a_item["attachment_point"] = True
            # 7. 确保 candidate_atoms 稳定计算并持久化
            if pos_variations:
                for pv in pos_variations:
                    if not pv.get("candidate_atoms"):
                        pv["candidate_atoms"] = position_variation.calculate_ring_vacancies(
                            mol_pred.get("atoms", []), mol_pred.get("bonds", []),
                            pv.get("ring_atoms", []), pv.get("branch_nodes", []),
                        )
            # 7.5 剪除环内冗余占位碳原子，将虚线直接连接到真实可变取代基根原子
            if pos_variations:
                mol_pred["atoms"], mol_pred["bonds"], pos_variations, brackets, repeat_units = (
                    position_variation.prune_position_variation_placeholders(
                        mol_pred.get("atoms", []),
                        mol_pred.get("bonds", []),
                        pos_variations,
                        brackets=brackets,
                        repeat_units=repeat_units,
                    )
                )

            # 8. 构建标准解耦 MolGraph
            graph = MolGraph.from_pred(
                pred=mol_pred, image_shape=(ch, cw), brackets=brackets,
                position_variations=pos_variations, repeat_units=repeat_units,
                metadata={"crop_path": crop_path, "box": box},
            )
            # 9. 通过格式转换器生成 CXSMILES 与 SMILES
            cxsmiles = molgraph_to_cxsmiles(graph, expand_superatoms=False)
            smiles = molgraph_to_smiles(graph) or cxsmiles
            # 组装返回前端/存储契约字典
            atoms_list = [a.to_dict() for a in graph.atoms]
            for a_dict in atoms_list:
                normalize_atom_dict(a_dict)
            bonds_list = [b.to_dict() for b in graph.bonds]
            brackets_list = [br.to_dict() for br in graph.brackets]
            pv_list = [pv.to_dict() for pv in graph.position_variations]
            ru_list = [ru.to_dict() for ru in graph.repeat_units]
            orig_bx = box.get("bbox")
            safe_bx = orig_bx if (isinstance(orig_bx, list) and len(orig_bx) == 4 and (orig_bx[2] > orig_bx[0] or orig_bx[3] > orig_bx[1])) else [0, 0, cw, ch]
            out_mol = {
                "mol_id": box.get("label", f"MOL_{idx:02d}"), "crop_path": crop_path,
                "bbox": safe_bx, "crop_box": safe_bx, "atoms": atoms_list,
                "bonds": bonds_list, "brackets": brackets_list,
                "position_variations": pv_list, "repeat_units": ru_list, "smiles": smiles, "cxsmiles": cxsmiles,
                "score": float(box.get("score", 1.0)), "status": "success", "warning": None,
            }
            mark_crop_px(out_mol)
            computed_role = classify_molecule_role(out_mol)
            out_mol["role"] = computed_role
            out_mol["is_scaffold"] = (computed_role == "scaffold")
            out_mol["has_scaffold"] = (computed_role == "scaffold")
            return out_mol
        except Exception as e:
            log.exception(f"OCSR recognition error on crop {crop_path}: {e}")
            orig_bx = box.get("bbox")
            safe_bx = orig_bx if (isinstance(orig_bx, list) and len(orig_bx) == 4 and (orig_bx[2] > orig_bx[0] or orig_bx[3] > orig_bx[1])) else [0, 0, cw, ch]
            return mark_crop_px({
                "mol_id": box.get("label", f"MOL_{idx:02d}"), "crop_path": crop_path,
                "bbox": safe_bx, "crop_box": safe_bx, "atoms": [], "bonds": [],
                "brackets": [], "position_variations": [], "repeat_units": [], "smiles": "", "cxsmiles": "",
                "score": 0.0, "status": "error", "has_scaffold": False,
                "warning": f"OCSR recognition error: {str(e)}", "role": "general", "is_scaffold": False,
            })
