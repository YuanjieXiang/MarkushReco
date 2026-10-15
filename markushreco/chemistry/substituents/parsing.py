import csv
import logging
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from itertools import product
from typing import List, Optional, Tuple, Union

import requests
from .opsin_adapter import convert_iupac_with_resident_opsin
from rdkit import Chem

from markushreco.settings import settings
from .chemistry import (
    _condensed_formula_list_to_smiles,
    _expand_carbon,
    _parse_formula,
)
from .constant import (
    ABBRS,
    CONVERTIBLE_ELEMENTS,
    FORMULA_ISOMERS,
    MULTIPLIERS,
)
from .formatting import format

log = logging.getLogger(__name__)


class SubstituentSmiles(str):
    """SMILES string with fuzzy equivalence for halogen radicals ([Cl] == *Cl)."""

    def __eq__(self, other):
        if super().__eq__(other):
            return True
        if not isinstance(other, str):
            return False
        s1 = self.replace('*', '').replace('[', '').replace(']', '')
        s2 = other.replace('*', '').replace('[', '').replace(']', '')
        return s1 in ('Cl', 'Br', 'F', 'I') and s1 == s2


@dataclass
class PositionalSubstituent:
    """单个带位置编号的取代基。"""

    position: str
    substituent: str
    smiles: SubstituentSmiles

    def __init__(self, position: str, substituent: str, smiles: str):
        self.position, self.substituent, self.smiles = str(position), str(substituent), SubstituentSmiles(smiles)

    def __iter__(self):
        return iter((self.position, self.substituent, self.smiles))

    def __repr__(self):
        return f"PositionalSubstituent(position={self.position!r}, substituent={self.substituent!r}, smiles={self.smiles!r})"


class PositionalResult(list):
    """带位置取代基结果列表，提供便利属性与格式化输出。"""

    @property
    def smiles(self) -> str:
        if not self:
            return ""
        return str(self[0].smiles) if len(self) == 1 else "; ".join(f"{s.position}:{s.smiles}" for s in self)

    def __str__(self):
        return self.smiles

    def to_dict(self) -> dict:
        return {s.position: str(s.smiles) for s in self}


POSITIONAL_LEAD_RE = re.compile(
    r'^(?:[0-9]+(?:\s*,\s*[0-9]+)*|[omp](?:\s*,\s*[omp])*)\s*-'
)


def is_positional(text: str) -> bool:
    """判断字符串是否为含位置信息的取代基表达式（如 '3,4-Cl', '4-Cl, 2,3-methyl'）。"""
    t = text.strip()
    if POSITIONAL_LEAD_RE.match(t):
        return True
    if ',' in t or ';' in t:
        return any(POSITIONAL_LEAD_RE.match(p) for p in re.split(r'[,;]', t) if p.strip())
    return False


def decompose_positional_tokens(text: str) -> list[tuple[list[str], str]]:
    """将复合位置取代基文本分解为 [(positions_list, substituent_str), ...]

    例如:
        '3,4-Cl' -> [(['3', '4'], 'Cl')]
        '2,3,4-Cl' -> [(['2', '3', '4'], 'Cl')]
        '4-Cl, 2,3-methyl' -> [(['4'], 'Cl'), (['2', '3'], 'methyl')]
        '3,4,5-methyl' -> [(['3', '4', '5'], 'methyl')]
        '3,5-trifluoromethyl' -> [(['3', '5'], 'trifluoromethyl')]
    """
    raw = text.strip()
    pat = re.compile(
        r'(?P<locants>[0-9]+(?:\s*,\s*[0-9]+)*|[omp](?:\s*,\s*[omp])*)'
        r'\s*-\s*'
        r'(?P<subst>[A-Za-z0-9_#+=\(\)\[\]]+(?:\s+[A-Za-z0-9_#+=\(\)\[\]]+)*)'
    )
    matches = list(pat.finditer(raw))
    if not matches:
        return [([''], raw)]

    results = []
    for m in matches:
        locants_str = m.group('locants')
        locs = [x.strip() for x in locants_str.split(',') if x.strip()]
        sub = m.group('subst').strip()
        # 检查 multiplier (di, tri, tetra 等)
        for mult_name, mult_count in MULTIPLIERS.items():
            if sub.lower().startswith(mult_name + '-') and mult_count == len(locs):
                sub = sub[len(mult_name) + 1:]
                break
            elif sub.lower().startswith(mult_name) and mult_count == len(locs) and not sub.lower().startswith('trifluoromethyl'):
                candidate = sub[len(mult_name):]
                if candidate.lower() in ('chloro', 'bromo', 'fluoro', 'iodo', 'methyl', 'ethyl', 'propyl', 'butyl', 'phenyl'):
                    sub = candidate
                    break
        results.append((locs, sub))

    return results


