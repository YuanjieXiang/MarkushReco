import logging
import sys
import os
import re
import threading
from pathlib import Path
from typing import List

log = logging.getLogger(__name__)

# 预先在主线程初始化进程池退出机制，防止后台线程首次 import 时触发 atexit 注册冲突
try:
    import concurrent.futures.process
    import joblib
except Exception:
    pass

# 模型全局并发推理锁，避免多线程调度单例模型时的资源争抢与显存冲突
_GPU_INFERENCE_LOCK = threading.RLock()
_MOL_INFERENCE_LOCK = _GPU_INFERENCE_LOCK
_BRACKET_INFERENCE_LOCK = _GPU_INFERENCE_LOCK
_DOC_INFERENCE_LOCK = _GPU_INFERENCE_LOCK

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_MOLSCRIBE_PARENT = PROJECT_ROOT / "external"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from markushreco.core.utils.dependency_resolver import ensure_molscribe_available
ensure_molscribe_available(required=False)

from markushreco.vision.document.labels import TEXT_LABELS, TABLE_LABELS
from markushreco.vision.document.table_struct import _parse_html_table
from markushreco.core.utils.table_format import (
    rows_to_markdown,
    rows_to_html,
    _rows_to_markdown,
    _rows_to_html,
)

from markushreco.core.constants.elements import ELEMENT_SYMBOLS as STANDARD_ELEMENTS
from markushreco.core.constants.abbreviations import COMMON_CHEM_ABBREVIATIONS

_AMBIGUOUS_ABBR_ELEMENTS = {"Ac", "Pr", "Ts", "Ar", "W", "Y"}
_PURE_PERIODIC_ELEMENTS = STANDARD_ELEMENTS - _AMBIGUOUS_ABBR_ELEMENTS

# Filter out elemental symbols and simple charged ions (e.g. Cl, Br, F, I, H, N+, O-, O+, C-) so they parse as genuine atoms
FORCED_SUPERATOMS = (
    {
        a for a in COMMON_CHEM_ABBREVIATIONS
        if a not in _PURE_PERIODIC_ELEMENTS
        and not (len(a) <= 3 and any(ch in "+-" for ch in a) and a[0].upper() in STANDARD_ELEMENTS)
    }
    | {
        "Me", "Et", "Pr", "iPr", "nPr", "Bu", "iBu", "sBu", "tBu", "nBu",
        "Ph", "Bn", "Bz", "Tol", "Xy", "Mes", "Tr", "Cp",
        "Ac", "Tf", "Ts", "Ms", "Bs", "Ns",
        "Boc", "Cbz", "Fmoc", "Alloc", "Teoc",
        "OMe", "OEt", "OPr", "OiPr", "OBu", "OtBu", "OBn", "OPh", "OAc", "OTs", "OTf", "OMs",
        "SMe", "SEt", "SPh", "SBn",
        "NMe2", "NEt2", "NHMe", "NHEt", "NHAc", "NHBoc", "NHCbz",
        "CF3", "CCl3", "CHF2", "CH2F",
        "NO2", "NO", "SO2", "SO3", "SO3H", "PO3", "PO3H2", "PO4",
        "COOH", "COOMe", "COOEt", "COOtBu", "COOBn", "COOPh",
        "CONH2", "CONHMe", "CONMe2", "CONHEt", "CONNEt2",
        "CHO", "CN", "NC", "SCN", "NCS", "N3",
        "TMS", "TES", "TIPS", "TBDMS", "TBS", "TBDPS",
    }
) - _PURE_PERIODIC_ELEMENTS



def clean_chiral_symbol(raw: str) -> str:
    if not raw:
        return raw
    s = str(raw).strip()
    m = re.match(r"^([A-Z][a-z]?)@{1,2}$", s)
    if m:
        return m.group(1)
    m = re.match(r"^\[([A-Z][a-z]?)@{1,2}\]$", s)
    if m:
        return m.group(1)
    m = re.match(r"^\[([A-Z][a-z]?)@{1,2}H\d*\]$", s)
    if m:
        return m.group(1)
    inner = s[1:-1].strip() if s.startswith("[") and s.endswith("]") else s
    inner_no_at = re.sub(r"@{1,2}", "", inner)
    if inner_no_at.capitalize() in STANDARD_ELEMENTS:
        return inner_no_at.capitalize()
    return f"[{inner_no_at}]" if s.startswith("[") and s.endswith("]") else inner_no_at


