# -*- coding: utf-8 -*-
"""End-to-End PDF-Direct Markush Recognition Pipeline.

Coordinates fast molecular structure detection, table extraction,
spatial-topological alignment, and compound assembly directly on PDF files.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import fitz

from markushreco.api.compound import assemble_compounds, extract_substituents
from markushreco.api.lifecycle import cleanup_memory
from markushreco.pipeline.pdf.matcher import PDFScaffoldTableMatcher
from markushreco.pipeline.pdf.scanner import PDFMoleculeScanner
from markushreco.pipeline.pdf.schemas import (
    PDFPageMolecule,
    PDFPageTable,
    PDFPipelineResult,
    PDFScaffoldTablePair,
)
from markushreco.pipeline.pdf.table_extractor import PDFTableExtractor

log = logging.getLogger(__name__)


class PDFMarkushPipeline:
    """High-level pipeline executing chemical information extraction directly on PDFs."""

    def __init__(
        self,
        scanner: Optional[PDFMoleculeScanner] = None,
        table_extractor: Optional[PDFTableExtractor] = None,
        matcher: Optional[PDFScaffoldTableMatcher] = None,
    ) -> None:
        self.scanner = scanner or PDFMoleculeScanner()
        self.table_extractor = table_extractor or PDFTableExtractor()
        self.matcher = matcher or PDFScaffoldTableMatcher()

    def run(
        self,
        pdf_path: Union[str, Path],
        target_pages: Optional[List[int]] = None,
        generate_svg: bool = False,
    ) -> PDFPipelineResult:
        """Execute end-to-end PDF Markush extraction on a PDF document.

        Args:
            pdf_path: Path to the target PDF file.
            target_pages: Optional list of 0-indexed page numbers to process.
                          If None, automatically scans and processes all pages with molecules.
            generate_svg: Whether to render 2D SVG for assembled compounds.

        Returns:
            PDFPipelineResult containing all detected scaffolds, tables, pairs, and compounds.
        """
        t0 = time.time()
        p_path = Path(pdf_path).resolve()
        if not p_path.exists():
            raise FileNotFoundError(f"PDF file not found: {p_path}")

        log.info("[PDFPipeline] Opening document: %s", p_path.name)
        doc = fitz.open(str(p_path))
        total_pages = len(doc)

        # 1. Fast Scan: Detect molecular structures across candidate pages
        pages_to_scan = target_pages if target_pages is not None else list(range(total_pages))
        page_mols_map = self.scanner.scan_document(p_path, target_pages=pages_to_scan)
        active_pages = sorted(list(page_mols_map.keys()))

        log.info("[PDFPipeline] Found molecular structures on %d/%d pages: %s",
                 len(active_pages), total_pages, active_pages)

        all_scaffolds: List[PDFPageMolecule] = []
        all_tables: List[PDFPageTable] = []
        all_pairs: List[PDFScaffoldTablePair] = []
        all_compounds: List[Dict[str, Any]] = []

        # 2. Process only active pages containing molecules
        for p_idx in active_pages:
            page = doc[p_idx]
            page_mols = page_mols_map[p_idx]
            all_scaffolds.extend(page_mols)

            # Extract tables on this page
            page_tables = self.table_extractor.extract_tables(
                page=page,
                page_idx=p_idx,
                molecules_on_page=page_mols,
            )
            all_tables.extend(page_tables)

            # 3. Spatial-topological matching: "Table directly above molecule"
            pairs = self.matcher.match_page(
                page_idx=p_idx,
                molecules=page_mols,
                tables=page_tables,
                page_w=page.rect.width,
                page_h=page.rect.height,
            )

            # 4. Substituent extraction and compound assembly
            for pair in pairs:
                scaff_cxsmiles = pair.scaffold.cxsmiles
                tbl_rows = pair.table.rows

                if scaff_cxsmiles and tbl_rows and len(tbl_rows) >= 2:
                    try:
                        # Extract substituents from table rows
                        subst_res = extract_substituents(
                            table_or_text=tbl_rows,
                            scaffold_cxsmiles=scaff_cxsmiles,
                        )

                        # Incorporate cell-embedded molecules if any substituent cell is image-based
                        if pair.table.cell_molecules and subst_res.entries:
                            for e_idx, entry in enumerate(subst_res.entries):
                                # If any r-group is missing, check if cell has embedded molecule
                                for cell_key, cell_mol in pair.table.cell_molecules.items():
                                    if cell_mol.cxsmiles:
                                        # Use cell molecule cxsmiles as substituent
                                        entry.r_groups.setdefault("R", cell_mol.cxsmiles)

                        # Assemble final compounds
                        assembled = assemble_compounds(
                            scaffold_cxsmiles=scaff_cxsmiles,
                            r_group_definitions=subst_res,
                            generate_svg=generate_svg,
                        )
                        pair.compounds = assembled
                        all_compounds.extend(assembled)
                        log.info("Page %d: Assembled %d compounds from table '%s'",
                                 p_idx, len(assembled), pair.table.caption or "Table")
                    except Exception as e_asm:
                        log.warning("Compound assembly failed for pair on page %d: %s", p_idx, e_asm)

            all_pairs.extend(pairs)

        doc.close()
        cleanup_memory()

        elapsed = time.time() - t0
        log.info("[PDFPipeline] Completed in %.2fs: %d scaffolds, %d tables, %d compounds",
                 elapsed, len(all_scaffolds), len(all_tables), len(all_compounds))

        return PDFPipelineResult(
            pdf_path=str(p_path),
            total_pages=total_pages,
            active_pages=active_pages,
            scaffolds=all_scaffolds,
            tables=all_tables,
            pairs=all_pairs,
            compounds=all_compounds,
            elapsed_seconds=elapsed,
        )
