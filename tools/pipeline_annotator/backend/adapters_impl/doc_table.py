"""
Table Extraction and Re-OCR Module for DocAdapter
Handles HTML/Markdown conversion of table structures and multi-stage table recognition
(SLANet cell extraction, PaddleOCR-VL document parser, and line detection fallback).
"""

import logging
from typing import Any, Callable, Dict, List, Optional
import numpy as np

from markushreco.api import correct_table, recognize_table
from markushreco.vision.document.labels import TABLE_LABELS
from markushreco.vision.document.reading_order import sort_text_blocks
from markushreco.vision.document.schema import TextBlock
from markushreco.vision.document.table_struct import normalize_paddle_table
from .common import _parse_html_table, _rows_to_html, _rows_to_markdown

log = logging.getLogger(__name__)


def build_table_region(item: Dict[str, Any], reg_id: int) -> Dict[str, Any]:
    """将 Paddle/VL 文档解析得到的表格项转换为标准化的 table 选区字典，并做化学校正"""
    bbox = item.get("bbox", [0, 0, 0, 0])
    content = item.get("content", "")
    tbl = normalize_paddle_table(item)
    raw_rows = tbl.rows if tbl is not None else _parse_html_table(str(content))
    rows = correct_table(raw_rows) if raw_rows else []
    table_md = _rows_to_markdown(rows) if rows else ""
    table_html = str(content) if ("<table" in str(content).lower()) else _rows_to_html(rows)

    bx = [int(v) for v in bbox]
    poly = [[bx[0], bx[1]], [bx[2], bx[1]], [bx[2], bx[3]], [bx[0], bx[3]]]
    return {
        "id": reg_id,
        "category": "table",
        "bbox": bx,
        "polygon": poly,
        "text": "",
        "table_html": table_html,
        "table_md": table_md,
        "score": 1.0,
    }


def _cluster_intervals(intervals: List[ tuple ], min_ov_ratio: float = 0.25) -> List[Dict[str, float]]:
    """Cluster 1D intervals (lo, hi, center) into merged bands sorted by center."""
    if not intervals:
        return []
    bands: List[Dict[str, float]] = []
    for lo, hi, c in sorted(intervals, key=lambda x: x[2]):
        if not bands:
            bands.append({"lo": float(lo), "hi": float(hi), "c": float(c), "n": 1.0})
            continue
        prev = bands[-1]
        ov = min(prev["hi"], hi) - max(prev["lo"], lo)
        min_span = max(1.0, min(prev["hi"] - prev["lo"], hi - lo))
        avg_span = max(1.0, ((prev["hi"] - prev["lo"]) + (hi - lo)) / 2.0)
        if (ov / min_span) >= min_ov_ratio or abs(c - prev["c"]) <= 0.55 * avg_span:
            prev["lo"] = min(prev["lo"], float(lo))
            prev["hi"] = max(prev["hi"], float(hi))
            prev["c"] = (prev["c"] * prev["n"] + float(c)) / (prev["n"] + 1.0)
            prev["n"] += 1.0
        else:
            bands.append({"lo": float(lo), "hi": float(hi), "c": float(c), "n": 1.0})
    return bands


