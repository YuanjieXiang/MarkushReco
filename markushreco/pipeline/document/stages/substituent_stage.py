# -*- coding: utf-8 -*-
"""Stage 4: Structured Substituent Parsing & Scaffold Mapping.

Uses Task 3 SubstituentExtractor to parse R-group definitions from tables/text,
then maps and topologically substitutes them onto specific Markush scaffolds using RDKit,
supporting both single-scaffold documents and multi-scaffold schemes.
"""

from __future__ import annotations

import logging
import re
from typing import List, Optional, Tuple

from markushreco.vision.document.schema import Compound
from markushreco.pipeline.document.assembler import assemble_compound_smiles
from markushreco.pipeline.document.context import DocumentPipelineContext
from markushreco.pipeline.document.stages.base import BasePipelineStage
from markushreco.substituent_extraction.extractor import SubstituentExtractor
from markushreco.substituent_extraction.schemas import SubstituentExtractionResult, SubstituentTableEntry

log = logging.getLogger(__name__)


def _resolve_compound_scaffold(
    cmpd_id: str,
    ctx: DocumentPipelineContext,
    default_scaffold: str,
) -> Tuple[str, Optional[int]]:
    """Resolve the target Markush scaffold for a given compound ID.

    Checks:
      1. Coreference links matching cmpd_id
      2. Molecular assigned labels matching cmpd_id
      3. Fallback to default primary scaffold
    """
    clean_id = (cmpd_id or "").strip()
    if not clean_id:
        return default_scaffold, None

    id_pattern = re.compile(r"(?<![a-zA-Z0-9])" + re.escape(clean_id) + r"(?![a-zA-Z0-9])", re.IGNORECASE)

    # 1. Check coref_links
    for link in ctx.coref_links:
        if id_pattern.search(link.label_text):
            if link.mol_idx < len(ctx.mol_results):
                mol = ctx.mol_results[link.mol_idx]
                cxsmi = mol.get("cxsmiles", "")
                if cxsmi:
                    return cxsmi, link.mol_idx

    # 2. Check mol_results assigned labels
    for idx, mol in enumerate(ctx.mol_results):
        assigned = mol.get("assigned_label", "")
        if assigned and id_pattern.search(assigned):
            cxsmi = mol.get("cxsmiles", "")
            if cxsmi:
                return cxsmi, idx

    return default_scaffold, None


class SubstituentStage(BasePipelineStage):
    """Stage 4: Substituent extraction, scaffold mapping, and compound expansion."""

    name = "substituent"

    def __init__(
        self,
        extractor: Optional[SubstituentExtractor] = None,
    ) -> None:
        self.extractor = extractor or SubstituentExtractor()

    def should_run(self, ctx: DocumentPipelineContext) -> bool:
        has_tables = bool(ctx.corrected_tables)
        has_text = bool(ctx.cleaned_text.strip())
        return has_tables or has_text

    def run(self, ctx: DocumentPipelineContext) -> None:
        log.info("[SubstituentStage] Starting substituent extraction and compound mapping...")

        scaffold_smi = ctx.scaffold_cxsmiles or ""
        r_symbols = ctx.detected_r_symbols or None

        all_entries: List[SubstituentTableEntry] = []
        detected_r_keys: List[str] = []

        # 1. Extract from structured tables
        if ctx.corrected_tables:
            for tbl in ctx.corrected_tables:
                if not tbl.rows or len(tbl.rows) < 2:
                    continue
                try:
                    res = self.extractor.extract_from_structured_table(
                        table=tbl,
                        scaffold_cxsmiles=scaffold_smi,
                    )
                    if res and res.entries:
                        all_entries.extend(res.entries)
                        detected_r_keys.extend(res.r_groups_detected)
                except Exception as e:
                    log.warning("[SubstituentStage] Table extraction error: %s", e)
                    ctx.errors[f"{self.name}:table"] = str(e)

        # 2. Extract from document text / footnotes if tables yielded no entries
        if not all_entries and ctx.cleaned_text.strip():
            try:
                res = self.extractor.extract_from_text(
                    text=ctx.cleaned_text,
                    scaffold_cxsmiles=scaffold_smi,
                    r_symbols=r_symbols,
                )
                if res and res.entries:
                    all_entries.extend(res.entries)
                    detected_r_keys.extend(res.r_groups_detected)
            except Exception as e:
                log.warning("[SubstituentStage] Text extraction error: %s", e)
                ctx.errors[f"{self.name}:text"] = str(e)

        # Deduplicate detected R keys
        unique_r_keys = sorted(list(set(detected_r_keys)))
        extraction_result = SubstituentExtractionResult(
            entries=all_entries,
            r_groups_detected=unique_r_keys,
            scaffold_context=scaffold_smi,
        )
        ctx.extraction_result = extraction_result

        # 3. Convert extracted entries to Compound domain objects
        compounds: List[Compound] = extraction_result.to_compounds(scaffold_smiles=scaffold_smi)

        # 4. Topological assembly: substitute R-groups into resolved scaffold via RDKit
        expanded_smiles_list: List[str] = []
        for cmpd in compounds:
            target_scaffold, scaffold_idx = _resolve_compound_scaffold(
                cmpd_id=cmpd.cmpd_id,
                ctx=ctx,
                default_scaffold=scaffold_smi,
            )

            # Store resolved scaffold metadata
            cmpd.origin_smi = target_scaffold
            setattr(cmpd, "scaffold_idx", scaffold_idx)

            if target_scaffold and cmpd.r_groups:
                assembled_smi, success = assemble_compound_smiles(
                    scaffold_cxsmiles=target_scaffold,
                    r_groups=cmpd.r_groups,
                )
                if success:
                    cmpd.smiles = assembled_smi
                    expanded_smiles_list.append(assembled_smi)
                else:
                    cmpd.smiles = target_scaffold
            elif target_scaffold:
                cmpd.smiles = target_scaffold
                expanded_smiles_list.append(target_scaffold)

        ctx.compounds = compounds
        ctx.expanded_smiles = expanded_smiles_list
        ctx.structured_substituents = {
            entry.compound_id: {k: str(v) for k, v in entry.r_groups.items()}
            for entry in all_entries
        }

        log.info(
            "[SubstituentStage] Completed: extracted %d compound(s), %d successfully assembled",
            len(compounds),
            len(expanded_smiles_list),
        )
