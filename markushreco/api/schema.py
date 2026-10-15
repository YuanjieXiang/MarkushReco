# -*- coding: utf-8 -*-
"""Chemical Graph Data Model (MolGraph).

Provides a clean, standardized, format-agnostic intermediate graph data structure
that decouples molecule topology, brackets, position variations, and repeat units
from any specific downstream output format.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Tuple, Union

from markushreco.api.types import (
    AtomDict,
    BondDict,
    CrossingBondDict,
    RepeatUnitDict,
    PositionVariationDict,
    AttachmentPointDict,
    MolPredDict,
    MolRecBenchCarbonDict,
    MolRecBenchSmilesRecord,
    SubstituentDebugDict,
    validate_mol_pred,
    validate_repeat_unit,
    validate_position_variation,
    get_atom_symbol,
    get_atom_coords,
    get_bond_endpoints,
    clone_mol_pred,
)

try:
    from pydantic import BaseModel, ConfigDict, Field
    _EXTRA_ALLOW = ConfigDict(extra="allow")
except ImportError:
    from pydantic import BaseModel, Field  # type: ignore
    _EXTRA_ALLOW = None


class _BaseSchema(BaseModel):
    if _EXTRA_ALLOW is not None:
        model_config = _EXTRA_ALLOW
    else:
        class Config:
            extra = "allow"


class AtomNode(_BaseSchema):
    """分子图原子节点契约"""
    id: int
    x: float
    y: float
    symbol: str = "C"
    charge: int = 0
    label: Optional[str] = None
    is_attachment_point: bool = False
    ocr_overridden: bool = False
    raw_properties: Dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> AtomDict:
        d: AtomDict = {
            "id": self.id,
            "x": self.x,
            "y": self.y,
            "symbol": self.symbol,
            "charge": self.charge,
            "label": self.label,
            "is_attachment_point": self.is_attachment_point,
            "ocr_overridden": self.ocr_overridden,
        }
        if self.raw_properties:
            d["raw_properties"] = copy.deepcopy(self.raw_properties)
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any], default_id: int = 0) -> "AtomNode":
        atom_id = int(d.get("id", default_id))
        sym = d.get("atom_symbol", d.get("symbol", "C"))
        if sym == "[_AP]":
            sym = "*"
        lab = d.get("label")
        sym_str = str(sym).strip()
        lab_str = str(lab).strip() if lab is not None else ""
        if sym_str in ("*", "[*]"):
            sym = "*"
            is_ap = (not lab_str or lab_str.upper() in ("*", "[*]", "_AP", "AP"))
        elif sym_str.upper() in ("_AP", "AP") or lab_str.upper() in ("*", "[*]", "_AP", "AP"):
            sym = "*"
            is_ap = True
        else:
            is_ap = bool(d.get("attachment_point", False) or d.get("is_attachment_point", False))
            if is_ap and lab_str and lab_str.upper() not in ("*", "[*]", "_AP", "AP"):
                is_ap = False
        if is_ap and (not lab_str or lab_str.upper() in ("*", "[*]", "_AP", "AP")):
            lab = "_AP"
        raw_keys = ("id", "x", "y", "symbol", "atom_symbol", "charge", "label",
                    "attachment_point", "ocr_overridden")
        return cls(
            id=atom_id,
            x=float(d.get("x", 0.0)),
            y=float(d.get("y", 0.0)),
            symbol=str(sym),
            charge=int(d.get("charge", 0)),
            label=lab,
            is_attachment_point=is_ap,
            ocr_overridden=bool(d.get("ocr_overridden", False)),
            raw_properties={k: v for k, v in d.items() if k not in raw_keys},
        )


class BondEdge(_BaseSchema):
    """分子图化学键边契约"""
    id: int
    u: int
    v: int
    order: int = 1
    bond_type: str = "single"
    raw_properties: Dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> BondDict:
        return {
            "id": self.id,
            "u": self.u,
            "v": self.v,
            "atom1": self.u,
            "atom2": self.v,
            "order": self.order,
            "type": self.order,
            "bond_type": self.bond_type,
        }

    @classmethod
    def from_dict(cls, b: Any, default_id: int = 0) -> "BondEdge":
        b_type_map = {1: "single", 2: "double", 3: "triple", 4: "aromatic", 5: "wedge", 6: "dash"}
        inv_type_map = {"single": 1, "double": 2, "triple": 3, "aromatic": 4,
                        "wedge": 5, "dash": 6, "solid wedge": 5, "dashed wedge": 6}
        if isinstance(b, dict):
            ep = b.get("endpoint_atoms", (b.get("source", b.get("u", b.get("atom1", 0))),
                                          b.get("target", b.get("v", b.get("atom2", 1)))))
            u, v = int(ep[0]), int(ep[1])
            raw_order = b.get("order", b.get("type", b.get("bond_type", 1)))
            if isinstance(raw_order, str):
                order = inv_type_map.get(raw_order.lower(), 1)
                b_type = raw_order.lower()
            else:
                order = int(raw_order)
                b_type = b_type_map.get(order, "single")
            raw_props = {k: v for k, v in b.items() if k not in (
                "id", "u", "v", "atom1", "atom2", "order", "type", "bond_type", "endpoint_atoms"
            )}
            return cls(id=int(b.get("id", default_id)), u=u, v=v, order=order, bond_type=b_type, raw_properties=raw_props)
        elif isinstance(b, (list, tuple)) and len(b) >= 2:
            u, v = int(b[0]), int(b[1])
            order = int(b[2]) if len(b) > 2 else 1
            b_type = b_type_map.get(order, "single")
            return cls(id=default_id, u=u, v=v, order=order, bond_type=b_type)
        return cls(id=default_id, u=0, v=1, order=1, bond_type="single")


class BracketData(_BaseSchema):
    """括号标注组件契约"""
    id: int
    group_id: int = 1
    type: str = "left"
    polygon: List[List[float]] = Field(default_factory=list)
    text: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = {"id": self.id, "group_id": self.group_id, "type": self.type, "polygon": self.polygon}
        if self.text is not None:
            d["text"] = self.text
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any], default_id: int = 0) -> "BracketData":
        return cls(
            id=int(d.get("id", default_id)),
            group_id=int(d.get("group_id", 1)),
            type=str(d.get("type", "left")),
            polygon=d.get("polygon", []),
            text=d.get("text"),
        )


class PositionVariationData(_BaseSchema):
    """位置可变基团拓扑与候选连接位点契约"""
    ring_id: int
    anchor_idx: int
    branch_nodes: List[int] = Field(default_factory=list)
    ring_atoms: List[int] = Field(default_factory=list)
    candidate_atoms: List[int] = Field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ring_id": self.ring_id,
            "anchor_idx": self.anchor_idx,
            "branch_nodes": list(self.branch_nodes),
            "ring_atoms": list(self.ring_atoms),
            "candidate_atoms": list(self.candidate_atoms),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PositionVariationData":
        return cls(
            ring_id=int(d.get("ring_id", 0)),
            anchor_idx=int(d.get("anchor_idx", 0)),
            branch_nodes=[int(x) for x in d.get("branch_nodes", [])],
            ring_atoms=[int(x) for x in d.get("ring_atoms", [])],
            candidate_atoms=[int(x) for x in d.get("candidate_atoms", [])],
        )


class RepeatUnitData(_BaseSchema):
    """重复单元契约"""
    group_id: int = 1
    subscript: str = "n"
    inside_atoms: List[int] = Field(default_factory=list)
    crossing_bonds: List[Tuple[int, int]] = Field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group_id": self.group_id,
            "subscript_label": self.subscript,
            "inside_atoms": list(self.inside_atoms),
            "crossing_bonds": [list(cb) for cb in self.crossing_bonds],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RepeatUnitData":
        crossing_bonds = []
        for b in d.get("crossing_bonds", []):
            if isinstance(b, (list, tuple)) and len(b) >= 2:
                crossing_bonds.append((int(b[0]), int(b[1])))
            elif isinstance(b, dict):
                if "endpoint_atoms" in b:
                    ep = b["endpoint_atoms"]
                    crossing_bonds.append((int(ep[0]), int(ep[1])))
                else:
                    v0 = b.get(0, b.get("0", b.get("atom1", b.get("endpoint1", None))))
                    v1 = b.get(1, b.get("1", b.get("atom2", b.get("endpoint2", None))))
                    if v0 is not None and v1 is not None:
                        crossing_bonds.append((int(v0), int(v1)))
        return cls(
            group_id=int(d.get("group_id", 1)),
            subscript=str(d.get("subscript_label", d.get("subscript", "n"))),
            inside_atoms=[int(x) for x in d.get("inside_atoms", [])],
            crossing_bonds=crossing_bonds,
        )


class MolGraph(_BaseSchema):
    """标准中间化学图模型 (Standard Molecular Graph Representation)."""
    atoms: List[AtomNode] = Field(default_factory=list)
    bonds: List[BondEdge] = Field(default_factory=list)
    brackets: List[BracketData] = Field(default_factory=list)
    position_variations: List[PositionVariationData] = Field(default_factory=list)
    repeat_units: List[RepeatUnitData] = Field(default_factory=list)
    image_size: Optional[Tuple[int, int]] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @property
    def num_atoms(self) -> int:
        return len(self.atoms)

    @property
    def num_bonds(self) -> int:
        return len(self.bonds)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "atoms": [a.to_dict() for a in self.atoms],
            "bonds": [b.to_dict() for b in self.bonds],
            "brackets": [br.to_dict() for br in self.brackets],
            "position_variations": [pv.to_dict() for pv in self.position_variations],
            "repeat_units": [ru.to_dict() for ru in self.repeat_units],
            "image_size": list(self.image_size) if self.image_size else None,
            "metadata": copy.deepcopy(self.metadata),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "MolGraph":
        return cls(
            atoms=[AtomNode.from_dict(a) if isinstance(a, dict) else a for a in d.get("atoms", [])],
            bonds=[BondEdge.from_dict(b) if isinstance(b, dict) else b for b in d.get("bonds", [])],
            brackets=[BracketData.from_dict(br) if isinstance(br, dict) else br for br in d.get("brackets", [])],
            position_variations=[PositionVariationData.from_dict(pv) if isinstance(pv, dict) else pv for pv in d.get("position_variations", [])],
            repeat_units=[RepeatUnitData.from_dict(ru) if isinstance(ru, dict) else ru for ru in d.get("repeat_units", [])],
            image_size=tuple(d["image_size"]) if d.get("image_size") else None,
            metadata=d.get("metadata", {}),
        )

    @property
    def smiles(self) -> str:
        from markushreco.api.converters import molgraph_to_smiles
        return molgraph_to_smiles(self)

    @property
    def cxsmiles(self) -> str:
        from markushreco.api.converters import molgraph_to_cxsmiles
        return molgraph_to_cxsmiles(self)

    def get(self, item: str, default: Any = None) -> Any:
        if hasattr(self, item):
            val = getattr(self, item)
            return val if val is not None else default
        return self.metadata.get(item, default)

    def __getitem__(self, item: str) -> Any:
        if hasattr(self, item):
            return getattr(self, item)
        if item in self.metadata:
            return self.metadata[item]
        raise KeyError(item)

    def to_pred(self, normalized_coords: bool = True) -> MolPredDict:
        from markushreco.api.builder import molgraph_to_pred
        return molgraph_to_pred(self, normalized_coords=normalized_coords)

    @classmethod
    def from_pred(
        cls,
        pred: Dict[str, Any],
        image_shape: Optional[Tuple[int, int]] = None,
        brackets: Optional[List[Any]] = None,
        position_variations: Optional[List[Any]] = None,
        repeat_units: Optional[List[Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> "MolGraph":
        from markushreco.api.builder import pred_to_molgraph
        return pred_to_molgraph(
            pred=pred,
            image_shape=image_shape,
            brackets=brackets,
            position_variations=position_variations,
            repeat_units=repeat_units,
            metadata=metadata,
        )


__all__ = [
    "AtomNode",
    "BondEdge",
    "BracketData",
    "PositionVariationData",
    "RepeatUnitData",
    "MolGraph",
    "AtomDict",
    "BondDict",
    "CrossingBondDict",
    "RepeatUnitDict",
    "PositionVariationDict",
    "AttachmentPointDict",
    "MolPredDict",
    "MolRecBenchCarbonDict",
    "MolRecBenchSmilesRecord",
    "SubstituentDebugDict",
    "validate_mol_pred",
    "validate_repeat_unit",
    "validate_position_variation",
    "get_atom_symbol",
    "get_atom_coords",
    "get_bond_endpoints",
    "clone_mol_pred",
]
