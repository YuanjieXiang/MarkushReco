# -*- coding: utf-8 -*-
"""
Carbon Graph Topology and Feature Representation Converter for MolGraph.
Translates MolGraph into pure topological nodes, edges, adjacency, and feature tensors.
"""

from __future__ import annotations
from typing import Any, Dict, List
from markushreco.api.schema import MolGraph


def molgraph_to_carbon_graph(graph: Any) -> Dict[str, Any]:
    """
    Convert standard MolGraph or MarkushMolecule to dictionary format suitable for GNN / Carbon graph processing.
    Includes node features (atomic number, charge, 2D coords, attach points), edge features, and virtual bonds.
    """
    if hasattr(graph, "to_molgraph"):
        graph = graph.to_molgraph()
    element_map = {
        "H": 1, "He": 2, "Li": 3, "Be": 4, "B": 5, "C": 6, "N": 7, "O": 8, "F": 9,
        "Ne": 10, "Na": 11, "Mg": 12, "Al": 13, "Si": 14, "P": 15, "S": 16, "Cl": 17,
        "Ar": 18, "K": 19, "Ca": 20, "Br": 35, "I": 53, "*": 0, "[_AP]": 0,
    }

    id_to_idx = {atom.id: idx for idx, atom in enumerate(graph.atoms)}

    node_features = []
    coords = []
    for atom in graph.atoms:
        clean_sym = atom.symbol.strip("[]")
        atomic_num = element_map.get(clean_sym, element_map.get(atom.symbol, 6))
        node_features.append({
            "index": id_to_idx[atom.id],
            "symbol": atom.symbol,
            "atomic_num": atomic_num,
            "charge": atom.charge,
            "is_attachment_point": atom.is_attachment_point,
            "label": atom.label,
        })
        coords.append([atom.x, atom.y])

    edge_index: List[List[int]] = [[], []]
    edge_features: List[Dict[str, Any]] = []

    for edge in graph.bonds:
        if edge.u in id_to_idx and edge.v in id_to_idx:
            u_idx = id_to_idx[edge.u]
            v_idx = id_to_idx[edge.v]
            # Undirected bidirectional edges
            edge_index[0].extend([u_idx, v_idx])
            edge_index[1].extend([v_idx, u_idx])
            feat = {"order": edge.order, "bond_type": edge.bond_type}
            edge_features.extend([feat, feat])

    # Extract virtual dashed edges from anchor to candidate ring atoms
    variation_edges = []
    for pv in graph.position_variations:
        if pv.anchor_idx in id_to_idx:
            anchor_u = id_to_idx[pv.anchor_idx]
            for cand in pv.candidate_atoms:
                if cand in id_to_idx:
                    cand_v = id_to_idx[cand]
                    variation_edges.append({
                        "anchor": anchor_u,
                        "candidate": cand_v,
                        "ring_id": pv.ring_id,
                        "type": "position_variation_virtual",
                    })

    return {
        "num_nodes": len(node_features),
        "num_edges": len(edge_index[0]),
        "node_features": node_features,
        "coordinates": coords,
        "edge_index": edge_index,
        "edge_features": edge_features,
        "variation_virtual_edges": variation_edges,
        "image_size": list(graph.image_size) if graph.image_size else [1000, 1000],
        "metadata": graph.metadata,
    }