def resolve_single_substituent(sub_text: str) -> str:
    """将单个取代基名称/公式/缩写解析为标准 SMILES。"""
    sub = sub_text.strip()
    if not sub:
        return ""
    if sub in settings.base.abbr_dict:
        return settings.base.abbr_dict[sub]
    if sub in CONVERTIBLE_ELEMENTS:
        return f"*{sub}"
    if sub in ABBRS:
        smi = iupac2smiles(ABBRS[sub])
        if smi:
            return smi
    if sub in FORMULA_ISOMERS:
        return FORMULA_ISOMERS[sub][0]['smiles']
    form_smi = formula2smiles(sub, link_bond_num=1)
    if form_smi:
        return form_smi
    opsin_smi = iupac2smiles(sub)
    if opsin_smi:
        return opsin_smi
    return ""


def parse_positional(raw_text: str) -> PositionalResult:
    """解析含位置信息的取代基文本，分解并返回各连接位置及对应 SMILES。"""
    clauses = decompose_positional_tokens(raw_text)
    results = PositionalResult()
    for positions, sub_str in clauses:
        sub_smi = resolve_single_substituent(sub_str)
        if not sub_smi:
            log.warning(f"Failed to resolve substituent {sub_str} in {raw_text}")
            continue
        for pos in positions:
            results.append(PositionalSubstituent(position=pos, substituent=sub_str, smiles=sub_smi))
    return results


@lru_cache(maxsize=None)
def parse(raw_group_text: str):
    """解析R基团字符的对外接口，输入R基团字符，返回对应的SMILES字符串或PositionalResult对象"""
    raw_group_text = raw_group_text.strip()
    if not raw_group_text or (len(raw_group_text) == 1 and not raw_group_text.isalnum()):
        return "[H]"

    if raw_group_text in settings.base.abbr_dict:
        return settings.base.abbr_dict[raw_group_text]

    # 位置多取代基检测与处理 (如 3,4-Cl, 2,3,4-Cl, 4-Cl, 2,3-methyl 等)
    if is_positional(raw_group_text):
        # 如果包含母核/环体系名称，先检验 OPSIN 是否能将其作为单个完整 IUPAC 取代基解析 (例如 4-methoxy-1-naphthyl, 4-chloro-5,6,7,8-tetrahydronaphthalen-1-ol)
        lower_t = raw_group_text.lower()
        has_parent_ring = any(r in lower_t for r in ('naphth', 'phen', 'pyrid', 'quinol', 'piper', 'azep', 'benzo', 'indol', 'thiophen', 'furan', 'oxazol', 'thiazol', 'ol', 'one', 'acid', 'amide', 'ate'))
        if has_parent_ring:
            norm_whole = re.sub(r'\s*,\s*', '-', raw_group_text)
            whole_opsin = iupac2smiles(norm_whole)
            if whole_opsin:
                return whole_opsin
            whole_opsin_raw = iupac2smiles(raw_group_text)
            if whole_opsin_raw:
                return whole_opsin_raw
        pos_res = parse_positional(raw_group_text)
        if pos_res:
            return pos_res

    chem_groups = format(raw_group_text)
    res = _parse(chem_groups)

    if not res:
        return None
    return res


def _parse(groups):
    """将输入的基团列表转换为单个的SMILES字符串

    Args:
        groups (list): 基团列表

    Returns:
        str: 基团列表对应的SMIELS字符串
    """
    if not groups:
        return None

    smis = []
    # 分三种情况处理，iupac、formula和复合类型
    for group in groups:
        # 复合类型递归处理
        if isinstance(group, list):
            smi = _parse(group)
        elif group.group_type == 'iupac':
            iupac_str = group.value.strip('-')
            smi = iupac2smiles(iupac_str)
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
        smiles = _combine_smis(smis)
        return smiles
    except Exception as e:
        log.debug(f"发生了一个异常: {e}")
        return None


