# -*- coding: utf-8 -*-
"""Substituent SMILES resolution, R-group grafting, and repeat unit variation engine.

Decoupled core grafting operations for Markush scaffold manipulation using RDKit RWMol.
"""

from __future__ import annotations

from functools import lru_cache
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from rdkit import Chem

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
from markushreco.substituent_extraction.rules.patterns import SUBSCRIPT_TRANS
from markushreco.vision.document.schema import RGroupAbbr

log = logging.getLogger(__name__)

_ELEMENT_FORMULA_REGEX = re.compile(r"([A-Z][a-z]+|[A-Z]|[0-9]+|[\(\)])")
_LEADING_NUM_COLON_RE = re.compile(r"^\d+:\s*")
_M_SECTION_RE = re.compile(r"\bm:(\d+):([0-9.]+)")


@lru_cache(maxsize=1024)
def _resolve_substituent_smiles_cached(val_str: str, num_links: int = 1) -> str:
    """Internal cached resolver for substituent SMILES string."""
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
    s = _LEADING_NUM_COLON_RE.sub("", s).strip().rstrip(";,")
    if s not in ("[H]", "H") and "*" not in s and "[" in s:
        m_rad = group_smi_to_mol(s)
        if m_rad is not None and sum(a.GetNumRadicalElectrons() for a in m_rad.GetAtoms()) > 0:
            return _mol_to_substituent_smiles(m_rad)
    return s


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
            return _LEADING_NUM_COLON_RE.sub("", s_str).strip().rstrip(";,")
        subst_val = subst_val.abbr

    val_str = str(subst_val).strip() if subst_val is not None else ""
    return _resolve_substituent_smiles_cached(val_str, num_links)


_resolve_substituent_smiles.cache_info = _resolve_substituent_smiles_cached.cache_info
_resolve_substituent_smiles.cache_clear = _resolve_substituent_smiles_cached.cache_clear


def _find_target_atom_idx(mol: Chem.Mol, clean_label: str) -> Optional[int]:
    """Find the atom index in the scaffold matching an R-group label."""
    norm_target = clean_label.strip().upper().translate(SUBSCRIPT_TRANS)

    for atom in mol.GetAtoms():
        if atom.HasProp("atomLabel"):
            lbl = atom.GetProp("atomLabel").strip().upper().translate(SUBSCRIPT_TRANS)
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


def _extract_scaffold_pos_vars(scaffold_cxsmiles: str) -> List[Dict[str, Any]]:
    """Extract position variations directly from scaffold CXSMILES."""
    if not scaffold_cxsmiles or "|" not in scaffold_cxsmiles:
        return []
    ext = scaffold_cxsmiles.split("|")[1]
    res: List[Dict[str, Any]] = []
    for m in _M_SECTION_RE.finditer(ext):
        try:
            anc_i = int(m.group(1))
            cands = [int(x) for x in m.group(2).split(".") if x.strip().isdigit() and int(x) != anc_i]
            if cands:
                res.append({"anchor_idx": anc_i, "ring_atoms": cands})
        except Exception as e:
            log.debug("Scaffold position variation parsing skipped for token %s: %s", m.group(0), e)
    return res


def _map_derivative_pos_vars(
    scaffold_cxsmiles: str,
    current_mol: Chem.Mol,
    order: List[int],
) -> List[Dict[str, Any]]:
    """Map scaffold position variations to new canonical derivative atom indices."""
    scaf_pvs = _extract_scaffold_pos_vars(scaffold_cxsmiles)
    if not scaf_pvs or not order:
        return []

    old_to_new = {int(old_i): new_i for new_i, old_i in enumerate(order)}
    deriv_pvs: List[Dict[str, Any]] = []

    for pv in scaf_pvs:
        scaf_anc = pv.get("anchor_idx")
        scaf_cands = set(pv.get("ring_atoms") or [])
        if not scaf_cands:
            continue

        new_anc = None
        for b in current_mol.GetBonds():
            u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
            a_u = current_mol.GetAtomWithIdx(u)
            a_v = current_mol.GetAtomWithIdx(v)
            u_orig = a_u.GetIntProp("_orig_idx") if a_u.HasProp("_orig_idx") else None
            v_orig = a_v.GetIntProp("_orig_idx") if a_v.HasProp("_orig_idx") else None

            # Substituted group connects to ring
            if u_orig in scaf_cands and v_orig is None and a_v.HasProp("_hl_sub"):
                new_anc = old_to_new.get(v)
                break
            elif v_orig in scaf_cands and u_orig is None and a_u.HasProp("_hl_sub"):
                new_anc = old_to_new.get(u)
                break
            # Unsubstituted anchor
            elif scaf_anc is not None and (u_orig == scaf_anc or v_orig == scaf_anc):
                new_anc = old_to_new.get(u) if u_orig == scaf_anc else old_to_new.get(v)
                break

        new_cands = []
        for a in current_mol.GetAtoms():
            if a.HasProp("_orig_idx") and a.GetIntProp("_orig_idx") in scaf_cands:
                mapped_i = old_to_new.get(a.GetIdx())
                if mapped_i is not None:
                    new_cands.append(mapped_i)
        new_cands.sort()

        if new_anc is not None and new_cands:
            deriv_pvs.append({
                "anchor_idx": new_anc,
                "ring_atoms": new_cands,
                "label": pv.get("label", ""),
            })

    return deriv_pvs


__all__ = [
    "_ELEMENT_FORMULA_REGEX",
    "_resolve_substituent_smiles",
    "_find_target_atom_idx",
    "apply_repeat_unit_variation",
    "substitute_r_group",
    "_extract_scaffold_pos_vars",
    "_map_derivative_pos_vars",
]
