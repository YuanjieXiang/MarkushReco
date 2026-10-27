#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verification routines for R-groups, M-sections, and SGroups during MCS evaluation."""

from __future__ import annotations

import copy
from statistics import mean
from typing import Any

from markushreco.eval.metrics_core.parser import Chem, _sgroup_signature


def _check_aligned_r_groups(
    gt_labels: dict[int, str],
    pred_labels: dict[int, str],
    gt_to_pred: dict[int, list[int]],
    scores: dict[str, Any],
) -> None:
    """Evaluate R-group label accuracy using MCS atom mapping."""
    if not gt_labels:
        scores["r_labels"] = None
        scores["r"] = None
        scores["r_group_accuracy"] = None
        scores["r_full_match"] = len(pred_labels) == 0
        return

    r_results: list[bool] = []
    mapping_for_r = copy.deepcopy(gt_to_pred)
    matched_pred_r_indices: set[int] = set()
    for gt_idx, gt_label in gt_labels.items():
        correct = False
        for pred_idx in list(mapping_for_r.get(gt_idx, [])):
            if pred_labels.get(pred_idx, "").lower() == gt_label.lower():
                correct = True
                matched_pred_r_indices.add(pred_idx)
                for key in list(mapping_for_r):
                    mapping_for_r[key] = [idx for idx in mapping_for_r[key] if idx != pred_idx]
                break
        r_results.append(correct)

    scores["r_labels"] = r_results
    scores["r"] = round(mean(r_results), 3) if r_results else 0.0
    scores["r_group_accuracy"] = scores["r"]
    scores["r_full_match"] = all(r_results) and len(matched_pred_r_indices) == len(
        pred_labels
    ) == len(gt_labels)


def _check_aligned_m_sections(
    gt_m_sections: list[dict[str, Any]],
    pred_m_sections: list[dict[str, Any]],
    gt_to_pred: dict[int, list[int]],
    scores: dict[str, Any],
    protocol: str = "ours",
) -> None:
    """Evaluate positional variation (m: sections) using MCS atom mapping."""
    if not gt_m_sections:
        scores["m_sections"] = None
        scores["m"] = None
        scores["m_section_match"] = None
        scores["m_full_match"] = len(pred_m_sections) == 0
        return

    m_results: list[bool] = []
    mapping_for_m = copy.deepcopy(gt_to_pred)
    matched_pred_m_indices: set[int] = set()
    for gt_section in gt_m_sections:
        section_correct = False
        for pred_idx, pred_section in enumerate(pred_m_sections):
            if pred_idx in matched_pred_m_indices:
                continue
            connector_ok = pred_section["atom_connector"] in mapping_for_m.get(
                gt_section["atom_connector"], []
            )
            if protocol == "mg2":
                _ring_hits: list[bool] = []
                for gt_ring_atom in gt_section["ring_atoms"]:
                    if gt_ring_atom not in mapping_for_m:
                        continue
                    _ring_hits.append(
                        any(
                            pred_atom_idx in pred_section["ring_atoms"]
                            for pred_atom_idx in mapping_for_m[gt_ring_atom]
                        )
                    )
                ring_ok = all(_ring_hits)
            else:
                ring_ok = all(
                    any(
                        pred_atom_idx in pred_section["ring_atoms"]
                        for pred_atom_idx in mapping_for_m.get(gt_ring_atom, [])
                    )
                    for gt_ring_atom in gt_section["ring_atoms"]
                )
            if connector_ok and ring_ok:
                section_correct = True
                matched_pred_m_indices.add(pred_idx)
                connector = pred_section["atom_connector"]
                for key in list(mapping_for_m):
                    mapping_for_m[key] = [idx for idx in mapping_for_m[key] if idx != connector]
                break
        m_results.append(section_correct)

    scores["m_sections"] = m_results
    scores["m"] = round(mean(m_results), 3) if m_results else 0.0
    scores["m_section_match"] = scores["m"]
    scores["m_full_match"] = all(m_results) and len(matched_pred_m_indices) == len(
        pred_m_sections
    ) == len(gt_m_sections)


def _check_aligned_sg_sections(
    gt_mol: Any,
    predicted_mol: Any,
    gt_to_pred: dict[int, list[int]],
    scores: dict[str, Any],
    protocol: str = "ours",
) -> None:
    """Evaluate frequency variation (Sg: substance groups) using MCS atom mapping."""
    try:
        gt_sgroups = list(Chem.rdchem.GetMolSubstanceGroups(gt_mol))
        pred_sgroups = list(Chem.rdchem.GetMolSubstanceGroups(predicted_mol))
    except Exception:
        gt_sgroups = [None]
        pred_sgroups = []

    if not gt_sgroups:
        scores["sg_sections"] = None
        scores["sg"] = None
        scores["sg_section_match"] = None
        scores["sg_full_match"] = len(pred_sgroups) == 0
        return

    sg_results: list[bool] = []
    mapping_for_sg = copy.deepcopy(gt_to_pred)
    matched_pred_sg_indices: set[int] = set()
    for gt_sgroup in gt_sgroups:
        if gt_sgroup is None:
            sg_results.append(False)
            continue
        gt_atoms = list(gt_sgroup.GetAtoms())
        gt_signature = _sgroup_signature(gt_sgroup, protocol=protocol)
        section_correct = False
        if all(atom_idx in mapping_for_sg for atom_idx in gt_atoms):
            for pred_idx, pred_sgroup in enumerate(pred_sgroups):
                if pred_idx in matched_pred_sg_indices:
                    continue
                pred_atoms = set(pred_sgroup.GetAtoms())
                pred_signature = _sgroup_signature(pred_sgroup, protocol=protocol)
                if pred_signature != gt_signature or len(pred_atoms) != len(gt_atoms):
                    continue
                gt_to_pred_ok = all(
                    any(pred_atom in mapping_for_sg.get(gt_atom, []) for pred_atom in pred_atoms)
                    for gt_atom in gt_atoms
                )
                pred_to_gt_ok = all(
                    any(pred_atom in mapping_for_sg.get(gt_atom, []) for gt_atom in gt_atoms)
                    for pred_atom in pred_atoms
                )
                if gt_to_pred_ok and pred_to_gt_ok:
                    section_correct = True
                    matched_pred_sg_indices.add(pred_idx)
                    break
        sg_results.append(section_correct)

    scores["sg_sections"] = sg_results
    scores["sg"] = round(mean(sg_results), 3) if sg_results else 0.0
    scores["sg_section_match"] = scores["sg"]
    scores["sg_full_match"] = all(sg_results) and len(matched_pred_sg_indices) == len(
        pred_sgroups
    ) == len(gt_sgroups)
