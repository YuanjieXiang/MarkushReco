# -*- coding: utf-8 -*-
"""Compound Assembly & Classification Adapter (Stage 4).

Separates discrete, single-structure compounds from Markush core scaffolds,
resolves authentic substituents from tables and label annotations, and renders
clean, high-contrast depictions with highlighted variable substituents,
ring-center dashed bonds for variable positions, and repeating unit brackets.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from markushreco.api import (
    assemble_compounds,
    cleanup_memory,
    extract_substituents,
)
from markushreco.core.utils.geometry import box_iou
from markushreco.pipeline.document.assembler import extract_r_symbols_from_cxsmiles
from markushreco.substituent_extraction.rules.table_rules import _is_non_r_assay_column
from markushreco.substituent_extraction.schemas import SubstituentTableEntry
from .common import _rows_to_markdown, normalize_scaffold_cxsmiles
from .compound_renderer import (
    build_mol_with_predicted_coords,
    calculate_mol_props,
    get_substituent_highlights,
    render_clean_svg,
)
from .markush_render import (
    extract_position_variations,
    extract_repeating_units,
    has_explicit_locant,
)
from .mol import classify_molecule_role

log = logging.getLogger(__name__)

_R_GROUP_REGEX = re.compile(r"([RXY]\d*)\s*[:=]\s*([A-Za-z0-9\-–]+)", re.IGNORECASE)
_INTERNAL_MOL_ID_RE = re.compile(r"^MOL_?\d+$", re.IGNORECASE)
_MOL_TOKEN_RE = re.compile(r"^\[?(MOL_?\d+)\]?$", re.IGNORECASE)
_MOL_TOKEN_FIND_RE = re.compile(r"\[(MOL_?\d+)\]", re.IGNORECASE)


def is_markush_scaffold(mol: Dict[str, Any]) -> bool:
    """Determine whether a molecule is a Markush scaffold containing variable points."""
    if mol.get("user_role_override") and mol.get("role"):
        return mol.get("role") == "scaffold"
    if mol.get("role") == "scaffold" or mol.get("is_scaffold"):
        return True
    if mol.get("role") == "substituent":
        return False
    return classify_molecule_role(mol) == "scaffold"


def parse_label_r_definitions(label: str) -> Tuple[Optional[str], Dict[str, str]]:
    """Parse derivative code and inline R-group definitions from text labels (e.g. '9, R = Cl, PSB-1643429')."""
    if not label:
        return None, {}
    r_matches = _R_GROUP_REGEX.findall(label)
    if not r_matches:
        return None, {}
    r_groups = {k.strip().upper(): v.strip() for k, v in r_matches}
    parts = [p.strip() for p in re.split(r"[,;]\s*", label) if p.strip()]
    id_parts = [p for p in parts if not _R_GROUP_REGEX.search(p)]
    if len(id_parts) >= 2:
        deriv_id = f"{id_parts[0]} ({id_parts[1]})"
    elif id_parts:
        deriv_id = id_parts[0]
    else:
        deriv_id = "Deriv_01"
    return deriv_id, r_groups


def extract_scaffold_variation_symbols(cxsmiles: str) -> List[str]:
    """Find all genuine variable site symbols in a Markush scaffold."""
    return extract_r_symbols_from_cxsmiles(cxsmiles)


def _sync_molecules_with_doc_regions(
    raw_molecules: List[Dict[str, Any]],
    regions: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Sync molecule list with latest user-edited regions in doc.json (respecting deletions & role changes)."""
    molecules = [dict(m) for m in (raw_molecules or [])]
    mol_regions = [r for r in (regions or []) if r.get("category") in ("molecule", "mol")]
    if not mol_regions:
        for m in molecules:
            if not m.get("user_role_override"):
                role = classify_molecule_role(m)
                m["role"] = role
                m["is_scaffold"] = (role == "scaffold")
        return molecules

    synced: List[Dict[str, Any]] = []
    matched_reg_ids = set()

    for idx_m, m in enumerate(molecules):
        mid = (m.get("mol_id") or f"MOL_{idx_m:02d}").upper()
        mbbox = m.get("bbox", [0, 0, 0, 0])
        best_r = None
        for r in mol_regions:
            rid = (r.get("mol_id") or r.get("label") or "").upper()
            if rid == mid:
                best_r = r
                break
        if best_r is None and len(mbbox) == 4:
            best_iou = 0.0
            for r in mol_regions:
                rb = r.get("bbox", [])
                if len(rb) == 4:
                    iou = box_iou(mbbox, rb)
                    if iou > best_iou and iou > 0.35:
                        best_iou, best_r = iou, r
        if best_r is None:
            # Molecule box was deleted in the annotation workbench
            continue
        matched_reg_ids.add(id(best_r))
        if best_r.get("bbox"):
            m["bbox"] = best_r["bbox"]
        if best_r.get("cxsmiles") or best_r.get("smiles"):
            r_smi = best_r.get("cxsmiles") or best_r.get("smiles")
            if r_smi and not m.get("cxsmiles"):
                m["cxsmiles"] = r_smi
        auto_role = classify_molecule_role(m)
        r_role = best_r.get("role")
        if best_r.get("user_role_override") and r_role:
            m["role"] = r_role
            m["user_role_override"] = True
        elif r_role in ("scaffold", "substituent") and auto_role == "general":
            m["role"] = r_role
        else:
            m["role"] = auto_role
        m["is_scaffold"] = (m["role"] == "scaffold")
        synced.append(m)

    # Include any newly drawn molecule regions from doc_data not yet in mol_data
    for r in mol_regions:
        if id(r) not in matched_reg_ids:
            mid = r.get("mol_id") or r.get("label") or f"MOL_{len(synced):02d}"
            r_smi = r.get("cxsmiles") or r.get("smiles") or r.get("text") or ""
            r_role = r.get("role") or ("scaffold" if r.get("is_scaffold") else "general")
            synced.append({
                "mol_id": mid, "bbox": r.get("bbox", [0, 0, 0, 0]), "crop_path": r.get("crop_path", ""),
                "smiles": r_smi, "cxsmiles": r_smi, "role": r_role,
                "is_scaffold": (r_role == "scaffold"), "user_role_override": bool(r.get("user_role_override")),
            })
    return synced


