# -*- coding: utf-8 -*-
"""逐图预测缓存: 把昂贵的 OCSR/OCR 结果落盘, 使同一推理配置可零成本重放。

缓存的是"后处理之前"的最终 mol_pred 及配套结构 (repeat_units / position_variations /
attachment_points / carbon_dict / smiles_dict), 因此:
  - 换 expand_superatoms / b_as_element 等**只影响 CXSMILES 渲染**的开关时, 可直接重放,
    不必再跑模型 (见 scripts/replay_variants.py);
  - 同一推理配置再跑一次 (如只改了评估口径) 可整表命中, 跳过 GPU。

布局: <cache_dir>/<cache_key>/<stem>.pkl
"""
import hashlib
import os
import pickle
from typing import Any, Dict, Optional

import numpy as np

_CACHE_VERSION = 1


def image_hash(img) -> str:
    """图像内容哈希, 防止换图后误命中旧缓存。"""
    try:
        arr = np.ascontiguousarray(img)
        h = hashlib.sha1()
        h.update(str(arr.shape).encode())
        h.update(str(arr.dtype).encode())
        h.update(arr.tobytes())
        return h.hexdigest()[:16]
    except Exception:
        return ""


def cache_root(cache_dir: str, cache_key: str) -> str:
    return os.path.join(cache_dir, cache_key)


def record_path(cache_dir: str, cache_key: str, image_name: str) -> str:
    stem = os.path.splitext(os.path.basename(str(image_name)))[0]
    return os.path.join(cache_root(cache_dir, cache_key), stem + ".pkl")


def load_record(cache_dir: str, cache_key: str, image_name: str,
                img_hash: Optional[str] = None) -> Optional[Dict[str, Any]]:
    p = record_path(cache_dir, cache_key, image_name)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, "rb") as f:
            rec = pickle.load(f)
    except Exception:
        return None
    if not isinstance(rec, dict) or rec.get("version") != _CACHE_VERSION:
        return None
    if img_hash is not None and rec.get("img_hash") != img_hash:
        return None
    if not rec.get("mol_pred"):
        return None
    return rec


def save_record(cache_dir: str, cache_key: str, image_name: str, img_hash: str,
                mol_pred: Dict[str, Any], repeat_units=None, position_variations=None,
                attachment_points=None, carbon_dict=None, smiles_dict=None,
                extra: Optional[Dict[str, Any]] = None) -> None:
    root = cache_root(cache_dir, cache_key)
    try:
        os.makedirs(root, exist_ok=True)
        rec = {
            "version": _CACHE_VERSION,
            "image_name": image_name,
            "img_hash": img_hash,
            "mol_pred": mol_pred,
            "repeat_units": repeat_units,
            "position_variations": position_variations,
            "attachment_points": attachment_points,
            "carbon_dict": carbon_dict,
            "smiles_dict": smiles_dict,
        }
        if extra:
            rec.update(extra)
        tmp = record_path(cache_dir, cache_key, image_name) + ".tmp"
        with open(tmp, "wb") as f:
            pickle.dump(rec, f, protocol=4)
        os.replace(tmp, record_path(cache_dir, cache_key, image_name))
    except Exception:
        pass
