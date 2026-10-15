# -*- coding: utf-8 -*-
"""Topological R-Group Substitution and Molecule Assembler.

Assembles candidate compound structures from Markush scaffold CXSMILES and
extracted R-group definitions using RDKit RWMol topology manipulation.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from rdkit import Chem

from markushreco.vision.document.schema import RGroupAbbr
from markushreco.chemistry.substituents.chemistry import (
    _condensed_formula_list_to_smiles,
    _expand_carbon,
    _parse_formula,
)
from markushreco.chemistry.substituents.constant import FORMULA_ISOMERS
from markushreco.chemistry.substituents.parsing import (
    _mol_to_substituent_smiles,
    group_smi_to_mol,
    parse as abbr_parse,
)
from markushreco.core.constants import COMMON_CHEM_ABBREVIATIONS
from markushreco.chemistry.serialization.cxsmiles_helpers import _is_markush_rgroup_label

log = logging.getLogger(__name__)

_ELEMENT_FORMULA_REGEX = re.compile(r"([A-Z][a-z]+|[A-Z]|[0-9]+|[\(\)])")
_SG_REPEAT_RE = re.compile(r"\bSg:n:([0-9,]+):([^:]*):")


def _extract_sg_repeat_units(cxsmiles: str) -> List[Tuple[List[int], str]]:
    """Extract (atom_indices, normalized_subscript) pairs from CXSMILES Sg:n blocks."""
    units: List[Tuple[List[int], str]] = []
    if not cxsmiles or "|" not in cxsmiles:
        return units
    for m in _SG_REPEAT_RE.finditer(cxsmiles):
        idxs = [int(x) for x in m.group(1).split(",") if x.strip().isdigit()]
        raw_sub = m.group(2).strip()
        sub = "n" if (not raw_sub or raw_sub.lower() in ("r", "ht", "hh", "eu")) else raw_sub
        if idxs:
            units.append((idxs, sub))
    return units


def extract_r_symbols_from_cxsmiles(cxsmiles: str) -> List[str]:
    """Extract distinct genuine R-group and repeating unit symbols from CXSMILES."""
    if not cxsmiles:
        return []
    symbols: List[str] = []
    seen = set()

    label_match = re.search(r"\$(.*?)\$", cxsmiles)
    if label_match:
        for lbl in label_match.group(1).split(";"):
            clean = lbl.strip()
            if clean and clean not in ("*", "_AP", "AP") and clean not in seen:
                if clean not in COMMON_CHEM_ABBREVIATIONS and _is_markush_rgroup_label(clean):
                    seen.add(clean)
                    symbols.append(clean)

    for m in re.findall(r"\[\*?:(\d+)\]", cxsmiles):
        lbl = f"R{m}"
        if lbl not in seen:
            seen.add(lbl)
            symbols.append(lbl)

    for r_sym in re.findall(r"\[([RrXxYy]\d*)\]", cxsmiles):
        norm = r_sym.upper()
        if norm not in seen and _is_markush_rgroup_label(norm):
            seen.add(norm)
            symbols.append(norm)

    for _, sub in _extract_sg_repeat_units(cxsmiles):
        if sub not in seen:
            seen.add(sub)
            symbols.append(sub)

    return symbols


def is_markush_cxsmiles(cxsmiles: str) -> bool:
    """Determine whether a CXSMILES represents a genuine Markush scaffold structure."""
    if not cxsmiles:
        return False
    if extract_r_symbols_from_cxsmiles(cxsmiles):
        return True
    return (",m:" in cxsmiles) or ("|...,Sg:" in cxsmiles) or ("Sg:n:" in cxsmiles)


def _resolve_substituent_smiles(subst_val: Any, num_links: int = 1) -> str:
    """Resolve a substituent representation (str, dict, or RGroupAbbr) into SMILES with '*' attachment points."""
    if isinstance(subst_val, dict):
        subst_val = subst_val.get("smiles") or subst_val.get("abbr")
    if isinstance(subst_val, RGroupAbbr):
        s = subst_val.smiles
        if s:
            s_str = str(s.smiles) if (hasattr(s, "smiles") and s.smiles) else (
                next(iter(s.values()), "") if isinstance(s, dict) else str(s)
            )
            if ";" in s_str:
                s_str = s_str.split(";")[0].strip()
            return re.sub(r"^\d+:\s*", "", s_str).strip().rstrip(";,")
        subst_val = subst_val.abbr

    val_str = str(subst_val).strip() if subst_val is not None else ""
    if not val_str or val_str in ("-", "—", "–", "None", "null"):
        return ""
    val_str = val_str.strip().rstrip(";,")
    if "," in val_str and " " in val_str:
        val_str = val_str.split(",")[0].strip()
    if " |" in val_str:
        val_str = val_str.split(" |")[0].strip()

    if "*" in val_str and val_str.count("*") >= num_links and Chem.MolFromSmiles(val_str) is not None:
        return val_str

    if num_links >= 2:
        if val_str in FORMULA_ISOMERS:
            matched = [iso["smiles"] for iso in FORMULA_ISOMERS[val_str] if iso.get("valence") == num_links]
            if matched:
                return matched[0]
        if "=" in val_str or val_str in ("NH", "NMe"):
            p_raw = abbr_parse(val_str)
            p_str = str(p_raw.smiles if hasattr(p_raw, "smiles") and p_raw.smiles else (p_raw or "")).strip()
            m_rad = group_smi_to_mol(p_str) if p_str else None
            if m_rad is not None and sum(a.GetNumRadicalElectrons() for a in m_rad.GetAtoms()) >= num_links:
                return _mol_to_substituent_smiles(m_rad)
        fl = _expand_carbon(_parse_formula(val_str, regex=_ELEMENT_FORMULA_REGEX))
        if fl:
            c_smi = _condensed_formula_list_to_smiles(fl, num_links, 0)[0]
            if not c_smi and num_links == 2:
                c_smi = _condensed_formula_list_to_smiles(fl, 1, 1)[0]
            if c_smi:
                m_rad = group_smi_to_mol(c_smi)
                if m_rad is not None:
                    return _mol_to_substituent_smiles(m_rad)

    parsed = abbr_parse(val_str)
    s = str(parsed.smiles) if (hasattr(parsed, "smiles") and parsed.smiles) else (str(parsed) if parsed else val_str)
    if ";" in s:
        s = s.split(";")[0].strip()
    s = re.sub(r"^\d+:\s*", "", s).strip().rstrip(";,")
    if s not in ("[H]", "H") and "*" not in s and "[" in s:
        m_rad = group_smi_to_mol(s)
        if m_rad is not None and sum(a.GetNumRadicalElectrons() for a in m_rad.GetAtoms()) > 0:
            return _mol_to_substituent_smiles(m_rad)
    return s


def _find_target_atom_idx(mol: Chem.Mol, clean_label: str) -> Optional[int]:
    """Find the atom index in the scaffold matching an R-group label."""
    norm_target = clean_label.strip().upper()
    for sub, normal in [
        ("¹", "1"), ("₁", "1"), ("²", "2"), ("₂", "2"), ("³", "3"), ("₃", "3"),
        ("⁴", "4"), ("₄", "4"), ("⁵", "5"), ("₅", "5"), ("⁶", "6"), ("₆", "6"),
        ("⁷", "7"), ("₇", "7"), ("⁸", "8"), ("₈", "8"), ("⁹", "9"), ("₉", "9"),
    ]:
        norm_target = norm_target.replace(sub, normal)

    for atom in mol.GetAtoms():
        if atom.HasProp("atomLabel"):
            lbl = atom.GetProp("atomLabel").strip().upper()
            for sub, normal in [("¹", "1"), ("₁", "1"), ("²", "2"), ("₂", "2"), ("³", "3"), ("₃", "3")]:
                lbl = lbl.replace(sub, normal)
            if lbl == norm_target:
                return atom.GetIdx()

    if norm_target.startswith("R") and norm_target[1:].isdigit():
        target_map = int(norm_target[1:])
        for atom in mol.GetAtoms():
            if atom.GetAtomMapNum() == target_map:
                return atom.GetIdx()

    if norm_target in ("*", "R", "R1"):
        dummy_indices = [a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "*"]
        if len(dummy_indices) == 1:
            return dummy_indices[0]
    return None


def apply_repeat_unit_variation(mol: Chem.Mol, unit_orig_indices: List[int], count: int) -> Chem.Mol:
    """Apply repeating unit count (n=0: delete & bridge, n=1: keep & highlight, n>=2: expand & highlight)."""
    if count < 0 or count > 20 or not unit_orig_indices:
        return mol
    orig_set = set(unit_orig_indices)
    unit_set = {
        a.GetIdx() for a in mol.GetAtoms()
        if (a.GetIntProp("_orig_idx") if a.HasProp("_orig_idx") else a.GetIdx()) in orig_set
    }
    if not unit_set:
        return mol

    crossing: List[Tuple[int, int, Chem.BondType]] = []
    for b in mol.GetBonds():
        u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        if (u in unit_set) != (v in unit_set):
            u_in, v_out = (u, v) if u in unit_set else (v, u)
            crossing.append((u_in, v_out, b.GetBondType()))

    rw = Chem.RWMol(mol)
    try:
        if count == 0:
            if len(crossing) >= 2:
                _, out_1, bt_1 = crossing[0]
                _, out_2, _ = crossing[1]
                if out_1 != out_2 and rw.GetBondBetweenAtoms(out_1, out_2) is None:
                    rw.AddBond(out_1, out_2, bt_1)
                rw.GetAtomWithIdx(out_1).SetIntProp("_hl_sub", 1)
                rw.GetAtomWithIdx(out_1).SetIntProp("_hl_bridge", 1)
                rw.GetAtomWithIdx(out_2).SetIntProp("_hl_sub", 1)
                rw.GetAtomWithIdx(out_2).SetIntProp("_hl_bridge", 1)
            for idx in sorted(unit_set, reverse=True):
                rw.RemoveAtom(idx)
            res = rw.GetMol()
            Chem.SanitizeMol(res)
            return res

        for idx in unit_set:
            rw.GetAtomWithIdx(idx).SetIntProp("_hl_sub", 1)
        if count == 1 or len(crossing) < 2:
            return rw.GetMol()

        in_1, out_1, _ = crossing[0]
        in_2, out_2, bt_2 = crossing[1]
        rw.RemoveBond(in_2, out_2)
        unit_list = sorted(unit_set)
        internal_bonds = [
            (b.GetBeginAtomIdx(), b.GetEndAtomIdx(), b.GetBondType())
            for b in mol.GetBonds()
            if b.GetBeginAtomIdx() in unit_set and b.GetEndAtomIdx() in unit_set
        ]
        prev_tail = in_2
        for _ in range(1, count):
            old_to_new: Dict[int, int] = {}
            for u_idx in unit_list:
                orig_a = mol.GetAtomWithIdx(u_idx)
                new_a = Chem.Atom(orig_a.GetAtomicNum())
                new_a.SetFormalCharge(orig_a.GetFormalCharge())
                new_a.SetIsAromatic(orig_a.GetIsAromatic())
                new_a.SetIntProp("_hl_sub", 1)
                old_to_new[u_idx] = rw.AddAtom(new_a)
            for bu, bv, btype in internal_bonds:
                rw.AddBond(old_to_new[bu], old_to_new[bv], btype)
            rw.AddBond(prev_tail, old_to_new[in_1], bt_2)
            prev_tail = old_to_new[in_2]
        rw.AddBond(prev_tail, out_2, bt_2)
        res = rw.GetMol()
        Chem.SanitizeMol(res)
        return res
    except Exception as e:
        log.debug("Repeat unit variation error (n=%s): %s", count, e)
        return mol


def substitute_r_group(mol: Chem.Mol, r_label: str, subst_value: Any) -> Chem.Mol:
    """Substitute a single R-group (monovalent or multivalent linker) onto the molecule."""
    target_idx = _find_target_atom_idx(mol, r_label.strip())
    if target_idx is None:
        return mol
    target_atom = mol.GetAtomWithIdx(target_idx)
    scaffold_neighbors = [
        (nb.GetIdx(), mol.GetBondBetweenAtoms(target_idx, nb.GetIdx()).GetBondType())
        for nb in target_atom.GetNeighbors()
    ]
    num_links = len(scaffold_neighbors)
    if num_links == 0:
        return mol

    subst_smi = _resolve_substituent_smiles(subst_value, num_links=num_links)
    if not subst_smi:
        return mol

    if subst_smi in ("[H]", "H") and num_links == 1:
        rw = Chem.RWMol(mol)
        rw.RemoveAtom(target_idx)
        res = rw.GetMol()
        try:
            Chem.SanitizeMol(res)
            return res
        except Exception:
            return mol

    subst_mol = Chem.MolFromSmiles(subst_smi)
    if subst_mol is None and " |" in subst_smi:
        subst_mol = Chem.MolFromSmiles(subst_smi.split(" |")[0].strip())
    if subst_mol is None:
        return mol

    if any(a.GetNumRadicalElectrons() > 0 for a in subst_mol.GetAtoms()):
        subst_smi_stars = _mol_to_substituent_smiles(subst_mol)
        subst_mol = Chem.MolFromSmiles(subst_smi_stars) or subst_mol

    star_indices: List[int] = []
    attach_slots: List[int] = []
    for a in subst_mol.GetAtoms():
        if a.GetAtomicNum() == 0:
            star_indices.append(a.GetIdx())
            for nb in a.GetNeighbors():
                if nb.GetAtomicNum() != 0:
                    attach_slots.append(nb.GetIdx())
    if not attach_slots:
        non_dummy = [a.GetIdx() for a in subst_mol.GetAtoms() if a.GetAtomicNum() != 0]
        if not non_dummy:
            return mol
        attach_slots = [non_dummy[0]]

    try:
        combined = Chem.CombineMols(mol, subst_mol)
        rw_comb = Chem.RWMol(combined)
        offset = mol.GetNumAtoms()
        for a in subst_mol.GetAtoms():
            if a.GetAtomicNum() != 0:
                comb_a = rw_comb.GetAtomWithIdx(offset + a.GetIdx())
                comb_a.SetIntProp("_hl_sub", 1)
                comb_a.SetNumRadicalElectrons(0)

        for i, (scaf_nb_idx, scaf_btype) in enumerate(scaffold_neighbors):
            slot_idx = attach_slots[min(i, len(attach_slots) - 1)]
            real_attach = offset + slot_idx
            if rw_comb.GetBondBetweenAtoms(scaf_nb_idx, real_attach) is None:
                rw_comb.AddBond(scaf_nb_idx, real_attach, scaf_btype)

        remove_list = [target_idx] + [offset + s_idx for s_idx in star_indices]
        for rem_idx in sorted(set(remove_list), reverse=True):
            rw_comb.RemoveAtom(rem_idx)
        res = rw_comb.GetMol()
        Chem.SanitizeMol(res)
        return res
    except Exception as e:
        log.debug("R-group substitution error for %s (%s): %s", r_label, subst_smi, e)
        return mol


def assemble_compound_with_highlights(
    scaffold_cxsmiles: str,
    r_groups: Dict[str, Any],
) -> Tuple[str, bool, List[int], List[int]]:
    """Assemble compound SMILES and return (canonical_smiles, modified, highlight_atoms, highlight_bonds)."""
    if not scaffold_cxsmiles:
        return "", False, [], []

    mol = Chem.MolFromSmiles(scaffold_cxsmiles)
    if mol is None:
        base_smi = scaffold_cxsmiles.split(" |")[0].strip()
        mol = Chem.MolFromSmiles(base_smi)
    if mol is None:
        return scaffold_cxsmiles, False, [], []

    for a in mol.GetAtoms():
        a.SetIntProp("_orig_idx", a.GetIdx())

    sg_units = _extract_sg_repeat_units(scaffold_cxsmiles)
    current_mol = mol
    modified = False

    for r_lbl, subst_val in (r_groups or {}).items():
        clean_k = str(r_lbl).strip()
        val_s = str(subst_val).strip() if subst_val is not None else ""
        matched_sg = None
        if sg_units and re.match(r"^\d+$", val_s):
            for u_idxs, u_sub in sg_units:
                if (
                    clean_k.lower() == u_sub.lower()
                    or clean_k.lower().endswith(f"_{u_sub.lower()}")
                    or (len(sg_units) == 1 and clean_k.lower() in ("n", "m"))
                ):
                    matched_sg = u_idxs
                    break
        if matched_sg is not None:
            new_mol = apply_repeat_unit_variation(current_mol, matched_sg, int(val_s))
        else:
            new_mol = substitute_r_group(current_mol, clean_k, subst_val)
        if new_mol is not current_mol:
            current_mol = new_mol
            modified = True

    try:
        assembled_smiles = Chem.MolToSmiles(current_mol)
        order = list(current_mol.GetPropsAsDict(True, True).get("_smilesAtomOutputOrder", []))
        can_mol = Chem.MolFromSmiles(assembled_smiles)
        hl_atoms: List[int] = []
        hl_bonds: List[int] = []
        if can_mol is not None and len(order) == can_mol.GetNumAtoms():
            regular_hl = set()
            bridge_hl = set()
            for new_i, old_i in enumerate(order):
                old_a = current_mol.GetAtomWithIdx(int(old_i))
                if old_a.HasProp("_hl_sub"):
                    hl_atoms.append(new_i)
                    if old_a.HasProp("_hl_bridge"):
                        bridge_hl.add(new_i)
                    else:
                        regular_hl.add(new_i)
            for b in can_mol.GetBonds():
                u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
                if u in regular_hl or v in regular_hl or (u in bridge_hl and v in bridge_hl):
                    hl_bonds.append(b.GetIdx())
        return assembled_smiles, modified, hl_atoms, hl_bonds
    except Exception as e:
        log.warning("Failed to canonicalize assembled compound: %s", e)
        return scaffold_cxsmiles, False, [], []


def assemble_compound_smiles(
    scaffold_cxsmiles: str,
    r_groups: Dict[str, Any],
) -> Tuple[str, bool]:
    """Assemble a complete compound SMILES by substituting R-groups into scaffold."""
    smi, mod, _, _ = assemble_compound_with_highlights(scaffold_cxsmiles, r_groups)
    return smi, mod

