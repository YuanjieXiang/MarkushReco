# -*- coding: utf-8 -*-
"""
Chemical Substituent Extraction and Compound Assembly API.
Extracts R-group definitions from tables and text, substitutes them onto Markush scaffolds,
and validates/renders candidate compound structures.
"""

from __future__ import annotations

import html
import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from markushreco.chemistry.depict import calculate_mol_props, render_2d_svg
from markushreco.pipeline.document.assembler import (
    assemble_compound_smiles,
    assemble_compound_with_highlights,
)
from markushreco.substituent_extraction.extractor import SubstituentExtractor
from markushreco.substituent_extraction.schemas import SubstituentExtractionResult, SubstituentTableEntry
from markushreco.vision.document.schema import Compound, StructuredTable

log = logging.getLogger(__name__)

_render_2d_svg = render_2d_svg


def _try_parse_table_string(text: str) -> Optional[List[List[str]]]:
    """Parse a Markdown pipe table or HTML <table> string into a 2D list of cell strings."""
    if not text or not isinstance(text, str):
        return None
    s = text.strip()
    if "<tr" in s.lower() and ("<td" in s.lower() or "<th" in s.lower()):
        tr_blocks = re.findall(r"<tr[^>]*>(.*?)</tr>", s, flags=re.IGNORECASE | re.DOTALL)
        rows: List[List[str]] = []
        for tr_b in tr_blocks:
            cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr_b, flags=re.IGNORECASE | re.DOTALL)
            if cells:
                clean_cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in cells]
                rows.append(clean_cells)
        if len(rows) >= 2 and max(len(r) for r in rows) >= 2:
            return rows

    if "|" in s:
        md_rows: List[List[str]] = []
        for line in s.splitlines():
            ln = line.strip()
            if "|" not in ln:
                continue
            inner = ln[1:] if ln.startswith("|") else ln
            if inner.endswith("|"):
                inner = inner[:-1]
            cells = [html.unescape(c.strip()) for c in inner.split("|")]
            if len(cells) < 2:
                continue
            if all(not c or set(c) <= {"-", ":", " "} for c in cells):
                continue
            md_rows.append(cells)
        if len(md_rows) >= 2 and max(len(r) for r in md_rows) >= 2:
            return md_rows

    return None


def extract_substituents(
    table_or_text: Union[str, List[List[str]], StructuredTable, Dict[str, Any]],
    scaffold_cxsmiles: str = "",
    r_symbols: Optional[List[str]] = None,
    strategy: str = "rule_only",
) -> SubstituentExtractionResult:
    """
    Extract structured substituent definitions from a table or free-text block.

    Args:
        table_or_text: A StructuredTable object, 2D row list, table dict with 'rows',
                       Markdown/HTML table string, or raw text string.
        scaffold_cxsmiles: Optional scaffold CXSMILES context to align R-symbols.
        r_symbols: Optional list of expected R-group symbols (e.g. ['R1', 'R2']).
        strategy: Extraction strategy ('rule_only', 'llm_only', or 'hybrid').

    Returns:
        SubstituentExtractionResult containing extracted entries and detected R-groups.
    """
    extractor = SubstituentExtractor(strategy=strategy)

    if isinstance(table_or_text, StructuredTable):
        return extractor.extract_from_structured_table(
            table=table_or_text,
            scaffold_cxsmiles=scaffold_cxsmiles,
            r_symbols=r_symbols,
        )
    elif isinstance(table_or_text, list):
        return extractor.extract_from_table(
            rows=table_or_text,
            scaffold_cxsmiles=scaffold_cxsmiles,
            r_symbols=r_symbols,
        )
    elif isinstance(table_or_text, dict) and "rows" in table_or_text:
        return extractor.extract_from_table(
            rows=table_or_text["rows"],
            scaffold_cxsmiles=scaffold_cxsmiles,
            r_symbols=r_symbols,
        )
    elif isinstance(table_or_text, str):
        parsed_rows = _try_parse_table_string(table_or_text)
        if parsed_rows:
            tbl_res = extractor.extract_from_table(
                rows=parsed_rows,
                scaffold_cxsmiles=scaffold_cxsmiles,
                r_symbols=r_symbols,
            )
            if tbl_res and tbl_res.entries:
                return tbl_res
        return extractor.extract_from_text(
            text=table_or_text,
            scaffold_cxsmiles=scaffold_cxsmiles,
            r_symbols=r_symbols,
        )
    else:
        return extractor.extract_from_text(
            text=str(table_or_text),
            scaffold_cxsmiles=scaffold_cxsmiles,
            r_symbols=r_symbols,
        )


