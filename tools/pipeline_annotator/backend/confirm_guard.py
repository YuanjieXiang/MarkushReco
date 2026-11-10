"""Confirmation guards.

A stage must not be confirmed with data it never produced. The workbench
synthesises a *view* of the document stage from the molecule boxes while the
document stage has no data of its own; saving that view used to persist a
"confirmed" doc record holding copies of the molecule boxes. Downstream code
treats ``CONFIRMED`` as "this stage is finished", so the document stage then
never ran for that page - the page looked reviewed but got no document analysis.

``run_version`` is not proof: ``engine.schedule_stage`` bumps it when the stage is
*queued*, not when it produces output. A page whose document inference was still
running when the workbench saved the synthesised view therefore has
``run_version=1`` and no document data at all. The guard keys on the producer
signature instead - the document stage always stamps ``doc_pipeline`` and the
3b OCR stage always stamps ``image_path``.
"""

from typing import Any, List, Optional

DOC_LIKE_STAGES = ("doc", "doc_ocr")
# Key that only the stage adapter writes; a synthesised workbench view never has it.
DOC_STAGE_SIGNATURE = {"doc": "doc_pipeline", "doc_ocr": "image_path"}
_BBOX_TOLERANCE = 2.0


class ConfirmationRejected(RuntimeError):
    """Raised when a confirm request would freeze data the stage never produced."""


def _bbox(item: Any) -> Optional[List[float]]:
    if not isinstance(item, dict):
        return None
    box = item.get("bbox") or item.get("box")
    if not isinstance(box, (list, tuple)) or len(box) < 4:
        return None
    try:
        return [float(v) for v in box[:4]]
    except (TypeError, ValueError):
        return None


def _same_box(left: List[float], right: List[float]) -> bool:
    return all(abs(a - b) <= _BBOX_TOLERANCE for a, b in zip(left, right))


def _molecule_boxes(engine: Any, task_id: str) -> List[List[float]]:
    # The molecule stage is usually still *unconfirmed* when the document stage is
    # confirmed, so a confirmed-only read returns nothing and silently disables the
    # guard. Fall back to whatever the molecule stage produced.
    data: Any = {}
    for prefer_confirmed in (True, False):
        try:
            data = engine.storage.load_stage_data(task_id, "mol", prefer_confirmed=prefer_confirmed) or {}
        except Exception:  # noqa: BLE001 - a missing stage must not block confirmation
            data = {}
        if data.get("molecules"):
            break
    boxes = []
    for mol in data.get("molecules") or []:
        box = _bbox(mol)
        if box is not None:
            boxes.append(box)
    return boxes


def copied_from_molecules(engine: Any, task_id: str, items: Any) -> bool:
    """True when every item is a copy of a molecule box from the molecule stage."""
    if not isinstance(items, list) or not items:
        return False
    boxes = _molecule_boxes(engine, task_id)
    if not boxes:
        return False
    for item in items:
        box = _bbox(item)
        if box is None or not any(_same_box(box, known) for known in boxes):
            return False
    return True


def _run_version(engine: Any, task_id: str, stage_name: str) -> int:
    getter = getattr(getattr(engine, "storage", None), "get_stage_record", None)
    if not callable(getter):
        return 1  # no provenance available: never block on a guess
    try:
        record = getter(task_id, stage_name) or {}
    except Exception:  # noqa: BLE001 - provenance lookup must not break confirmation
        return 1
    return int(record.get("run_version") or 0)


def _stored_stage_data(engine: Any, task_id: str, stage_name: str) -> dict:
    loader = getattr(getattr(engine, "storage", None), "load_stage_data", None)
    if not callable(loader):
        return {}
    try:
        return loader(task_id, stage_name, prefer_confirmed=False) or {}
    except Exception:  # noqa: BLE001 - a missing stage must not break confirmation
        return {}


def stage_produced_data(engine: Any, task_id: str, stage_name: str, payload: Any = None) -> bool:
    """True when the stage stamped its producer signature on the payload or the stored data."""
    key = DOC_STAGE_SIGNATURE.get(stage_name)
    if not key:
        return True
    if isinstance(payload, dict) and payload.get(key):
        return True
    return bool(_stored_stage_data(engine, task_id, stage_name).get(key))


def _all_molecule_categories(items: Any) -> bool:
    """True when every item is labelled as a molecule (never a document region)."""
    if not isinstance(items, list) or not items:
        return False
    for item in items:
        if not isinstance(item, dict):
            return False
        category = str(item.get("category") or item.get("type") or "").strip().lower()
        if not category.startswith("molecul"):
            return False
    return True


def ensure_stage_produced_data(engine: Any, task_id: str, stage_name: str, payload: Any) -> None:
    """Reject confirming a doc-like stage with data it never produced.

    A payload is accepted once the stage stamped its producer signature (on the
    payload itself or on the stored data, which the confirm merge preserves).
    Otherwise only the synthesised shapes are rejected: boxes copied verbatim
    from the molecule stage, and payloads made *only* of molecule-category
    regions. Manual annotation of a page (arbitrary boxes) still passes.
    """
    if stage_name not in DOC_LIKE_STAGES or not isinstance(payload, dict):
        return
    if stage_produced_data(engine, task_id, stage_name, payload):
        return
    regions = payload.get("regions")
    if _all_molecule_categories(regions) or copied_from_molecules(engine, task_id, regions):
        raise ConfirmationRejected(
            f"{stage_name} has never run for task {task_id} (run_version="
            f"{_run_version(engine, task_id, stage_name)}): the submitted regions are copies of the "
            "molecule boxes, so confirming them would mark the document stage as done without inference. "
            "Run the document stage first."
        )
