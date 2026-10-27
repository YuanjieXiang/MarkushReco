# -*- coding: utf-8 -*-
"""CXSMILES Sections and R-Group / Sg-Group Attribute Parser."""

import ast
import re

from rdkit import Chem, rdBase
from rdkit.Chem import rdmolops


def parse_sections(rtable, split_on=","):
    """Parse comma-separated extension sections in CXSMILES tail table (m: and Sg: sections)."""
    if "$" in rtable:
        rtable = rtable[1:]
    sections = rtable.split(split_on)
    sections_list = []
    for i in range(len(sections)):
        if (len(sections[i]) >= 1) and (sections[i][0] == "m"):
            sections_list.append(sections[i])
        if (len(sections[i]) >= 2) and (sections[i][:2] == "Sg"):
            merged_section = sections[i] + ","
            j = i + 1
            while (
                (j < len(sections))
                and (len(sections[j]) >= 1)
                and (sections[j][0] != "m")
                and (sections[j][:2] != "Sg")
            ):
                merged_section += sections[j] + ","
                j += 1
            merged_section = merged_section[:-1]
            sections_list.append(merged_section)
    return sections_list


def parse_m_section(section, split_on=":"):
    """Parse position variation ring section, e.g. m:0:15.16.17.18.19.20"""
    section_list = []
    if (len(section) >= 1) and (section[0] == "m"):
        parts = section.split(split_on)
        m = parts[0]
        atom_connector = parts[1]
        atom_rings = parts[2].split(".")
        section_list.append(m)
        section_list.append(atom_connector)

        for atom_ring in atom_rings:
            section_list.append(atom_ring)
            section_list.append(".")
        section_list = section_list[:-1]
    return section_list


def parse_sg_section(section, split_on=":"):
    """Parse repeat unit Sg section, e.g. Sg:n:11,12:F:ht"""
    section_list = []
    if (len(section) >= 2) and (section[:2] == "Sg"):
        parts = section.split(split_on)
        section_list.append(parts[0])
        section_list.append(parts[1])
        indices = parts[2].split(",")
        for index in indices:
            section_list.append(index)
            section_list.append(",")
        section_list = section_list[:-1]
        section_list.append("<atom_list_end>")
        section_list.extend(parts[3:])
    return section_list


def get_rgroup_current_valence(atom_index, molecule):
    """Compute current total bond order sum for designated atom."""
    current_valence = 0
    for bond in molecule.GetAtomWithIdx(atom_index).GetBonds():
        bond_type = bond.GetBondType()
        if bond_type == Chem.rdchem.BondType.AROMATIC:
            bond_type = 1.5
        current_valence += bond_type
    return int(current_valence)


def get_rgroup_type(rgroup_index, molecule, rgroup_valence):
    """Infer R-group class (residual / heteroatom / linking)."""
    for fragment_indices in rdmolops.GetMolFrags(molecule):
        if (
            (rgroup_index in fragment_indices)
            and (len(fragment_indices) == 2)
            and (rgroup_valence == 1)
        ):
            return "residual"

    rings_atoms = molecule.GetRingInfo().AtomRings()
    for ring_atoms in rings_atoms:
        if rgroup_index in ring_atoms:
            return "heteroatom"

    if rgroup_valence > 1:
        return "linking"
    else:
        return "residual"


def get_text_aliases(cxsmiles, cxsmiles_dataset, verbose=False):
    """Extract alias annotations for R-groups and Sg units from CXSMILES."""
    parser_params = Chem.SmilesParserParams()
    parser_params.strictCXSMILES = False
    parser_params.sanitize = False
    parser_params.removeHs = False
    molecule = Chem.MolFromSmiles(cxsmiles, parser_params)
    rgroups = {}

    for i, atom in enumerate(molecule.GetAtoms()):
        if atom.HasProp("dummyLabel"):
            rgroups[i] = atom.GetProp("dummyLabel")
    if "$" in cxsmiles:
        for i, c in enumerate(cxsmiles.split("$")[1].split(";")):
            if c == "":
                continue
            rgroups[i] = c

    aliases = []
    for rgroup_index, rgroup_label in rgroups.items():
        valence = get_rgroup_current_valence(rgroup_index, molecule)
        aliases.append(
            {
                "label": rgroup_label,
                "type": "r",
                "valence": valence,
                "r_type": get_rgroup_type(rgroup_index, molecule, valence),
            }
        )

    rtable = cxsmiles_dataset.split("|")[1]
    if verbose:
        print(rtable)
    for section in parse_sections(rtable):
        if verbose:
            print(section)
        if not (section[:2] == "Sg"):
            continue
        for i, item in enumerate(parse_sg_section(section)):
            if item == "<atom_list_end>":
                label = parse_sg_section(section)[i + 1]
                break
        aliases.append({"label": label, "type": "sg", "valence": 0})
    return aliases


