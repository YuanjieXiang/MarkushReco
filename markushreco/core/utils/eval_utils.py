# -*- coding: utf-8 -*-
"""Core Evaluation Utilities for Markush Structures and CXSMILES."""

import copy
import logging
from collections import defaultdict
import numpy as np
from rdkit import Chem, DataStructs
from rdkit.Chem import rdFMCS, rdmolfiles
from rdkit.Chem.Draw import rdMolDraw2D
from markushreco.chemistry.serialization.cxsmiles_tokenizer import CXSMILESTokenizer

log = logging.getLogger(__name__)

# Global permissive sanitize options (disable valence check, allow pseudo-atoms)
RELAXED_SANITIZE_OPTS = (
    Chem.SanitizeFlags.SANITIZE_ALL
    ^ Chem.SanitizeFlags.SANITIZE_KEKULIZE
    ^ Chem.SanitizeFlags.SANITIZE_FINDRADICALS
    ^ Chem.SanitizeFlags.SANITIZE_PROPERTIES
)


def _make_parser_params():
    p = Chem.SmilesParserParams()
    p.strictCXSMILES = p.sanitize = p.removeHs = False
    return p


def robust_mol_from_smiles(smiles, remove_stereo=False, kekulize=True):
    """Robust replacement for legacy get_molecule_from_smiles."""
    mol = Chem.MolFromSmiles(smiles, _make_parser_params())
    if mol is None:
        return None

    try:
        Chem.SanitizeMol(mol, sanitizeOps=RELAXED_SANITIZE_OPTS)
        if kekulize:
            Chem.Kekulize(mol, clearAromaticFlags=True)
    except Exception as e:
        log.debug("Relaxed sanitization/kekulization skipped: %s", e)

    if remove_stereo:
        try:
            mol = Chem.RemoveHs(mol, sanitize=False)
        except Exception as e:
            log.debug("RemoveHs skipped for molecule: %s", e)
    return mol


def replace_wildcards(cxsmiles, remove_stereo=True):
    """Replace wildcard * with carbon for fingerprint computation."""
    parser_params = _make_parser_params()
    m = Chem.MolFromSmiles(cxsmiles, parser_params)
    if m is None:
        return cxsmiles

    try:
        Chem.SanitizeMol(m, sanitizeOps=RELAXED_SANITIZE_OPTS)
    except (RuntimeError, ValueError) as e:
        log.debug("SanitizeMol relaxed failed in replace_wildcards: %s", e)
        m = Chem.MolFromSmiles(cxsmiles, parser_params)

    for atom in m.GetAtoms():
        if atom.GetAtomicNum() == 0:
            atom.SetAtomicNum(6)
            atom.SetIsotope(0)

    smiles = Chem.MolToSmiles(m)
    m2 = robust_mol_from_smiles(smiles, remove_stereo)
    if m2 is None:
        m = Chem.MolFromSmiles(cxsmiles, parser_params)
        smiles = Chem.MolToSmiles(m)
    return smiles


def compute_tanimoto_only(predicted_smiles, gt_smiles, remove_stereo=True):
    """Simplified molecular similarity calculation (Tanimoto only)."""
    if not predicted_smiles or not gt_smiles:
        return 0.0

    pred_mol = robust_mol_from_smiles(predicted_smiles, remove_stereo=remove_stereo, kekulize=True)
    gt_mol = robust_mol_from_smiles(gt_smiles, remove_stereo=remove_stereo, kekulize=True)
    if pred_mol is None or gt_mol is None:
        return 0.0

    try:
        for mol in (gt_mol, pred_mol):
            for bond in mol.GetBonds():
                bond.SetStereo(Chem.rdchem.BondStereo.STEREONONE)
        gt_mol = rdMolDraw2D.PrepareMolForDrawing(gt_mol, addChiralHs=False)
        pred_mol = rdMolDraw2D.PrepareMolForDrawing(pred_mol, addChiralHs=False)
        return DataStructs.FingerprintSimilarity(Chem.RDKFingerprint(gt_mol), Chem.RDKFingerprint(pred_mol))
    except Exception:
        return 0.0


