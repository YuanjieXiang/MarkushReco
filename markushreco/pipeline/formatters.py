"""Markush 结果格式化与封装模块 (Formatters).

负责将后处理产生的分子拓扑结构 (mol_pred, repeat_units, position_variations, attachment_points)
格式化为各种目标表示与数据载荷:
- CXSMILES 字符串序列化
- MolRecBench-Wild 评测格式: CARBON 拓扑字典与 SMILES 记录
- 异常/占位记录构建
- 预测结果缓存重放 (Cache replay)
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
    """生成空的 MolRecBench CARBON 图结构表示。"""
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
    """生成空的 MolRecBench SMILES 记录表示。"""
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
    """将单张图片的预测结果转换为 MolRecBench 评测格式 (carbon_dict, smiles_record)。

    若转换异常则安全回退为空字典，不打断整批任务。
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
        print(f"[WARNING] {image_id} MolRecBench 格式转换失败: {conv_e}")
        return create_empty_carbon_dict(image_id), create_empty_smiles_record(image_id)


def try_build_from_cache(
    original_images: Sequence[Any],
    image_names: Optional[Sequence[str]],
    cache_dir: Optional[str],
    cache_key: Optional[str],
    expand_superatoms: bool,
    b_as_element: bool,
    expand_position_variations: bool,
) -> Optional[Tuple[List[MolRecBenchCarbonDict], List[MolRecBenchSmilesRecord], List[str]]]:
    """若所有图像都有匹配的缓存记录, 直接重放 (不加载任何模型) 并返回三元组; 否则 None。

    缓存里存的是"后处理之前"的最终 mol_pred 及配套结构, 因此换
    expand_superatoms / b_as_element 这类只影响 CXSMILES 渲染的开关时可以直接重放。
    :return: (carbon_results, smiles_results, cxsmiles_results) 或 None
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

    print(f"[CACHE] 命中 {len(records)} 张图的预测缓存 (key={cache_key}), 已跳过全部模型推理。")
    return carbon_results, smiles_results, cxsmiles_results


# 向后兼容别名
_try_build_from_cache = try_build_from_cache
