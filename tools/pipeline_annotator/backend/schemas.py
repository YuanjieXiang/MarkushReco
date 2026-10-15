from __future__ import annotations
from enum import Enum
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field


class StageName(str, Enum):
    SEPARATOR = "separator"        # 分子分割与占位符绘制
    MOL = "mol"                    # 分子结构识别 (OCSR)
    DOC = "doc"                    # 版面分析与文本/表格识别 (结合/兼容)
    DOC_LAYOUT = "doc_layout"      # 阶段 3a: 文档版面分析与分块校对
    DOC_OCR = "doc_ocr"            # 阶段 3b: 表格结构与文本内容识别
    COMPOUND = "compound"          # 结果整合与化合物展开


class StageStatus(str, Enum):
    PENDING = "pending"                # 等待前序依赖完成
    RUNNING = "running"                # 后台正在推理计算
    AWAITING_REVIEW = "awaiting_review"# 已计算完成，阻塞等待人工审查/修改
    CONFIRMED = "confirmed"            # 人工已确认或自动放行
    SKIPPED = "skipped"                # 用户配置跳过此阶段
    FAILED = "failed"                  # 阶段执行出错
    INVALIDATED = "invalidated"        # 上游修改导致结果失效，需重算


class TaskStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    AWAITING_REVIEW = "awaiting_review"
    COMPLETED = "completed"
    PAUSED = "paused"
    FAILED = "failed"


class TaskAddRequest(BaseModel):
    input_path: Optional[str] = None
    input_paths: Optional[List[str]] = None


class SessionCreateRequest(BaseModel):
    name: Optional[str] = None
    session_name: Optional[str] = None
    input_path: Optional[str] = None
    input_paths: Optional[List[str]] = None
    export_path: Optional[str] = None
    mode: Optional[str] = "full"  # "mol_only", "mol_extract", "full"
    active_stages: Optional[List[StageName]] = None
    auto_advance: bool = True  # 确认后是否自动进入下一张图片/下一阶段
    async_tasks: bool = False  # 异步后台扫描与渐进式任务载入

    def get_name(self) -> str:
        return (self.name or self.session_name or "Annotation Session").strip()


class SessionUpdateRequest(BaseModel):
    name: Optional[str] = None
    export_path: Optional[str] = None
    active_stages: Optional[List[StageName]] = None
    auto_advance: Optional[bool] = None


class DirectoryPickRequest(BaseModel):
    initialdir: Optional[str] = None


class FilesPickRequest(BaseModel):
    initialdir: Optional[str] = None


class PathValidationRequest(BaseModel):
    path: Optional[str] = ""
    mode: Optional[str] = "full"


class PathValidationResponse(BaseModel):
    valid: bool
    raw_path: str
    resolved_path: str = ""
    is_dir: bool = False
    is_file: bool = False
    is_pdf: bool = False
    image_count: int = 0
    pdf_count: int = 0
    sample_images: List[str] = []
    error: Optional[str] = None


class SessionInfo(BaseModel):
    id: str
    name: str
    input_path: str
    export_path: Optional[str] = None
    mode: str = "full"
    active_stages: List[str]
    total_tasks: int
    completed_tasks: int
    awaiting_tasks: int
    auto_advance: bool = True
    status: str = "active"
    created_at: str


class TaskSummary(BaseModel):
    id: str
    session_id: str
    image_name: str
    image_path: str
    status: TaskStatus
    current_stage: Optional[str] = None
    stage_statuses: Dict[str, StageStatus]
    is_archived: bool = False
    source_doc: str = ""
    page_index: int = 1
    review_status: str = "pending_review"


class TreeEntityNode(BaseModel):
    id: Union[int, str]
    type: str  # "molecule" | "table"
    label: str = ""
    smiles: Optional[str] = None
    bbox: Optional[List[int]] = None
    status: Optional[str] = None


class TreePageNode(BaseModel):
    task_id: str
    page_index: int
    image_name: str
    is_archived: bool = False
    status: TaskStatus
    stage_statuses: Dict[str, StageStatus]
    review_status: str = "pending_review"
    molecule_count: int = 0
    table_count: int = 0
    entities: List[TreeEntityNode] = []


class TreeDocumentNode(BaseModel):
    doc_id: str
    doc_name: str
    is_pdf: bool = False
    is_parsing: bool = False
    total_pages: int = 0
    useful_pages: int = 0
    archived_pages: int = 0
    pages: List[TreePageNode] = []


class SessionTreeResponse(BaseModel):
    session_id: str
    mode: str
    total_documents: int
    total_pages: int
    total_useful_pages: int
    total_archived_pages: int
    documents: List[TreeDocumentNode]