def _combine_single_sequence(smis):
    """顺序连接一组 SMILES，返回 (最终SMILES, 剩余自由基数)。"""
    if not smis:
        return None, float('inf')
    if len(smis) == 1:
        mol = group_smi_to_mol(smis[0])
        if mol is None:
            return None, float('inf')
        rad_count = sum(a.GetNumRadicalElectrons() for a in mol.GetAtoms())
        return _mol_to_substituent_smiles(mol), rad_count

    root_mol = group_smi_to_mol(smis[0])
    if root_mol is None:
        return None, float('inf')

    for smi in smis[1:]:
        root_atom_num = root_mol.GetNumAtoms()
        right_radical_electron_idx = -1
        for i in range(root_atom_num):
            atom = root_mol.GetAtomWithIdx(i)
            if atom.GetNumRadicalElectrons() > 0:
                right_radical_electron_idx = i
        if right_radical_electron_idx == -1:
            return None, float('inf')

        mol = group_smi_to_mol(smi)
        if mol is None:
            return None, float('inf')

        left_radical_electron_idx = -1
        atom_num = mol.GetNumAtoms()
        for i in range(atom_num):
            atom = mol.GetAtomWithIdx(i)
            if atom.GetNumRadicalElectrons() > 0:
                left_radical_electron_idx = i
                break
        if left_radical_electron_idx == -1:
            return None, float('inf')

        combine_mol = Chem.RWMol(Chem.CombineMols(root_mol, mol))
        left_radical_electron_idx += root_atom_num
        combine_mol.AddBond(right_radical_electron_idx, left_radical_electron_idx,
                            order=Chem.rdchem.BondType.SINGLE)
        atom_l = combine_mol.GetAtomWithIdx(left_radical_electron_idx)
        atom_l.SetNumRadicalElectrons(atom_l.GetNumRadicalElectrons() - 1)
        atom_r = combine_mol.GetAtomWithIdx(right_radical_electron_idx)
        atom_r.SetNumRadicalElectrons(atom_r.GetNumRadicalElectrons() - 1)

        root_mol = combine_mol

    total_rads = sum(a.GetNumRadicalElectrons() for a in root_mol.GetAtoms())
    return _mol_to_substituent_smiles(root_mol), total_rads


def _combine_smis(smis):
    """使用RDKit工具将SMILES字符串数组链接起来，考虑多价态与多种异构体可能性。"""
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

    best_smiles = None
    min_leftover_radicals = float('inf')

    for candidate_tuple in product(*expanded_candidates):
        res_smi, leftover_rads = _combine_single_sequence(candidate_tuple)
        if res_smi is not None:
            if leftover_rads < min_leftover_radicals:
                min_leftover_radicals = leftover_rads
                best_smiles = res_smi
                if leftover_rads == 0:
                    break

    return best_smiles


def _mol_to_substituent_smiles(mol) -> str:
    """将含自由基的分子转换为带 * 连接点的标准取代基 SMILES。"""
    if mol is None:
        return ""
    radical_count = sum(atom.GetNumRadicalElectrons() for atom in mol.GetAtoms())
    if radical_count == 0:
        return Chem.MolToSmiles(mol)

    rw = Chem.RWMol(mol)
    atom_count = rw.GetNumAtoms()
    for i in range(atom_count):
        atom = rw.GetAtomWithIdx(i)
        num_rad = atom.GetNumRadicalElectrons()
        if num_rad > 0:
            for _ in range(num_rad):
                dummy_idx = rw.AddAtom(Chem.Atom(0))
                rw.AddBond(i, dummy_idx, Chem.rdchem.BondType.SINGLE)
            atom.SetNumRadicalElectrons(0)

    return Chem.MolToSmiles(rw.GetMol())


