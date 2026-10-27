# -*- coding: utf-8 -*-
"""Static CSS styles for MarkushReco Stage Gallery."""

GALLERY_CSS = """
        :root {
            --bg-color: #0b1120;
            --card-bg: #1e293b;
            --card-border: #334155;
            --text-main: #f8fafc;
            --text-muted: #94a3b8;
            --primary: #38bdf8;
            --success: #22c55e;
            --danger: #ef4444;
            --warning: #f59e0b;
            --purple: #c084fc;
        }
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            background-color: var(--bg-color);
            color: var(--text-main);
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
            padding: 24px;
            font-size: 14px;
        }
        header {
            margin-bottom: 24px;
            border-bottom: 1px solid var(--card-border);
            padding-bottom: 18px;
        }
        h1 { font-size: 24px; font-weight: 700; color: #fff; margin-bottom: 8px; }
        .subtitle { color: var(--text-muted); font-size: 14px; }
        
        .controls-panel {
            background: #131d31;
            border: 1px solid var(--card-border);
            border-radius: 12px;
            padding: 18px 22px;
            margin-bottom: 24px;
            display: flex;
            flex-direction: column;
            gap: 14px;
        }
        .control-row {
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            align-items: center;
        }
        .control-label {
            font-weight: 600;
            color: var(--primary);
            font-size: 13px;
            min-width: 105px;
        }
        .chip {
            background: #1e293b;
            border: 1px solid #475569;
            color: #cbd5e1;
            padding: 5px 12px;
            border-radius: 20px;
            cursor: pointer;
            font-size: 13px;
            transition: all 0.2s;
            user-select: none;
        }
        .chip:hover { background: #334155; color: #fff; }
        .chip.active {
            background: #0284c7;
            border-color: #38bdf8;
            color: #fff;
            font-weight: 600;
        }
        .chip.danger.active { background: #dc2626; border-color: #ef4444; }
        .chip.success.active { background: #16a34a; border-color: #22c55e; }
        .chip.warning.active { background: #d97706; border-color: #f59e0b; }
        .chip.purple.active { background: #9333ea; border-color: #c084fc; }

        .col-toggle-chip {
            background: #1e293b;
            border: 1px solid #475569;
            color: #94a3b8;
            padding: 4px 10px;
            border-radius: 6px;
            cursor: pointer;
            font-size: 12px;
            user-select: none;
        }
        .col-toggle-chip.active {
            background: #1e3a8a;
            border-color: #60a5fa;
            color: #bfdbfe;
            font-weight: 600;
        }

        .search-input {
            background: #1e293b;
            border: 1px solid #475569;
            color: #fff;
            padding: 6px 14px;
            border-radius: 6px;
            font-size: 13px;
            width: 320px;
            outline: none;
        }
        .search-input:focus { border-color: var(--primary); }

        .stats-bar {
            display: flex;
            gap: 20px;
            padding-top: 8px;
            border-top: 1px solid #24324d;
            font-size: 13px;
            color: var(--text-muted);
        }
        .stats-item b { color: #fff; }

        /* Card container */
        .sample-card {
            background: var(--card-bg);
            border: 1px solid var(--card-border);
            border-radius: 12px;
            margin-bottom: 28px;
            overflow: hidden;
            box-shadow: 0 4px 16px rgba(0,0,0,0.3);
        }
        .card-header {
            background: #172033;
            padding: 12px 18px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid var(--card-border);
        }
        .sample-title {
            font-size: 15px;
            font-weight: 600;
            color: #fff;
            display: flex;
            align-items: center;
            gap: 10px;
        }
        .badge {
            padding: 3px 8px;
            border-radius: 4px;
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
        }
        .badge-pass { background: rgba(34, 197, 94, 0.2); color: #4ade80; border: 1px solid #22c55e; }
        .badge-fail { background: rgba(239, 68, 68, 0.2); color: #f87171; border: 1px solid #ef4444; }
        .badge-regression { background: rgba(239, 68, 68, 0.3); color: #fca5a5; border: 1px solid #f87171; font-weight: 700; }
        .badge-consistent { background: rgba(56, 189, 248, 0.2); color: #38bdf8; border: 1px solid #0284c7; }
        .badge-univ-fix { background: rgba(34, 197, 94, 0.25); color: #4ade80; border: 1px solid #22c55e; font-weight: 700; }
        .badge-ocr-fix { background: rgba(16, 185, 129, 0.25); color: #34d399; border: 1px solid #10b981; font-weight: 700; }
        .badge-univ-reg { background: rgba(239, 68, 68, 0.3); color: #fca5a5; border: 1px solid #ef4444; font-weight: 700; }
        .badge-ocr-reg { background: rgba(244, 63, 94, 0.3); color: #fda4af; border: 1px solid #f43f5e; font-weight: 700; }
        .badge-variation { background: rgba(192, 132, 252, 0.2); color: #c084fc; border: 1px solid #a855f7; }
        .badge-attach { background: rgba(251, 191, 36, 0.2); color: #fde047; border: 1px solid #f59e0b; }
        .badge-inherent { background: rgba(148, 163, 184, 0.2); color: #cbd5e1; border: 1px solid #64748b; }

        /* Ablation transition badges */
        .ablation-ladder {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: #0f172a;
            padding: 3px 10px;
            border-radius: 16px;
            border: 1px solid #334155;
            margin-left: 10px;
            font-size: 11px;
            font-family: ui-monospace, monospace;
        }
        .ab-stage {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            color: #94a3b8;
        }
        .ab-pill {
            padding: 1px 6px;
            border-radius: 4px;
            font-weight: 700;
            font-size: 10px;
        }
        .ab-pill.pass {
            background: #15803d;
            color: #dcfce7;
        }
        .ab-pill.fail {
            background: #991b1b;
            color: #fee2e2;
        }
        .ab-arrow {
            color: #64748b;
            font-size: 10px;
        }
        .ablation-box {
            background: #0b1120;
            border: 1px solid #334155;
            border-radius: 6px;
            padding: 8px 10px;
            margin-top: 8px;
            display: flex;
            flex-direction: column;
            gap: 4px;
        }
        .ab-row {
            display: flex;
            justify-content: space-between;
            color: #cbd5e1;
            font-family: ui-monospace, monospace;
            font-size: 11px;
        }
        .ab-row b.pass { color: #4ade80; }
        .ab-row b.fail { color: #f87171; }

        /* Adaptive multi-layout engine */
        .grid-stage-container {
            padding: 16px;
            background: #0f172a;
            display: grid;
            gap: 14px;
        }

        /* 模式 1: 3列自适应双行 (默认·推荐) */
        .grid-stage-container.layout-grid3 {
            display: grid !important;
            grid-template-columns: repeat(3, minmax(0, 1fr)) !important;
            gap: 16px !important;
        }

        /* 模式 2: 2+4 分区分组 */
        .grid-stage-container.layout-split {
            display: grid !important;
            grid-template-columns: repeat(4, minmax(0, 1fr)) !important;
            gap: 14px !important;
        }
        .grid-stage-container.layout-split .col-box[data-col="col1_orig"],
        .grid-stage-container.layout-split .col-box[data-col="col2_gt"] {
            grid-column: span 2 !important;
        }

        /* 模式 3: 2列巨幅大图 */
        .grid-stage-container.layout-grid2 {
            display: grid !important;
            grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
            gap: 20px !important;
        }

        /* 模式 4: 紧凑 6 列单行 */
        .grid-stage-container.layout-row6 {
            display: grid !important;
            grid-template-columns: repeat(6, minmax(0, 1fr)) !important;
            gap: 10px !important;
        }

        /* 特殊自适应铺满 */
        .grid-stage-container.cols-only-2 {
            grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
        }
        .grid-stage-container.cols-only-1 {
            grid-template-columns: 1fr !important;
        }

        .col-box {
            background: #1e293b;
            border: 1px solid var(--card-border);
            border-radius: 8px;
            overflow: hidden;
            display: flex;
            flex-direction: column;
            transition: all 0.2s;
        }
        .col-box:hover {
            border-color: #64748b;
            box-shadow: 0 4px 12px rgba(0,0,0,0.4);
        }
        .col-header {
            background: #131d31;
            padding: 8px 12px;
            font-size: 13px;
            font-weight: 600;
            color: #cbd5e1;
            border-bottom: 1px solid var(--card-border);
            text-align: center;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        .col-header span.tag {
            font-size: 11px;
            color: var(--primary);
            font-weight: normal;
        }
        .col-img-wrapper {
            aspect-ratio: 1 / 1;
            display: flex;
            align-items: center;
            justify-content: center;
            background: #ffffff;
            cursor: pointer;
            position: relative;
            overflow: hidden;
        }
        .col-img-wrapper img {
            width: 100%;
            height: 100%;
            object-fit: contain;
            display: block;
            transition: transform 0.2s ease;
        }
        .col-img-wrapper:hover img {
            transform: scale(1.02);
        }

        .card-details {
            padding: 14px 18px;
            background: #131d31;
            border-top: 1px solid var(--card-border);
            font-size: 12px;
            display: grid;
            grid-template-columns: 1.2fr 1fr 1fr;
            gap: 16px;
        }
        .card-details h4 {
            font-size: 12px;
            color: var(--primary);
            margin-bottom: 6px;
            text-transform: uppercase;
            font-weight: 700;
        }
        .audit-list {
            list-style: none;
            display: flex;
            flex-direction: column;
            gap: 4px;
        }
        .audit-item {
            color: #cbd5e1;
            display: flex;
            gap: 6px;
        }
        .audit-step {
            color: #38bdf8;
            font-family: monospace;
            font-weight: bold;
        }
        .triage-desc {
            color: #e2e8f0;
            line-height: 1.5;
        }
        .cx-box {
            word-break: break-all;
            font-family: monospace;
            background: #0b1120;
            padding: 8px 10px;
            border-radius: 6px;
            border: 1px solid #334155;
            color: #94a3b8;
            display: flex;
            flex-direction: column;
            gap: 6px;
        }
        .cx-box b { color: #cbd5e1; }

        /* 模态框 */
        #modal {
            display: none;
            position: fixed;
            z-index: 9999;
            left: 0;
            top: 0;
            width: 100%;
            height: 100%;
            background: rgba(0, 0, 0, 0.88);
            justify-content: center;
            align-items: center;
        }
        #modal.active { display: flex; }
        #modal-img-container {
            max-width: 90vw;
            max-height: 90vh;
            background: #fff;
            padding: 16px;
            border-radius: 10px;
            box-shadow: 0 0 30px rgba(0,0,0,0.8);
            display: flex;
            align-items: center;
            justify-content: center;
        }
        #modal-img {
            max-width: 85vw;
            max-height: 85vh;
            object-fit: contain;
        }
        #modal-close {
            position: absolute;
            top: 20px;
            right: 30px;
            color: #fff;
            font-size: 32px;
            font-weight: bold;
            cursor: pointer;
        }
"""
