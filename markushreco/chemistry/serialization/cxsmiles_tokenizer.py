#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CXSMILES Tokenizer and Format Conversion Core Module."""

import re
from rdkit import Chem, rdBase

from markushreco.chemistry.serialization.cxsmiles_vocab import (
    ATOMIC_SYMBOLS_EXCEPTIONS,
    build_default_cxsmiles_vocabulary,
)
from markushreco.chemistry.serialization.cxsmiles_sections import (
    append_m_section_to_rtable,
    assemble_cxsmiles,
    build_base_rtable,
    condense_smiles_labels,
    cxs_to_m_section,
    cxs_to_sg_section,
    extract_cdk_coordinates_and_keypoints,
    extract_m_section_from_molfile,
    extract_rgroups_from_mol,
    extract_smiles_coordinates_and_keypoints,
    format_sg_section_entries,
    format_sg_sections_from_cdk,
    get_rgroup_current_valence,
    get_rgroup_type,
    get_text_aliases,
    parse_m_section,
    parse_sections,
    parse_sg_section,
    set_molecule_rgroup_wildcards,
)


class CXSMILESTokenizer:
    """Tokenizer and serializer for Markush CXSMILES notation."""

    def __init__(self, training_dataset=None, condense_labels=True):
        self.atomic_symbols_exceptions = ATOMIC_SYMBOLS_EXCEPTIONS
        self.vocabulary = build_default_cxsmiles_vocabulary()
        self.training_dataset = training_dataset
        self.condense_labels = condense_labels

    def parse_sections(self, rtable, split_on=","):
        return parse_sections(rtable, split_on=split_on)

    def parse_m_section(self, section, split_on=":"):
        return parse_m_section(section, split_on=split_on)

    def parse_sg_section(self, section, split_on=":"):
        return parse_sg_section(section, split_on=split_on)

    def get_rgroup_current_valence(self, atom_index, molecule):
        return get_rgroup_current_valence(atom_index, molecule)

    def get_rgroup_type(self, rgroup_index, molecule, rgroup_valence):
        return get_rgroup_type(rgroup_index, molecule, rgroup_valence)

    def get_text_aliases(self, cxsmiles, cxsmiles_dataset, verbose=False):
        return get_text_aliases(cxsmiles, cxsmiles_dataset, verbose=verbose)

    def _cxs_to_m_section(self, cxs: str) -> dict:
        return cxs_to_m_section(cxs)

    def _cxs_to_sg_section(self, cxs: str) -> list:
        return cxs_to_sg_section(cxs)

    def convert_cdk_to_opt(
        self, cxsmiles_mol, molfile_path, mol_to_cxsmi_i_mapping, verbose=False
    ):
        """Convert CDK-generated CXSMILES into optimized representation with embedded labels."""
        with rdBase.BlockLogs():
            parser_params = Chem.SmilesParserParams()
            parser_params.strictCXSMILES = False
            parser_params.sanitize = False
            parser_params.removeHs = False
            molecule = Chem.MolFromSmiles(cxsmiles_mol, parser_params)
        if molecule is None:
            print("Invalid CXSMILES")
            return None, []

        rgroups, _ = extract_rgroups_from_mol(molecule, cxsmiles_mol)
        if verbose:
            print(f"R Groups: {rgroups}")

        m_section = extract_m_section_from_molfile(
            molfile_path, mol_to_cxsmi_i_mapping
        )
        if verbose:
            print("m_section:", m_section)

        set_molecule_rgroup_wildcards(molecule, rgroups)

        with rdBase.BlockLogs():
            cxsmiles = Chem.MolToCXSmiles(molecule, canonical=False)
        if verbose:
            print(f"cxsmiles: {cxsmiles}")

        smiles_opt = cxsmiles.split("|")[0].strip()
        if verbose:
            print(f"smiles_opt 1: {smiles_opt}")

        smiles_opt = condense_smiles_labels(
            smiles_opt,
            rgroups,
            self.atomic_symbols_exceptions,
            training_dataset=self.training_dataset,
            condense_labels=self.condense_labels,
        )
        if verbose:
            print(f"smiles_opt 2: {smiles_opt}")

        rtable = cxsmiles.split("|")[1] if len(cxsmiles.split("|")) > 1 else ""
        rtable, keypoints = extract_cdk_coordinates_and_keypoints(rtable)

        rtable_opt = build_base_rtable(molecule, rgroups, self.condense_labels)
        rtable_split = rtable.split(",")

        rtable_opt += format_sg_sections_from_cdk(rtable_split, verbose=verbose)
        rtable_opt = append_m_section_to_rtable(rtable_opt, m_section)

        if verbose:
            print(f"rtable_opt: {rtable_opt}")
            print(f"rtable_split: {rtable_split}")

        cxsmiles_opt = assemble_cxsmiles(smiles_opt, rtable_opt)
        if verbose:
            print(f"cxsmiles_opt 3: {cxsmiles_opt}")
        return cxsmiles_opt, keypoints

    def convert_smiles_to_opt(
        self, cxsmiles_mol: str, verbose: bool = False
    ) -> tuple[str | None, list]:
        """Convert standard CXSMILES into optimized representation with embedded labels."""
        with rdBase.BlockLogs():
            parser_params = Chem.SmilesParserParams()
            parser_params.strictCXSMILES = False
            parser_params.sanitize = False
            parser_params.removeHs = False
            molecule = Chem.MolFromSmiles(cxsmiles_mol, parser_params)
        if molecule is None:
            print("Invalid CXSMILES")
            return None, []

        rgroups, n_grps = extract_rgroups_from_mol(molecule, cxsmiles_mol)
        if molecule.GetNumAtoms() != n_grps and n_grps > 0:
            print("Invalid CXSMILES")
            return None, []

        if verbose:
            print(f"R Groups: {rgroups}")

        m_section = self._cxs_to_m_section(cxsmiles_mol)
        if verbose:
            print("m_section:", m_section)

        if not set_molecule_rgroup_wildcards(molecule, rgroups):
            print(f"problem with {cxsmiles_mol}", flush=True)
            exit(-1)

        with rdBase.BlockLogs():
            cxsmiles = Chem.MolToCXSmiles(molecule, canonical=False)
        if verbose:
            print(f"cxsmiles: {cxsmiles}")

        smiles_opt = cxsmiles.split("|")[0].strip()
        if verbose:
            print(f"smiles_opt 1: {smiles_opt}")

        smiles_opt = condense_smiles_labels(
            smiles_opt,
            rgroups,
            self.atomic_symbols_exceptions,
            training_dataset=self.training_dataset,
            condense_labels=self.condense_labels,
        )
        if verbose:
            print(f"smiles_opt 2: {smiles_opt}")

        rtable = cxsmiles.split("|")[1] if len(cxsmiles.split("|")) > 1 else ""
        rtable, keypoints = extract_smiles_coordinates_and_keypoints(rtable)

        rtable_opt = build_base_rtable(molecule, rgroups, self.condense_labels)
        rtable_split = rtable.split(",")

        sg_section = self._cxs_to_sg_section(cxsmiles_mol)
        rtable_opt += format_sg_section_entries(sg_section)
        rtable_opt = append_m_section_to_rtable(rtable_opt, m_section)

        if verbose:
            print(f"rtable_opt: {rtable_opt}")
            print(f"rtable_split: {rtable_split}")

        cxsmiles_opt = assemble_cxsmiles(smiles_opt, rtable_opt)
        if verbose:
            print(f"cxsmiles_opt 3: {cxsmiles_opt}")
        return cxsmiles_opt, keypoints

    def convert_opt_to_out(
        self,
        cxsmiles_opt,
        from_prediction=True,
        verbose=False,
        r_group_separator="<r>",
    ):
        """Reconstruct full CXSMILES with $$ section from optimized condensed format."""
        if verbose:
            print("cxsmiles_opt:", cxsmiles_opt)

        if cxsmiles_opt is None:
            return None
        cxsmiles = cxsmiles_opt.split("|")[0]

        i = 0
        rgroups = {}
        if self.condense_labels:
            if (self.training_dataset and ("mdu_2002" in self.training_dataset)) or (
                r_group_separator == "["
            ):
                for r_label in self.vocabulary["all_r_label"]:
                    for number in self.vocabulary["rlabel_ring_number"]:
                        r_label_number = r_label + number
                        if not ("[" + r_label_number + "]" in cxsmiles_opt):
                            continue
                        cxsmiles = cxsmiles.replace(
                            ("[" + r_label_number + "]"), f"[{i + 1}*]"
                        )
                        rgroups[i] = r_label_number
                        i += 1
            else:
                for i, r_label_number in enumerate(
                    re.findall(r"<r>(.*?)<\/r>", cxsmiles_opt)
                ):
                    cxsmiles = cxsmiles.replace(
                        ("<r>" + r_label_number + "</r>"), f"[{i + 1}*]"
                    )
                    rgroups[i] = r_label_number
                    i += 1

            if verbose:
                print("rgroups:", rgroups)

            molecule = Chem.MolFromSmiles(cxsmiles.split("|")[0], sanitize=False)
            if from_prediction and (molecule is None):
                print(
                    f"Can't convert optimized to out because the molecule is invalid: {cxsmiles}"
                )
                return None

            rgroups_indices = {}
            for idx, atom in enumerate(molecule.GetAtoms()):
                if (atom.GetAtomicNum() == 0) and (atom.GetIsotope() != 0):
                    rgroups_indices[idx] = rgroups[atom.GetIsotope() - 1]
            if verbose:
                print("rgroups_indices", rgroups_indices)

            # Add $$ section
            rtable = "$"
            for idx, atom in enumerate(molecule.GetAtoms()):
                if idx in rgroups_indices:
                    rtable += rgroups_indices[idx]
                if idx != molecule.GetNumAtoms() - 1:
                    rtable += ";"
            rtable += "$"
            cxsmiles += " |" + rtable
        else:
            cxsmiles += " |"
        # Append rest of rtable
        if len(cxsmiles_opt.split("|")) > 1:
            cxsmiles += "," + cxsmiles_opt.split("|")[1]
        cxsmiles += "|"
        if verbose:
            print("cxsmiles out:", cxsmiles)
        return cxsmiles