def cxs_to_m_section(cxs: str) -> dict:
    """Extract and parse all m: position variation ring definitions from CXSMILES extensions."""
    import re
    m_section = {}
    for _ in range(1000):
        m = re.search(
            r"(?:[|,])((?:m:)(\d+:\d+(?:\.\d+)*)(,(\d+:\d+(?:\.\d+)*))+)(?=[|,])",
            cxs,
        )
        if m is None:
            break
        cxs = cxs[: m.start(1)] + m.group(1).replace(",", ",m:") + cxs[m.end(1):]

    m_exts = re.findall(r"(?:[|,])(m:(\d+):((?:\d+\.)*\d+))(?=[|,])", cxs)
    for m_ext in m_exts:
        atom_id = int(m_ext[1])
        endpts = m_ext[2].split(".")
        m_section[atom_id] = endpts

    return {k: sorted(v, key=int) for k, v in m_section.items()}


def cxs_to_sg_section(cxs: str) -> list:
    """Extract all Sg repeat unit definitions from CXSMILES extensions."""
    sg_section = []
    for m in re.finditer(
        r"(?:[|,])(Sg:n:\d+(?:\,\d+)*:([\w\.\'\<\>\= \-\+\(\)\%\*,]*):ht(?::\w*:\w*:)?)(?=[|,])",
        cxs,
    ):
        gs = m.group(1).split(":")
        sg_section.append(
            {
                "atom_ids": sorted([int(i) for i in gs[2].split(",")]),
                "n": m.group(2),
            }
        )
    return sg_section


def extract_m_section_from_molfile(
    molfile_path: str, mol_to_cxsmi_i_mapping: dict
) -> dict:
    """Read m groups from MOL File and map atom connectors and ring endpoints."""
    with rdBase.BlockLogs():
        molecule_mol = Chem.MolFromMolFile(
            molfile_path, strictParsing=False, removeHs=False, sanitize=False
        )
    if molecule_mol is None:
        return {}
    m_section = {}
    for bond in molecule_mol.GetBonds():
        props = bond.GetPropsAsDict()
        if "_MolFileBondEndPts" in props:
            if bond.GetBeginAtom().GetSymbol() == "*":
                atom_connector = bond.GetBeginAtom().GetIdx()
            elif bond.GetEndAtom().GetSymbol() == "*":
                atom_connector = bond.GetEndAtom().GetIdx()
            else:
                atom_connector = min(
                    bond.GetBeginAtom().GetIdx(), bond.GetEndAtom().GetIdx()
                )
            m_section[mol_to_cxsmi_i_mapping[atom_connector]] = [
                str(mol_to_cxsmi_i_mapping[int(c) - 1])
                for c in props["_MolFileBondEndPts"][1:-1].split(" ")[1:]
            ]

    return {k: sorted(v, key=int) for k, v in m_section.items()}


def format_sg_sections_from_cdk(rtable_split: list, verbose: bool = False) -> str:
    """Format and consume Sg section tokens from CDK CXSMILES rtable split."""
    rtable_opt = ""
    for i, s in enumerate(rtable_split):
        if "atomProp" in s or s == "" or "Sg" not in s:
            continue

        parsed_section = [c for c in s.split(":") if c != ""]
        s = ":".join(parsed_section)
        if len(parsed_section) == 3:
            offset = 1
            next_index = rtable_split[i + offset].split(":")
            while len(next_index) == 1:
                s += "," + next_index[0]
                offset += 1
                next_index = rtable_split[i + offset].split(":")
                if verbose:
                    print("Next index:", next_index)
            parsed_section_end = [c for c in next_index if c != ""]
            s += "," + ":".join(parsed_section_end)

        rtable_opt += s + ","
    return rtable_opt


def format_sg_section_entries(sg_section: list) -> str:
    """Format parsed Sg repeat unit list into CXSMILES rtable format."""
    rtable_opt = ""
    for sg in sg_section:
        rtable_opt += (
            "Sg:n:"
            + ",".join([str(i) for i in sg.get("atom_ids", [])])
            + ":"
            + str(sg.get("n", ""))
            + ":ht,"
        )
    return rtable_opt


