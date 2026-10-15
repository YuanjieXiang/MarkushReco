# -*- coding: utf-8 -*-
"""OBB 旋转框容器与去重实用工具模块。

包含轻量级 SimpleOBBData/SimpleResults 结果容器与跨类别/同类别 NMS 拓扑去重算法。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
import numpy as np
import torch

from markushreco.core.utils.geometry import (
    ensure_cw,
    polygon_area,
    polygon_iou,
    sutherland_hodgman,
)

# ---------------------------------------------------------------------------
# 1. 结果容器
# ---------------------------------------------------------------------------


class SimpleOBBData:
    """Minimal stand-in for ultralytics OBB."""

    __slots__ = ('xyxyxyxy', 'cls', 'conf', 'source_confs')

    def __init__(
        self,
        corners: torch.Tensor,
        cls_ids: torch.Tensor,
        confs: torch.Tensor,
        source_confs: Optional[List[List[float]]] = None,
    ) -> None:
        self.xyxyxyxy = corners
        self.cls = cls_ids
        self.conf = confs
        self.source_confs = source_confs

    def __len__(self) -> int:
        return int(self.cls.shape[0])

    def __getitem__(self, idx):
        new = object.__new__(SimpleOBBData)
        new.xyxyxyxy = self.xyxyxyxy[idx]
        new.cls = self.cls[idx]
        new.conf = self.conf[idx]
        if self.source_confs is not None:
            if isinstance(idx, int):
                new.source_confs = [self.source_confs[idx]]
            elif isinstance(idx, slice):
                new.source_confs = self.source_confs[idx]
            else:
                new.source_confs = [self.source_confs[i] for i in idx]
        else:
            new.source_confs = None
        return new

    def cpu(self) -> "SimpleOBBData":
        return self


class SimpleResults:
    """Minimal stand-in for ultralytics Results."""

    __slots__ = ('obb', 'names', 'orig_img', 'boxes', 'masks', 'discarded', 'path')

    def __init__(
        self,
        obb: SimpleOBBData,
        names: Dict[int, str],
        orig_img: Optional[np.ndarray] = None,
        discarded: Optional[List[dict]] = None,
        path: Optional[str] = None,
    ) -> None:
        self.obb = obb
        self.names = names
        self.orig_img = orig_img
        self.boxes = None
        self.masks = None
        self.discarded = discarded or []
        self.path = path

    def __getitem__(self, idx):
        new = object.__new__(SimpleResults)
        new.obb = self.obb[idx]
        new.names = self.names
        new.orig_img = self.orig_img
        new.boxes = None
        new.masks = None
        new.discarded = self.discarded
        new.path = self.path
        return new


# ---------------------------------------------------------------------------
# 2. 去重算法
# ---------------------------------------------------------------------------

_CROSS_CLASS_PRIORITY = {
    1: 3,  # left_bracket
    2: 3,  # right_bracket
    3: 3,  # bracket_subscript
    0: 2,  # text
    # attach / cut / star (cls >= 4) default to 1 (lowest)
}


def get_class_priority(cls_id: int) -> int:
    """Higher priority survives cross-class dedup."""
    return _CROSS_CLASS_PRIORITY.get(int(cls_id), 1)


_get_class_priority = get_class_priority


def deduplicate_cross_class(obb_data_list: List[Dict[str, Any]], iou_threshold: float = 0.3) -> List[Dict[str, Any]]:
    """Remove lower-priority detections that overlap with higher-priority ones."""
    for data in obb_data_list:
        corners = data['corners']
        cls_arr = data['cls']
        conf_arr = data['conf']
        n = len(corners)
        if n <= 1:
            continue

        priorities = np.array([get_class_priority(c) for c in cls_arr])
        sort_idx = np.lexsort((conf_arr, priorities))[::-1]

        keep = np.ones(n, dtype=bool)
        for rank_i, i in enumerate(sort_idx):
            if not keep[i]:
                continue
            for j in sort_idx[rank_i + 1:]:
                if not keep[j]:
                    continue
                if priorities[i] == priorities[j]:
                    continue
                if polygon_iou(corners[i], corners[j]) > iou_threshold:
                    keep[j] = False

        data['corners'] = corners[keep]
        data['cls'] = cls_arr[keep]
        data['conf'] = conf_arr[keep]
    return obb_data_list


_deduplicate_cross_class = deduplicate_cross_class


def deduplicate_same_class(
    obb_data_list: List[Dict[str, Any]],
    iou_threshold: float = 0.3,
    containment_threshold: float = 0.6,
) -> List[Dict[str, Any]]:
    """Remove lower-confidence same-class detections that heavily overlap."""
    for data in obb_data_list:
        corners = data['corners']
        cls_arr = data['cls']
        conf_arr = data['conf']
        n = len(corners)
        if n <= 1:
            continue

        sort_idx = np.argsort(conf_arr)[::-1]
        keep = np.ones(n, dtype=bool)
        for rank_i, i in enumerate(sort_idx):
            if not keep[i]:
                continue
            ci = ensure_cw(corners[i])
            area_i = polygon_area(ci)
            for j in sort_idx[rank_i + 1:]:
                if not keep[j] or cls_arr[i] != cls_arr[j]:
                    continue

                cj = ensure_cw(corners[j])
                if polygon_iou(ci, cj) > iou_threshold:
                    keep[j] = False
                    continue

                area_j = polygon_area(cj)
                if area_i <= 0.0 or area_j <= 0.0:
                    continue
                inter = sutherland_hodgman(ci, cj)
                if len(inter) < 3:
                    continue
                if (polygon_area(inter) / min(area_i, area_j)) > containment_threshold:
                    keep[j] = False

        data['corners'] = corners[keep]
        data['cls'] = cls_arr[keep]
        data['conf'] = conf_arr[keep]
    return obb_data_list


_deduplicate_same_class = deduplicate_same_class

__all__ = [
    "SimpleOBBData",
    "SimpleResults",
    "get_class_priority",
    "_get_class_priority",
    "deduplicate_cross_class",
    "_deduplicate_cross_class",
    "deduplicate_same_class",
    "_deduplicate_same_class",
]
