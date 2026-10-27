# -*- coding: utf-8 -*-
"""Chemical Invariant Guard.

Enforces fundamental chemical invariants on recognized molecular entities:
- Valence sanity (carbon octet, heteroatom degrees, salt/noise segregation)
- Aromaticity conservation and Kekulizability
- Markush topological consistency (valid variation anchors, candidates, repeat units)
- Heuristic auto-repair dispatch
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set, Tuple

from markushreco.core.constants import UPPER_TO_ELEMENT_SYMBOL, is_markush_rgroup_label
from .helpers import COMMON_SALTS, parse_bond_order, parse_endpoints
from .repair_engine import sanitize_and_repair_molecule
from .schemas import InvariantIssue, InvariantSeverity, ValidationReport

logger = logging.getLogger(__name__)


class ChemicalInvariantGuard:
    """Enforces chemical plausibility invariants and sanitizes structural predictions."""

    def __init__(
        self,
        max_carbon_valence: int = 4,
        allow_radicals: bool = False,
        prune_single_atom_noise: bool = True,
    ) -> None:
        self.max_carbon_valence = max_carbon_valence
        self.allow_radicals = allow_radicals
        self.prune_single_atom_noise = prune_single_atom_noise

    def validate_valence(
        self,
        atoms: List[Dict[str, Any]],
        bonds: List[Dict[str, Any]],
    ) -> List[InvariantIssue]:
        """Validate atom valences and flag hypervalent centers and noise fragments."""
        id_to_idx: Dict[Any, int] = {}
        for i, a in enumerate(atoms):
            aid = a.get("id")
            if aid is not None:
                id_to_idx[aid] = i
            id_to_idx[i] = i

        adj: Dict[int, List[Tuple[int, Dict[str, Any]]]] = {i: [] for i in range(len(atoms))}
        for b in bonds:
            u_raw, v_raw = parse_endpoints(b)
            u, v = id_to_idx.get(u_raw), id_to_idx.get(v_raw)
            if u is not None and v is not None and u != v:
                adj[u].append((v, b))
                adj[v].append((u, b))

        issues: List[InvariantIssue] = []
        for idx, atom in enumerate(atoms):
            raw_sym = str(atom.get("symbol") or atom.get("atom_symbol") or atom.get("label") or "C")
            clean_sym = raw_sym.strip("[] ")
            sym = UPPER_TO_ELEMENT_SYMBOL.get(clean_sym.upper(), clean_sym.capitalize() if clean_sym else "C")
            is_ap = bool(
                clean_sym in ("*", "_AP", "AP")
                or atom.get("is_attachment_point")
                or atom.get("is_attachment")
                or is_markush_rgroup_label(raw_sym)
            )
            degree = len(adj[idx])
            order_sum = sum(parse_bond_order(b) for _, b in adj[idx])
            charge = int(atom.get("charge", atom.get("formal_charge", 0)))

            if sym == "C" and not is_ap:
                if order_sum > self.max_carbon_valence or degree > self.max_carbon_valence:
                    issues.append(InvariantIssue(
                        code="PENTAVALENT_CARBON", severity=InvariantSeverity.ERROR,
                        message=f"Carbon atom {idx} has invalid valence {order_sum} > {self.max_carbon_valence}",
                        atom_indices=[idx], details={"valence": order_sum, "degree": degree, "max_allowed": self.max_carbon_valence},
                    ))
            elif sym in ("F", "Cl", "Br", "I") and not is_ap:
                if degree > 1 and charge == 0:
                    issues.append(InvariantIssue(
                        code="HYPERVALENT_HALOGEN", severity=InvariantSeverity.WARNING,
                        message=f"Halogen {sym} atom {idx} has degree {degree} > 1 without charge",
                        atom_indices=[idx], details={"degree": degree, "symbol": sym},
                    ))
            elif sym == "O" and not is_ap:
                if charge == 0 and (order_sum > 2.0 or degree > 2):
                    issues.append(InvariantIssue(
                        code="HYPERVALENT_OXYGEN", severity=InvariantSeverity.WARNING,
                        message=f"Neutral oxygen atom {idx} has valence {order_sum} > 2",
                        atom_indices=[idx], details={"valence": order_sum, "degree": degree},
                    ))
            elif sym == "N" and not is_ap:
                if order_sum > 4.0:
                    issues.append(InvariantIssue(
                        code="HYPERVALENT_NITROGEN", severity=InvariantSeverity.ERROR,
                        message=f"Nitrogen atom {idx} has invalid valence {order_sum} > 4",
                        atom_indices=[idx], details={"valence": order_sum},
                    ))
                elif (order_sum == 4.0 or degree == 4) and charge == 0:
                    issues.append(InvariantIssue(
                        code="UNCHARGED_QUATERNARY_NITROGEN", severity=InvariantSeverity.WARNING,
                        message=f"Quaternary nitrogen atom {idx} is neutral (valence {order_sum}); requires positive charge",
                        atom_indices=[idx], details={"valence": order_sum},
                    ))

            if degree == 0 and len(atoms) > 1 and not is_ap and sym not in COMMON_SALTS:
                issues.append(InvariantIssue(
                    code="DISCONNECTED_NOISE", severity=InvariantSeverity.WARNING,
                    message=f"Isolated artifact atom {sym} (idx {idx}) with zero connectivity",
                    atom_indices=[idx], details={"symbol": sym},
                ))
        return issues

    def validate_aromaticity(self, smiles_or_mol: Any) -> List[InvariantIssue]:
        """Verify aromaticity conservation and kekulizability via RDKit."""
        if not smiles_or_mol:
            return []
        from rdkit import Chem

        mol, smi_str = None, ""
        if isinstance(smiles_or_mol, str):
            smi_str = smiles_or_mol.split("|")[0].strip() if "|" in smiles_or_mol else smiles_or_mol.strip()
            if not smi_str:
                return []
            try:
                p = Chem.SmilesParserParams()
                p.strictCXSMILES, p.sanitize = False, False
                mol = Chem.MolFromSmiles(smi_str, p)
            except Exception as err:
                return [InvariantIssue("AROMATICITY_BREAKDOWN", InvariantSeverity.ERROR, f"Failed to parse SMILES: {err}", details={"smiles": smi_str, "error": str(err)})]
            if mol is None:
                return [InvariantIssue("AROMATICITY_BREAKDOWN", InvariantSeverity.ERROR, f"Failed to parse aromatic/ring SMILES: {smi_str}", details={"smiles": smi_str})]
        elif hasattr(smiles_or_mol, "GetAtoms"):
            try:
                mol = Chem.Mol(smiles_or_mol)
            except Exception:
                mol = smiles_or_mol

        if mol is not None:
            has_aromatic = any(a.GetIsAromatic() for a in mol.GetAtoms()) or (
                bool(smi_str) and any(c.islower() for c in smi_str if c.isalpha())
            )
            if has_aromatic:
                try:
                    Chem.SanitizeMol(mol, sanitizeOps=Chem.SANITIZE_KEKULIZE)
                except Exception as err:
                    return [InvariantIssue("AROMATICITY_BREAKDOWN", InvariantSeverity.ERROR, f"Aromatic system cannot be kekulized: {err}", details={"error": str(err), "smiles": smi_str})]
        return []

    def validate_markush_topology(self, molecule: Any) -> List[InvariantIssue]:
        """Validate topological integrity of Markush variations, anchors, and repeat units."""
        atoms = getattr(molecule, "atoms", None) or (molecule.get("atoms", []) if isinstance(molecule, dict) else [])
        pv = getattr(molecule, "position_variations", None) or (molecule.get("position_variations", []) if isinstance(molecule, dict) else [])
        ap = getattr(molecule, "attachment_points", None) or (molecule.get("attachment_points", []) if isinstance(molecule, dict) else [])
        ru = getattr(molecule, "repeat_units", None) or (molecule.get("repeat_units", []) if isinstance(molecule, dict) else [])
        num_atoms = len(atoms)
        issues: List[InvariantIssue] = []

        for idx, p in enumerate(pv):
            anc = p.get("anchor_idx", p.get("anchor", -1))
            if num_atoms > 0 and (anc < 0 or anc >= num_atoms):
                issues.append(InvariantIssue("INVALID_POSITION_VARIATION_ANCHOR", InvariantSeverity.ERROR, f"Position variation anchor_idx {anc} out of bounds [0, {num_atoms})", details={"pv_index": idx, "anchor_idx": anc}))
            cands = p.get("candidate_atoms", p.get("candidates", p.get("ring_atoms", [])))
            if not cands:
                issues.append(InvariantIssue("EMPTY_POSITION_VARIATION_CANDIDATES", InvariantSeverity.WARNING, f"Position variation {idx} has no candidate attachment atoms", details={"pv_index": idx, "anchor_idx": anc}))
            elif num_atoms > 0:
                for c in cands:
                    if c < 0 or c >= num_atoms:
                        issues.append(InvariantIssue("INVALID_POSITION_VARIATION_CANDIDATE", InvariantSeverity.ERROR, f"Position variation candidate {c} out of bounds [0, {num_atoms})", details={"pv_index": idx, "candidate": c}))

        for idx, a in enumerate(ap):
            aid = a.get("atom_id", a.get("id", -1))
            if num_atoms > 0 and (aid < 0 or aid >= num_atoms):
                issues.append(InvariantIssue("INVALID_ATTACHMENT_POINT", InvariantSeverity.ERROR, f"Attachment point atom_id {aid} out of bounds [0, {num_atoms})", details={"ap_index": idx, "atom_id": aid}))

        for idx, r in enumerate(ru):
            ru_atoms = r.get("atom_ids", r.get("atoms", []))
            if not ru_atoms and num_atoms > 0:
                issues.append(InvariantIssue("EMPTY_REPEAT_UNIT", InvariantSeverity.WARNING, f"Repeat unit {idx} has no designated atoms", details={"ru_index": idx}))
            elif num_atoms > 0:
                for ra in ru_atoms:
                    if ra < 0 or ra >= num_atoms:
                        issues.append(InvariantIssue("INVALID_REPEAT_UNIT_ATOM", InvariantSeverity.ERROR, f"Repeat unit atom {ra} out of bounds [0, {num_atoms})", details={"ru_index": idx, "atom_id": ra}))
        return issues

    def validate(self, molecule: Any) -> ValidationReport:
        """Run all chemical invariant validations and return a comprehensive ValidationReport."""
        atoms, bonds, smi, pv, ap, ru = [], [], "", [], [], []
        if hasattr(molecule, "atoms"):
            atoms, bonds = list(molecule.atoms), list(molecule.bonds)
            smi = molecule.cxsmiles or molecule.smiles
            pv, ap, ru = molecule.position_variations, molecule.attachment_points, molecule.repeat_units
        elif isinstance(molecule, dict):
            atoms, bonds = list(molecule.get("atoms", [])), list(molecule.get("bonds", []))
            smi = molecule.get("cxsmiles", molecule.get("smiles", ""))
            pv, ap, ru = molecule.get("position_variations", []), molecule.get("attachment_points", []), molecule.get("repeat_units", [])
        elif isinstance(molecule, str):
            smi = molecule

        if not atoms and smi:
            try:
                from markushreco.domain.helpers import parse_topology_from_cxsmiles

                p_atoms, p_bonds, p_pv = parse_topology_from_cxsmiles(smi)
                if p_atoms:
                    atoms, bonds = p_atoms, p_bonds
                    if not pv:
                        pv = p_pv
            except Exception:
                pass

        issues: List[InvariantIssue] = []
        if atoms:
            issues.extend(self.validate_valence(atoms, bonds))
        if smi:
            issues.extend(self.validate_aromaticity(smi))
        elif hasattr(molecule, "GetAtoms"):
            issues.extend(self.validate_aromaticity(molecule))

        topo_input = molecule if hasattr(molecule, "atoms") else {
            "atoms": atoms, "position_variations": pv, "attachment_points": ap, "repeat_units": ru,
        }
        issues.extend(self.validate_markush_topology(topo_input))

        is_valid = not any(i.severity == InvariantSeverity.ERROR for i in issues)
        if not issues:
            summary = "Validation passed: chemical invariants verified with 0 issues."
        else:
            err_c = sum(1 for i in issues if i.severity == InvariantSeverity.ERROR)
            warn_c = sum(1 for i in issues if i.severity == InvariantSeverity.WARNING)
            summary = f"Validation found {err_c} error(s), {warn_c} warning(s): " + "; ".join(
                i.message for i in issues[:2]
            )

        return ValidationReport(is_valid=is_valid, issues=issues, summary=summary)

    def sanitize_and_repair(self, molecule: Any) -> Any:
        """Apply heuristic chemical invariant sanitization and auto-repair."""
        return sanitize_and_repair_molecule(
            molecule=molecule,
            max_carbon_valence=self.max_carbon_valence,
            prune_single_atom_noise=self.prune_single_atom_noise,
        )


__all__ = ["ChemicalInvariantGuard"]
