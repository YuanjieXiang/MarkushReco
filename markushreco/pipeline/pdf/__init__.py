# -*- coding: utf-8 -*-
"""PDF-Direct Markush Recognition Pipeline Package.

Provides high-speed direct PDF processing by extracting molecular structures
and tables from digital chemical publications.
"""

from .schemas import (
    PDFPageMolecule,
    PDFPageTable,
    PDFScaffoldTablePair,
    PDFPipelineResult,
)
from .scanner import PDFMoleculeScanner
from .table_extractor import PDFTableExtractor
from .matcher import PDFScaffoldTableMatcher, compute_table_scaffold_affinity
from .pipeline import PDFMarkushPipeline

__all__ = [
    "PDFPageMolecule",
    "PDFPageTable",
    "PDFScaffoldTablePair",
    "PDFPipelineResult",
    "PDFMoleculeScanner",
    "PDFTableExtractor",
    "PDFScaffoldTableMatcher",
    "compute_table_scaffold_affinity",
    "PDFMarkushPipeline",
]
