import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from tools.pipeline_annotator.backend.pdf_utils import resolve_source_pdf
from tools.pipeline_annotator.backend.page_readiness import (
    page_source_coordinates,
    require_page_image,
)
from tools.pipeline_annotator.backend.schemas import StageName, StageStatus

log = logging.getLogger(__name__)


class StageRunner:
    """单一职责：执行具体阶段的模型推理与回退数据生成（带前置图像就绪与阶段依赖防护）"""

    def __init__(
        self,
        separator_adapter: Any,
        mol_adapter: Any,
        doc_adapter: Any,
        compound_adapter: Any,
        storage: Any,
    ):
        self.separator_adapter = separator_adapter
        self.mol_adapter = mol_adapter
        self.doc_adapter = doc_adapter
        self.compound_adapter = compound_adapter
        self.storage = storage

    def run_separator_batch(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        for it in items:
            ip = it.get("image_path")
            if ip:
                require_page_image(
                    str(ip),
                    pdf_path=it.get("pdf_path"),
                    page_num=it.get("page_num"),
                )
        return self.separator_adapter.run_batch(items)

    def run_mol_batch(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return self.mol_adapter.run_batch(items)

    def _resolve_source_pdf(self, task: Dict[str, Any]) -> Optional[str]:
        return resolve_source_pdf(self.storage, task)

    def _ensure_separator_data_if_active(
        self,
        task_id: str,
        task: Dict[str, Any],
        image_path: str,
        task_dir: Path,
        pdf_path: Optional[str] = None,
        page_num: int = 1,
    ) -> Optional[Dict[str, Any]]:
        sep_data = self.storage.load_stage_data(task_id, StageName.SEPARATOR.value, prefer_confirmed=True)
        if sep_data is not None:
            return sep_data
        session_id = task.get("session_id")
        session = self.storage.get_session(session_id) if session_id else None
        active_stages = session.active_stages if session else []
        if StageName.SEPARATOR.value in active_stages:
            require_page_image(image_path, pdf_path=pdf_path, page_num=page_num)
            sep_data = self.separator_adapter.run(image_path, task_dir)
            self.storage.save_stage_data(task_id, StageName.SEPARATOR.value, sep_data, is_confirmed=False)
            self.storage.update_stage_status(task_id, StageName.SEPARATOR.value, StageStatus.AWAITING_REVIEW)
            return sep_data
        return None

    def run_stage(
        self,
        stage_name: str,
        task: Dict[str, Any],
        task_id: str,
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> Dict[str, Any]:
        task_dir = Path(task["task_dir"])
        image_path = task["image_path"]
        pdf_path, page_num = page_source_coordinates(task)
        pdf_path = self._resolve_source_pdf(task) or pdf_path
        # A page whose raster never materialised is a *source* problem: raise so
        # the engine records an explicit failure instead of "zero boxes".
        require_page_image(image_path, pdf_path=pdf_path, page_num=page_num)

        def emit(pct: int, msg: str):
            if progress_callback:
                try:
                    progress_callback(pct, msg)
                except Exception:
                    pass

        if stage_name == StageName.SEPARATOR.value:
            emit(15, "Loading and preprocessing image...")
            emit(40, "YOLO-OBB detecting molecular scaffolds and connected components...")
            res = self.separator_adapter.run(image_path, task_dir)
            emit(90, "Cropping target molecular regions and constructing layout...")
            return res

        elif stage_name == StageName.MOL.value:
            emit(15, "Extracting and normalizing molecular bounding boxes...")
            sep_data = self._ensure_separator_data_if_active(task_id, task, image_path, task_dir, pdf_path, page_num)
            if sep_data is None:
                # mol_only mode (separator not in active_stages)
                sep_data = {"boxes": [{"id": 0, "bbox": [0, 0, 0, 0], "crop_path": image_path, "label": "MOL_00"}]}
            elif not sep_data.get("boxes"):
                return {"molecules": [], "has_scaffold": False, "image_path": image_path, "is_confirmed": False}
            if not sep_data.get("image_path"):
                sep_data["image_path"] = image_path
            emit(35, "MolScribe-Markush network decoding atoms and chemical bonds...")
            emit(70, "Resolving positional variation, repeating units, and attachment points...")
            res = self.mol_adapter.run(task_dir, sep_data)
            emit(92, "Validating chemical valences and generating standard CXSMILES...")
            return res

        elif stage_name == StageName.DOC_LAYOUT.value:
            emit(15, "Analyzing document geometry and paragraph distribution...")
            sep_data = self._ensure_separator_data_if_active(task_id, task, image_path, task_dir, pdf_path, page_num)
            doc_img_path = sep_data.get("doc_image_path") if sep_data else None
            if not doc_img_path or not Path(doc_img_path).exists():
                doc_img_path = image_path
            mol_data = self.storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True)
            emit(50, "MinerU engine detecting table boundaries and text regions...")
            res = self.doc_adapter.run_layout(doc_img_path, mol_data=mol_data, sep_data=sep_data)
            emit(90, "Document layout structure tree constructed...")
            return res

        elif stage_name == StageName.DOC_OCR.value:
            emit(20, "Locating table cells and chemical caption texts...")
            sep_data = self._ensure_separator_data_if_active(task_id, task, image_path, task_dir, pdf_path, page_num)
            doc_img_path = sep_data.get("doc_image_path") if sep_data else None
            if not doc_img_path or not Path(doc_img_path).exists():
                doc_img_path = image_path
            layout_data = self.storage.load_stage_data(task_id, StageName.DOC_LAYOUT.value, prefer_confirmed=True) or {}
            mol_data = self.storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True)
            emit(55, "Extracting chemical-specific OCR text and error correction...")
            res = self.doc_adapter.run_ocr(doc_img_path, layout_data.get("regions", []), mol_data=mol_data)
            emit(90, "Structured table data aligned...")
            return res

        elif stage_name == StageName.DOC.value:
            emit(15, "Parsing patent document and extracting figures...")
            sep_data = self._ensure_separator_data_if_active(task_id, task, image_path, task_dir, pdf_path, page_num)
            doc_img_path = sep_data.get("doc_image_path") if sep_data else None
            if not doc_img_path or not Path(doc_img_path).exists():
                doc_img_path = image_path
            mol_data = self.storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True)
            page_index = page_num
            emit(50, "Executing layout-guided pruning and batch table/label recognition...")
            emit(80, "Associating molecular scaffold with substituent variables...")
            res = self.doc_adapter.run(
                doc_img_path,
                mol_data=mol_data,
                sep_data=sep_data,
                pdf_path=pdf_path,
                page_index=page_index,
            )
            emit(95, "Patent document elements extracted...")
            return res

        elif stage_name == StageName.COMPOUND.value:
            emit(20, "Extracting core scaffold definitions and substituent candidates...")
            mol_data = self.storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True) or {}
            doc_data = (
                self.storage.load_stage_data(task_id, StageName.DOC_OCR.value, prefer_confirmed=True)
                or self.storage.load_stage_data(task_id, StageName.DOC.value, prefer_confirmed=True)
                or {}
            )
            session = self.storage.get_session(task.get("session_id", ""))
            session_mode = getattr(session, "mode", None) if session else None
            res = self.compound_adapter.run(mol_data, doc_data, mode=session_mode)
            emit(95, "Rendering 2D vector compound structures...")
            return res

        return {}

    def get_fallback_data(self, stage_name: str, task: Dict[str, Any]) -> Dict[str, Any]:
        if stage_name == StageName.SEPARATOR.value:
            return {
                "image_path": task["image_path"],
                "image_size": [1000, 1000],
                "doc_image_path": task["image_path"],
                "boxes": [],
                "is_confirmed": True,
            }
        elif stage_name == StageName.MOL.value:
            return {"molecules": [], "is_confirmed": True}
        elif stage_name == StageName.DOC.value:
            return {"image_path": task["image_path"], "regions": [], "full_text": "", "is_confirmed": True}
        elif stage_name == StageName.COMPOUND.value:
            return {"compounds": [], "markdown_table": "", "is_confirmed": True}
        return {"is_confirmed": True}