def append_m_section_to_rtable(rtable_opt: str, m_section: dict) -> str:
    """Append m: position variation entries to rtable and strip trailing comma."""
    for idx, ring_indices in m_section.items():
        rtable_opt += "m:" + str(idx) + ":" + ".".join(ring_indices) + ","
    if rtable_opt.endswith(","):
        rtable_opt = rtable_opt[:-1]
    return rtable_opt


def extract_cdk_coordinates_and_keypoints(rtable: str) -> tuple[str, list]:
    """Extract coordinates and parse keypoints from CDK CXSMILES rtable."""
    coordinates = rtable[rtable.find("("): rtable.find(")") + 1]
    keypoints = [
        ast.literal_eval("[" + c[:-1] + "]") for c in coordinates[1:-1].split(";")
    ]
    rtable = rtable.replace(coordinates, "")
    return rtable, keypoints


def extract_smiles_coordinates_and_keypoints(rtable: str) -> tuple[str, list]:
    """Extract coordinates and parse keypoints from regex CXSMILES rtable."""
    m = re.search(
        r"(\((([-\d.]*,){2}([-\d.]*)?;)+([-\d.]*,){2}([-\d.]*)?\)),?", rtable
    )
    if m is not None:
        coordinates = m.group(1)
    else:
        coordinates = ""
    keypoints = [
        ast.literal_eval("[" + c[:-1] + "]") for c in coordinates[1:-1].split(";")
    ]
    rtable = rtable.replace(coordinates, "")
    return rtable, keypoints


def condense_smiles_labels(
    smiles_opt: str,
    rgroups: dict,
    atomic_symbols_exceptions: list,
    training_dataset: str = None,
    condense_labels: bool = True,
) -> str:
    """Condense wildcard isotopes and exception atoms in SMILES string."""
    if not condense_labels:
        return smiles_opt

    for i, rgroup in rgroups.items():
        first_i = smiles_opt.find(f"[{i + 1}*")
        if first_i == -1:
            continue
        last_i = first_i
        for idx in range(first_i, len(smiles_opt)):
            if smiles_opt[idx] == "]":
                last_i = idx
                break
        if training_dataset and ("mdu_2002" in training_dataset):
            smiles_opt = smiles_opt.replace(
                smiles_opt[first_i: last_i + 1], f"[{rgroup}]"
            )
        else:
            smiles_opt = smiles_opt.replace(
                smiles_opt[first_i: last_i + 1], f"<r>{rgroup}</r>"
            )

    for atom_symbol in atomic_symbols_exceptions:
        smiles_opt = smiles_opt.replace(
            f"[{atom_symbol}]", f"<r>{atom_symbol}</r>"
        )

    return smiles_opt


def build_base_rtable(molecule, rgroups: dict, condense_labels: bool) -> str:
    """Build initial rtable string ($...$ for un-condensed labels, or empty string)."""
    if condense_labels:
        return ""
    rtable_base = "$"
    for i, atom in enumerate(molecule.GetAtoms()):
        if i in rgroups:
            rtable_base += rgroups[i]
        rtable_base += ";"
    rtable_base += "$,"
    return rtable_base


def extract_rgroups_from_mol(molecule, cxsmiles_mol: str) -> tuple[dict, int]:
    """Extract R-groups from molecule atom properties and $$ section."""
    rgroups = {}
    for atom in molecule.GetAtoms():
        i = atom.GetIdx()
        if atom.HasProp("dummyLabel"):
            rgroups[i] = atom.GetProp("dummyLabel")
    n_grps = 0
    if "$" in cxsmiles_mol:
        for i, c in enumerate(cxsmiles_mol.split("$")[1].split(";")):
            n_grps += 1
            if c == "":
                continue
            rgroups[i] = c
    return rgroups, n_grps


def set_molecule_rgroup_wildcards(molecule, rgroups: dict) -> bool:
    """Set atomic number 0 and isotope i+1 for R-group atoms in-place."""
    num_atoms = molecule.GetNumAtoms()
    for i in rgroups:
        if i >= num_atoms:
            return False
        atom = molecule.GetAtomWithIdx(i)
        atom.SetAtomicNum(0)
        atom.SetIsotope(i + 1)
    return True


def assemble_cxsmiles(smiles_opt: str, rtable_opt: str) -> str:
    """Combine smiles_opt and rtable_opt into CXSMILES string."""
    if rtable_opt:
        return f"{smiles_opt}|{rtable_opt}"
    return smiles_opt

