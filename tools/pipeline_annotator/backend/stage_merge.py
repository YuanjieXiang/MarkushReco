"""Merge a review-UI confirmation payload into the stage data it is editing.

The workbench editor owns exactly one list per stage (``boxes`` for separator,
``molecules`` for mol, ``regions`` for doc, ``compounds`` for compound).  The
browser sends that list back on confirm -- and nothing else.  Writing the
payload verbatim as the new stage data therefore destroys everything the stage
produced but the editor never held:

    image_path, image_size, full_text, doc_pipeline, ...

Pages confirmed from the UI then looked like "data no stage ever produced"
(10 molecules, 0 text, no producer signature) and the ownership guards in
``orchestrator`` rightly refused to touch them.

The merge lives here, server-side, so every caller gets the same answer
regardless of what a given UI build happens to post.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from .schemas import StageName

#: The single list each editor owns. Anything else in a payload is an addition.
STAGE_LIST_KEYS: Dict[str, str] = {
    StageName.SEPARATOR.value: "boxes",
    StageName.MOL.value: "molecules",
    StageName.DOC.value: "regions",
    StageName.DOC_OCR.value: "regions",
    StageName.COMPOUND.value: "compounds",
}


def list_key_for(stage_name: str) -> Optional[str]:
    """Return the list key the editor for ``stage_name`` owns (None if unknown)."""
    return STAGE_LIST_KEYS.get(stage_name)


def merge_confirm_payload(
    stage_name: str,
    existing: Optional[Dict[str, Any]],
    payload: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Overlay a UI payload on the stage data, keeping unedited producer fields.

    - the stage's own list is replaced when the payload carries it;
    - extra keys in the payload are added (forward compatible with new editors);
    - existing keys are never dropped, so producer metadata survives a confirm.
    """
    merged: Dict[str, Any] = dict(existing or {})
    if not isinstance(payload, dict):
        return merged

    key = list_key_for(stage_name)
    if key is not None and payload.get(key) is not None:
        merged[key] = payload[key]

    for name, value in payload.items():
        if key is not None and name == key:
            continue
        if name not in merged or merged[name] is None:
            merged[name] = value
    return merged


__all__ = ["STAGE_LIST_KEYS", "list_key_for", "merge_confirm_payload"]