def parse_charged_element(raw_sym: str, default_charge: int = 0):
    if not raw_sym:
        return None, 0, 0, False
    s = str(raw_sym).strip()
    if s in FORCED_SUPERATOMS or s in ("*", "_AP"):
        return None, 0, 0, False
    if s.startswith("R") and (len(s) == 1 or s[1:].isdigit() or s[1:] in "abcdef"):
        return None, 0, 0, False
    if s.endswith("*") and s[:-1].isdigit():
        return None, 0, 0, False

    inner = s
    if inner.startswith("[") and inner.endswith("]"):
        inner = inner[1:-1].strip()

    if inner in FORCED_SUPERATOMS or inner in ("*", "_AP"):
        return None, 0, 0, False

    if "@" in inner:
        inner = re.sub(r"@{1,2}", "", inner)

    m = re.match(r"^([A-Za-z][a-z]?)(H\d*)?([+-]+\d*|\d+[+-]+)?$", inner)
    if not m:
        norm_elem = inner.capitalize() if len(inner) <= 2 else inner
        if norm_elem in STANDARD_ELEMENTS:
            return norm_elem, int(default_charge), 0, True
        return None, 0, 0, False

    elem_raw, h_raw, chg_raw = m.group(1), m.group(2), m.group(3)
    elem = elem_raw.capitalize()
    if elem not in STANDARD_ELEMENTS:
        return None, 0, 0, False

    hs = 0
    if h_raw:
        h_str = h_raw[1:]
        hs = int(h_str) if h_str else 1

    chg = int(default_charge)
    if chg_raw:
        if set(chg_raw) == {"+"}:
            chg = len(chg_raw)
        elif set(chg_raw) == {"-"}:
            chg = -len(chg_raw)
        elif chg_raw.endswith("+"):
            val_str = chg_raw.rstrip("+")
            chg = int(val_str) if val_str.isdigit() else chg_raw.count("+")
        elif chg_raw.endswith("-"):
            val_str = chg_raw.rstrip("-")
            chg = -int(val_str) if val_str.isdigit() else -chg_raw.count("-")
        elif chg_raw.startswith("+"):
            val_str = chg_raw.lstrip("+")
            chg = int(val_str) if val_str.isdigit() else chg_raw.count("+")
        elif chg_raw.startswith("-"):
            val_str = chg_raw.lstrip("-")
            chg = -int(val_str) if val_str.isdigit() else -chg_raw.count("-")

    return elem, chg, hs, True


