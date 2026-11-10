"""Decide which structure a printed text describes.

Three rules, in order (they are the contract, not heuristics):

* **Single-structure scope** -- the chemical scope that produced the text holds
  exactly one structure, so every text of that scope belongs to it.  No direction
  is needed: in a box that holds one structure, a caption can only describe that
  structure (left/right/top text of a *lone* structure is its own annotation).
* **Reaction scope** -- the scope holds several structures (a reaction scheme).
  Geometry rules cannot tell a substituent label from a reaction condition, so the
  whole scope is handed to the coreference model at once: it ranks every
  (text, structure) pair against all competitors and solves a global assignment.
  Feeding it the leftovers of a rule pass is what linked ``[11C]CH3I, K2CO3`` to the
  structure on its left -- the model only saw that one structure.
* **Domain fallback** -- the text was read from a box that holds no structure at all
  (a label that became its own box) or from the page.  Its competitors are then the
  structures of the layout *domain* that contains it, never the whole page.

Tables are excluded: ``table_links`` owns tables with its own rule, and text inside
a table is parsed with the table.

Every link carries ``rule``/``scope``/``confidence`` so the workbench can explain it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

__all__ = [
    "LabelLink",
    "LabelLinkResult",
    "RULE_SINGLE_STRUCTURE",
    "RULE_ML_SCOPE",
    "RULE_ML_DOMAIN",
    "RULE_SCAFFOLD_ABOVE",
    "MIN_TEXT_WIDTH",
    "MIN_TEXT_HEIGHT",
    "link_labels",
]

RULE_SINGLE_STRUCTURE = "single_structure"
RULE_ML_SCOPE = "ml_scope"
RULE_ML_DOMAIN = "ml_domain"
RULE_SCAFFOLD_ABOVE = "scaffold_above"

# A 5x5 px "text" is a bond or an atom glyph, never a label.
MIN_TEXT_WIDTH = 10.0
MIN_TEXT_HEIGHT = 8.0

# A scaffold may describe several analogues, so a caption the model could not place
# still belongs to the scaffold printed directly above it.
SCAFFOLD_MAX_GAP = 160.0
SCAFFOLD_ABOVE_TOLERANCE = 8.0
SCAFFOLD_MIN_X_OVERLAP = 0.15

_CENTER_TOLERANCE = 2.0


@dataclass(frozen=True)
class LabelLink:
    index: int  # index into the ``texts`` list
    mol_id: str
    rule: str
    scope: str
    confidence: float


@dataclass
class LabelLinkResult:
    links: List[LabelLink] = field(default_factory=list)
    unresolved: List[Tuple[int, str]] = field(default_factory=list)

    def by_index(self) -> Dict[int, LabelLink]:
        return {link.index: link for link in self.links}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "links": [
                {
                    "index": link.index,
                    "mol_id": link.mol_id,
                    "rule": link.rule,
                    "scope": link.scope,
                    "confidence": round(float(link.confidence), 3),
                }
                for link in self.links
            ],
            "unresolved": [{"index": idx, "reason": reason} for idx, reason in self.unresolved],
        }


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------

def _box(value: Any) -> Optional[List[float]]:
    if not value or len(value) != 4:
        return None
    return [float(v) for v in value]


def _center(box: Sequence[float]) -> Tuple[float, float]:
    return (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0


def _contains(outer: Sequence[float], inner: Sequence[float]) -> bool:
    cx, cy = _center(inner)
    return (
        outer[0] - _CENTER_TOLERANCE <= cx <= outer[2] + _CENTER_TOLERANCE
        and outer[1] - _CENTER_TOLERANCE <= cy <= outer[3] + _CENTER_TOLERANCE
    )


def _key(value: Any) -> Optional[Tuple[float, ...]]:
    box = _box(value)
    if box is None:
        return None
    return tuple(round(v, 1) for v in box)


def _molecules_in(molecules: Sequence[Dict[str, Any]], box: Sequence[float]) -> List[Dict[str, Any]]:
    return [mol for mol in molecules if _contains(box, _box(mol.get("bbox")) or [])]


def _is_scaffold(mol: Dict[str, Any]) -> bool:
    role = str(mol.get("role") or "").lower()
    return role == "scaffold" or bool(mol.get("is_scaffold"))


def _x_overlap_ratio(outer: Sequence[float], inner: Sequence[float]) -> float:
    width = min(outer[2], inner[2]) - max(outer[0], inner[0])
    if width <= 0:
        return 0.0
    base = min(outer[2] - outer[0], inner[2] - inner[0])
    return width / base if base > 0 else 0.0


def _scaffold_above(text: Dict[str, Any], molecules: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Nearest scaffold printed directly above ``text`` (within the same domain)."""
    box = _box(text.get("bbox"))
    if box is None:
        return None
    best: Optional[Tuple[float, Dict[str, Any]]] = None
    for mol in molecules:
        mol_box = _box(mol.get("bbox"))
        if mol_box is None or not _is_scaffold(mol):
            continue
        gap = box[1] - mol_box[3]
        if gap < -SCAFFOLD_ABOVE_TOLERANCE or gap > SCAFFOLD_MAX_GAP:
            continue
        if _x_overlap_ratio(box, mol_box) < SCAFFOLD_MIN_X_OVERLAP:
            continue
        if best is None or gap < best[0]:
            best = (gap, mol)
    return best[1] if best else None


