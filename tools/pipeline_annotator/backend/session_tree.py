from typing import Any, Dict, List, Optional
from fastapi import HTTPException

try:
    from tools.pipeline_annotator.backend.schemas import (
        SessionTreeResponse,
        StageName,
        TreeDocumentNode,
        TreeEntityNode,
        TreePageNode,
    )
except ImportError:
    from schemas import (
        SessionTreeResponse,
        StageName,
        TreeDocumentNode,
        TreeEntityNode,
        TreePageNode,
    )


def build_session_tree(storage: Any, session_id: str) -> SessionTreeResponse:
    """Build a structured 3-level hierarchical file tree (Document -> Page -> Entities)."""
    s = storage.get_session(session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")

    tasks = storage.list_tasks(session_id)
    doc_map: Dict[str, List[Any]] = {}
    for t in tasks:
        doc_key = t.source_doc or t.image_name
        doc_map.setdefault(doc_key, []).append(t)

    parsing_docs = set(storage.get_parsing_docs(session_id)) if hasattr(storage, "get_parsing_docs") else set()
    for pdoc in parsing_docs:
        if pdoc not in doc_map:
            doc_map[pdoc] = []

    documents: List[TreeDocumentNode] = []
    total_pages = len(tasks)
    total_useful = 0
    total_archived = 0

    for doc_name, dtasks in doc_map.items():
        is_pdf = doc_name.lower().endswith(".pdf")
        is_parsing = doc_name in parsing_docs
        sorted_dtasks = sorted(dtasks, key=lambda x: x.page_index)
        page_nodes: List[TreePageNode] = []
        doc_useful = 0
        doc_archived = 0

        for t in sorted_dtasks:
            if t.is_archived:
                doc_archived += 1
                total_archived += 1
            else:
                doc_useful += 1
                total_useful += 1

            entities: List[TreeEntityNode] = []
            sep_data = storage.load_stage_data(t.id, StageName.SEPARATOR.value, prefer_confirmed=True)
            mol_data = storage.load_stage_data(t.id, StageName.MOL.value, prefer_confirmed=True)
            smiles_map = {}
            if mol_data and "molecules" in mol_data:
                for m in mol_data["molecules"]:
                    smiles_map[str(m.get("id"))] = m.get("smiles")

            mol_count = 0
            if sep_data and "boxes" in sep_data:
                for b in sep_data["boxes"]:
                    bid = str(b.get("id", mol_count))
                    entities.append(TreeEntityNode(
                        id=bid,
                        type="molecule",
                        label=b.get("label", "MOL"),
                        smiles=smiles_map.get(bid),
                        bbox=b.get("bbox"),
                    ))
                    mol_count += 1

            doc_ocr_data = storage.load_stage_data(t.id, StageName.DOC_OCR.value, prefer_confirmed=True)
            table_count = 0
            if doc_ocr_data and "tables" in doc_ocr_data:
                for tb in doc_ocr_data["tables"]:
                    entities.append(TreeEntityNode(
                        id=f"tbl_{table_count}",
                        type="table",
                        label=tb.get("name", f"Table {table_count + 1}"),
                        bbox=tb.get("bbox"),
                    ))
                    table_count += 1

            page_nodes.append(TreePageNode(
                task_id=t.id,
                page_index=t.page_index,
                image_name=t.image_name,
                is_archived=t.is_archived,
                status=t.status,
                stage_statuses=t.stage_statuses,
                review_status=getattr(t, "review_status", "pending_review") or "pending_review",
                molecule_count=mol_count,
                table_count=table_count,
                entities=entities,
            ))

        documents.append(TreeDocumentNode(
            doc_id=doc_name,
            doc_name=doc_name,
            is_pdf=is_pdf,
            is_parsing=is_parsing,
            total_pages=len(dtasks),
            useful_pages=doc_useful,
            archived_pages=doc_archived,
            pages=page_nodes,
        ))

    return SessionTreeResponse(
        session_id=session_id,
        mode=s.mode,
        total_documents=len(documents),
        total_pages=total_pages,
        total_useful_pages=total_useful,
        total_archived_pages=total_archived,
        documents=documents,
    )