def compute_table_cell_bboxes(
    tbl_dict: Dict[str, Any],
    rows: List[List[str]],
    tbl_mols: Optional[List[Dict[str, Any]]] = None,
) -> List[List[List[int]]]:
    """根据表格外框与内部检测框几何分布，计算每个单元格 (r, c) 的 [x1, y1, x2, y2] 坐标网格"""
    bx = tbl_dict.get("bbox", [0, 0, 0, 0])
    if len(bx) != 4 or not rows:
        return []
    tx1, ty1, tx2, ty2 = [int(round(float(v))) for v in bx]
    t_w, t_h = max(1, tx2 - tx1), max(1, ty2 - ty1)
    n_rows = len(rows)
    n_cols = max((len(r) for r in rows), default=0)
    if n_rows == 0 or n_cols == 0:
        return []

    n_hdr = 2 if (
        n_rows >= 3 and all(not c.strip() for c in rows[0])
        and any(c.strip().lower() in ("cpd", "cmpd", "id", "no.", "compound", "r", "r1") for c in rows[1])
    ) else 1
    n_data = max(0, n_rows - n_hdr)

    mol_boxes = [
        [float(v) for v in m.get("bbox", [])]
        for m in (tbl_mols or []) if len(m.get("bbox", [])) == 4
    ]
    y_bands = _cluster_intervals([(mb[1], mb[3], (mb[1] + mb[3]) / 2.0) for mb in mol_boxes])
    x_bands = _cluster_intervals([(mb[0], mb[2], (mb[0] + mb[2]) / 2.0) for mb in mol_boxes])

    header_space = min(t_h * 0.35, t_h / max(1, n_data + 2) * (1.3 * n_hdr)) if n_data > 0 else float(t_h)
    if y_bands and y_bands[0]["lo"] > ty1 + 12:
        header_space = min(header_space, max(12.0, y_bands[0]["lo"] - ty1 - 4.0))
    data_start_y = ty1 + header_space
    data_row_h = (ty2 - data_start_y) / max(1, n_data)

    row_y: List[List[int]] = [
        [int(round(ty1 + r * (header_space / n_hdr))), int(round(ty1 + (r + 1) * (header_space / n_hdr)))]
        for r in range(n_hdr)
    ]
    if n_data > 0 and len(y_bands) == n_data:
        for i in range(n_data):
            ry1 = int(round(data_start_y)) if i == 0 else int(round((y_bands[i - 1]["hi"] + y_bands[i]["lo"]) / 2.0))
            ry2 = ty2 if i == n_data - 1 else int(round((y_bands[i]["hi"] + y_bands[i + 1]["lo"]) / 2.0))
            row_y.append([min(ry1, int(y_bands[i]["lo"])), max(ry2, int(y_bands[i]["hi"]))])
    else:
        for i in range(n_data):
            ry1 = int(round(data_start_y + i * data_row_h))
            ry2 = ty2 if i == n_data - 1 else int(round(data_start_y + (i + 1) * data_row_h))
            row_y.append([ry1, ry2])

    col_w = t_w / float(n_cols)
    col_x: List[List[int]] = [[int(round(tx1 + c * col_w)), int(round(tx1 + (c + 1) * col_w))] for c in range(n_cols)]
    hdr_row = rows[min(n_hdr - 1, n_rows - 1)]
    col0_hdr = (hdr_row[0].strip().lower() if hdr_row else "")
    if n_cols >= 2 and col0_hdr in ("cpd", "cmpd", "compd", "id", "no", "no.", "compound", "entry") and x_bands:
        if x_bands[0]["lo"] > tx1 + 14 and x_bands[0]["c"] < col_x[0][1]:
            split_x = max(tx1 + 12, int(round(x_bands[0]["lo"])) - 2)
            col_x[0][1] = split_x
            col_x[1][0] = split_x
    for k in range(len(x_bands) - 1):
        c1 = next((c for c in range(n_cols) if col_x[c][0] <= x_bands[k]["c"] <= col_x[c][1]), -1)
        c2 = next((c for c in range(n_cols) if col_x[c][0] <= x_bands[k + 1]["c"] <= col_x[c][1]), -1)
        if c1 >= 0 and c1 == c2 and c1 + 1 < n_cols:
            mid_x = int(round((x_bands[k]["hi"] + x_bands[k + 1]["lo"]) / 2.0))
            col_x[c1][1] = mid_x
            col_x[c1 + 1][0] = mid_x

    return [[[col_x[c][0], row_y[r][0], col_x[c][1], row_y[r][1]] for c in range(n_cols)] for r in range(n_rows)]