def _default_extractor() -> Any:
    """Load the coreference model once per process (``None`` when unavailable)."""
    global _EXTRACTOR
    try:
        from markushreco.pipeline.document.relation_extractor import ChemicalRelationExtractor
    except Exception as error:  # pragma: no cover - import guard
        log.warning("Coreference model unavailable: %s", error)
        return None
    if _EXTRACTOR is None:
        try:
            _EXTRACTOR = ChemicalRelationExtractor()
        except Exception as error:  # pragma: no cover - model guard
            log.warning("Failed to initialise coreference model: %s", error)
            return None
    return _EXTRACTOR


_EXTRACTOR: Any = None


def _match(
    extractor: Any,
    texts: Sequence[Dict[str, Any]],
    indices: Sequence[int],
    molecules: Sequence[Dict[str, Any]],
    size: Tuple[int, int],
) -> Dict[int, Dict[str, Any]]:
    """Return ``text index -> {mol_id, confidence}`` for one competition set."""
    if extractor is None or not indices or not molecules:
        return {}
    mol_boxes = [{"bbox": _box(mol.get("bbox"))} for mol in molecules]
    label_boxes = [
        {"bbox": _box(texts[idx].get("bbox")), "text": texts[idx].get("text") or ""} for idx in indices
    ]
    try:
        links = extractor.match_structures_and_labels(mol_boxes, label_boxes, (size[1], size[0]))
    except Exception as error:  # pragma: no cover - model runtime guard
        log.warning("Coreference matching failed: %s", error)
        return {}
    matched: Dict[int, Dict[str, Any]] = {}
    for link in links:
        if not (0 <= link.mol_idx < len(molecules) and 0 <= link.label_idx < len(indices)):
            continue
        matched[indices[link.label_idx]] = {
            "mol_id": str(molecules[link.mol_idx].get("mol_id")),
            "confidence": float(getattr(link, "confidence", 0.0)),
        }
    return matched


# ----------------------------------------------------------------------
# public entry point
# ----------------------------------------------------------------------

def link_labels(
    texts: Sequence[Dict[str, Any]],
    molecules: Sequence[Dict[str, Any]],
    size: Tuple[int, int],
    extractor: Any = None,
) -> LabelLinkResult:
    """Link each text to the structure it describes (see module contract).

    Args:
        texts: region dicts with ``bbox`` and, when available, ``chem_bbox`` (the
            chemical scope the text was read from) and ``domain_bbox`` (the layout
            domain that contains that scope).
        molecules: region dicts with ``mol_id`` and ``bbox``.
        size: ``(width, height)`` of the page image.
        extractor: coreference matcher; ``None`` loads the shipped model.
    """
    result = LabelLinkResult()
    if not texts or not molecules:
        result.unresolved = [(index, "no_molecule") for index in range(len(texts))]
        return result

    model = extractor if extractor is not None else _default_extractor()

    scopes: Dict[Optional[Tuple[float, ...]], List[int]] = {}
    for index, text in enumerate(texts):
        box = _box(text.get("bbox"))
        if box is None:
            result.unresolved.append((index, "no_bbox"))
            continue
        if box[2] - box[0] < MIN_TEXT_WIDTH or box[3] - box[1] < MIN_TEXT_HEIGHT:
            result.unresolved.append((index, "too_small"))
            continue
        scopes.setdefault(_key(text.get("chem_bbox")), []).append(index)

    fallback: List[int] = []
    for scope_key, indices in scopes.items():
        scope_box = list(scope_key) if scope_key else None
        inside = _molecules_in(molecules, scope_box) if scope_box else []
        if not inside:
            fallback.extend(indices)
            continue
        label = "scope_%d_%d" % (int(scope_box[0]), int(scope_box[1])) if scope_box else "page"
        if len(inside) == 1:
            for index in indices:
                result.links.append(LabelLink(index, str(inside[0].get("mol_id")), RULE_SINGLE_STRUCTURE, label, 1.0))
            continue
        matched = _match(model, texts, indices, inside, size)
        for index in indices:
            hit = matched.get(index)
            if hit is None:
                result.unresolved.append((index, "ml_no_match"))
                continue
            result.links.append(LabelLink(index, hit["mol_id"], RULE_ML_SCOPE, label, hit["confidence"]))

    if fallback:
        by_domain: Dict[Optional[Tuple[float, ...]], List[int]] = {}
        for index in fallback:
            by_domain.setdefault(_key(texts[index].get("domain_bbox")), []).append(index)
        for domain_key, indices in by_domain.items():
            domain_box = list(domain_key) if domain_key else None
            inside = _molecules_in(molecules, domain_box) if domain_box else []
            if not inside:
                # A caption printed alone in its own layout box (p02: "10, R = Br"
                # right under the shared scaffold) has no scope and no domain. Its
                # own geometry still says which scaffold it belongs to, so the local
                # scaffold rule applies before giving up -- never a page-wide model.
                for index in indices:
                    scaffold = _scaffold_above(texts[index], molecules)
                    if scaffold is not None:
                        result.links.append(
                            LabelLink(index, str(scaffold.get("mol_id")), RULE_SCAFFOLD_ABOVE, "page", 1.0)
                        )
                        continue
                    result.unresolved.append((index, "no_scope_molecule"))
                continue
            label = "domain_%d_%d" % (int(domain_box[0]), int(domain_box[1]))
            matched = _match(model, texts, indices, inside, size)
            for index in indices:
                hit = matched.get(index)
                if hit is None:
                    scaffold = _scaffold_above(texts[index], inside)
                    if scaffold is not None:
                        result.links.append(
                            LabelLink(index, str(scaffold.get("mol_id")), RULE_SCAFFOLD_ABOVE, label, 1.0)
                        )
                        continue
                    result.unresolved.append((index, "ml_no_match"))
                    continue
                result.links.append(LabelLink(index, hit["mol_id"], RULE_ML_DOMAIN, label, hit["confidence"]))

    return result
