# -*- coding: utf-8 -*-
"""Interactive Multi-Panel HTML Visualizer for Document-to-Markush Pipeline.

Generates separate high-resolution visual stage diagrams (layout, text classification,
entity coreference matching with distinct matching colors, and 2D chemical structures)
and compiles them into a self-contained HTML dashboard.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import cv2
import numpy as np
from rdkit import Chem
from rdkit.Chem import Draw

from markushreco.pipeline.document.context import DocumentPipelineContext
from markushreco.pipeline.document.html_template import build_pipeline_html_report

log = logging.getLogger(__name__)

# Distinct high-contrast palette for matched pairs (BGR format)
PALETTE_BGR: List[Tuple[int, int, int]] = [
    (40, 110, 230),   # Bright Orange / Blue-tint
    (60, 180, 75),    # Forest Green
    (230, 25, 75),    # Crimson Red
    (200, 130, 0),    # Vivid Cyan-Blue
    (145, 30, 180),   # Purple
    (0, 130, 200),    # Strong Blue
    (240, 50, 230),   # Magenta
    (0, 128, 128),    # Teal
    (245, 130, 48),   # Amber
    (70, 240, 240),   # Light Cyan
    (170, 110, 40),   # Brown
    (210, 245, 60),   # Lime
]

PALETTE_RGB: List[Tuple[int, int, int]] = [
    (c[2], c[1], c[0]) for c in PALETTE_BGR
]


def _draw_pill_label(
    img: np.ndarray,
    text: str,
    pt: Tuple[int, int],
    bg_color: Tuple[int, int, int],
    text_color: Tuple[int, int, int] = (255, 255, 255),
    scale: float = 0.45,
    thickness: int = 1,
) -> None:
    """Draw a text label with a filled background pill rectangle."""
    (tw, th), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)
    x, y = pt
    h_img, w_img = img.shape[:2]
    x = max(2, min(x, w_img - tw - 6))
    y = max(th + 6, min(y, h_img - 4))

    cv2.rectangle(img, (x - 3, y - th - 4), (x + tw + 3, y + baseline + 2), bg_color, -1)
    cv2.putText(img, text, (x, y - 2), cv2.FONT_HERSHEY_SIMPLEX, scale, text_color, thickness, cv2.LINE_AA)


def _render_mol_image(
    smi_or_cxsmi: str,
    output_path: Path,
    size: Tuple[int, int] = (300, 220),
) -> bool:
    """Safely render a SMILES / CXSMILES string to a 2D depiction PNG using RDKit."""
    if not smi_or_cxsmi or smi_or_cxsmi.startswith("ERROR:"):
        return False
    try:
        clean_smi = smi_or_cxsmi.split()[0] if " " in smi_or_cxsmi else smi_or_cxsmi
        mol = Chem.MolFromSmiles(clean_smi)
        if mol is None:
            mol = Chem.MolFromSmarts(clean_smi)
        if mol is None:
            return False

        opts = Draw.MolDrawOptions()
        opts.addAtomIndices = False
        opts.clearBackground = True
        img = Draw.MolToImage(mol, size=size, options=opts)
        img.save(str(output_path))
        return True
    except Exception as e:
        log.debug("RDKit rendering warning for '%s': %s", smi_or_cxsmi[:30], e)
        return False


class DocumentHtmlVisualizer:
    """Produces multi-stage diagnostic images and an interactive HTML report."""

    def __init__(
        self,
        output_dir: Optional[Union[str, Path]] = None,
        output_root: Optional[Union[str, Path]] = None,
    ):
        target = output_root or output_dir
        self.output_dir = Path(target) if target else Path("outputs") / "visualizations"
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def visualize(
        self,
        ctx: DocumentPipelineContext,
        image_stem: Optional[str] = None,
    ) -> Path:
        """Compatibility wrapper for pipeline visualizer call."""
        return self.render(ctx, doc_name=image_stem)

    def render(
        self,
        ctx: DocumentPipelineContext,
        doc_name: Optional[str] = None,
    ) -> Path:
        """Render all stage diagnostic images and compile the final HTML dashboard."""
        doc_stem = (
            doc_name
            or ctx.meta.get("source_file")
            or ctx.meta.get("image_name")
            or ctx.meta.get("image_path")
            or "document_report"
        )
        vis_dir = self.output_dir / Path(doc_stem).stem
        vis_dir.mkdir(parents=True, exist_ok=True)
        ctx.vis_dir = str(vis_dir)

        base_img = ctx.doc_image if ctx.doc_image is not None else ctx.image
        if base_img is None:
            h = ctx.meta.get("height", 800)
            w = ctx.meta.get("width", 1000)
            base_img = np.full((h, w, 3), 255, dtype=np.uint8)

        assets: Dict[str, str] = {}

        # 1. Stage 1: Layout & Slices
        layout_img = base_img.copy()
        for idx, p in enumerate(ctx.placeholders):
            bb = p.get("bbox", [0, 0, 10, 10])
            cv2.rectangle(layout_img, (bb[0], bb[1]), (bb[2], bb[3]), (220, 80, 20), 2)
            _draw_pill_label(layout_img, f"Mol #{idx}", (bb[0], bb[1]), bg_color=(200, 70, 10))

        for idx, tbl in enumerate(ctx.corrected_tables):
            bb = tbl.bbox or [0, 0, 10, 10]
            cv2.rectangle(layout_img, (bb[0], bb[1]), (bb[2], bb[3]), (180, 20, 180), 2)
            _draw_pill_label(layout_img, f"Table #{idx+1}", (bb[0], bb[1]), bg_color=(150, 10, 150))

        layout_path = vis_dir / "stage1_layout.png"
        cv2.imwrite(str(layout_path), layout_img)
        assets["layout_img"] = layout_path.name

        # 2. Stage 2: OCR Classification Overlay
        class_img = base_img.copy()
        for tb in ctx.text_boxes:
            x1, y1, x2, y2 = tb.get("bbox", [0, 0, 10, 10])
            txt = str(tb.get("text", tb.get("content", ""))).strip()
            if tb.get("is_identifier"):
                cv2.rectangle(class_img, (x1, y1), (x2, y2), (0, 180, 255), 2)
                _draw_pill_label(class_img, f"ID: {txt}", (x1, y1), bg_color=(0, 150, 230))
            elif "R" in txt and "=" in txt:
                cv2.rectangle(class_img, (x1, y1), (x2, y2), (220, 50, 220), 2)
                _draw_pill_label(class_img, f"Subst: {txt}", (x1, y1), bg_color=(190, 30, 190))
            else:
                cv2.rectangle(class_img, (x1, y1), (x2, y2), (180, 180, 180), 1)

        class_path = vis_dir / "stage2_classification.png"
        cv2.imwrite(str(class_path), class_img)
        assets["classification_img"] = class_path.name

        # 3. Stage 3: Coreference Entity Matching (Same-color molecule-label groups, no arrows)
        coref_img = base_img.copy()
        mol_to_links: Dict[int, List[Any]] = {}
        for link in ctx.coref_links:
            mol_to_links.setdefault(link.mol_idx, []).append(link)

        # Draw paired molecules and their matched labels using the molecule's unique color
        for m_idx, links in mol_to_links.items():
            color = PALETTE_BGR[m_idx % len(PALETTE_BGR)]
            m_bbox = links[0].mol_bbox
            mx1, my1, mx2, my2 = m_bbox

            # Draw Molecule Box once with its unique group color
            cv2.rectangle(coref_img, (mx1, my1), (mx2, my2), color, 3)
            _draw_pill_label(coref_img, f"Mol #{m_idx}", (mx1, my1), bg_color=color, scale=0.45)

            # Draw all text boxes linked to this molecule with the exact same color
            sorted_links = sorted(links, key=lambda lk: lk.label_bbox[1])
            for i, link in enumerate(sorted_links):
                lx1, ly1, lx2, ly2 = link.label_bbox
                cv2.rectangle(coref_img, (lx1, ly1), (lx2, ly2), color, 2)
                rel_tag = "Subst" if link.relation_type == "substituent_def" else "ID"
                badge_text = f"{rel_tag} {link.confidence:.2f}"
                (tw, th), _ = cv2.getTextSize(badge_text, cv2.FONT_HERSHEY_SIMPLEX, 0.35, 1)
                badge_pt = (lx1, ly1 - 2) if i % 2 == 0 else (lx1, ly2 + th + 6)
                _draw_pill_label(
                    coref_img,
                    badge_text,
                    badge_pt,
                    bg_color=color,
                    scale=0.35,
                )

        # Draw subtle gray outline for unpaired molecules
        for idx, m in enumerate(ctx.mol_results):
            if idx not in mol_to_links:
                bb = m.get("bbox", [0, 0, 10, 10])
                cv2.rectangle(coref_img, (bb[0], bb[1]), (bb[2], bb[3]), (180, 180, 180), 1)
                _draw_pill_label(coref_img, f"Mol #{idx}", (bb[0], bb[1]), bg_color=(130, 130, 130), scale=0.4)

        coref_path = vis_dir / "stage3_coreference.png"
        cv2.imwrite(str(coref_path), coref_img)
        assets["coreference_img"] = coref_path.name

        # 4. Stage 4: Render Markush Scaffolds (Supports Multi-Scaffold Schemes)
        scaffold_cards = []
        scaffolds_to_render = ctx.scaffolds if ctx.scaffolds else []
        if not scaffolds_to_render and ctx.scaffold_cxsmiles:
            scaffolds_to_render = [{
                "mol_idx": 0,
                "cxsmiles": ctx.scaffold_cxsmiles,
                "r_symbols": ctx.detected_r_symbols,
            }]

        mol_to_cmpds: Dict[int, List[str]] = {}
        for cmpd in ctx.compounds:
            mid = getattr(cmpd, "scaffold_idx", None)
            if mid is not None and cmpd.cmpd_id:
                mol_to_cmpds.setdefault(mid, []).append(cmpd.cmpd_id)

        for sc in scaffolds_to_render:
            mid = sc.get("mol_idx", 0)
            cxsmi = sc.get("cxsmiles", "")
            sc_img_name = None
            if cxsmi:
                sc_path = vis_dir / f"scaffold_{mid}.png"
                if _render_mol_image(cxsmi, sc_path, size=(380, 260)):
                    sc_img_name = sc_path.name

            scaffold_cards.append({
                "mol_idx": mid,
                "cxsmiles": cxsmi,
                "r_symbols": sc.get("r_symbols", []),
                "image": sc_img_name,
                "assigned_compounds": mol_to_cmpds.get(mid, []),
            })

        # 5. Stage 5: Render Assembled Compounds
        compound_cards = []
        for idx, cmpd in enumerate(ctx.compounds):
            cid = cmpd.cmpd_id or f"cmpd_{idx+1}"
            smi = cmpd.smiles or cmpd.origin_smi or ""
            cmpd_img_name = None
            if smi:
                cmpd_path = vis_dir / f"compound_{idx}_{cid}.png"
                if _render_mol_image(smi, cmpd_path, size=(280, 220)):
                    cmpd_img_name = cmpd_path.name

            r_str = ", ".join(f"{k}={v.abbr if hasattr(v, 'abbr') else v}" for k, v in cmpd.r_groups.items())
            compound_cards.append({
                "id": cid,
                "smiles": smi,
                "scaffold_idx": getattr(cmpd, "scaffold_idx", None),
                "r_groups": r_str or "N/A",
                "image": cmpd_img_name,
                "status": "SUCCESS" if smi and not smi.startswith("ERROR") else "FALLBACK",
            })

        ctx.vis_assets = assets

        # 6. Build Standalone HTML Dashboard
        total_time = sum(ctx.stage_durations.values())
        html_content = build_pipeline_html_report(
            doc_name=doc_stem,
            total_time=total_time,
            ctx=ctx,
            assets=assets,
            scaffold_cards=scaffold_cards,
            compound_cards=compound_cards,
            palette_rgb=PALETTE_RGB,
        )

        html_path = vis_dir / "index.html"
        html_path.write_text(html_content, encoding="utf-8")
        ctx.vis_html_path = str(html_path)

        log.info("Interactive pipeline HTML report generated at %s", html_path)
        return html_path


# Backward compatibility alias
DocumentPipelineVisualizer = DocumentHtmlVisualizer

