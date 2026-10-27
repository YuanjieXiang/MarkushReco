# -*- coding: utf-8 -*-
"""Substituent SMILES parsing, combination, and chemical nomenclature resolution.

Provides pipeline-grade parsing of substituent expressions, IUPAC chemical names,
condensed molecular formulas, and radical graph connections using RDKit and OPSIN.
"""

from __future__ import annotations

from functools import lru_cache
from itertools import product
import logging
import re
from typing import List, Optional, Tuple, Union

from rdkit import Chem
import requests

from markushreco.settings import settings
from .chemistry import (
    _condensed_formula_list_to_smiles,
    _expand_carbon,
    _parse_formula,
)
from .constant import FORMULA_ISOMERS
from .formatting import format
from .opsin_adapter import convert_iupac_with_resident_opsin
from .positional_parser import (
    POSITIONAL_LEAD_RE,
    PositionalResult,
    PositionalSubstituent,
    SubstituentSmiles,
    decompose_positional_tokens,
    is_positional,
    parse_positional,
    resolve_single_substituent,
)

log = logging.getLogger(__name__)


@lru_cache(maxsize=None)
def parse(raw_group_text: str):
    """Public interface for R-group text parsing; returns SMILES string or PositionalResult."""
    raw_group_text = raw_group_text.strip()
    if not raw_group_text or (len(raw_group_text) == 1 and not raw_group_text.isalnum()):
        return "[H]"

    if raw_group_text in settings.base.abbr_dict:
        return settings.base.abbr_dict[raw_group_text]

    # Positional multi-substituent detection and resolution (e.g. 3,4-Cl, 2,3,4-Cl, 4-Cl, 2,3-methyl)
    if is_positional(raw_group_text):
        lower_t = raw_group_text.lower()
        has_parent_ring = any(r in lower_t for r in (
            'naphth', 'phen', 'pyrid', 'quinol', 'piper', 'azep', 'benzo', 'indol',
            'thiophen', 'furan', 'oxazol', 'thiazol', 'ol', 'one', 'acid', 'amide', 'ate',
        ))
        if has_parent_ring:
            norm_whole = re.sub(r'\s*,\s*', '-', raw_group_text)
            whole_opsin = iupac2smiles(norm_whole) or iupac2smiles(raw_group_text)
            if whole_opsin:
                return whole_opsin
        pos_res = parse_positional(raw_group_text)
        if pos_res:
            return pos_res

    chem_groups = format(raw_group_text)
    res = _parse(chem_groups)
    return res if res else None


def _parse(groups):
    """Convert list of parsed group fragments into unified substituent SMILES."""
    if not groups:
        return None

    smis = []
    for group in groups:
        if isinstance(group, list):
            smi = _parse(group)
        elif group.group_type == 'iupac':
            smi = iupac2smiles(group.value.strip('-'))
        elif group.group_type == 'formula':
            if group.value in FORMULA_ISOMERS:
                smi = [iso['smiles'] for iso in FORMULA_ISOMERS[group.value]]
            else:
                smi = formula2smiles(group.value)
        else:
            smi = None
        if not smi:
            log.debug(f"Cannot parse group: {str(group)}")
            return None
        smis.append(smi)
    try:
        return _combine_smis(smis)
    except Exception as e:
        log.debug(f"Exception during substituent parsing: {e}")
        return None