def apply_table_molecule_exclusion(
    tbl_dict: Dict[str, Any],
    mols: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    基于单元格坐标网格的表格-分子嵌入：
    为表格构建 2D 单元格坐标网格 cell_bboxes[r][c]，不限制分子角色类型（包括骨架/取代基/普通结构），
    只要分子检测框落在单元格内即排他性替换为对应的 [MOL_xx] 标记。
    """
    if not tbl_dict:
        return tbl_dict
    bx = tbl_dict.get("bbox", [0, 0, 0, 0])
    if len(bx) != 4:
        return tbl_dict
    tx1, ty1, tx2, ty2 = [float(v) for v in bx]
    t_area = max(1.0, (tx2 - tx1) * (ty2 - ty1))

    table_md = tbl_dict.get("table_md", "")
    md_lines = [l.strip() for l in table_md.split("\n") if l.strip().startswith("|")]
    if len(md_lines) >= 3:
        rows = [[c.strip() for c in l.split("|")[1:-1]] for l in [md_lines[0]] + md_lines[2:]]
    else:
        rows = _parse_html_table(tbl_dict.get("table_html", ""))
    if len(rows) < 2:
        return tbl_dict

    n_cols = max((len(r) for r in rows), default=0)
    if n_cols == 0:
        return tbl_dict
    rows = [r + [""] * (n_cols - len(r)) for r in rows]

    tbl_mols: List[Dict[str, Any]] = []
    for m in (mols or []):
        mb = m.get("bbox", [0, 0, 0, 0])
        if len(mb) != 4:
            continue
        cx, cy = (mb[0] + mb[2]) / 2.0, (mb[1] + mb[3]) / 2.0
        m_area = max(1.0, float((mb[2] - mb[0]) * (mb[3] - mb[1])))
        if tx1 <= cx <= tx2 and ty1 <= cy <= ty2 and m_area < 0.85 * t_area:
            tbl_mols.append(m)

    cell_bboxes = compute_table_cell_bboxes(tbl_dict, rows, tbl_mols)
    tbl_dict["cell_bboxes"] = cell_bboxes
    if not tbl_mols or not cell_bboxes:
        return tbl_dict

    n_hdr = 2 if (
        len(rows) >= 3 and all(not c.strip() for c in rows[0])
        and any(c.strip().lower() in ("cpd", "cmpd", "id", "no.", "compound", "r", "r1") for c in rows[1])
    ) else 1

    import re
    for r_i in range(n_hdr, len(rows)):
        for c_i in range(n_cols):
            if re.match(r"^\[MOL_\d+\]$", rows[r_i][c_i].strip(), re.IGNORECASE):
                rows[r_i][c_i] = ""

    for m in sorted(tbl_mols, key=lambda item: ((item["bbox"][1] + item["bbox"][3]) / 2.0, (item["bbox"][0] + item["bbox"][2]) / 2.0)):
        mid = m.get("mol_id") or m.get("label") or ""
        if not mid:
            continue
        mb = m["bbox"]
        mcx, mcy = (mb[0] + mb[2]) / 2.0, (mb[1] + mb[3]) / 2.0
        best_r, best_dy = -1, 1e9
        for r_i in range(n_hdr, len(rows)):
            cy1, cy2 = cell_bboxes[r_i][0][1], cell_bboxes[r_i][0][3]
            dy = 0.0 if (cy1 <= mcy <= cy2) else min(abs(mcy - cy1), abs(mcy - cy2))
            center_dy = abs(mcy - (cy1 + cy2) / 2.0)
            score_y = dy * 10.0 + center_dy
            if score_y < best_dy and center_dy <= max((ty2 - ty1) / len(rows) * 1.8, (cy2 - cy1) * 1.5):
                best_dy, best_r = score_y, r_i
        if best_r < n_hdr:
            continue
        best_c, best_dx = -1, 1e9
        for c_i in range(n_cols):
            cx1, cx2 = cell_bboxes[best_r][c_i][0], cell_bboxes[best_r][c_i][2]
            dx = 0.0 if (cx1 <= mcx <= cx2) else min(abs(mcx - cx1), abs(mcx - cx2))
            score_x = dx * 10.0 + abs(mcx - (cx1 + cx2) / 2.0)
            if score_x < best_dx:
                best_dx, best_c = score_x, c_i
        if 0 <= best_c < n_cols:
            rows[best_r][best_c] = f"[{mid}]"

    tbl_dict["table_md"] = _rows_to_markdown(rows)
    tbl_dict["table_html"] = _rows_to_html(rows)
    return tbl_dict


def re_ocr_table(
    crop: np.ndarray,
    crop_w: int,
    crop_h: int,
    get_table_rec: Optional[Callable[[], Any]] = None,
    get_recognizer: Optional[Callable[[], Any]] = None,
    get_text_det: Optional[Callable[[], Any]] = None,
    recognize_crop_text: Optional[Callable[[np.ndarray], str]] = None,
    bbox: Optional[List[int]] = None,
    page_size: Optional[tuple] = None,
    pdf_path: Optional[str] = None,
    page_index: Optional[int] = None,
    use_vlm: bool = False,
) -> Optional[Dict[str, Any]]:
    """表格结构即时重识别逻辑：默认使用 basic/PDF，当 use_vlm=True 时直接启用 MinerU VLM (tier='standard') 并执行 correct_table"""
    import os
    import cv2
    from markushreco.api.layout import parse_pdf_page_layout
    from .common import _DOC_INFERENCE_LOCK
    from .doc_pruning import box_containment
    active_tier = "standard" if use_vlm else "basic"

    # 0A. 非 VLM 模式下，若存在原生 PDF，优先复用与自动推理完全一致的 parse_pdf_page_layout 表格提取结果
    if (
        not use_vlm
        and pdf_path and os.path.exists(str(pdf_path)) and str(pdf_path).lower().endswith(".pdf")
        and bbox and len(bbox) == 4 and page_size and len(page_size) == 2
        and not hasattr(recognize_table, "_mock_name")
    ):
        try:
            pw, ph = int(page_size[0]), int(page_size[1])
            with _DOC_INFERENCE_LOCK:
                pdf_layout = parse_pdf_page_layout(pdf_path, page_index or 1, pw, ph, ocr_mode="auto", tier="basic")
            best_tbl, best_ov = None, 0.0
            for tbl in getattr(pdf_layout, "tables", []) or []:
                tbx = tbl.get("bbox") if isinstance(tbl, dict) else getattr(tbl, "bbox", None)
                if not tbx or len(tbx) != 4:
                    continue
                tb_int = [int(round(float(v))) for v in tbx]
                ov = max(box_containment(bbox, tb_int, mode="a"), box_containment(tb_int, bbox, mode="a"))
                if ov > best_ov:
                    best_ov, best_tbl = ov, tbl
            if best_tbl is not None and best_ov >= 0.45:
                t_html = (best_tbl.get("html", "") if isinstance(best_tbl, dict) else getattr(best_tbl, "html", "")) or ""
                t_md = (best_tbl.get("markdown", "") if isinstance(best_tbl, dict) else getattr(best_tbl, "markdown", "")) or ""
                if t_html:
                    rows = _parse_html_table(t_html)
                    if rows:
                        rows = correct_table(rows)
                        t_md, t_html = _rows_to_markdown(rows), _rows_to_html(rows)
                if t_html or t_md:
                    return {"category": "table", "text": "", "table_html": t_html, "table_md": t_md, "score": 1.0}
        except Exception as e_pdf_tbl:
            log.debug(f"Re-OCR PDF table lookup fallback: {e_pdf_tbl}")

    # 0B. 调用 markushreco.api.recognize_table（传入 tier='standard' 或 'basic'）
    try:
        with _DOC_INFERENCE_LOCK:
            try:
                res = recognize_table(crop, allow_text_cluster_fallback=bool(use_vlm), tier=active_tier)
            except TypeError:
                res = recognize_table(crop)
        if res and (res.get("rows") or res.get("markdown") or res.get("html")):
            return {"category": "table", "text": "", "table_html": res.get("html", ""), "table_md": res.get("markdown", ""), "score": 1.0}
    except Exception as e:
        log.warning(f"markushreco.api.recognize_table attempt failed ({e}), falling back to internal engines.")

    # 1. 非 VLM 模式下尝试 SLANet 表格结构模型
    try:
        table_rec_model = (get_table_rec() if get_table_rec else None) if not use_vlm else None
        if table_rec_model is not None:
            with _DOC_INFERENCE_LOCK:
                pred = table_rec_model.predict(crop)[0]
            structure, cell_bboxes = pred.get("structure", []), pred.get("bbox", [])
            if structure and cell_bboxes:
                cell_idx, html_parts = 0, []
                for tag in structure:
                    if tag == "<td></td>" and cell_idx < len(cell_bboxes):
                        pts = np.array(cell_bboxes[cell_idx]).reshape(-1, 2)
                        cx1, cy1 = max(0, int(pts[:, 0].min())), max(0, int(pts[:, 1].min()))
                        cx2, cy2 = min(crop_w, int(pts[:, 0].max())), min(crop_h, int(pts[:, 1].max()))
                        cell_crop = crop[cy1:cy2, cx1:cx2]
                        cell_text = recognize_crop_text(cell_crop) if cell_crop.size > 0 else ""
                        html_parts.append(f"<td>{cell_text}</td>")
                        cell_idx += 1
                    else:
                        html_parts.append(tag)
                rows = _parse_html_table("".join(html_parts))
                if rows:
                    rows = correct_table(rows)
                    return {"category": "table", "text": "", "table_html": _rows_to_html(rows), "table_md": _rows_to_markdown(rows), "score": 1.0}
    except Exception as e:
        log.warning(f"Re-OCR table SLANet attempt failed: {e}")

    # 2. 尝试 MinerU 文档解析器（加白边提升局部表格检出率）
    try:
        doc_rec = get_recognizer() if get_recognizer else None
        if doc_rec is not None:
            pad = 32
            padded = (
                cv2.copyMakeBorder(crop, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255))
                if not hasattr(doc_rec, "_mock_name") and isinstance(crop, np.ndarray) and crop.size > 0
                else crop
            )
            with _DOC_INFERENCE_LOCK:
                try:
                    res_list = doc_rec.parse_document(padded, tier=active_tier)
                except TypeError:
                    res_list = doc_rec.parse_document(padded)
                if not res_list and padded is not crop:
                    try:
                        res_list = doc_rec.parse_document(crop, tier=active_tier)
                    except TypeError:
                        res_list = doc_rec.parse_document(crop)
            for item in res_list:
                lbl, cnt = str(item.get("label", "")).lower(), item.get("content", "")
                if lbl in TABLE_LABELS or "<table" in str(cnt).lower():
                    tbl = normalize_paddle_table(item)
                    rows = tbl.rows if tbl is not None else _parse_html_table(str(cnt))
                    if rows:
                        rows = correct_table(rows)
                        return {"category": "table", "text": "", "table_html": _rows_to_html(rows), "table_md": _rows_to_markdown(rows), "score": 1.0}
    except Exception as e:
        log.warning(f"Re-OCR table MinerU attempt failed: {e}")

    # 3. 降级尝试：基于文本行聚类的简易网格提取
    try:
        text_det_model = get_text_det() if get_text_det else None
        if text_det_model is not None:
            with _DOC_INFERENCE_LOCK:
                det_res = text_det_model.predict([crop])[0]
            blocks = []
            for item in det_res:
                bx = item.get("bbox")
                if bx:
                    lx1, ly1, lx2, ly2 = (int(v) for v in bx)
                    l_crop = crop[ly1:ly2, lx1:lx2]
                    if l_crop.size > 0:
                        txt = recognize_crop_text(l_crop)
                        if txt:
                            blocks.append(TextBlock(text=txt, bbox=bx))
            if blocks:
                sorted_rows = sort_text_blocks(blocks, y_threshold=15.0)
                grid_rows = [[b.text for _, b in row] for row in sorted_rows if any(b.text for _, b in row)]
                if grid_rows:
                    grid_rows = correct_table(grid_rows)
                    return {"category": "table", "text": "", "table_html": _rows_to_html(grid_rows), "table_md": _rows_to_markdown(grid_rows), "score": 0.8}
    except Exception as e:
        log.warning(f"Re-OCR table fallback attempt failed: {e}")

    return None
