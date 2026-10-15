# -*- coding: utf-8 -*-
"""HTML Dashboard Template Generator for Document-to-Markush Pipeline.

Generates responsive, self-contained HTML reports featuring multi-stage visual
diagnostics, Native LaTeX tables, and multi-scaffold chemical dashboards.
"""

from __future__ import annotations

import html
from typing import Any, Dict, List, Optional, Tuple


def build_pipeline_html_report(
    doc_name: str,
    total_time: float,
    ctx: Any,
    assets: Dict[str, str],
    scaffold_cards: List[Dict[str, Any]],
    compound_cards: List[Dict[str, Any]],
    palette_rgb: List[Tuple[int, int, int]],
) -> str:
    """Build a standalone, responsive HTML report for the document pipeline."""

    # 1. Timing telemetry rows
    stage_rows = "".join(
        f"<tr><td><code>{k}</code></td><td>{v:.3f} s</td></tr>"
        for k, v in ctx.stage_durations.items()
    )

    # 2. Rendered tables HTML
    tables_html_parts = []
    for t_idx, tbl in enumerate(ctx.corrected_tables):
        if not tbl.rows:
            continue
        hdr_idx = tbl.header_row_idx or 0
        table_rows_html = []
        for r_i, row in enumerate(tbl.rows):
            is_hdr = (r_i == hdr_idx)
            tag = "th" if is_hdr else "td"
            cls = " class='table-light fw-bold'" if is_hdr else ""
            cells_html = "".join(f"<{tag}{cls}>{html.escape(c)}</{tag}>" for c in row)
            table_rows_html.append(f"<tr>{cells_html}</tr>")
        tables_html_parts.append(f"""
        <div class="card mb-3 shadow-sm border">
            <div class="card-header bg-light d-flex justify-content-between align-items-center py-2">
                <span class="fw-semibold">Table #{t_idx+1} [Rows: {len(tbl.rows)}, Cols: {len(tbl.rows[0]) if tbl.rows else 0}]</span>
                <span class="badge bg-secondary font-monospace">BBox: {tbl.bbox}</span>
            </div>
            <div class="table-responsive p-2">
                <table class="table table-sm table-bordered table-hover mb-0">
                    <tbody>{''.join(table_rows_html)}</tbody>
                </table>
            </div>
        </div>
        """)
    tables_render_html = "\n".join(tables_html_parts) if tables_html_parts else "<p class='text-muted'>No structured tables detected on page.</p>"

    # 3. Classified OCR text rows
    ocr_rows = []
    for idx, tb in enumerate(ctx.text_boxes):
        txt = str(tb.get("text", tb.get("content", ""))).strip()
        cat = "Compound ID" if tb.get("is_identifier") else ("Substituent Def" if "R" in txt and "=" in txt else "Text / Context")
        badge_cls = "bg-warning text-dark" if tb.get("is_identifier") else ("bg-info text-dark" if "R" in txt and "=" in txt else "bg-secondary")
        conf = tb.get("id_confidence", 0.0)
        ocr_rows.append(f"""
        <tr>
            <td><code>#{idx}</code></td>
            <td><code>{tb.get('bbox', [])}</code></td>
            <td class="fw-semibold font-monospace">{html.escape(txt)}</td>
            <td><span class='badge {badge_cls}'>{cat}</span></td>
            <td>{conf:.2f}</td>
        </tr>
        """)
    ocr_table_rows = "".join(ocr_rows)

    # 4. Coreference Binding Matrix rows (with matching color chips per molecule)
    coref_rows = []
    for idx, link in enumerate(ctx.coref_links):
        r, g, b = palette_rgb[link.mol_idx % len(palette_rgb)]
        mol_badge = f"<span class='badge' style='background-color: rgb({r},{g},{b}); font-size: 0.9em;'>Mol #{link.mol_idx}</span>"
        rel_badge = "<span class='badge bg-info text-dark'>SUBST_DEF</span>" if link.relation_type == "substituent_def" else "<span class='badge bg-primary'>IDENTIFIER</span>"
        coref_rows.append(f"""
        <tr>
            <td class="text-center font-monospace">#{idx+1}</td>
            <td class="fw-bold">{mol_badge}</td>
            <td class="font-monospace text-break">{html.escape(link.label_text)}</td>
            <td>{rel_badge}</td>
            <td><span class="badge bg-dark font-monospace">{link.confidence:.2f}</span></td>
            <td><span class="badge bg-success">MATCHED</span></td>
        </tr>
        """)
    coref_table_rows = "".join(coref_rows) if coref_rows else "<tr><td colspan='6' class='text-muted text-center'>No coreference pairs bound.</td></tr>"

    # 5. Scaffold & Substituents Section HTML
    scaffold_section_html = _build_scaffolds_html(scaffold_cards, ctx)

    # 6. Compound Cards HTML
    compounds_html = []
    for card in compound_cards:
        badge_cls = "bg-success" if card["status"] == "SUCCESS" else "bg-warning text-dark"
        img_tag = f"<img src='{card['image']}' class='card-img-top p-2' style='max-height: 180px; object-fit: contain;'>" if card["image"] else "<div class='text-center p-4 text-muted'>No 2D Render</div>"
        scaffold_badge = f"<span class='badge bg-secondary me-1'>Scaffold #{card.get('scaffold_idx', 0)}</span>" if card.get("scaffold_idx") is not None else ""
        compounds_html.append(f"""
        <div class="col-md-3 col-sm-6 mb-4">
            <div class="card h-100 shadow-sm border compound-card">
                <div class="card-header d-flex justify-content-between align-items-center py-2 bg-light">
                    <span class="fw-bold font-monospace">{html.escape(card['id'])}</span>
                    <span class="badge {badge_cls}">{card['status']}</span>
                </div>
                {img_tag}
                <div class="card-body p-2 border-top">
                    <div class="small mb-1">{scaffold_badge}<b>R:</b> <span class="font-monospace text-primary">{html.escape(card['r_groups'])}</span></div>
                    <div class="font-monospace small text-muted text-break" style="font-size: 0.75rem;" title="{html.escape(card['smiles'])}">{html.escape(card['smiles'][:60])}...</div>
                </div>
            </div>
        </div>
        """)
    cards_html = "".join(compounds_html) if compounds_html else "<p class='text-muted'>No compounds assembled.</p>"

    # 7. Final Assembled Page
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Pipeline Diagnostics - {html.escape(doc_name)}</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    <script src="https://polyfill.io/v3/polyfill.min.js?features=es6"></script>
    <script id="MathJax-script" async src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js"></script>
    <style>
        body {{ background-color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; }}
        .header-box {{ background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%); color: #fff; padding: 24px 32px; margin-bottom: 24px; border-radius: 0 0 12px 12px; }}
        .stage-image {{ max-width: 100%; height: auto; border-radius: 8px; border: 1px solid #e2e8f0; }}
        .panel-container {{ background: #fff; border-radius: 10px; border: 1px solid #e2e8f0; padding: 24px; margin-bottom: 24px; }}
        .nav-tabs .nav-link {{ font-weight: 500; color: #475569; }}
        .nav-tabs .nav-link.active {{ font-weight: 600; color: #0284c7; border-bottom: 2px solid #0284c7; }}
        .compound-card {{ transition: transform 0.15s ease-in-out; }}
        .compound-card:hover {{ transform: translateY(-3px); box-shadow: 0 6px 16px rgba(0,0,0,0.08)!important; }}
    </style>
</head>
<body>
<div class="container-fluid px-4 py-2">
    <div class="header-box shadow-sm">
        <div class="d-flex justify-content-between align-items-center">
            <div>
                <h2 class="h3 mb-1">Document-to-Markush End-to-End Diagnostics</h2>
                <div class="text-light opacity-75 small">Document ID: <span class="font-monospace text-warning">{html.escape(doc_name)}</span> | Pipeline Status: <span class="badge bg-success">COMPLETE</span></div>
            </div>
            <div class="text-end">
                <span class="badge bg-primary fs-6 px-3 py-2">Total Time: {total_time:.2f}s</span>
            </div>
        </div>
    </div>

    <ul class="nav nav-tabs mb-3" id="pipelineTabs" role="tablist">
        <li class="nav-item"><button class="nav-link active" data-bs-toggle="tab" data-bs-target="#tab-layout">1. Layout & Molecules</button></li>
        <li class="nav-item"><button class="nav-link" data-bs-toggle="tab" data-bs-target="#tab-ocr">2. OCR & Tables</button></li>
        <li class="nav-item"><button class="nav-link" data-bs-toggle="tab" data-bs-target="#tab-coreference">3. Coreference Matching ({len(ctx.coref_links)})</button></li>
        <li class="nav-item"><button class="nav-link" data-bs-toggle="tab" data-bs-target="#tab-scaffold">4. Scaffolds & Substituents ({len(scaffold_cards)})</button></li>
        <li class="nav-item"><button class="nav-link" data-bs-toggle="tab" data-bs-target="#tab-compounds">5. Compounds Gallery ({len(compound_cards)})</button></li>
    </ul>

    <div class="tab-content" id="pipelineTabsContent">
        <!-- Tab 1: Layout -->
        <div class="tab-pane fade show active" id="tab-layout">
            <div class="panel-container">
                <h4 class="mb-3">Stage 1: Document Layout & Molecular Slices</h4>
                <p class="text-muted small">Blue boxes denote segmented molecular structures (DocParsing & MolDetV2), purple denotes tables, and green represents text regions.</p>
                <div class="text-center">
                    <img src="{assets.get('layout_img', '')}" class="stage-image shadow-sm" alt="Stage 1 Layout">
                </div>
            </div>
        </div>

        <!-- Tab 2: OCR & Tables -->
        <div class="tab-pane fade" id="tab-ocr">
            <div class="panel-container">
                <h4 class="mb-3">Stage 2: Document Tables & Structured Text Recognition</h4>
                <div class="mb-4">
                    <h5 class="border-bottom pb-2 mb-3">1. Rendered Document Tables ({len(ctx.corrected_tables)})</h5>
                    {tables_render_html}
                </div>
                <div class="mb-4">
                    <h5 class="border-bottom pb-2 mb-3">2. Classified OCR Text Regions ({len(ctx.text_boxes)})</h5>
                    <div class="table-responsive">
                        <table class="table table-sm table-striped table-hover border">
                            <thead class="table-light"><tr><th>#</th><th>BBox</th><th>Recognized Text</th><th>Category</th><th>Confidence</th></tr></thead>
                            <tbody>{ocr_table_rows}</tbody>
                        </table>
                    </div>
                </div>
                <div class="mt-4">
                    <h5 class="border-bottom pb-2 mb-3">3. Spatial Classification Overlay</h5>
                    <div class="text-center">
                        <img src="{assets.get('classification_img', '')}" class="stage-image shadow-sm" alt="Stage 2 Text Classification">
                    </div>
                </div>
            </div>
        </div>

        <!-- Tab 3: Coreference (Clean matching colors, no arrows, no gallery) -->
        <div class="tab-pane fade" id="tab-coreference">
            <div class="panel-container">
                <div class="d-flex justify-content-between align-items-center mb-3">
                    <div>
                        <h4 class="mb-1">Stage 3: Entity Coreference Matching</h4>
                        <p class="text-muted small mb-0">Molecules and their associated compound identifier / substituent definitions share the exact same border and badge colors.</p>
                    </div>
                    <span class="badge bg-primary fs-6">{len(ctx.coref_links)} Coreference Link(s)</span>
                </div>
                <div class="mb-4 text-center">
                    <img src="{assets.get('coreference_img', '')}" class="stage-image shadow-sm" alt="Stage 3 Coreference Matching">
                </div>
                <div>
                    <h5 class="border-bottom pb-2 mb-3">Coreference Binding Matrix</h5>
                    <div class="table-responsive">
                        <table class="table table-sm table-bordered table-hover align-middle">
                            <thead class="table-light"><tr><th style="width: 70px;">#</th><th>Target Molecule</th><th>Label / Definition Text</th><th>Type</th><th>Confidence</th><th>Status</th></tr></thead>
                            <tbody>{coref_table_rows}</tbody>
                        </table>
                    </div>
                </div>
            </div>
        </div>

        <!-- Tab 4: Scaffolds & Substituents -->
        <div class="tab-pane fade" id="tab-scaffold">
            <div class="panel-container">
                <h4 class="mb-3">Stage 4: Markush Scaffolds & Substituent Definitions</h4>
                {scaffold_section_html}
            </div>
        </div>

        <!-- Tab 5: Compounds Gallery -->
        <div class="tab-pane fade" id="tab-compounds">
            <div class="panel-container">
                <div class="d-flex justify-content-between align-items-center mb-3">
                    <h4 class="mb-0">Stage 5: Final Assembled Compounds</h4>
                    <span class="badge bg-primary fs-6">{len(compound_cards)} Enumerated</span>
                </div>
                <div class="row">{cards_html}</div>
            </div>
        </div>
    </div>

    <!-- Execution Telemetry -->
    <div class="panel-container">
        <h5 class="mb-3">Execution Telemetry & Benchmark Timing Breakdown</h5>
        <div class="row">
            <div class="col-md-6">
                <table class="table table-sm table-hover border">
                    <thead class="table-light"><tr><th>Stage</th><th>Duration</th></tr></thead>
                    <tbody>{stage_rows}</tbody>
                    <tfoot class="table-light"><tr><th>Total Pipeline Time</th><th>{total_time:.3f} s</th></tr></tfoot>
                </table>
            </div>
            <div class="col-md-6">
                <div class="p-3 bg-light rounded small border">
                    <h6>Pipeline Health & Performance Profile</h6>
                    <ul class="mb-0">
                        <li><b>Slices:</b> {len(ctx.placeholders)} placeholders detected</li>
                        <li><b>Scaffolds:</b> {len(scaffold_cards)} Markush structure(s) recognized</li>
                        <li><b>Coreference:</b> {len(ctx.coref_links)} entity link(s) bound</li>
                        <li><b>Compounds:</b> {len(compound_cards)} compound(s) successfully expanded</li>
                    </ul>
                </div>
            </div>
        </div>
    </div>
</div>
<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/js/bootstrap.bundle.min.js"></script>
</body>
</html>"""


def _build_scaffolds_html(scaffold_cards: List[Dict[str, Any]], ctx: Any) -> str:
    """Build the HTML view for single or multiple Markush scaffolds."""
    subst_rows = []
    for cmpd in ctx.compounds:
        cid = cmpd.cmpd_id or "N/A"
        r_str = ", ".join(f"<b>{k}</b>: {v.abbr if hasattr(v, 'abbr') else v}" for k, v in cmpd.r_groups.items()) or "None"
        scaffold_tag = f"<span class='badge bg-secondary font-monospace'>Mol #{getattr(cmpd, 'scaffold_idx', 'primary')}</span>"
        subst_rows.append(f"<tr><td class='fw-bold font-monospace'>{html.escape(cid)}</td><td>{scaffold_tag}</td><td>{r_str}</td></tr>")
    subst_table_body = "".join(subst_rows) if subst_rows else "<tr><td colspan='3' class='text-muted'>No substituents extracted.</td></tr>"

    subst_table_html = f"""
    <div class="table-responsive">
        <table class="table table-striped table-bordered table-hover">
            <thead class="table-light"><tr><th>Compound ID</th><th>Target Scaffold</th><th>R-Group Substituents</th></tr></thead>
            <tbody>{subst_table_body}</tbody>
        </table>
    </div>
    """

    # If only 1 scaffold exists, render side-by-side
    if len(scaffold_cards) <= 1:
        card = scaffold_cards[0] if scaffold_cards else {}
        img_tag = f"<img src='{card.get('image', '')}' class='img-fluid my-2' style='max-height: 220px;'>" if card.get('image') else "<p class='text-muted my-4'>No 2D render</p>"
        cxsmi = card.get('cxsmiles', ctx.scaffold_cxsmiles or 'N/A')
        return f"""
        <div class="row">
            <div class="col-md-5 text-center mb-3">
                <div class="p-3 border rounded bg-light">
                    <h5>Recognized Primary Scaffold</h5>
                    {img_tag}
                    <div class="text-start mt-2">
                        <span class="badge bg-primary">CXSMILES</span>
                        <div class="bg-white p-2 rounded mt-1 font-monospace small text-break border">{html.escape(cxsmi)}</div>
                    </div>
                </div>
            </div>
            <div class="col-md-7">
                <h5>Extracted Substituents</h5>
                {subst_table_html}
            </div>
        </div>
        """

    # Multiple scaffolds: Render responsive cards grid + substituent mapping table
    cards_html = []
    for sc in scaffold_cards:
        img_tag = f"<img src='{sc.get('image', '')}' class='img-fluid my-2' style='max-height: 180px; object-fit: contain;'>" if sc.get('image') else "<p class='text-muted my-3'>No 2D render</p>"
        cmpds = ", ".join(sc.get("assigned_compounds", [])) or "None"
        cards_html.append(f"""
        <div class="col-md-4 col-sm-6 mb-3">
            <div class="card h-100 shadow-sm border text-center p-3 bg-light">
                <div class="d-flex justify-content-between align-items-center mb-1">
                    <span class="badge bg-primary font-monospace fs-6">Mol #{sc['mol_idx']}</span>
                    <span class="badge bg-info text-dark">R: {', '.join(sc.get('r_symbols', []))}</span>
                </div>
                {img_tag}
                <div class="text-start mt-2">
                    <div class="small fw-bold text-muted mb-1">Assigned Compounds: <span class="text-primary font-monospace">{html.escape(cmpds)}</span></div>
                    <div class="bg-white p-2 rounded font-monospace small text-break border" style="font-size: 0.75rem;">{html.escape(sc.get('cxsmiles', ''))}</div>
                </div>
            </div>
        </div>
        """)

    return f"""
    <div class="mb-4">
        <h5 class="border-bottom pb-2 mb-3">Recognized Markush Scaffolds ({len(scaffold_cards)} Structures)</h5>
        <div class="row">{''.join(cards_html)}</div>
    </div>
    <div class="mt-4">
        <h5 class="border-bottom pb-2 mb-3">Extracted Substituent Definitions</h5>
        {subst_table_html}
    </div>
    """