def _combine_single_sequence(smis):
    """Sequentially connect a sequence of radical SMILES fragments; returns (final_smiles, remaining_radicals)."""
    if not smis:
        return None, float('inf')
    if len(smis) == 1:
        mol = group_smi_to_mol(smis[0])
        if mol is None:
            return None, float('inf')
        return _mol_to_substituent_smiles(mol), sum(a.GetNumRadicalElectrons() for a in mol.GetAtoms())

    root_mol = group_smi_to_mol(smis[0])
    if root_mol is None:
        return None, float('inf')

    for smi in smis[1:]:
        root_atom_num = root_mol.GetNumAtoms()
        right_radical_idx = -1
        for i in range(root_atom_num):
            if root_mol.GetAtomWithIdx(i).GetNumRadicalElectrons() > 0:
                right_radical_idx = i
        if right_radical_idx == -1:
            return None, float('inf')

        mol = group_smi_to_mol(smi)
        if mol is None:
            return None, float('inf')

        left_radical_idx = -1
        for i in range(mol.GetNumAtoms()):
            if mol.GetAtomWithIdx(i).GetNumRadicalElectrons() > 0:
                left_radical_idx = i
                break
        if left_radical_idx == -1:
            return None, float('inf')

        combine_mol = Chem.RWMol(Chem.CombineMols(root_mol, mol))
        left_radical_idx += root_atom_num
        combine_mol.AddBond(right_radical_idx, left_radical_idx, order=Chem.rdchem.BondType.SINGLE)
        atom_l = combine_mol.GetAtomWithIdx(left_radical_idx)
        atom_l.SetNumRadicalElectrons(atom_l.GetNumRadicalElectrons() - 1)
        atom_r = combine_mol.GetAtomWithIdx(right_radical_idx)
        atom_r.SetNumRadicalElectrons(atom_r.GetNumRadicalElectrons() - 1)
        root_mol = combine_mol

    total_rads = sum(a.GetNumRadicalElectrons() for a in root_mol.GetAtoms())
    return _mol_to_substituent_smiles(root_mol), total_rads


def _combine_smis(smis):
    """Connect an array of SMILES fragments using RDKit, accounting for polyvalence and isomeric possibilities."""
    if not smis:
        return None

    expanded_candidates = []
    for item in smis:
        if isinstance(item, list):
            expanded_candidates.append(item)
        elif isinstance(item, str) and item in FORMULA_ISOMERS:
            expanded_candidates.append([iso['smiles'] for iso in FORMULA_ISOMERS[item]])
        else:
            expanded_candidates.append([item])

    best_smiles, min_leftover_radicals = None, float('inf')
    for candidate_tuple in product(*expanded_candidates):
        res_smi, leftover_rads = _combine_single_sequence(candidate_tuple)
        if res_smi is not None and leftover_rads < min_leftover_radicals:
            min_leftover_radicals = leftover_rads
            best_smiles = res_smi
            if leftover_rads == 0:
                break

    return best_smiles


def _mol_to_substituent_smiles(mol) -> str:
    """Convert radical molecule graph into canonical substituent SMILES with * attachment points."""
    if mol is None:
        return ""
    if sum(a.GetNumRadicalElectrons() for a in mol.GetAtoms()) == 0:
        return Chem.MolToSmiles(mol)

    rw = Chem.RWMol(mol)
    for i in range(rw.GetNumAtoms()):
        atom = rw.GetAtomWithIdx(i)
        num_rad = atom.GetNumRadicalElectrons()
        if num_rad > 0:
            for _ in range(num_rad):
                dummy_idx = rw.AddAtom(Chem.Atom(0))
                rw.AddBond(i, dummy_idx, Chem.rdchem.BondType.SINGLE)
            atom.SetNumRadicalElectrons(0)

    return Chem.MolToSmiles(rw.GetMol())


@lru_cache(maxsize=2048)
def _cached_group_smi_to_mol(smiles: str) -> Optional[Chem.Mol]:
    if not smiles:
        return None

    if smiles.startswith('[') and smiles.endswith(']') and len(smiles) in (3, 4) and smiles[1:-1].isalpha():
        mol = Chem.MolFromSmiles(smiles)
        if mol is not None:
            return mol
    else:
        mol = Chem.MolFromSmiles(smiles)

    if mol is None:
        if smiles.count('[') == 1 and smiles.count(']') == 1:
            alt_smiles = smiles.replace('[', '').replace(']', '(*)')
            mol = Chem.MolFromSmiles(alt_smiles)
        if mol is None:
            return None

    if any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms()):
        rw = Chem.RWMol(mol)
        dummy_indices = [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() == 0]
        for dummy_idx in reversed(dummy_indices):
            dummy_atom = rw.GetAtomWithIdx(dummy_idx)
            for bond in dummy_atom.GetBonds():
                neighbor = bond.GetOtherAtom(dummy_atom)
                order = int(bond.GetBondTypeAsDouble())
                neighbor.SetNumRadicalElectrons(neighbor.GetNumRadicalElectrons() + order)
            rw.RemoveAtom(dummy_idx)
        mol = rw.GetMol()

    return mol


def group_smi_to_mol(smiles: str) -> Optional[Chem.Mol]:
    """Convert substituent SMILES to RDKit Mol with explicit radical electrons."""
    m = _cached_group_smi_to_mol(smiles)
    return Chem.Mol(m) if m is not None else None