def _extract_mol_fragments(mol, frag_indices, parser_params):
    """Extract and sanitize individual fragments from a molecule."""
    frags = []
    for f_idx in frag_indices:
        f_mol = Chem.MolFromSmiles(rdmolfiles.MolFragmentToSmiles(mol, atomsToUse=f_idx), parser_params)
        try:
            Chem.SanitizeMol(f_mol, sanitizeOps=RELAXED_SANITIZE_OPTS)
        except (RuntimeError, ValueError) as e:
            log.debug("SanitizeMol failed on fragment: %s", e)
        frags.append(f_mol)
    return frags


def compute_markush_prediction_quality(predicted_smiles, gt_smiles, remove_stereo=True):
    """Evaluate predicted Markush CXSMILES against ground truth with fragment matching."""
    scores = {
        "tanimoto": 0.0, "valid": False, "r_labels": [], "m_sections": [],
        "sg_sections": [], "r": 0.0, "m": 0.0, "sg": 0.0,
        "num_fragments_gt": 0, "num_fragments_pred": 0,
        "num_fragments_equal": False, "cxsmi_equality": False,
    }
    if not predicted_smiles or not isinstance(predicted_smiles, str):
        return scores

    parser_params = _make_parser_params()
    predicted_molecule = Chem.MolFromSmiles(predicted_smiles, parser_params)
    gt_molecule = Chem.MolFromSmiles(gt_smiles, parser_params)
    if predicted_molecule is None or gt_molecule is None:
        return scores

    scores["valid"] = True
    gt_fragments_indices = Chem.GetMolFrags(gt_molecule)
    predicted_fragments_indices = Chem.GetMolFrags(predicted_molecule)
    scores["num_fragments_gt"] = len(gt_fragments_indices)
    scores["num_fragments_pred"] = len(predicted_fragments_indices)
    scores["num_fragments_equal"] = (scores["num_fragments_gt"] == scores["num_fragments_pred"])

    gt_rgroups = {i: atom.GetProp("atomLabel") for i, atom in enumerate(gt_molecule.GetAtoms()) if atom.HasProp("atomLabel")}

    for mol in (predicted_molecule, gt_molecule):
        for atom in mol.GetAtoms():
            if atom.HasProp("atomLabel"):
                atom.SetAtomicNum(6)
        try:
            Chem.SanitizeMol(mol, sanitizeOps=RELAXED_SANITIZE_OPTS)
        except Exception as e:
            log.debug("Aromatization sanitization failed: %s", e)
        for atom in mol.GetAtoms():
            if atom.HasProp("atomLabel"):
                atom.SetAtomicNum(0)

    predicted_fragments = _extract_mol_fragments(predicted_molecule, predicted_fragments_indices, parser_params)
    gt_fragments = _extract_mol_fragments(gt_molecule, gt_fragments_indices, parser_params)
    if not gt_fragments:
        return scores

    core_gt_idx = max(enumerate(gt_fragments), key=lambda m: m[1].GetNumAtoms())[0]
    core_backbone_size = gt_fragments[core_gt_idx].GetNumAtoms()
    fragments_total_size = sum(f.GetNumAtoms() for f in gt_fragments if f.GetNumAtoms() != core_backbone_size)

    fragments_mapping = defaultdict(list)
    fragments_indices_mapping = defaultdict(list)
    pred_frags_curr = copy.deepcopy(predicted_fragments)
    pred_frags_idx_curr = copy.deepcopy(predicted_fragments_indices)

    core_tanimoto = 0.0
    frag_tanimotos = []

    # Fragment mapping and Tanimoto calculation
    for i_gt, gt_frag in enumerate(gt_fragments):
        if len(pred_frags_curr) == 0:
            selected_indices = []
        else:
            nb_atoms_found = [rdFMCS.FindMCS([pf, gt_frag], timeout=5).numAtoms for pf in pred_frags_curr]
            selected_indices = [i for i, j in enumerate(nb_atoms_found) if j == max(nb_atoms_found)]

            if len(selected_indices) > 1:
                remove_indices = []
                for r_idx, r_label in gt_rgroups.items():
                    if r_idx not in gt_fragments_indices[i_gt]:
                        continue
                    for s_idx in selected_indices:
                        matched = any(
                            predicted_molecule.GetAtomWithIdx(p_idx).HasProp("atomLabel") and
                            predicted_molecule.GetAtomWithIdx(p_idx).GetProp("atomLabel").lower() == r_label.lower()
                            for p_idx in pred_frags_idx_curr[s_idx]
                        )
                        if not matched:
                            remove_indices.append(s_idx)
                selected_indices = [s for s in selected_indices if s not in remove_indices]
                if not selected_indices:
                    max_atoms = max(nb_atoms_found)
                    candidates = [i for i, j in enumerate(nb_atoms_found) if j == max_atoms]
                    selected_indices = [np.argmin([len(pred_frags_idx_curr[s]) for s in candidates])]

        sel_idx = selected_indices[0] if selected_indices else None
        pred_frag_smi_rep = replace_wildcards(Chem.MolToSmiles(pred_frags_curr[sel_idx]) if sel_idx is not None else "", remove_stereo)
        gt_frag_smi_rep = replace_wildcards(Chem.MolToSmiles(gt_frag), remove_stereo)
        frag_score = compute_tanimoto_only(pred_frag_smi_rep, gt_frag_smi_rep, remove_stereo)

        if gt_frag.GetNumAtoms() == core_backbone_size:
            core_tanimoto = frag_score
        else:
            frag_tanimotos.append(frag_score)

        if sel_idx is not None:
            fragments_mapping[i_gt].append(pred_frags_curr[sel_idx])
            fragments_indices_mapping[i_gt].append(pred_frags_idx_curr[sel_idx])
            pred_frags_curr = [f for i, f in enumerate(pred_frags_curr) if i != sel_idx]
            pred_frags_idx_curr = [f for i, f in enumerate(pred_frags_idx_curr) if i != sel_idx]

    # Weighted total Tanimoto calculation
    frag_t_reduced = np.mean(frag_tanimotos) if frag_tanimotos else 0.0
    total_size = fragments_total_size + core_backbone_size
    if total_size > 0:
        scores["tanimoto"] = np.round(
            (frag_t_reduced * fragments_total_size + core_tanimoto * core_backbone_size) / total_size, 3
        )

    # Generate global atom mapping dict gt_to_pred_indices_mapping
    gt_to_pred_indices_mapping = defaultdict(list)
    for i_gt, gt_frag in enumerate(gt_fragments):
        for pred_frag, p_indices in zip(fragments_mapping.get(i_gt, []), fragments_indices_mapping.get(i_gt, [])):
            mcs = rdFMCS.FindMCS([pred_frag, gt_frag], timeout=3)
            if not mcs.smartsString:
                continue
            mcs_mol = Chem.MolFromSmarts(mcs.smartsString)
            if not mcs_mol:
                continue

            for mol in (gt_frag, pred_frag):
                try:
                    Chem.SanitizeMol(mol, sanitizeOps=RELAXED_SANITIZE_OPTS)
                except (RuntimeError, ValueError) as e:
                    log.debug("SanitizeMol failed during MCS mapping: %s", e)

            gt_matches = gt_frag.GetSubstructMatches(mcs_mol, uniquify=False, maxMatches=32)
            pred_matches = pred_frag.GetSubstructMatches(mcs_mol, uniquify=False, maxMatches=32)
            gt_f_indices = gt_fragments_indices[i_gt]
            for gt_m in gt_matches:
                for pred_m in pred_matches:
                    for local_p, local_g in zip(pred_m, gt_m):
                        if local_g < len(gt_f_indices) and local_p < len(p_indices):
                            m_g = gt_f_indices[local_g]
                            m_p = p_indices[local_p]
                            if m_p not in gt_to_pred_indices_mapping[m_g]:
                                gt_to_pred_indices_mapping[m_g].append(m_p)

    # Evaluate R-groups
    gt_map_r = copy.deepcopy(gt_to_pred_indices_mapping)
    for i, r_label in gt_rgroups.items():
        correct = False
        if i in gt_map_r:
            for j in gt_map_r[i]:
                r_atom = predicted_molecule.GetAtomWithIdx(j)
                if r_atom.HasProp("atomLabel") and r_atom.GetProp("atomLabel").lower() == r_label.lower():
                    correct = True
                    gt_map_r = {k: [idx for idx in v if idx != j] for k, v in gt_map_r.items()}
                    break
        scores["r_labels"].append(correct)

    # Evaluate m-sections (multicenter attachment points)
    tokenizer = CXSMILESTokenizer()

    def get_m_sections(smi):
        sec_list = []
        if len(smi.split("|")) > 1:
            for s in tokenizer.parse_sections(smi.split("|")[1]):
                if s.startswith("m:"):
                    m_sec = tokenizer.parse_m_section(s)
                    sec_list.append({
                        "ring_atoms": [int(idx) for idx in m_sec[2:] if idx != "."],
                        "atom_connector": int(m_sec[1]),
                    })
        return sec_list

    m_sec_gt = get_m_sections(gt_smiles)
    m_sec_pred = get_m_sections(predicted_smiles)
    gt_map_m = copy.deepcopy(gt_to_pred_indices_mapping)
    for m_gt in m_sec_gt:
        correct = False
        for m_pred in m_sec_pred:
            conn_ok = (m_gt["atom_connector"] in gt_map_m) and (
                m_pred["atom_connector"] in gt_map_m[m_gt["atom_connector"]]
            )
            rings_ok = all(any(p in m_pred["ring_atoms"] for p in gt_map_m.get(g, [])) for g in m_gt["ring_atoms"])
            if conn_ok and rings_ok:
                correct = True
                gt_map_m = {k: [idx for idx in v if idx != m_pred["atom_connector"]] for k, v in gt_map_m.items()}
                break
        scores["m_sections"].append(correct)

    # Evaluate Sg-sections (polymers or substance groups)
    gt_map_sg = copy.deepcopy(gt_to_pred_indices_mapping)
    gt_sgroups = Chem.rdchem.GetMolSubstanceGroups(gt_molecule)
    pred_sgroups = Chem.rdchem.GetMolSubstanceGroups(predicted_molecule)

    for gt_sg in gt_sgroups:
        correct = False
        gt_atoms = list(gt_sg.GetAtoms())
        gt_label = gt_sg.GetProp("LABEL") if gt_sg.HasProp("LABEL") else None
        for pred_sg in pred_sgroups:
            pred_atoms = set(pred_sg.GetAtoms())
            pred_label = pred_sg.GetProp("LABEL") if pred_sg.HasProp("LABEL") else None
            if len(pred_atoms) == len(gt_atoms) and pred_label == gt_label:
                if all(any(p in pred_atoms for p in gt_map_sg.get(g, [])) for g in gt_atoms):
                    correct = True
                    gt_map_sg = {k: [idx for idx in v if idx not in pred_atoms] for k, v in gt_map_sg.items()}
                    break
        scores["sg_sections"].append(correct)

    # Summary aggregation
    scores["r"] = np.round(np.mean(scores["r_labels"]), 3) if scores["r_labels"] else (None if not gt_rgroups else 0.0)
    scores["m"] = np.round(np.mean(scores["m_sections"]), 3) if scores["m_sections"] else (None if not m_sec_gt else 0.0)
    scores["sg"] = np.round(np.mean(scores["sg_sections"]), 3) if scores["sg_sections"] else (None if not gt_sgroups else 0.0)

    if (
        all(scores[k] in (1.0, None) for k in ("r", "m", "sg"))
        and scores["num_fragments_equal"]
        and scores["tanimoto"] >= 0.99
    ):
        scores["cxsmi_equality"] = True

    return scores


def calculate_average_metrics(results_list):
    """Aggregate per-sample metric dicts into summary averages."""
    if not results_list:
        return {}
    summary = {
        "valid_rate": np.mean([r["valid"] for r in results_list]),
        "num_fragments_equal_rate": np.mean([r["num_fragments_equal"] for r in results_list]),
        "cxsmi_equality_rate": np.mean([r["cxsmi_equality"] for r in results_list]),
        "tanimoto_avg": np.mean([r["tanimoto"] for r in results_list]),
    }
    for key in ("r", "m", "sg"):
        valid_vals = [r[key] for r in results_list if r[key] is not None]
        summary[f"{key}_avg"] = np.mean(valid_vals) if valid_vals else 0.0
    return summary


def plot_metrics_comparison(*args, **kwargs):
    """Plot metrics comparison (lazy-delegated to markushreco.eval.eval_plots)."""
    from markushreco.eval.eval_plots import plot_metrics_comparison as _plot
    return _plot(*args, **kwargs)


def evaluate_models(*args, **kwargs):
    """Evaluate models (lazy-delegated to markushreco.eval.eval_plots)."""
    from markushreco.eval.eval_plots import evaluate_models as _eval
    return _eval(*args, **kwargs)