def normalize_atom_dict(a: dict) -> dict:
    raw_sym = str(a.get("symbol", "C")).strip()
    raw_lab = a.get("label")
    charge_val = int(a.get("charge", 0))
    existing_hs = int(a.get("num_hs", 0))
    existing_no_implicit = bool(a.get("no_implicit", False))
    if isinstance(raw_lab, str):
        raw_lab = raw_lab.strip()
    if not raw_lab:
        raw_lab = None

    if "@" in raw_sym:
        raw_sym = clean_chiral_symbol(raw_sym)
        a["symbol"] = raw_sym
    if raw_lab and "@" in raw_lab:
        raw_lab = clean_chiral_symbol(raw_lab)
        a["label"] = raw_lab

    if raw_lab in ("*", "[*]", "_AP", "[_AP]", "AP", "[AP]"):
        a["symbol"] = "*"
        a["label"] = "_AP"
        a["is_attachment_point"] = True
        return a

    if raw_lab:
        elem, chg, hs, is_elem = parse_charged_element(raw_lab, charge_val)
        if is_elem:
            a["symbol"] = elem
            a["label"] = None
            a["charge"] = chg
            final_hs = hs if hs > 0 else existing_hs
            a["num_hs"] = final_hs
            a["no_implicit"] = True
            return a
        clean_lab = raw_lab[1:-1].strip() if (raw_lab.startswith("[") and raw_lab.endswith("]")) else raw_lab
        a["symbol"] = "*"
        a["label"] = clean_lab or raw_lab
        return a

    if raw_sym in ("*", "[*]", "_AP", "[_AP]"):
        a["symbol"] = "*"
        a["label"] = "_AP"
        a["is_attachment_point"] = True
        return a

    had_brackets = raw_sym.startswith("[") and raw_sym.endswith("]")
    elem, chg, hs, is_elem = parse_charged_element(raw_sym, charge_val)
    if is_elem:
        a["symbol"] = elem
        a["label"] = None
        a["charge"] = chg
        final_hs = hs if hs > 0 else existing_hs
        a["num_hs"] = final_hs
        if had_brackets or chg != 0 or final_hs > 0 or existing_no_implicit:
            a["no_implicit"] = True
        return a

    is_rgroup = False
    if raw_sym.startswith("R") and (len(raw_sym) == 1 or raw_sym[1:].isdigit() or raw_sym[1:] in "abcdef"):
        is_rgroup = True
    elif raw_sym.endswith("*") and raw_sym[:-1].isdigit():
        raw_sym = "R" + raw_sym[:-1]
        is_rgroup = True

    if (
        is_rgroup
        or raw_sym in FORCED_SUPERATOMS
        or any(ch.isdigit() for ch in raw_sym)
        or len(raw_sym) > 2
        or raw_sym not in STANDARD_ELEMENTS
    ):
        a["symbol"] = "*"
        a["label"] = raw_sym
    else:
        norm_sym = raw_sym.capitalize() if len(raw_sym) <= 2 else raw_sym
        a["symbol"] = norm_sym
        a["label"] = None
        if charge_val != 0:
            a["charge"] = charge_val
            a["no_implicit"] = True

    return a


