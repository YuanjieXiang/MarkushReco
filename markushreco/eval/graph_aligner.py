# -*- coding: utf-8 -*-
"""Deterministic Chemical Prior-Guided Graph Alignment (CPGA) for Markush Molecules.

Aligns a predicted Markush molecular graph to ground truth using a multi-stage
chemical prior hierarchy:
1. Exact Isomorphism Shortpath: Uses VF2 backtracking isomorphism to directly retrieve
   exact mathematical node mapping if isomorphic (< 0.1ms).
2. Hard Chemical Anchors: Binds unique substituent labels (R1, R2, *, Me, Ph),
   chiral centers, and rare heteroatoms (P, S, N, halogens by element, degree, ring).
3. Ring System Permutation Matching (D_n Dihedral Group): For each ring in GT,
   evaluates all 2n cyclic rotations and reflections on matching candidate rings in Pred,
   selecting the permutation that maximizes attached substituent and element compatibility.
4. Deterministic BFS Expansion: Propagates anchor alignments along covalent bonds.
5. Remainder Backbone Mapping: Greedily binds remaining atoms by element and degree.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple
from rdkit import Chem
import logging
logger = logging.getLogger(__name__)

from markushreco.eval.markush_graph import ParsedMarkushGraph, _find_isomorphism


def _normalize_label(label: str) -> str:
    """Normalize label string for robust comparison."""
    return (label or "").strip().lower()


def _atom_signature(mol: Chem.Mol, atom_idx: int, label: str = "") -> Tuple[str, str, int, bool]:
    """Compute local topological signature for an atom: (label, symbol, degree, in_ring)."""
    atom = mol.GetAtomWithIdx(atom_idx)
    return (
        _normalize_label(label),
        atom.GetSymbol(),
        atom.GetDegree(),
        atom.IsInRing(),
    )


def _get_ring_permutations(ring: list[int]) -> list[list[int]]:
    """Return all dihedral group (2n: rotation + reflection) permutations of a ring."""
    n = len(ring)
    perms: list[list[int]] = []
    # Rotations
    for k in range(n):
        perms.append([ring[(i + k) % n] for i in range(n)])
    # Reflections + Rotations
    rev = list(reversed(ring))
    for k in range(n):
        perms.append([rev[(i + k) % n] for i in range(n)])
    return perms


def align_markush_graphs(
    g_graph: ParsedMarkushGraph,
    p_graph: ParsedMarkushGraph,
) -> Dict[int, int]:
    """Deterministically map ground-truth atom indices to predicted atom indices.

    Args:
        g_graph: Ground truth parsed Markush graph.
        p_graph: Predicted parsed Markush graph.

    Returns:
        Dict mapping gt_atom_idx -> pred_atom_idx.
    """
    if not g_graph.valid or not p_graph.valid:
        return {}
    if g_graph.mol is None or p_graph.mol is None:
        return {}

    g_mol: Chem.Mol = g_graph.mol
    p_mol: Chem.Mol = p_graph.mol
    n_g = g_mol.GetNumAtoms()
    n_p = p_mol.GetNumAtoms()

    # Exact string shortcut
    if g_graph.raw.strip() and g_graph.raw.strip() == p_graph.raw.strip():
        return {i: i for i in range(min(n_g, n_p))}

    # Stage 0: If mathematically isomorphic, retrieve exact isomorphism mapping directly!
    try:
        iso_map, _ = _find_isomorphism(g_graph, p_graph, include_stereo=False, max_states=10000)
        if iso_map is not None:
            return iso_map
    except Exception as e:
        logger.debug("Isomorphism search aborted or failed: %s", e)

    g_labels = g_graph.atom_labels
    p_labels = p_graph.atom_labels

    g_matched: Dict[int, int] = {}
    p_matched: Dict[int, int] = {}

    def bind(u_g: int, u_p: int) -> None:
        if u_g not in g_matched and u_p not in p_matched:
            g_matched[u_g] = u_p
            p_matched[u_p] = u_g

    # -------------------------------------------------------------
    # Stage 1: Exact Non-empty Label Matching (Unique & Multi)
    # -------------------------------------------------------------
    g_by_label: Dict[str, List[int]] = {}
    for idx, lbl in g_labels.items():
        norm = _normalize_label(lbl)
        if norm and idx < n_g:
            g_by_label.setdefault(norm, []).append(idx)

    p_by_label: Dict[str, List[int]] = {}
    for idx, lbl in p_labels.items():
        norm = _normalize_label(lbl)
        if norm and idx < n_p:
            p_by_label.setdefault(norm, []).append(idx)

    for norm, g_list in g_by_label.items():
        if norm in p_by_label:
            p_list = p_by_label[norm]
            if len(g_list) == 1 and len(p_list) == 1:
                bind(g_list[0], p_list[0])
            else:
                for u_g in g_list:
                    if u_g in g_matched:
                        continue
                    sig_g = _atom_signature(g_mol, u_g, norm)
                    best_p = -1
                    best_score = -1
                    for u_p in p_list:
                        if u_p in p_matched:
                            continue
                        sig_p = _atom_signature(p_mol, u_p, norm)
                        score = 0
                        if sig_g[1] == sig_p[1]:
                            score += 3
                        if sig_g[2] == sig_p[2]:
                            score += 2
                        if sig_g[3] == sig_p[3]:
                            score += 1
                        if score > best_score:
                            best_score = score
                            best_p = u_p
                    if best_p != -1:
                        bind(u_g, best_p)

    # -------------------------------------------------------------
    # Stage 2: Heteroatom & Rare Element Anchors (Non-Carbon)
    # -------------------------------------------------------------
    unmatched_g_hetero = [
        i for i in range(n_g)
        if i not in g_matched and g_mol.GetAtomWithIdx(i).GetSymbol() not in ("C", "H", "*")
    ]
    unmatched_p_hetero = [
        i for i in range(n_p)
        if i not in p_matched and p_mol.GetAtomWithIdx(i).GetSymbol() not in ("C", "H", "*")
    ]

    for u_g in unmatched_g_hetero:
        if u_g in g_matched:
            continue
        sym_g = g_mol.GetAtomWithIdx(u_g).GetSymbol()
        deg_g = g_mol.GetAtomWithIdx(u_g).GetDegree()
        ring_g = g_mol.GetAtomWithIdx(u_g).IsInRing()

        candidates = [
            u_p for u_p in unmatched_p_hetero
            if u_p not in p_matched and p_mol.GetAtomWithIdx(u_p).GetSymbol() == sym_g
        ]
        if len(candidates) == 1:
            bind(u_g, candidates[0])
        elif len(candidates) > 1:
            best_c = max(
                candidates,
                key=lambda cp: (
                    (deg_g == p_mol.GetAtomWithIdx(cp).GetDegree()) * 2
                    + (ring_g == p_mol.GetAtomWithIdx(cp).IsInRing())
                ),
            )
            bind(u_g, best_c)

    # -------------------------------------------------------------
    # Stage 3: Ring System Permutation Matching (Dihedral Group D_n)
    # -------------------------------------------------------------
    g_rings = [list(r) for r in g_mol.GetRingInfo().AtomRings()]
    p_rings = [list(r) for r in p_mol.GetRingInfo().AtomRings()]

    if len(p_rings) <= 30 and len(g_rings) <= 30:
        for r_g in g_rings:
            sz = len(r_g)
            bound_in_rg = {idx: g_matched[idx] for idx in r_g if idx in g_matched}
            cand_p_rings = [r_p for r_p in p_rings if len(r_p) == sz][:10]
            if not cand_p_rings:
                continue

            best_score = -1e9
            best_perm_map: Optional[Dict[int, int]] = None

            for r_p in cand_p_rings:
                perms = _get_ring_permutations(r_p)
                for perm in perms:
                    # Check consistency with already bound ring atoms
                    consistent = True
                    for g_idx, p_idx in bound_in_rg.items():
                        pos_in_rg = r_g.index(g_idx)
                        if perm[pos_in_rg] != p_idx:
                            consistent = False
                            break
                    if not consistent:
                        continue

                    score = 0
                    for i_pos in range(sz):
                        ag = g_mol.GetAtomWithIdx(r_g[i_pos])
                        ap = p_mol.GetAtomWithIdx(perm[i_pos])
                        if ag.GetSymbol() == ap.GetSymbol():
                            score += 6
                        if ag.GetDegree() == ap.GetDegree():
                            score += 3

                        # Compare attached substituents (outside the ring)
                        nbrs_g = [
                            b.GetOtherAtomIdx(r_g[i_pos]) for b in ag.GetBonds()
                            if b.GetOtherAtomIdx(r_g[i_pos]) not in r_g
                        ]
                        nbrs_p = [
                            b.GetOtherAtomIdx(perm[i_pos]) for b in ap.GetBonds()
                            if b.GetOtherAtomIdx(perm[i_pos]) not in perm
                        ]
                        if len(nbrs_g) == len(nbrs_p) and len(nbrs_g) > 0:
                            score += 2

                        for ng in nbrs_g:
                            sym_ng = g_mol.GetAtomWithIdx(ng).GetSymbol()
                            lbl_ng = _normalize_label(g_labels.get(ng, ""))
                            for np_idx in nbrs_p:
                                sym_np = p_mol.GetAtomWithIdx(np_idx).GetSymbol()
                                lbl_np = _normalize_label(p_labels.get(np_idx, ""))
                                if lbl_ng and lbl_ng == lbl_np:
                                    score += 12
                                elif sym_ng == sym_np:
                                    score += 5

                    if score > best_score:
                        best_score = score
                        best_perm_map = {r_g[i]: perm[i] for i in range(sz)}

            if best_perm_map:
                for g_i, p_i in best_perm_map.items():
                    bind(g_i, p_i)

    # -------------------------------------------------------------
    # Stage 4: BFS Neighbor Expansion from Confirmed Anchors
    # -------------------------------------------------------------
    def expand_from_anchors() -> None:
        queue = list(g_matched.items())
        while queue:
            curr_g, curr_p = queue.pop(0)
            atom_g = g_mol.GetAtomWithIdx(curr_g)
            atom_p = p_mol.GetAtomWithIdx(curr_p)

            for b_g in atom_g.GetBonds():
                nbr_g = b_g.GetOtherAtomIdx(curr_g)
                if nbr_g in g_matched:
                    continue

                nbr_atom_g = g_mol.GetAtomWithIdx(nbr_g)
                sym_g = nbr_atom_g.GetSymbol()
                lbl_g = _normalize_label(g_labels.get(nbr_g, ""))
                btype_g = b_g.GetBondType()

                best_nbr_p = -1
                best_score = -1

                for b_p in atom_p.GetBonds():
                    nbr_p = b_p.GetOtherAtomIdx(curr_p)
                    if nbr_p in p_matched:
                        continue

                    nbr_atom_p = p_mol.GetAtomWithIdx(nbr_p)
                    sym_p = nbr_atom_p.GetSymbol()
                    lbl_p = _normalize_label(p_labels.get(nbr_p, ""))
                    btype_p = b_p.GetBondType()

                    score = 0
                    if lbl_g == lbl_p and lbl_g != "":
                        score += 15
                    elif lbl_g and lbl_p and lbl_g != lbl_p:
                        score -= 5

                    if sym_g == sym_p:
                        score += 8
                    if btype_g == btype_p:
                        score += 4
                    if nbr_atom_g.GetDegree() == nbr_atom_p.GetDegree():
                        score += 2
                    if nbr_atom_g.IsInRing() == nbr_atom_p.IsInRing():
                        score += 2

                    if score > best_score and score >= 6:
                        best_score = score
                        best_nbr_p = nbr_p

                if best_nbr_p != -1:
                    bind(nbr_g, best_nbr_p)
                    queue.append((nbr_g, best_nbr_p))

    expand_from_anchors()

    # -------------------------------------------------------------
    # Stage 5: Remaining Carbons / Backbone Greedy Mapping
    # -------------------------------------------------------------
    unmatched_g = [i for i in range(n_g) if i not in g_matched]
    unmatched_p = [i for i in range(n_p) if i not in p_matched]

    for u_g in unmatched_g:
        if u_g in g_matched:
            continue
        atom_g = g_mol.GetAtomWithIdx(u_g)
        sym_g = atom_g.GetSymbol()
        deg_g = atom_g.GetDegree()
        ring_g = atom_g.IsInRing()

        best_p = -1
        best_score = -1

        for u_p in unmatched_p:
            if u_p in p_matched:
                continue
            atom_p = p_mol.GetAtomWithIdx(u_p)
            score = 0
            if sym_g == atom_p.GetSymbol():
                score += 5
            if deg_g == atom_p.GetDegree():
                score += 2
            if ring_g == atom_p.IsInRing():
                score += 2

            if score > best_score:
                best_score = score
                best_p = u_p

        if best_p != -1 and best_score >= 5:
            bind(u_g, best_p)
            expand_from_anchors()

    return g_matched