def assemble_compounds(
    scaffold_cxsmiles: str,
    r_group_definitions: Union[
        List[Dict[str, Any]],
        SubstituentExtractionResult,
        List[SubstituentTableEntry],
        List[Compound],
    ],
    generate_svg: bool = True,
    svg_size: Tuple[int, int] = (300, 300),
) -> List[Dict[str, Any]]:
    """
    Assemble and evaluate candidate compounds by substituting R-groups into a Markush scaffold.

    Generates expanded SMILES, RDKit validity verification, molecular weight,
    molecular formula, and 2D vector SVG representations.

    Args:
        scaffold_cxsmiles: Markush scaffold CXSMILES or SMILES.
        r_group_definitions: Definitions of R-groups per compound. Can be a
                             SubstituentExtractionResult, list of entries, or list of dicts.
        generate_svg: Whether to generate 2D SVG diagrams for valid molecules.
        svg_size: Width and height of SVG renderings.

    Returns:
        List of assembled compound dictionaries with properties and SVG diagrams.
    """
    # Normalize input definitions into a standard list of (cmpd_id, r_groups_dict, properties_dict)
    normalized_items: List[Tuple[str, Dict[str, Any], Dict[str, Any]]] = []

    if isinstance(r_group_definitions, SubstituentExtractionResult):
        for entry in r_group_definitions.entries:
            c_id = getattr(entry, "compound_id", None) or getattr(entry, "id", None) or f"cmpd_{len(normalized_items)+1}"
            props_dict = getattr(entry, "properties", {}) or {}
            normalized_items.append((c_id, entry.r_groups, props_dict))
    elif isinstance(r_group_definitions, list):
        for idx, item in enumerate(r_group_definitions):
            if isinstance(item, SubstituentTableEntry):
                c_id = getattr(item, "compound_id", None) or getattr(item, "id", None) or f"cmpd_{idx+1}"
                props_dict = getattr(item, "properties", {}) or {}
                normalized_items.append((c_id, item.r_groups, props_dict))
            elif isinstance(item, Compound):
                c_id = item.cmpd_id or f"cmpd_{idx+1}"
                props_dict = getattr(item, "properties", {}) or {}
                normalized_items.append((c_id, item.r_groups, props_dict))
            elif isinstance(item, dict):
                c_id = str(item.get("cmpd_id", item.get("compound_id", item.get("id", f"cmpd_{idx+1}"))))
                props_dict = item.get("properties", {}) if isinstance(item.get("properties"), dict) else {}
                # Check if 'r_groups' sub-dict exists or if keys themselves are R-groups
                if "r_groups" in item and isinstance(item["r_groups"], dict):
                    r_map = item["r_groups"]
                else:
                    r_map = {
                        k: v for k, v in item.items()
                        if k not in ("cmpd_id", "compound_id", "id", "smiles", "origin_smi", "scaffold", "properties")
                    }
                normalized_items.append((c_id, r_map, props_dict))

    assembled_compounds: List[Dict[str, Any]] = []

    for cmpd_id, r_groups, properties in normalized_items:
        res = assemble_compound_with_highlights(
            scaffold_cxsmiles=scaffold_cxsmiles,
            r_groups=r_groups,
            include_pos_vars=True,
        )
        if len(res) == 5:
            assembled_smi, success, hl_atoms, hl_bonds, deriv_pos_vars = res
        else:
            assembled_smi, success, hl_atoms, hl_bonds = res
            deriv_pos_vars = []

        props = calculate_mol_props(assembled_smi)
        valid = props["valid"]
        can_smi = props["smiles"] if valid else (assembled_smi or "")
        mol_weight = props["molecular_weight"]
        mol_formula = props["molecular_formula"]
        svg_content = render_2d_svg(props["mol"], size=svg_size) if (valid and generate_svg) else ""

        assembled_compounds.append({
            "id": cmpd_id,
            "compound_id": cmpd_id,
            "cmpd_id": cmpd_id,
            "smiles": can_smi,
            "expanded_smiles": can_smi,
            "valid": valid,
            "is_valid": valid,
            "molecular_weight": mol_weight,
            "mol_weight": mol_weight,
            "molecular_formula": mol_formula,
            "mol_formula": mol_formula,
            "svg": svg_content,
            "scaffold": scaffold_cxsmiles,
            "r_groups": r_groups,
            "properties": properties,
            "assembled_successfully": success,
            "highlight_atoms": hl_atoms,
            "highlight_bonds": hl_bonds,
            "position_variations": deriv_pos_vars,
        })

    return assembled_compounds


__all__ = [
    "extract_substituents",
    "assemble_compounds",
    "assemble_compound_smiles",
]