def graph_to_smiles(
    atoms: list,
    bonds: list,
    brackets: list = None,
) -> str:
    """使用 RDKit 将 2D 图结构转换为标准 CXSMILES (含 |$...$| 扩展段)"""
    try:
        from rdkit import Chem
    except ImportError:
        return ""

    if not atoms:
        return ""

    try:
        rw = Chem.RWMol()
        atom_idx_map = {}

        for i, a in enumerate(atoms):
            norm_a = dict(a)
            normalize_atom_dict(norm_a)

            sym = norm_a.get("symbol", "C")
            label = norm_a.get("label")
            charge = int(norm_a.get("charge", 0))
            num_hs = int(norm_a.get("num_hs", 0))
            no_implicit = bool(norm_a.get("no_implicit", False))

            if sym == "*" or label:
                if label:
                    elem, chg, hs, is_elem = parse_charged_element(label, charge)
                    if is_elem:
                        sym, label, charge, num_hs = elem, None, chg, hs
                        no_implicit = True

            if sym == "*" or label:
                atom = Chem.Atom(0)
                atom_label = str(label) if label else "_AP"
                atom.SetProp("atomLabel", atom_label)
            else:
                try:
                    atom = Chem.Atom(sym)
                    if charge:
                        atom.SetFormalCharge(charge)
                    if no_implicit or num_hs > 0:
                        atom.SetNumExplicitHs(num_hs)
                        atom.SetNoImplicit(True)
                except (ValueError, RuntimeError) as e:
                    log.debug("Chem.Atom(%s) creation failed (%s), fallback to dummy atom", sym, e)
                    atom = Chem.Atom(0)
                    if sym != "C":
                        atom.SetProp("atomLabel", sym)
                except Exception as e:
                    log.debug("Unexpected error creating Chem.Atom(%s): %s", sym, e)
                    atom = Chem.Atom(0)
                    if sym != "C":
                        atom.SetProp("atomLabel", sym)

            idx = rw.AddAtom(atom)
            atom_idx_map[i] = idx

        bond_type_map = {
            1: Chem.BondType.SINGLE,
            2: Chem.BondType.DOUBLE,
            3: Chem.BondType.TRIPLE,
            4: Chem.BondType.AROMATIC,
            5: Chem.BondType.SINGLE,
            6: Chem.BondType.SINGLE,
            7: Chem.BondType.SINGLE,
        }

        for b in bonds:
            if isinstance(b, list) and len(b) >= 2:
                u, v = b[0], b[1]
                order = b[2] if len(b) > 2 else 1
            elif isinstance(b, dict):
                u = b.get("endpoint_atoms", [0, 1])[0] if "endpoint_atoms" in b else b.get("u", b.get("atom1", 0))
                v = b.get("endpoint_atoms", [0, 1])[1] if "endpoint_atoms" in b else b.get("v", b.get("atom2", 1))
                order = b.get("bond_type", b.get("order", b.get("type", 1)))
                if isinstance(order, str):
                    t_map = {"single": 1, "double": 2, "triple": 3, "aromatic": 4, "wedge": 5, "dash": 6}
                    order = t_map.get(order.lower(), 1)
            else:
                continue

            try:
                u, v, order = int(u), int(v), int(order)
            except (TypeError, ValueError):
                continue

            if u in atom_idx_map and v in atom_idx_map and u != v:
                b_type = bond_type_map.get(order, Chem.BondType.SINGLE)
                existing_bond = rw.GetBondBetweenAtoms(atom_idx_map[u], atom_idx_map[v])
                if not existing_bond:
                    rw.AddBond(atom_idx_map[u], atom_idx_map[v], b_type)
                    if order == 4:
                        rw.GetAtomWithIdx(atom_idx_map[u]).SetIsAromatic(True)
                        rw.GetAtomWithIdx(atom_idx_map[v]).SetIsAromatic(True)

        mol = rw.GetMol()
        try:
            Chem.SanitizeMol(mol, sanitizeOps=Chem.SANITIZE_ALL ^ Chem.SANITIZE_KEKULIZE ^ Chem.SANITIZE_SETAROMATICITY)
        except Exception as e:
            log.debug("SanitizeMol warning in graph_to_smiles: %s", e)

        has_dummy_labels = any(a.HasProp("atomLabel") for a in mol.GetAtoms())
        has_sgroups = hasattr(mol, "GetSubstanceGroups") and len(mol.GetSubstanceGroups()) > 0
        if not has_dummy_labels and not has_sgroups:
            try:
                return Chem.MolToSmiles(mol)
            except Exception as e:
                log.debug("MolToSmiles fallback to CXSmiles: %s", e)

        try:
            return Chem.MolToCXSmiles(mol)
        except Exception as e:
            log.debug("MolToCXSmiles failed (%s), fallback to MolToSmiles", e)
            try:
                return Chem.MolToSmiles(mol)
            except Exception as e2:
                log.debug("Fallback MolToSmiles failed: %s", e2)
                return ""
    except Exception as e:
        log.debug("graph_to_smiles unexpected error: %s", e)
        return ""


def normalize_scaffold_cxsmiles(scaffold: str) -> str:
    """归一化骨架 CXSMILES，确保 [R1]、[R2] 与未标记通配符 [*] 可供拓扑取代"""
    if not scaffold:
        return ""
    from rdkit import Chem
    parts = scaffold.split(" |", 1)
    base_smi = parts[0]
    ext_block = f" |{parts[1]}" if len(parts) > 1 else ""
    base_smi = re.sub(r'\[[Rr](\d+)\]', r'[*:\1]', base_smi)
    if not ext_block:
        base_smi = re.sub(r'(?<!\[)[Rr](\d+)(?!\])', r'[*:\1]', base_smi)
    s = base_smi + ext_block
    m = Chem.MolFromSmiles(s) or Chem.MolFromSmiles(base_smi)
    if m:
        cands = [
            a for a in m.GetAtoms()
            if a.GetSymbol() == "*" and a.GetAtomMapNum() == 0 and not a.HasProp("atomLabel")
        ]
        if cands:
            ex = {a.GetAtomMapNum() for a in m.GetAtoms() if a.GetAtomMapNum() > 0}
            nxt = 1
            for a in cands:
                while nxt in ex:
                    nxt += 1
                a.SetAtomMapNum(nxt)
                ex.add(nxt)
            has_cx = any(a.HasProp("atomLabel") for a in m.GetAtoms()) or bool(ext_block)
            s = Chem.MolToCXSmiles(m) if has_cx else Chem.MolToSmiles(m)
    return s



