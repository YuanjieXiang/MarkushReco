# -*- coding: utf-8 -*-
"""Domain aggregate root for patent document extraction results."""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from rdkit import Chem

from markushreco.domain.molecule import MarkushMolecule
from markushreco.vision.document.schema import Compound, StructuredTable

log = logging.getLogger(__name__)


def _get_val(res: Any, key: str, default: Any = None) -> Any:
    val = getattr(res, key, None)
    if val is None and isinstance(res, dict):
        val = res.get(key, default)
    return default if val is None else val


@dataclass
class PatentDocument:
    """Domain aggregate root representing the extraction output of a literature page or patent."""

    doc_id: str = ""
    source_path: Optional[str] = None
    molecules: List[MarkushMolecule] = field(default_factory=list)
    scaffold_molecule: Optional[MarkushMolecule] = None
    compounds: List[Compound] = field(default_factory=list)
    expanded_smiles: List[str] = field(default_factory=list)
    tables: List[StructuredTable] = field(default_factory=list)
    text: str = ""
    text_boxes: List[Dict[str, Any]] = field(default_factory=list)
    coref_links: List[Dict[str, Any]] = field(default_factory=list)
    structured_substituents: Dict[str, Dict[str, str]] = field(default_factory=dict)
    vis_html_path: Optional[str] = None
    stage_durations: Dict[str, float] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    success: bool = True

    @property
    def num_molecules(self) -> int:
        return len(self.molecules)

    @property
    def num_compounds(self) -> int:
        return len(self.compounds)

    @property
    def num_tables(self) -> int:
        return len(self.tables)

    @property
    def has_scaffold(self) -> bool:
        return self.scaffold_molecule is not None or bool(self.metadata.get("scaffold_cxsmiles"))

    def get_markush_scaffolds(self) -> List[MarkushMolecule]:
        """Return all Markush scaffold molecules identified within the document."""
        return [m for m in self.molecules if m.is_markush()]

    def to_dict(self) -> Dict[str, Any]:
        """Serialize domain document aggregate into a clean JSON-compatible dictionary."""
        return {
            "doc_id": self.doc_id, "source_path": self.source_path, "success": self.success,
            "num_molecules": self.num_molecules, "num_compounds": self.num_compounds,
            "num_tables": self.num_tables, "has_scaffold": self.has_scaffold,
            "scaffold_molecule": self.scaffold_molecule.to_dict() if self.scaffold_molecule else None,
            "molecules": [m.to_dict() if hasattr(m, "to_dict") else m for m in self.molecules],
            "compounds": [c.to_dict() if hasattr(c, "to_dict") else c for c in self.compounds],
            "expanded_smiles": list(self.expanded_smiles),
            "tables": [
                {"bbox": getattr(t, "bbox", []), "rows": getattr(t, "rows", []), "header_row_idx": getattr(t, "header_row_idx", 0)}
                for t in self.tables
            ],
            "text": self.text, "text_boxes": copy.deepcopy(self.text_boxes),
            "coref_links": copy.deepcopy(self.coref_links),
            "structured_substituents": copy.deepcopy(self.structured_substituents),
            "vis_html_path": self.vis_html_path, "stage_durations": copy.deepcopy(self.stage_durations),
            "metadata": copy.deepcopy(self.metadata),
        }

    def to_dataframe(self) -> Any:
        """Convert compounds list to a pandas DataFrame."""
        try:
            import pandas as pd
        except ImportError as exc:
            raise ImportError("pandas is required for to_dataframe(). Please install pandas.") from exc

        scaff_lbl = str(self.scaffold_molecule.metadata.get("assigned_label", "")) if self.scaffold_molecule and self.scaffold_molecule.metadata else ""
        if not scaff_lbl:
            scaff_lbl = str(self.metadata.get("scaffold_label", "-"))

        records: List[Dict[str, Any]] = []
        for c in self.compounds:
            cid = getattr(c, "compound_id", getattr(c, "cmpd_id", "-"))
            r_dict = getattr(c, "r_groups", {})
            r_str = str({k: getattr(v, "abbr", str(v)) for k, v in r_dict.items()}) if isinstance(r_dict, dict) else str(r_dict)
            props = getattr(c, "properties", {}) if hasattr(c, "properties") else {}
            records.append({
                "compound_id": cid, "smiles": getattr(c, "smiles", ""),
                "scaffold_label": props.get("scaffold_label", scaff_lbl),
                "r_groups": r_str, "confidence": float(props.get("confidence", 1.0)),
            })
        return pd.DataFrame(records, columns=["compound_id", "smiles", "scaffold_label", "r_groups", "confidence"])

    def to_markdown(self) -> str:
        """Generate structured Markdown summary report of the document extraction."""
        lines = [
            f"# Patent Extraction Report: {self.doc_id or 'Unnamed Document'}\n",
            f"- **Source File**: `{self.source_path or 'N/A'}`",
            f"- **Status**: {'Success' if self.success else 'Failed'}",
            f"- **Has Scaffold**: {'Yes' if self.has_scaffold else 'No'}\n",
            "## Summary Metrics\n",
            "| Metric | Count |\n| :--- | :--- |",
            f"| Molecules Extracted | {self.num_molecules} |",
            f"| Markush Scaffolds | {len(self.get_markush_scaffolds())} |",
            f"| Assembled Compounds | {self.num_compounds} |",
            f"| Structured Tables | {self.num_tables} |\n",
        ]
        if self.scaffold_molecule:
            smi = self.scaffold_molecule.cxsmiles or self.scaffold_molecule.smiles or "N/A"
            lines.extend(["## Markush Scaffold\n", f"```text\n{smi}\n```\n"])
        if self.compounds:
            lines.extend(["## Assembled Compounds\n", "| Compound ID | SMILES | R-Groups |\n| :--- | :--- | :--- |"])
            for c in self.compounds[:50]:
                cid = getattr(c, "compound_id", getattr(c, "cmpd_id", "-"))
                r_dict = getattr(c, "r_groups", {})
                r_str = ", ".join(f"{k}={getattr(v, 'abbr', v)}" for k, v in r_dict.items()) if isinstance(r_dict, dict) else "-"
                lines.append(f"| {cid} | `{getattr(c, 'smiles', '-')}` | {r_str} |")
            if len(self.compounds) > 50:
                lines.append(f"\n*... and {len(self.compounds) - 50} more compounds.*")
            lines.append("")
        if self.stage_durations:
            lines.extend(["## Stage Durations (s)\n", "| Stage | Duration (s) |\n| :--- | :--- |"])
            lines.extend(f"| {k} | {v:.2f} |" for k, v in self.stage_durations.items())
            lines.append("")
        return "\n".join(lines)

    def export_sdf(self, path: Union[str, Path]) -> int:
        """Export all valid assembled compounds to an SD file."""
        out_p = Path(path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        writer = Chem.SDWriter(str(out_p))
        exported = 0
        scaff_smi = (self.scaffold_molecule.cxsmiles or self.scaffold_molecule.smiles if self.scaffold_molecule else "") or str(self.metadata.get("scaffold_cxsmiles", ""))
        try:
            for c in self.compounds:
                smi = getattr(c, "smiles", "")
                if not smi: continue
                mol = Chem.MolFromSmiles(smi)
                if mol is None: continue
                cid = str(getattr(c, "compound_id", getattr(c, "cmpd_id", "-")))
                mol.SetProp("_Name", cid)
                mol.SetProp("Compound_ID", cid)
                if scaff_smi: mol.SetProp("Scaffold", scaff_smi)
                r_dict = getattr(c, "r_groups", {})
                mol.SetProp("R_Groups", str({k: getattr(v, "abbr", str(v)) for k, v in r_dict.items()}) if isinstance(r_dict, dict) else str(r_dict))
                for pk, pv in getattr(c, "properties", {}).items():
                    mol.SetProp(str(pk), str(pv))
                try:
                    from rdkit.Chem import AllChem
                    AllChem.Compute2DCoords(mol)
                except Exception:
                    pass
                writer.write(mol)
                exported += 1
        finally:
            writer.close()
        log.info("Exported %d compounds to SDF: %s", exported, out_p)
        return exported

    def summary(self) -> str:
        return f"PatentDocument(doc_id='{self.doc_id}', molecules={self.num_molecules}, compounds={self.num_compounds}, tables={self.num_tables})"

    def __repr__(self) -> str:
        return self.summary()

    @classmethod
    def from_pipeline_result(cls, res: Any, doc_id: str = "", source_path: Optional[str] = None) -> PatentDocument:
        """Construct a PatentDocument domain aggregate root from DocumentPipelineResult or dict."""
        if isinstance(res, PatentDocument):
            return res
        d_id = doc_id or _get_val(res, "doc_id", "")
        s_path = source_path or _get_val(res, "source_path", None)
        raw_mols = _get_val(res, "mol_results", _get_val(res, "candidates", []))
        molecules = [
            m if isinstance(m, MarkushMolecule) else (
                MarkushMolecule.from_prediction_dict(m, cxsmiles=m.get("cxsmiles", "")) if isinstance(m, dict) else MarkushMolecule.from_cxsmiles(str(m))
            ) for m in raw_mols
        ]
        scaffold_cxs = _get_val(res, "scaffold_cxsmiles", None)
        scaffold_mol = next((m for m in molecules if scaffold_cxs and (m.cxsmiles == scaffold_cxs or m.smiles == scaffold_cxs)), None)
        if scaffold_mol is None:
            scaffold_mol = next((m for m in molecules if m.is_markush()), None)
        if scaffold_mol is None and scaffold_cxs:
            scaffold_mol = MarkushMolecule.from_cxsmiles(scaffold_cxs)

        compounds = [
            c if isinstance(c, Compound) else Compound(
                cmpd_id=c.get("cmpd_id", c.get("compound_id", "-")), r_groups=c.get("r_groups", {}),
                origin_smi=c.get("origin_smi", ""), smiles=c.get("smiles", ""), properties=c.get("properties", {}),
            ) for c in _get_val(res, "compounds", [])
        ]
        tables = [
            t if isinstance(t, StructuredTable) else StructuredTable(
                bbox=t.get("bbox", []), rows=t.get("rows", []), header_row_idx=t.get("header_row_idx", 0),
                confidence=float(t.get("confidence", 0.0)), html=t.get("html", ""),
            ) for t in _get_val(res, "tables", [])
        ]
        meta = {k: v for k in ("scaffolds", "scaffold_cxsmiles", "vis_assets", "errors", "stages_executed", "placeholders") if (v := _get_val(res, k, None)) is not None}
        if isinstance(res, dict):
            meta.update({k: v for k, v in res.items() if k not in meta and k not in (
                "doc_id", "source_path", "mol_results", "candidates", "compounds", "expanded_smiles",
                "tables", "text", "text_boxes", "coref_links", "structured_substituents", "vis_html_path", "stage_durations", "success",
            )})

        return cls(
            doc_id=str(d_id), source_path=s_path, molecules=molecules, scaffold_molecule=scaffold_mol,
            compounds=compounds, expanded_smiles=list(_get_val(res, "expanded_smiles", [])), tables=tables,
            text=str(_get_val(res, "text", "")), text_boxes=list(_get_val(res, "text_boxes", [])),
            coref_links=list(_get_val(res, "coref_links", [])), structured_substituents=dict(_get_val(res, "structured_substituents", {})),
            vis_html_path=_get_val(res, "vis_html_path", None), stage_durations=dict(_get_val(res, "stage_durations", {})),
            metadata=meta, success=bool(_get_val(res, "success", True)),
        )


DocumentExtractionResult = PatentDocument
__all__ = ["PatentDocument", "DocumentExtractionResult"]
