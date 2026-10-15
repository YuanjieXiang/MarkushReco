# -*- coding: utf-8 -*-
"""Pydantic schemas for LLM-based chemical substituent extraction.

Integrates with markushreco.vision.document.schema (Compound, RGroupAbbr).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

from markushreco.vision.document.schema import Compound, RGroupAbbr


class SubstituentTableEntry(BaseModel):
    """A single compound definition row from a chemical table or footnote."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    compound_id: str = Field(
        ...,
        alias="cmpd_id",
        description="The compound identifier, e.g., '12', '17a', 'albubactin A', '66'."
    )
    r_groups: Dict[str, str] = Field(
        default_factory=dict,
        description="Mapping from variable group symbol (e.g. 'R', 'R1', 'R2', 'X', 'Y', 'n') to its substituent value."
    )
    properties: Dict[str, str] = Field(
        default_factory=dict,
        description="Structured key-value pairs (e.g. IC50, EC50, Ki, Yield, mp, optical rotation)."
    )
    notes: Optional[str] = Field(
        default=None,
        description="Optional additional notes such as alias, yield, or activity if present."
    )

    @model_validator(mode="before")
    @classmethod
    def _resolve_id_field(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Resolve compound ID from id, cmpd_id, or compound_id
            if "compound_id" not in data:
                if "cmpd_id" in data:
                    data["compound_id"] = str(data["cmpd_id"])
                elif "id" in data:
                    data["compound_id"] = str(data["id"])
                elif "Entry" in data:
                    data["compound_id"] = str(data["Entry"])
                elif "entry" in data:
                    data["compound_id"] = str(data["entry"])
            else:
                data["compound_id"] = str(data["compound_id"])

            if "properties" not in data:
                data["properties"] = {}

            # Support flat dictionary format: {"id": "12", "R1": "OMe", "R2": "Cl"}
            if "r_groups" not in data:
                id_keys = {"id", "compound_id", "cmpd_id", "Entry", "entry", "notes", "properties"}
                data["r_groups"] = {k: str(v) for k, v in data.items() if k not in id_keys}

        return data

    def normalized_r_groups(self) -> Dict[str, str]:
        """Return r_groups with normalized keys (e.g., 'R¹' -> 'R1', 'R₁' -> 'R1')."""
        normalized: Dict[str, str] = {}
        for k, v in self.r_groups.items():
            clean_k = str(k).strip()
            # Standardize unicode subscripts and superscripts
            clean_k = (
                clean_k.replace('¹', '1').replace('₁', '1')
                .replace('²', '2').replace('₂', '2')
                .replace('³', '3').replace('₃', '3')
                .replace('⁴', '4').replace('₄', '4')
                .replace('⁵', '5').replace('₅', '5')
                .replace('⁶', '6').replace('₆', '6')
                .replace('⁷', '7').replace('₇', '7')
                .replace('⁸', '8').replace('₈', '8')
            )
            # Standardize lowercase r1 -> R1, x -> X
            if len(clean_k) >= 2 and clean_k[0].lower() in ('r', 'x', 'y') and clean_k[1:].isdigit():
                clean_k = f"{clean_k[0].upper()}{clean_k[1:]}"
            elif clean_k.lower() == 'r':
                clean_k = 'R'
            normalized[clean_k] = str(v).strip()
        return normalized


class SubstituentExtractionResult(BaseModel):
    """Complete structured extraction result from a chemical document/table."""

    model_config = ConfigDict(extra="ignore")

    entries: List[SubstituentTableEntry] = Field(
        default_factory=list,
        description="List of extracted compounds with their respective R-group substituents."
    )
    r_groups_detected: List[str] = Field(
        default_factory=list,
        description="List of distinct R-group column symbols detected (e.g. ['R1', 'R2'] or ['R'])."
    )
    properties_detected: List[str] = Field(
        default_factory=list,
        description="List of distinct property/assay column headers detected (e.g. ['IC50', 'Yield (%)'])."
    )
    scaffold_context: Optional[str] = Field(
        default=None,
        description="Optional CXSMILES or description of the Markush scaffold if provided."
    )
    corrected_scaffold: Optional[str] = Field(
        default=None,
        alias="corrected_scaffold_cxsmiles",
        description="Corrected Markush scaffold CXSMILES with aligned R-groups and repaired ChemAxon extension syntax."
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_input(cls, data: Any) -> Any:
        if isinstance(data, list):
            return {"entries": data}
        if isinstance(data, dict):
            if "entries" not in data:
                if "compounds" in data:
                    data["entries"] = data["compounds"]
                elif "items" in data:
                    data["entries"] = data["items"]
                elif "substituents" in data:
                    data["entries"] = data["substituents"]
            if "corrected_scaffold" not in data:
                if "corrected_scaffold_cxsmiles" in data:
                    data["corrected_scaffold"] = data["corrected_scaffold_cxsmiles"]
                elif "scaffold" in data and isinstance(data["scaffold"], str) and data["scaffold"].strip():
                    data["corrected_scaffold"] = data["scaffold"].strip()
        return data

    def to_jmc_tsv(self, id_header: str = "compound") -> str:
        """Format the result as a JMC-style TSV table description string."""
        if not self.entries:
            return ""

        all_r_keys: List[str] = []
        if self.r_groups_detected:
            all_r_keys = list(self.r_groups_detected)
        else:
            seen = set()
            for entry in self.entries:
                for k in entry.normalized_r_groups().keys():
                    if k not in seen:
                        seen.add(k)
                        all_r_keys.append(k)

        header_line = "\t".join([id_header] + all_r_keys)
        rows: List[str] = [header_line]

        for entry in self.entries:
            norm_r = entry.normalized_r_groups()
            row_vals = [entry.compound_id]
            for r_key in all_r_keys:
                row_vals.append(norm_r.get(r_key, "-"))
            rows.append("\t".join(row_vals))

        return "\n".join(rows)

    def to_compounds(self, scaffold_smiles: str = "") -> List[Compound]:
        """Convert extracted entries into MarkushReco Compound domain objects.

        Each substituent is wrapped in an RGroupAbbr instance, enabling automatic
        SMILES resolution via r_group.smiles.
        """
        compounds: List[Compound] = []
        for entry in self.entries:
            norm_r = entry.normalized_r_groups()
            r_group_objects = {
                r_key: RGroupAbbr(abbr=val)
                for r_key, val in norm_r.items()
            }

            # Range expansion check: e.g. "65a-65c" -> ["65a", "65b", "65c"]
            expanded_ids = _expand_id_range(entry.compound_id)
            for cid in expanded_ids:
                cmpd = Compound(
                    cmpd_id=cid,
                    r_groups={k: RGroupAbbr(abbr=v.abbr) for k, v in r_group_objects.items()},
                    origin_smi=scaffold_smiles,
                )
                compounds.append(cmpd)

        return compounds


def _expand_id_range(cid: str) -> List[str]:
    """Expand ID ranges like '12a-c' -> ['12a', '12b', '12c'] or '1-3' -> ['1', '2', '3']."""
    cid = cid.strip()
    # Check letter suffix range e.g. 12a-c or 12a-12c
    m_let = re.match(r"^(\d+)([a-zA-Z])-(\d+)?([a-zA-Z])$", cid)
    if m_let:
        prefix1, let1, prefix2, let2 = m_let.groups()
        prefix = prefix1
        if prefix2 and prefix2 != prefix1:
            return [cid]
        start_code = ord(let1.lower())
        end_code = ord(let2.lower())
        if 0 < (end_code - start_code) <= 10:
            return [f"{prefix}{chr(c)}" for c in range(start_code, end_code + 1)]

    # Check numeric range e.g. 65-68
    m_num = re.match(r"^(\d+)-(\d+)$", cid)
    if m_num:
        n1, n2 = int(m_num.group(1)), int(m_num.group(2))
        if 0 < (n2 - n1) <= 20:
            return [str(n) for n in range(n1, n2 + 1)]

    return [cid]