@lru_cache(maxsize=16384)
def iupac2smiles(iupac_str, use_web_api=None, is_rgroup: bool = True):
    """Convert IUPAC chemical name into canonical SMILES."""
    if use_web_api is None:
        use_web_api = settings.base.use_opsin_web_api
    _convert_func = _opsin_web_api if use_web_api else _opsin_py_api
    smiles = _convert_func(iupac_str)

    if not smiles and is_rgroup and 'yl' not in iupac_str:
        smiles = _convert_func(iupac_str + '-yl')

    if not smiles:
        log.debug("Failed to convert IUPAC name to SMILES string")
    return smiles


def formula2smiles(formula_str: str, link_bond_num: Optional[int] = 1, return_all: bool = False):
    """Convert condensed molecular formula to SMILES, considering valence states and structural isomers."""
    clean_f = formula_str.strip()

    if clean_f in FORMULA_ISOMERS:
        isomers = FORMULA_ISOMERS[clean_f]
        if return_all:
            return [iso['smiles'] for iso in isomers]
        if link_bond_num is not None:
            matched = [iso['smiles'] for iso in isomers if iso['valence'] == link_bond_num]
            if matched:
                return matched[0]
        return isomers[0]['smiles']

    if link_bond_num and link_bond_num > 2:
        try:
            from .geometry import formula_to_multilink_smiles
            multi_smi = formula_to_multilink_smiles(clean_f, link_bond_num)
            if multi_smi:
                return [multi_smi] if return_all else multi_smi
        except Exception as e:
            log.debug("Multilink formula resolution failed for %s (valence=%s): %s", clean_f, link_bond_num, e)

    formula_list = _expand_carbon(_parse_formula(clean_f))
    smiles = None
    if link_bond_num == 2:
        smi, _, _, success = _condensed_formula_list_to_smiles(formula_list, 1, 1)
        if success:
            smiles = smi

    if not smiles:
        start_b = 1 if link_bond_num is None else link_bond_num
        smi, _, _, success = _condensed_formula_list_to_smiles(formula_list, start_b, None)
        if not success and start_b != 1:
            smi, _, _, success = _condensed_formula_list_to_smiles(formula_list, 1, None)
        if success:
            smiles = smi

    if not smiles:
        log.error(f"Cannot parse formula: {formula_str}")
        return [] if return_all else ""

    return [smiles] if return_all else smiles


def get_formula_isomers(formula_str: str) -> list[dict]:
    """Retrieve all known structural isomers and valence metadata for a given condensed formula."""
    clean_f = formula_str.strip()
    if clean_f in FORMULA_ISOMERS:
        return FORMULA_ISOMERS[clean_f]
    smi = formula2smiles(clean_f, link_bond_num=1)
    return [{'name': clean_f, 'smiles': smi, 'valence': 1, 'description': clean_f}] if smi else []


def _opsin_web_api(iupac_name: str) -> str:
    """Resolve IUPAC name to SMILES using official OPSIN REST API endpoint."""
    try:
        apiurl = f"https://opsin.ch.cam.ac.uk/opsin/{iupac_name}.json"
        return requests.get(apiurl).json().get('smiles') or ""
    except Exception as e:
        log.error(f"Request to opsin_web_api failed: {e}", exc_info=True)
        return ""


def _opsin_py_api(iupac_name: str) -> str:
    """Resolve IUPAC chemical name to SMILES using resident in-process OPSIN engine."""
    try:
        return convert_iupac_with_resident_opsin(iupac_name) or ""
    except Exception as e:
        log.error(f"Error converting IUPAC name '{iupac_name}' with resident OPSIN: {e}")
        return ""


__all__ = [
    "SubstituentSmiles",
    "PositionalSubstituent",
    "PositionalResult",
    "POSITIONAL_LEAD_RE",
    "is_positional",
    "decompose_positional_tokens",
    "resolve_single_substituent",
    "parse_positional",
    "parse",
    "_parse",
    "_combine_single_sequence",
    "_combine_smis",
    "_mol_to_substituent_smiles",
    "group_smi_to_mol",
    "iupac2smiles",
    "formula2smiles",
    "get_formula_isomers",
    "_opsin_web_api",
    "_opsin_py_api",
]
