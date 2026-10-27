#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Backbone, fingerprint, and molecular fragmentation utilities for MCS evaluation."""

from __future__ import annotations

import contextlib
import copy
from typing import Any

from markushreco.eval.metrics_core.parser import (
    Chem,
    DataStructs,
    MolToInchi,
    _mol_from_cxsmiles,
    _normalize_protocol,
    rdMolDraw2D,
    rdmolfiles,
)


def _aromatize_via_carbon(mol: Any) -> None:
    """Temporarily replace dummy/labeled atoms with carbon to perceive aromaticity."""
    if mol is None:
        return
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() in (0, 18):
            atom.SetAtomicNum(0)
            atom.SetIsotope(0)
            atom.SetNumExplicitHs(0)
            atom.SetNoImplicit(False)
    with contextlib.suppress(Exception):
        mol.UpdatePropertyCache(strict=False)
        Chem.FastFindRings(mol)
    saved_props: dict[int, tuple[int, int, int, bool]] = {}
    try:
        for atom in mol.GetAtoms():
            if atom.HasProp("atomLabel") or atom.GetAtomicNum() == 0:
                if atom.GetIsAromatic():
                    continue
                bond_order_sum = (
                    sum(b.GetBondTypeAsDouble() for b in atom.GetBonds())
                    + atom.GetNumExplicitHs()
                )
                if bond_order_sum > 4.0:
                    continue
                saved_props[atom.GetIdx()] = (
                    atom.GetAtomicNum(),
                    atom.GetIsotope(),
                    atom.GetNumExplicitHs(),
                    atom.GetNoImplicit(),
                )
                atom.SetAtomicNum(6)
                atom.SetIsotope(0)
                atom.SetNumExplicitHs(0)
                atom.SetNoImplicit(False)
        Chem.SanitizeMol(
            mol,
            sanitizeOps=Chem.SanitizeFlags.SANITIZE_ALL
            ^ Chem.SanitizeFlags.SANITIZE_KEKULIZE
            ^ Chem.SanitizeFlags.SANITIZE_FINDRADICALS,
        )
    except Exception:
        pass
    finally:
        for idx, (num, iso, nh, noimp) in saved_props.items():
            atom = mol.GetAtomWithIdx(idx)
            atom.SetAtomicNum(num)
            atom.SetIsotope(iso)
            atom.SetNumExplicitHs(nh)
            atom.SetNoImplicit(noimp)
        with contextlib.suppress(Exception):
            mol.UpdatePropertyCache(strict=False)
            Chem.FastFindRings(mol)


def _copy_with_wildcards_as_carbon(cxsmiles: str, *, remove_stereo: bool = True):
    mol = _mol_from_cxsmiles(cxsmiles, sanitize=False)
    if mol is None:
        return None
    mol = copy.deepcopy(mol)
    with contextlib.suppress(Exception):
        mol.UpdatePropertyCache(strict=False)
    wildcard_count = 0
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() in (0, 18):
            wildcard_count += 1
            bond_order_sum = (
                sum(b.GetBondTypeAsDouble() for b in atom.GetBonds())
                + atom.GetNumExplicitHs()
            )
            atom.SetAtomicNum(6 if bond_order_sum <= 4.0 else 16)
            atom.SetIsotope(0)
            atom.SetNumExplicitHs(0)
            atom.SetNoImplicit(False)
        if atom.HasProp("atomLabel"):
            atom.ClearProp("atomLabel")
    if wildcard_count > 0:
        for bond in mol.GetBonds():
            if bond.GetBondType() != Chem.rdchem.BondType.AROMATIC:
                bond.SetIsAromatic(False)
        for atom in mol.GetAtoms():
            if all(
                b.GetBondType() != Chem.rdchem.BondType.AROMATIC
                for b in atom.GetBonds()
            ):
                atom.SetIsAromatic(False)
    if remove_stereo:
        with contextlib.suppress(Exception):
            mol = Chem.RemoveHs(mol, sanitize=False)
        Chem.RemoveStereochemistry(mol)
        for bond in mol.GetBonds():
            bond.SetStereo(Chem.rdchem.BondStereo.STEREONONE)
    try:
        Chem.SanitizeMol(
            mol,
            sanitizeOps=Chem.SanitizeFlags.SANITIZE_ALL
            ^ Chem.SanitizeFlags.SANITIZE_KEKULIZE
            ^ Chem.SanitizeFlags.SANITIZE_FINDRADICALS,
        )
    except Exception:
        with contextlib.suppress(Exception):
            mol.UpdatePropertyCache(strict=False)
            Chem.FastFindRings(mol)
    return mol


def _inchi_for_backbone(
    cxsmiles: str, *, remove_stereo: bool = True, protocol: str = "ours"
) -> str | None:
    """InChI for a backbone after wildcard -> carbon and stereo removal."""
    protocol = _normalize_protocol(protocol)
    if not cxsmiles:
        return None
    mol = _copy_with_wildcards_as_carbon(cxsmiles, remove_stereo=remove_stereo)
    if mol is None:
        return None
    try:
        if protocol == "mg2" and rdMolDraw2D is not None:
            with contextlib.suppress(Exception):
                rdMolDraw2D.PrepareMolForDrawing(mol, addChiralHs=False)
        options = "/SNon" if remove_stereo else ""
        inchi = MolToInchi(mol, options=options)
    except Exception:
        return None
    return inchi or None


def _fingerprint_tanimoto(predicted_cxsmiles: str, gt_cxsmiles: str) -> float:
    pred_mol = _copy_with_wildcards_as_carbon(predicted_cxsmiles)
    gt_mol = _copy_with_wildcards_as_carbon(gt_cxsmiles)
    if pred_mol is None or gt_mol is None:
        return 0.0
    try:
        return float(
            DataStructs.FingerprintSimilarity(
                Chem.RDKFingerprint(gt_mol), Chem.RDKFingerprint(pred_mol)
            )
        )
    except Exception:
        return 0.0


def _replace_wildcards_for_fragment(
    fragment_smiles: str, *, remove_stereo: bool = True
) -> str | None:
    mol = _copy_with_wildcards_as_carbon(fragment_smiles, remove_stereo=remove_stereo)
    if mol is None:
        return None
    try:
        return Chem.MolToSmiles(mol)
    except Exception:
        return None


def _fragment_mols_and_indices(mol: Any) -> list[tuple[Any, tuple[int, ...], str]]:
    fragments: list[tuple[Any, tuple[int, ...], str]] = []
    if mol is None:
        return fragments
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() in (0, 18):
            atom.SetAtomicNum(0)
            atom.SetIsotope(0)
            atom.SetNumExplicitHs(0)
            atom.SetNoImplicit(False)
    with contextlib.suppress(Exception):
        mol.UpdatePropertyCache(strict=False)
        Chem.FastFindRings(mol)
    parser_params = Chem.SmilesParserParams()
    parser_params.strictCXSMILES = False
    parser_params.sanitize = False
    parser_params.removeHs = False
    for atom_indices in Chem.GetMolFrags(mol):
        try:
            frag_smiles = rdmolfiles.MolFragmentToSmiles(mol, atomsToUse=atom_indices)
            frag_mol = Chem.MolFromSmiles(frag_smiles, parser_params)
            if frag_mol is not None:
                _aromatize_via_carbon(frag_mol)
                fragments.append((frag_mol, tuple(atom_indices), frag_smiles))
        except Exception:
            continue
    return fragments