# ------------------ 阶段数据契约 (Stage Data Contracts) ------------------

class SeparatorBox(BaseModel):
    id: Union[int, str]
    bbox: List[int]  # [x1, y1, x2, y2]
    polygon: Optional[List[List[int]]] = None  # [[x1, y1], [x2, y2], ...]
    label: str = "MOL"
    category: Optional[str] = None
    score: float = 1.0
    mask_path: Optional[str] = None
    crop_path: Optional[str] = None
    locked: Optional[bool] = False
    is_dirty: Optional[bool] = False
    force_re_recognize: Optional[bool] = False
    class Config:
        extra = "allow"

class SeparatorData(BaseModel):
    image_path: str
    image_size: List[int] = [0, 0]  # [width, height]
    doc_image_path: Optional[str] = None
    boxes: List[SeparatorBox] = []
    is_confirmed: bool = False

class MoleculeItem(BaseModel):
    mol_id: str
    crop_path: Optional[str] = ""
    bbox: List[int] = [0, 0, 0, 0]
    polygon: Optional[List[List[int]]] = None  # [[x1, y1], [x2, y2], ...]
    atoms: List[Dict[str, Any]] = []
    bonds: List[Any] = []
    brackets: List[Dict[str, Any]] = []
    position_variations: List[Dict[str, Any]] = Field(default_factory=list)
    smiles: Optional[str] = ""
    cxsmiles: Optional[str] = ""
    score: float = 1.0
    status: Optional[str] = "success"
    has_scaffold: Optional[bool] = True
    warning: Optional[str] = None
    role: Optional[str] = "scaffold"
    is_scaffold: bool = True

    class Config:
        extra = "allow"


class MolData(BaseModel):
    image_name: Optional[str] = ""
    molecules: List[MoleculeItem] = []
    is_confirmed: bool = False
    has_scaffold: Optional[bool] = True
    warning: Optional[str] = None
    status: Optional[str] = "success"


class DocRegion(BaseModel):
    id: int
    category: str = "text"  # text, table, title, figure
    bbox: List[int]  # [x1, y1, x2, y2]
    polygon: Optional[List[List[int]]] = None  # [[x1, y1], [x2, y2], ...]
    text: Optional[str] = ""
    table_html: Optional[str] = ""
    table_md: Optional[str] = ""
    score: float = 1.0
    linked_mol_id: Optional[str] = None

    class Config:
        extra = "allow"


class DocData(BaseModel):
    image_path: str
    image_size: List[int] = [0, 0]
    regions: List[DocRegion] = []
    full_text: Optional[str] = ""
    is_confirmed: bool = False


class CompoundItem(BaseModel):
    id: str
    name: Optional[str] = ""
    core_smiles: Optional[str] = ""
    r_groups: Dict[str, str] = {}
    expanded_smiles: Optional[str] = ""
    svg_2d: Optional[str] = ""
    formula: Optional[str] = ""
    mw: Optional[float] = None
    valid: bool = True
    error: Optional[str] = None

    class Config:
        extra = "allow"


class CompoundData(BaseModel):
    compounds: List[CompoundItem] = []
    markdown_table: Optional[str] = ""
    is_confirmed: bool = False


# ------------------ 确认与请求契约 ------------------

class SeparatorConfirmRequest(BaseModel):
    boxes: List[SeparatorBox]
    recalc_compound: bool = True
class MolConfirmRequest(BaseModel):
    molecules: List[MoleculeItem]
    recalc_compound: bool = True
class DocConfirmRequest(BaseModel):
    regions: List[DocRegion]
    recalc_compound: bool = True
class CompoundConfirmRequest(BaseModel):
    compounds: List[CompoundItem]
class RegionReOCRRequest(BaseModel):
    bbox: List[int]
    category: str = "text"  # "text" or "table"
    use_vlm: bool = False
    mols: Optional[List[Dict[str, Any]]] = None
class BatchConfirmRequest(BaseModel):
    task_ids: List[str]
    stage: str

class MarkushExpandRequest(BaseModel):
    core_smiles: Optional[str] = None
    substituents: Optional[Dict[str, List[str]]] = None
    session_id: Optional[str] = None
    task_id: Optional[str] = None

class TaskArchiveRequest(BaseModel):
    is_archived: bool = True
class TaskReviewStatusRequest(BaseModel):
    review_status: str = "pending_review"
class BatchArchiveRequest(BaseModel):
    task_ids: List[str]
    is_archived: bool = True

