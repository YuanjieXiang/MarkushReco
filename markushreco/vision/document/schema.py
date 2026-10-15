"""Document content data types — recognition output and compound definitions."""

from dataclasses import dataclass, field
from typing import Optional

from markushreco.chemistry.substituents.parsing import parse as abbr_parse


@dataclass
class RGroupAbbr:
    """R-group substituent: raw abbreviation text -> parsed SMILES."""

    abbr: str = ""
    _smiles: Optional[str] = field(default=None, init=False, repr=False)

    @property
    def smiles(self) -> str:
        if self._smiles is None:
            self._smiles = abbr_parse(self.abbr) or ""
        return self._smiles

    def to_dict(self) -> dict:
        return {"abbr": self.abbr, "smiles": self.smiles}


@dataclass
class Compound:
    """One compound: ID + R-group definitions + properties/assays."""

    cmpd_id: str = "-"
    r_groups: dict = field(default_factory=dict)  # {R1: RGroupAbbr, ...}
    origin_smi: str = ""
    smiles: str = ""
    properties: dict = field(default_factory=dict)  # {IC50: "12 nM", Yield: "85%", ...}

    @property
    def compound_id(self) -> str:
        return self.cmpd_id

    def to_dict(self) -> dict:
        def _safe_val(v):
            if hasattr(v, "to_dict"):
                res = v.to_dict()
                if isinstance(res, dict):
                    return {rk: _safe_val(rv) for rk, rv in res.items()}
                return res
            if isinstance(v, (int, float, bool, str)) or v is None:
                return v
            if isinstance(v, (list, tuple)):
                return [_safe_val(x) for x in v]
            if isinstance(v, dict):
                return {rk: _safe_val(rv) for rk, rv in v.items()}
            return str(v)

        return {
            "cmpd_id": self.cmpd_id,
            "smiles": self.smiles,
            "origin_smi": self.origin_smi,
            "r_groups": {k: _safe_val(v) for k, v in self.r_groups.items()},
            "properties": {k: _safe_val(v) for k, v in self.properties.items()},
        }


@dataclass
class TextBlock:
    """A recognized block of text on the page."""

    text: str
    bbox: list[int]  # [xmin, ymin, xmax, ymax]
    confidence: float = 0.0
    label: str = "text"  # "text", "paragraph_title", "footnote", etc.


@dataclass
class StructuredTable:
    """Normalized table: 2D cell grid with merged cells filled."""

    bbox: list[int]  # [xmin, ymin, xmax, ymax]
    rows: list[list[str]]  # row-major, merged cells filled
    header_row_idx: int = 0
    confidence: float = 0.0
    html: str = ""


@dataclass
class DocContent:
    """All document-level content from a page."""

    text_blocks: list[TextBlock] = field(default_factory=list)
    tables: list[StructuredTable] = field(default_factory=list)
    molecules: list[TextBlock] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.text_blocks and not self.tables and not self.molecules

    def all_text(self) -> str:
        return "\n".join(b.text for b in self.text_blocks)

    def all_molecules(self) -> list[str]:
        return [b.text for b in self.molecules]

    def tables_as_tsv(self) -> list[str]:
        result = []
        for t in self.tables:
            lines = ["\t".join(row) for row in t.rows]
            result.append("\n".join(lines))
        return result
