# -*- coding: utf-8 -*-
"""PipelineContext and PipelineResult data contracts for Document-to-Markush processing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

import numpy as np

from markushreco.vision.document.preprocessor import PreprocessedDocResult
from markushreco.vision.document.schema import Compound, DocContent, StructuredTable
from markushreco.vision.document.table_detector import TableRegion
from markushreco.substituent_extraction.schemas import SubstituentExtractionResult


@dataclass
class CoreferenceEntity:
    """Binding between a molecular structure and an identifier label."""
    mol_idx: int
    label_idx: int
    mol_bbox: List[int]
    label_bbox: List[int]
    label_text: str
    confidence: float
    status: str = "MATCHED"
    relation_type: str = "identifier"  # "identifier" or "substituent_def"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mol_idx": self.mol_idx,
            "label_idx": self.label_idx,
            "mol_bbox": self.mol_bbox,
            "label_bbox": self.label_bbox,
            "label_text": self.label_text,
            "confidence": round(self.confidence, 4),
            "status": self.status,
            "relation_type": self.relation_type,
        }


@dataclass
class DocumentPipelineContext:
    """Shared state container passed sequentially across document pipeline stages."""

    # --- 1. Raw Input ---
    image: Optional[np.ndarray] = None
    meta: Dict[str, Any] = field(default_factory=dict)

    # --- 2. Stage 1 (DocParsing & Layout) Outputs ---
    doc_blocks: List[Dict[str, Any]] = field(default_factory=list)
    preprocessed: Optional[PreprocessedDocResult] = None
    doc_image: Optional[np.ndarray] = None
    tables: List[TableRegion] = field(default_factory=list)
    placeholders: List[Dict[str, Any]] = field(default_factory=list)

    # --- 3. Stage 2 (Molecular Recognition & Superatom Topology) Outputs ---
    mol_results: List[Dict[str, Any]] = field(default_factory=list)
    scaffold_cxsmiles: Optional[str] = None
    detected_r_symbols: List[str] = field(default_factory=list)
    scaffolds: List[Dict[str, Any]] = field(default_factory=list)

    # --- 4. Stage 3 (OCR & Text Classification) Outputs ---
    raw_ocr_regions: Optional[List[Dict[str, Any]]] = None
    doc_content: Optional[DocContent] = None
    corrected_tables: List[StructuredTable] = field(default_factory=list)
    text_boxes: List[Dict[str, Any]] = field(default_factory=list)
    cleaned_text: str = ""

    # --- 5. Stage 4 (Relation Extraction & Coreference) Outputs ---
    coref_links: List[CoreferenceEntity] = field(default_factory=list)

    # --- 6. Stage 5 & 6 (Substituents Extraction & Compound Assembly) Outputs ---
    extraction_result: Optional[SubstituentExtractionResult] = None
    structured_substituents: Dict[str, Dict[str, str]] = field(default_factory=dict)
    compounds: List[Compound] = field(default_factory=list)
    expanded_smiles: List[str] = field(default_factory=list)

    # --- 7. Visualization & HTML Reporting ---
    vis_dir: Optional[str] = None
    vis_html_path: Optional[str] = None
    vis_assets: Dict[str, str] = field(default_factory=dict)

    # --- 8. Telemetry & Execution Tracing ---
    stages_executed: List[str] = field(default_factory=list)
    stages_skipped: Set[str] = field(default_factory=set)
    errors: Dict[str, str] = field(default_factory=dict)
    stage_durations: Dict[str, float] = field(default_factory=dict)

    def to_result(self) -> "DocumentPipelineResult":
        """Generate an immutable client-facing result view."""
        return DocumentPipelineResult(
            compounds=list(self.compounds),
            expanded_smiles=list(self.expanded_smiles),
            scaffold_cxsmiles=self.scaffold_cxsmiles,
            scaffolds=list(self.scaffolds),
            mol_results=list(self.mol_results),
            tables=list(self.corrected_tables),
            text=self.cleaned_text,
            text_boxes=list(self.text_boxes),
            coref_links=[c.to_dict() if hasattr(c, "to_dict") else c for c in self.coref_links],
            structured_substituents=dict(self.structured_substituents),
            placeholders=list(self.placeholders),
            vis_html_path=self.vis_html_path,
            vis_assets=dict(self.vis_assets),
            stage_durations=dict(self.stage_durations),
            errors=dict(self.errors),
            stages_executed=list(self.stages_executed),
            success=(len(self.errors) == 0 or len(self.compounds) > 0 or self.scaffold_cxsmiles is not None),
        )


@dataclass
class DocumentPipelineResult:
    """Client-facing consolidated result of the Document-to-Markush pipeline."""

    compounds: List[Compound] = field(default_factory=list)
    expanded_smiles: List[str] = field(default_factory=list)
    scaffold_cxsmiles: Optional[str] = None
    scaffolds: List[Dict[str, Any]] = field(default_factory=list)
    mol_results: List[Dict[str, Any]] = field(default_factory=list)
    tables: List[StructuredTable] = field(default_factory=list)
    text: str = ""
    text_boxes: List[Dict[str, Any]] = field(default_factory=list)
    coref_links: List[Dict[str, Any]] = field(default_factory=list)
    structured_substituents: Dict[str, Dict[str, str]] = field(default_factory=dict)
    placeholders: List[Dict[str, Any]] = field(default_factory=list)
    vis_html_path: Optional[str] = None
    vis_assets: Dict[str, str] = field(default_factory=dict)
    stage_durations: Dict[str, float] = field(default_factory=dict)
    errors: Dict[str, str] = field(default_factory=dict)
    stages_executed: List[str] = field(default_factory=list)
    success: bool = True

    @property
    def num_compounds(self) -> int:
        return len(self.compounds)

    @property
    def has_scaffold(self) -> bool:
        return bool(self.scaffold_cxsmiles)

    def to_patent_document(self, doc_id: str = "", source_path: Optional[str] = None) -> Any:
        """Convert this pipeline result into a typed PatentDocument domain aggregate."""
        from markushreco.domain.document import PatentDocument

        return PatentDocument.from_pipeline_result(self, doc_id=doc_id, source_path=source_path)

    def to_dict(self) -> Dict[str, Any]:
        """Convert result to JSON-serializable dictionary."""
        return {
            "success": self.success,
            "scaffold_cxsmiles": self.scaffold_cxsmiles,
            "scaffolds": self.scaffolds,
            "num_molecules": len(self.mol_results),
            "mol_results": [
                {
                    "id": m.get("id"),
                    "bbox": m.get("bbox"),
                    "cxsmiles": m.get("cxsmiles"),
                    "is_markush": m.get("is_markush"),
                    "assigned_label": m.get("assigned_label"),
                }
                for m in self.mol_results
            ],
            "num_compounds": len(self.compounds),
            "compounds": [c.to_dict() if hasattr(c, "to_dict") else c for c in self.compounds],
            "expanded_smiles": self.expanded_smiles,
            "num_coref_links": len(self.coref_links),
            "coref_links": self.coref_links,
            "structured_substituents": self.structured_substituents,
            "num_tables": len(self.tables),
            "tables": [
                {"bbox": t.bbox, "rows": t.rows, "header_row_idx": t.header_row_idx}
                for t in self.tables
            ],
            "text": self.text,
            "num_text_boxes": len(self.text_boxes),
            "vis_html_path": self.vis_html_path,
            "vis_assets": self.vis_assets,
            "stages_executed": self.stages_executed,
            "stage_durations": self.stage_durations,
            "errors": self.errors,
        }
