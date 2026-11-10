# -*- coding: utf-8 -*-
"""Data schemas for demo space endpoints."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class DemoBox(BaseModel):
    id: str
    type: str = "scaffold"  # scaffold, substituent, bracket, text
    label: str
    score: Optional[float] = None
    bbox: Optional[List[int]] = None
    points: Optional[List[List[float]]] = None
    color: Optional[str] = None


class DemoStats(BaseModel):
    core_count: int = 1
    variable_groups: int = 0
    inference_time_ms: int = 0
    device: Optional[str] = "cuda:0"


class DemoPresetSummary(BaseModel):
    id: str
    title: str
    title_en: Optional[str] = None
    description: Optional[str] = None
    description_en: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    image_url: str
    stats: Optional[DemoStats] = None


class DemoResult(BaseModel):
    id: str
    title: str
    title_en: Optional[str] = None
    description: Optional[str] = None
    description_en: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    image_url: Optional[str] = None
    cxsmiles: str
    core_smiles: str
    core_svg: str = ""
    image_width: int
    image_height: int
    boxes: List[DemoBox] = Field(default_factory=list)
    mol_graph: Optional[Dict[str, Any]] = None
    r_groups: Optional[List[Dict[str, Any]]] = None
    stats: DemoStats
    source: str = "inference"  # "cached" or "inference"
    warning: Optional[str] = None