def group_smi_to_mol(smiles: str):
    """将基团 SMILES 转换为含自由基电子的 RDKit Mol 对象。
    支持含有多个 * 连接点的多价基团（如 *C(=O)O*、*C(*)(*)OO*）以及卤素/括号自由基。
    """
    if not smiles:
        return None

    # 针对单个卤素或原子如 [Cl], [Br], [F], [I]
    if smiles.startswith('[') and smiles.endswith(']') and len(smiles) in (3, 4) and smiles[1:-1].isalpha():
        mol = Chem.MolFromSmiles(smiles)
        if mol is not None:
            return mol

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        if smiles.count('[') == 1 and smiles.count(']') == 1:
            alt_smiles = smiles.replace('[', '').replace(']', '(*)')
            mol = Chem.MolFromSmiles(alt_smiles)
        if mol is None:
            return None

    has_dummy = any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms())
    if has_dummy:
        mol = Chem.RWMol(mol)
        dummy_indices = [atom.GetIdx() for atom in mol.GetAtoms() if atom.GetAtomicNum() == 0]
        for dummy_idx in reversed(dummy_indices):
            dummy_atom = mol.GetAtomWithIdx(dummy_idx)
            for bond in dummy_atom.GetBonds():
                neighbor = bond.GetOtherAtom(dummy_atom)
                order = int(bond.GetBondTypeAsDouble())
                neighbor.SetNumRadicalElectrons(neighbor.GetNumRadicalElectrons() + order)
            mol.RemoveAtom(dummy_idx)
        mol = mol.GetMol()

    return mol


@lru_cache(maxsize=16384)
def iupac2smiles(iupac_str, use_web_api=None, is_rgroup: bool = True):
    """将分子的IUPAC名转换为SMILES字符串。

    Args:
        iupac_str (str): 符合IUPAC命名规范的字符串。
        use_web_api (bool, optional): 是否使用web api, 如果为否则调用Java库. 默认读 settings。
        is_rgroup (bool): 是否解析的是基团

    Returns:
        str: IUPAC名对应的SMILES字符串, 如果失败则返回空。
    """
    if use_web_api is None:
        use_web_api = settings.base.use_opsin_web_api
    _convert_func = _opsin_web_api if use_web_api else _opsin_py_api

    smiles = _convert_func(iupac_str)

    # 第一种情况，应该加取代基后缀，表示这是一个取代基
    if (not smiles and '*' not in smiles) and (is_rgroup and 'yl' not in iupac_str):
        yl_iupac_str = iupac_str + '-yl'
        smiles = _convert_func(yl_iupac_str)

    if not smiles:
        log.debug("Failed to convert IUPAC name to SMILES string")
    return smiles


def formula2smiles(formula_str: str, link_bond_num: Optional[int] = 1, return_all: bool = False):
    """将化学分子式转换为SMILES字符串，考虑化学价态和多种异构体可能性。

    例如：COO 可解析为酯基/羧酸基 (-C(=O)O-, 可用价态 2) 或过氧醚 (-C-O-O-, 可用价态 4)。

    Args:
        formula_str (str): 化学分子式字符串，如 'COO', 'SO2', 'CH2' 等。
        link_bond_num (int, optional): 与该基团连接的化学键数/有效价态. Defaults to 1.
        return_all (bool, optional): 是否返回所有可能的异构体SMILES列表. Defaults to False.

    Returns:
        str or list[str]: SMILES字符串或异构体SMILES列表
    """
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
        except Exception:
            pass

    formula_list = _expand_carbon(_parse_formula(clean_f))
    smiles = None

    if link_bond_num == 2:
        smi, bonds_left, num_trials, success = _condensed_formula_list_to_smiles(formula_list, 1, 1)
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
    """获取指定分子式的全部已知异构体及其化学价态信息。"""
    clean_f = formula_str.strip()
    if clean_f in FORMULA_ISOMERS:
        return FORMULA_ISOMERS[clean_f]
    smi = formula2smiles(clean_f, link_bond_num=1)
    return [{'name': clean_f, 'smiles': smi, 'valence': 1, 'description': clean_f}] if smi else []


def _opsin_web_api(iupac_name: str) -> str:
    """使用OPSIN官方提供的web api, 将IUPAC名转换为SMILES字符串。"""
    try:
        apiurl = f"https://opsin.ch.cam.ac.uk/opsin/{iupac_name}.json"
        return requests.get(apiurl).json().get('smiles') or ""
    except Exception as e:
        log.error(f"Request to opsin_web_api failed: {e}", exc_info=True)
        return ""


def _opsin_py_api(iupac_name: str) -> str:
    """使用常驻 JVM OPSIN 引擎解析 IUPAC 命名为 SMILES。"""
    try:
        return convert_iupac_with_resident_opsin(iupac_name) or ""
    except Exception as e:
        log.error(f"Error converting IUPAC name '{iupac_name}' with resident OPSIN: {e}")
        return ""
