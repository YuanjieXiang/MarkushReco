# -*- coding: utf-8 -*-
"""Data models and schemas for PDF-Direct Markush Recognition Pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import numpy as np


@dataclass
class PDFPageMolecule:
    """Represents a molecular structure detected on a PDF page."""

    page_idx: int
    bbox: List[float]  # [x0, y0, x1, y1] in PDF page coordinates (points)
    score: float = 1.0
    cxsmiles: str = ""
    source: str = "embedded_image"  # "embedded_image" or "page_render"
    image_crop: Optional[np.ndarray] = None
    is_scaffold: bool = False
    attachment_points: List[str] = field(default_factory=list)
    cell_pos: Optional[tuple[int, int]] = None  # (row, col) if inside a table cell

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page_idx": self.page_idx,
            "bbox": self.bbox,
            "score": self.score,
            "cxsmiles": self.cxsmiles,
            "source": self.source,
            "is_scaffold": self.is_scaffold,
            "attachment_points": self.attachment_points,
            "cell_pos": self.cell_pos,
        }


@dataclass
class PDFPageTable:
    """Represents a table detected on a PDF page."""

    page_idx: int
    bbox: List[float]  # [x0, y0, x1, y1] in PDF page coordinates (points)
    caption: str = ""
    headers: List[str] = field(default_factory=list)
    rows: List[List[str]] = field(default_factory=list)
    markdown: str = ""
    score: float = 1.0
    cell_molecules: Dict[str, PDFPageMolecule] = field(default_factory=dict)  # "row_col" -> molecule

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page_idx": self.page_idx,
            "bbox": self.bbox,
            "caption": self.caption,
            "headers": self.headers,
            "rows": self.rows,
            "markdown": self.markdown,
            "score": self.score,
            "cell_molecules_count": len(self.cell_molecules),
        }


@dataclass
class PDFScaffoldTablePair:
    """Represents a resolved spatial-topological binding between a Markush scaffold and a table."""

    page_idx: int
    scaffold: PDFPageMolecule
    table: PDFPageTable
    affinity_score: float = 0.0
    matched_variables: List[str] = field(default_factory=list)
    compounds: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page_idx": self.page_idx,
            "affinity_score": self.affinity_score,
            "matched_variables": self.matched_variables,
            "scaffold_cxsmiles": self.scaffold.cxsmiles,
            "scaffold_bbox": self.scaffold.bbox,
            "table_bbox": self.table.bbox,
            "table_caption": self.table.caption,
            "compounds_count": len(self.compounds),
            "compounds": self.compounds,
        }


@dataclass
class PDFPipelineResult:
    """Final output container for the PDF-Direct Pipeline."""

    pdf_path: str
    total_pages: int
    active_pages: List[int] = field(default_factory=list)
    scaffolds: List[PDFPageMolecule] = field(default_factory=list)
    tables: List[PDFPageTable] = field(default_factory=list)
    pairs: List[PDFScaffoldTablePair] = field(default_factory=list)
    compounds: List[Dict[str, Any]] = field(default_factory=list)
    elapsed_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pdf_path": self.pdf_path,
            "total_pages": self.total_pages,
            "active_pages": self.active_pages,
            "scaffolds_count": len(self.scaffolds),
            "tables_count": len(self.tables),
            "pairs_count": len(self.pairs),
            "compounds_count": len(self.compounds),
            "elapsed_seconds": self.elapsed_seconds,
            "pairs": [p.to_dict() for p in self.pairs],
            "compounds": self.compounds,
        }