class CompoundAdapter:
    """Compounds and Markush scaffolds presentation adapter."""

    def __init__(self):
        pass

    def run(self, mol_data: Dict[str, Any], doc_data: Dict[str, Any], mode: Optional[str] = None) -> Dict[str, Any]:
        """Aggregate molecules into discrete compounds and Markush systems with verified derivatives."""
        try:
            regions = (doc_data or {}).get("regions", [])
            molecules = _sync_molecules_with_doc_regions((mol_data or {}).get("molecules", []), regions)

            # Build lookup map for all molecules on the page (for resolving [MOL_XX] / [MOLXX] table cells)
            page_mol_map: Dict[str, str] = {}
            page_mol_obj_map: Dict[str, Dict[str, Any]] = {}
            for idx_m, m_obj in enumerate(molecules):
                mid = (m_obj.get("mol_id") or f"MOL_{idx_m:02d}").upper()
                msmi = m_obj.get("cxsmiles") or m_obj.get("smiles") or ""
                page_mol_obj_map[mid] = m_obj
                page_mol_obj_map[mid.replace("_", "")] = m_obj
                if msmi:
                    page_mol_map[mid] = msmi
                    page_mol_map[mid.replace("_", "")] = msmi
            for r in regions:
                if r.get("category") in ("molecule", "mol"):
                    mid = (r.get("mol_id") or r.get("label") or "").upper()
                    msmi = r.get("cxsmiles") or r.get("smiles") or ""
                    if mid and msmi and mid not in page_mol_map:
                        page_mol_map[mid] = msmi
                        page_mol_map[mid.replace("_", "")] = msmi

            def _region_linked_ids(reg: Dict[str, Any]) -> List[str]:
                raw_ids = reg.get("linked_mol_ids")
                if isinstance(raw_ids, list) and raw_ids:
                    res = [str(x).strip() for x in raw_ids if str(x or "").strip()]
                else:
                    single = str(reg.get("linked_mol_id") or "").strip()
                    res = [single] if single else []
                return list(dict.fromkeys(res))

            # Map text labels (1-to-1 per molecule) and supplementary/substituent texts (M:N) by linked_mol_ids
            label_map: Dict[str, str] = {}
            supp_text_map: Dict[str, List[str]] = {}
            assay_map: Dict[str, List[str]] = {}
            referenced_sub_mols = set()
            for r in regions:
                if r.get("category") == "table":
                    for m_tok in _MOL_TOKEN_FIND_RE.findall(str(r.get("table_md") or "") + " " + str(r.get("table_html") or "")):
                        referenced_sub_mols.add(m_tok.upper())
                        referenced_sub_mols.add(m_tok.upper().replace("_", ""))
                elif r.get("category") == "text":
                    l_ids = _region_linked_ids(r)
                    txt = (r.get("text") or "").strip()
                    if not l_ids or not txt:
                        continue
                    role = r.get("text_type") or r.get("role")
                    is_lbl = (role == "label_text") or (role is None and r.get("is_label", True))
                    if is_lbl:
                        label_map[l_ids[0]] = txt
                    else:
                        for l_id in l_ids:
                            if txt not in supp_text_map.setdefault(l_id, []):
                                supp_text_map[l_id].append(txt)
                            if any(kw in txt.lower() for kw in ("ic50", "ec50", "ki", "kd", "nm", "μm", "um")):
                                if txt not in assay_map.setdefault(l_id, []):
                                    assay_map[l_id].append(txt)

            # Filter out fragment substituents only when genuine Markush scaffolds exist,
            # while preserving any molecule that has a standalone compound label or general role
            tables = [r for r in regions if r.get("category") == "table"]
            linked_scaffold_ids = {
                lid.upper()
                for r in regions
                if r.get("category") in ("table", "text")
                for lid in _region_linked_ids(r)
            }
            is_mol_extract = (mode == "mol_extract") or (not regions and not any(is_markush_scaffold(m) for m in molecules))
            has_scaffold = False if is_mol_extract else any(
                is_markush_scaffold(m) and (
                    (m.get("mol_id") or f"MOL_{idx_m:02d}").upper() not in referenced_sub_mols
                    or (m.get("mol_id") or f"MOL_{idx_m:02d}").upper() in linked_scaffold_ids
                )
                for idx_m, m in enumerate(molecules)
            )
            valid_mols: List[Dict[str, Any]] = []
            for idx_m, m in enumerate(molecules):
                mid = (m.get("mol_id") or f"MOL_{idx_m:02d}").upper()
                if has_scaffold:
                    is_ref_sub = (mid in referenced_sub_mols) or (mid.replace("_", "") in referenced_sub_mols)
                    if is_ref_sub and mid not in linked_scaffold_ids:
                        continue
                    if m.get("role") == "substituent" and (m.get("user_role_override") or mid not in label_map):
                        continue
                valid_mols.append(m)
            discrete_compounds, markush_systems, all_flat_compounds, scaffold_records = [], [], [], []
            scaffold_seq, discrete_seq = 0, 0

            def _entry_matches_scaffold(ent_dict: Dict[str, Any], scaf_id: str, scaf_lbl: str) -> bool:
                row_scaf = str(ent_dict.get("scaffold_id") or "").strip()
                return True if not row_scaf else (row_scaf.upper() in (scaf_id.upper(), scaf_lbl.upper()))

            for m_idx, mol in enumerate(valid_mols):
                m_id = mol.get("mol_id") or f"MOL_{m_idx:02d}"
                raw_smi = mol.get("cxsmiles") or mol.get("smiles") or ""
                explicit_mol_lbl = (mol.get("label") or "").strip()
                if _INTERNAL_MOL_ID_RE.match(explicit_mol_lbl):
                    explicit_mol_lbl = ""

                bbox = mol.get("bbox", [0, 0, 0, 0])
                crop_path = mol.get("crop_path", "")
                assays = list(dict.fromkeys(list(mol.get("assays") or []) + list(assay_map.get(m_id, []))))
                supp_texts = list(dict.fromkeys(list(mol.get("supplementary_texts") or []) + list(supp_text_map.get(m_id, []))))

                if not is_mol_extract and is_markush_scaffold(mol):
                    scaffold_seq += 1
                    m_label = label_map.get(m_id) or explicit_mol_lbl or f"Scaffold {scaffold_seq}"
                    norm_scaffold = normalize_scaffold_cxsmiles(raw_smi)
                    var_symbols = list(extract_scaffold_variation_symbols(raw_smi))
                    pos_vars = extract_position_variations(mol, raw_smi)
                    repeat_units = extract_repeating_units(mol, raw_smi)

                    for ru in repeat_units:
                        sub_sym = str(ru.get("subscript") or "n").strip()
                        if sub_sym and sub_sym not in var_symbols:
                            var_symbols.append(sub_sym)
                        frag_lbl = ru.get("fragment_str") or f"RU{ru.get('unit_index', 1)}"
                        ru_tag = f"[{frag_lbl}]_{sub_sym}"
                        if ru_tag not in var_symbols:
                            var_symbols.append(ru_tag)
                        sum_txt = ru.get("summary")
                        if sum_txt and sum_txt not in supp_texts:
                            supp_texts.append(sum_txt)

                    scaffold_tables = [t for t in tables if m_id in _region_linked_ids(t)]
                    entries: List[SubstituentTableEntry] = []
                    linked_tbl_id = None
                    for t in scaffold_tables:
                        linked_tbl_id = t.get("id")
                        saved_ents = t.get("markush_entries")
                        if isinstance(saved_ents, list) and saved_ents:
                            entries.extend(
                                SubstituentTableEntry(
                                    compound_id=str(e.get("compound_id", "")),
                                    r_groups=dict(e.get("r_groups") or {}),
                                    properties=dict(e.get("properties") or {}),
                                )
                                for e in saved_ents if isinstance(e, dict) and _entry_matches_scaffold(e, m_id, m_label)
                            )
                            continue
                        tbl_rows = t.get("rows")
                        tbl_md, tbl_html = t.get("table_md", ""), t.get("table_html", "")
                        target = tbl_rows if (isinstance(tbl_rows, list) and len(tbl_rows) >= 2) else (tbl_md or tbl_html)
                        if target:
                            try:
                                ext_res = extract_substituents(
                                    target, scaffold_cxsmiles=norm_scaffold or raw_smi, r_symbols=var_symbols or None
                                )
                                if ext_res and ext_res.entries:
                                    entries.extend(ext_res.entries)
                            except Exception as e_ext:
                                log.debug(f"extract_substituents table error: {e_ext}")

                    for tr in (r for r in regions if r.get("category") == "text" and m_id in _region_linked_ids(r)):
                        saved_ents = tr.get("markush_entries")
                        if isinstance(saved_ents, list) and saved_ents:
                            entries.extend(
                                SubstituentTableEntry(
                                    compound_id=str(e.get("compound_id", "")),
                                    r_groups=dict(e.get("r_groups") or {}),
                                    properties=dict(e.get("properties") or {}),
                                )
                                for e in saved_ents if isinstance(e, dict) and _entry_matches_scaffold(e, m_id, m_label)
                            )
                            continue
                        role = tr.get("text_type") or tr.get("role")
                        if (role == "label_text") or (role is None and tr.get("is_label", True)):
                            continue
                        supp_txt = (tr.get("text") or "").strip()
                        if supp_txt:
                            try:
                                ext_res = extract_substituents(
                                    supp_txt, scaffold_cxsmiles=norm_scaffold or raw_smi, r_symbols=var_symbols or None
                                )
                                if ext_res and ext_res.entries:
                                    entries.extend(ext_res.entries)
                            except Exception as e_supp:
                                log.debug(f"extract_substituents text error: {e_supp}")

                    if not entries:
                        for candidate_txt in [m_label] + supp_text_map.get(m_id, []):
                            d_id, inline_r = parse_label_r_definitions(candidate_txt)
                            if inline_r:
                                entries.append(SubstituentTableEntry(compound_id=d_id or f"{m_id}_01", r_groups=inline_r))

                    var_lower = {s.lower() for s in var_symbols}
                    has_r_var = any(s.startswith("r") for s in var_lower)
                    cleaned_entries: List[SubstituentTableEntry] = []
                    for ent in entries:
                        clean_rg = {}
                        extra_props = dict(ent.properties or {})
                        for rk, rv in (ent.r_groups or {}).items():
                            if _is_non_r_assay_column(str(rk), [str(rv)]):
                                if str(rk) not in extra_props:
                                    extra_props[str(rk)] = str(rv)
                            else:
                                clean_rg[rk] = rv
                        if clean_rg:
                            cleaned_entries.append(SubstituentTableEntry(
                                compound_id=ent.compound_id, r_groups=clean_rg, properties=extra_props
                            ))

                    if var_lower and cleaned_entries:
                        def _row_overlaps_vars(rg: Dict[str, Any]) -> bool:
                            for rk in rg:
                                kl = str(rk).strip().lower()
                                if kl in var_lower or any(v.endswith(f"_{kl}") for v in var_lower):
                                    return True
                                if has_r_var and kl in ("r", "r1", "group", "substituent", "ar"):
                                    return True
                            return False
                        matching_ents = [e for e in cleaned_entries if _row_overlaps_vars(e.r_groups)]
                        if matching_ents:
                            cleaned_entries = matching_ents

                    resolved_entries: List[SubstituentTableEntry] = []
                    display_r_groups_list: List[Dict[str, str]] = []
                    sub_has_pos_var_list: List[bool] = []
                    entry_props_list: List[Dict[str, str]] = []
                    for ent in cleaned_entries:
                        asm_r, disp_r, sub_pv = {}, {}, False
                        for rk, rv in (ent.r_groups or {}).items():
                            rv_str = str(rv).strip()
                            if rv_str == "0" and re.match(r"^(?:R\d*|[XYZWQA]\d*)$", rk.strip(), re.IGNORECASE):
                                rv_str = "O"
                            m_tok = _MOL_TOKEN_RE.match(rv_str)
                            if m_tok and m_tok.group(1).upper() in page_mol_map:
                                ref_id = m_tok.group(1).upper()
                                ref_smi = page_mol_map[ref_id]
                                ref_obj = page_mol_obj_map.get(ref_id)
                                if extract_position_variations(ref_obj, ref_smi):
                                    sub_pv = True
                                asm_r[rk] = ref_smi
                                disp_r[rk] = ref_smi.split(" |")[0].strip() or rv_str
                            else:
                                asm_r[rk] = disp_r[rk] = rv_str
                        resolved_entries.append(SubstituentTableEntry(
                            compound_id=ent.compound_id, r_groups=asm_r, properties=dict(ent.properties or {})
                        ))
                        display_r_groups_list.append(disp_r)
                        sub_has_pos_var_list.append(sub_pv)
                        entry_props_list.append(dict(ent.properties or {}))

                    core_mol = build_mol_with_predicted_coords(mol)
                    core_svg = render_clean_svg(core_mol if core_mol is not None else raw_smi, width=360, height=240)
                    core_props = calculate_mol_props(raw_smi)

                    derivatives: List[Dict[str, Any]] = []
                    if resolved_entries:
                        try:
                            assembled = assemble_compounds(norm_scaffold or raw_smi, resolved_entries, generate_svg=False)
                            for a_idx, item in enumerate(assembled):
                                cid = str(item.get("cmpd_id") or f"{m_id}_{a_idx+1:02d}")
                                exp_smi = item.get("expanded_smiles", item.get("smiles", ""))
                                is_val = bool(item.get("valid", True))
                                props = calculate_mol_props(exp_smi)
                                hl_atoms = item.get("highlight_atoms") or []
                                hl_bonds = item.get("highlight_bonds") or []
                                if not hl_atoms:
                                    hl_atoms, hl_bonds = get_substituent_highlights(raw_smi, exp_smi)
                                disp_rg = display_r_groups_list[a_idx] if a_idx < len(display_r_groups_list) else item.get("r_groups", {})
                                sub_pv = sub_has_pos_var_list[a_idx] if a_idx < len(sub_has_pos_var_list) else False
                                undet_pos = (bool(pos_vars) and not any(has_explicit_locant(v) for v in disp_rg.values())) or sub_pv
                                deriv_pvs = item.get("position_variations") or []
                                d_svg = render_clean_svg(
                                    exp_smi, width=320, height=220, highlight_atoms=hl_atoms, highlight_bonds=hl_bonds,
                                    core_mol=core_mol, undetermined_pos_vars=deriv_pvs if undet_pos else None,
                                )
                                row_props = entry_props_list[a_idx] if a_idx < len(entry_props_list) else item.get("properties", {})
                                deriv_item = {
                                    "id": cid, "name": f"Derivative {cid}", "scaffold_id": m_id, "r_groups": disp_rg,
                                    "properties": row_props, "expanded_smiles": exp_smi, "formula": props["formula"], "mw": props["mw"],
                                    "valid": is_val and props["valid"] and ("*" not in exp_smi) and ("." not in exp_smi or undet_pos),
                                    "svg_2d": d_svg, "highlight_atoms": hl_atoms, "highlight_bonds": hl_bonds,
                                    "undetermined_position": undet_pos, "position_variations": deriv_pvs, "assays": assays, "supplementary_texts": supp_texts,
                                }
                                derivatives.append(deriv_item)
                                all_flat_compounds.append(deriv_item)
                        except Exception as e_asm:
                            log.warning(f"assemble_compounds error for scaffold {m_id}: {e_asm}")

                    markush_systems.append({
                        "scaffold_id": m_id, "name": m_label, "label": m_label, "smiles": raw_smi,
                        "formula": core_props.get("formula") or "-", "mw": core_props.get("mw"),
                        "svg_2d": core_svg, "bbox": bbox, "crop_path": crop_path, "variations": var_symbols,
                        "repeating_units": repeat_units, "position_variations": pos_vars,
                        "linked_table_id": linked_tbl_id, "derivatives": derivatives,
                        "derivative_count": len(derivatives), "assays": assays, "supplementary_texts": supp_texts,
                    })
                    scaffold_records.append({
                        "core_id": m_id, "core_name": m_label, "core_smiles": raw_smi,
                        "crop_path": crop_path, "svg": core_svg, "compound_count": len(derivatives),
                    })
                else:
                    discrete_seq += 1
                    m_label = label_map.get(m_id) or explicit_mol_lbl or (f"Molecule {discrete_seq}" if is_mol_extract else f"Compound {discrete_seq}")
                    props = calculate_mol_props(raw_smi)
                    disc_mol = build_mol_with_predicted_coords(mol)
                    d_svg = render_clean_svg(disc_mol if disc_mol is not None else raw_smi, width=320, height=220)
                    disc_props: Dict[str, str] = dict(mol.get("properties") or {})
                    for tr in (r for r in regions if r.get("category") == "text" and m_id in _region_linked_ids(r)):
                        for ent in (tr.get("markush_entries") or []):
                            for pk, pv in (ent.get("properties") or {}).items():
                                if pv and pk not in disc_props:
                                    disc_props[pk] = str(pv)
                    for txt in supp_texts + assays:
                        for m_p in re.finditer(r"([A-Za-z0-9_/%-]+)\s*[:=]\s*([<>~±\d\.\s]+(?:nM|μM|uM|mM|%|mg/kg|g|mg)?)", txt):
                            kp, vp = m_p.group(1).strip(), m_p.group(2).strip()
                            if any(kw in kp.lower() for kw in ("ic50", "ec50", "ki", "kd", "yield", "mp", "purity")):
                                disc_props[kp] = vp
                    disc_item = {
                        "id": m_id, "name": m_label, "label": m_label, "smiles": props["smiles"] or raw_smi,
                        "properties": disc_props, "formula": props["formula"], "mw": props["mw"], "valid": props["valid"],
                        "svg_2d": d_svg, "bbox": bbox, "crop_path": crop_path, "assays": assays, "supplementary_texts": supp_texts,
                    }
                    discrete_compounds.append(disc_item)
                    all_flat_compounds.append(disc_item)

            table_rows = [["ID / Name", "Type", "SMILES", "Formula", "MW", "Assays"]]
            for dc in discrete_compounds:
                mw_str = f"{dc['mw']:.2f}" if dc.get("mw") is not None else "-"
                as_str = "; ".join(dc.get("assays", [])) or "-"
                table_rows.append([dc["name"], "Molecule" if is_mol_extract else "Discrete", dc["smiles"][:30] + "...", dc.get("formula", "-"), mw_str, as_str])
            for ms in markush_systems:
                for d in ms.get("derivatives", []):
                    mw_str = f"{d['mw']:.2f}" if d.get("mw") is not None else "-"
                    as_str = "; ".join(d.get("assays", [])) or "-"
                    r_str = ", ".join(f"{k}={v}" for k, v in d.get("r_groups", {}).items())
                    table_rows.append([d["name"], f"Derivative ({r_str})", d["expanded_smiles"][:30] + "...", d.get("formula", "-"), mw_str, as_str])
            return {
                "discrete_compounds": discrete_compounds, "markush_systems": markush_systems,
                "compounds": all_flat_compounds, "scaffolds": scaffold_records,
                "markdown_table": _rows_to_markdown(table_rows), "is_confirmed": False,
            }
        finally:
            cleanup_memory()
