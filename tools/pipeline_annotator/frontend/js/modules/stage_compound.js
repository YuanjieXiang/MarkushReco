/**
 * MarkushReco Pipeline Annotator - Stage 4: Compound Presentation & Assembly Module
 * Modern Card-Grid Stream architecture distinguishing Discrete Compounds from Markush Scaffolds.
 * Includes Stage 2 PIP Minimap reuse with mouse wheel zoom, RDKit clean substituent highlighting,
 * TSV export, light/dark theme adaptation, and full bilingual internationalization (i18n).
 * Strictly <= 500 lines rule compliant.
 */
(function (window) {
  'use strict';

  const PipelineStageCompoundModule = {
    renderCompoundStage(data) {
      if (!data) data = {};
      this.currentStageData = data;
      this.compoundViewMode = this.compoundViewMode || 'grid';
      const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
      const t = (k, zhFb, enFb) => {
        const fb = isEn ? (enFb || zhFb) : zhFb;
        return window.MRI18n ? window.MRI18n.t(k, fb) : (fb || k);
      };

      // 1. Separate Discrete Compounds and Markush Systems (preserve discrete compounds even when Markush systems exist)
      let discreteList = Array.isArray(data.discrete_compounds) ? [...data.discrete_compounds] : [];
      let markushList = Array.isArray(data.markush_systems) ? [...data.markush_systems] : [];

      const knownIds = new Set([...discreteList.map(c => c.mol_id || c.id), ...markushList.map(m => m.scaffold_id || m.id), ...markushList.flatMap(m => (m.derivatives || []).map(d => d.id || d.name))].filter(Boolean));

      if (Array.isArray(data.compounds)) {
        data.compounds.forEach(c => {
          const cid = c.mol_id || c.id || c.name;
          if (cid && knownIds.has(cid)) return;
          if (c.r_groups && Object.keys(c.r_groups).length > 0) {
            const scafId = c.scaffold_id || c.core_id || 'CORE_01';
            let ms = markushList.find(m => m.scaffold_id === scafId || m.id === scafId);
            if (!ms) {
              ms = { scaffold_id: scafId, name: `${t('stage.compound.scaffoldCore', '骨架母核', 'Scaffold Core')} (${scafId})`, smiles: c.core_smiles || '', svg_2d: '', bbox: c.bbox || [0, 0, 0, 0], variations: ['R'], derivatives: [] };
              markushList.push(ms);
            }
            ms.derivatives.push(c);
            if (cid) knownIds.add(cid);
          } else if (c.role !== 'scaffold') {
            discreteList.push(c);
            if (cid) knownIds.add(cid);
          }
        });
      }

      const totalDerivs = markushList.reduce((acc, ms) => acc + (ms.derivatives ? ms.derivatives.length : 0), 0);

      const isMolExtract = this.pipelineMode === 'mol_extract' || this.currentSession?.mode === 'mol_extract';

      // 2. Render Tiled Grid or Details Table
      const renderDiscreteGrid = (list) => {
        if (!list || list.length === 0) return '';
        const cardsHtml = list.map((c, idx) => window.StageCompoundCard ? window.StageCompoundCard.renderDiscreteCard(c, idx, { isMolExtract }) : `<div class="card">${c.name || c.id}</div>`).join('');
        const sectionTitle = isMolExtract
          ? t('stage.compound.molExtractTitle', '分子识别结果 (Recognized Molecules)', 'Recognized Molecules')
          : t('stage.compound.discreteTitle', '普通独立化合物 (Discrete Compounds)', 'Discrete Compounds');
        return `
          <div class="compound-section discrete-section">
            <div class="compound-section-header">
              <span style="font-size:16px; font-weight:700; color:var(--accent-blue);">${sectionTitle}</span>
              <span class="badge" style="background:rgba(59,130,246,0.15); color:var(--accent-blue); border:1px solid rgba(59,130,246,0.35); border-radius:12px; padding:2px 8px; font-size:11.5px; font-weight:600;">
                ${list.length} ${t('stage.compound.items', '个', 'items')}
              </span>
            </div>
            <div class="discrete-cards-grid" id="discrete-cards-grid">${cardsHtml}</div>
          </div>
        `;
      };

      const renderMarkushStream = (list) => {
        if (isMolExtract || !list || list.length === 0) return '';
        const cardsHtml = list.map((ms, idx) => window.StageCompoundCard ? window.StageCompoundCard.renderMarkushCard(ms, idx) : `<div class="card">${ms.name || ms.scaffold_id}</div>`).join('');
        return `
          <div class="compound-section markush-section">
            <div class="compound-section-header" style="border-bottom-color:rgba(168,85,247,0.3);">
              <span style="font-size:16px; font-weight:700; color:var(--accent-purple, #a855f7);">🏛️ ${t('stage.compound.markushTitle', '马库什母核与实测衍生物 (Markush Scaffolds & Derivatives)', 'Markush Scaffolds & Derivatives')}</span>
              <span class="badge" style="background:rgba(168,85,247,0.15); color:var(--accent-purple, #a855f7); border:1px solid rgba(168,85,247,0.35); border-radius:12px; padding:2px 8px; font-size:11.5px; font-weight:600;">
                ${list.length} ${t('stage.compound.systems', '个体系', 'systems')} / ${totalDerivs} ${t('stage.compound.derivatives', '个实测衍生物', 'derivatives')}
              </span>
            </div>
            <div class="markush-cards-stream" id="markush-cards-stream">${cardsHtml}</div>
          </div>
        `;
      };

      const emptyHintHtml = (discreteList.length === 0 && markushList.length === 0) ? `
        <div style="text-align:center; padding:60px 16px; color:var(--text-dim);">
          <div style="font-size:40px; margin-bottom:12px;">🧪</div>
          <div style="font-size:15px; font-weight:600; margin-bottom:6px;">${t('stage.compound.emptyTitle', '当前页面暂无提取到的化合物', 'No compounds extracted on this page')}</div>
          <div style="font-size:12px;">${t('stage.compound.emptyDesc', '请检查前序阶段分子识别与版面关系连接状态', 'Please check molecule recognition and layout linking in the workbench')}</div>
        </div>
      ` : '';

      const isDetailsMode = this.compoundViewMode === 'details';
      const bodyContentHtml = isDetailsMode && window.StageCompoundMagnifier
        ? window.StageCompoundMagnifier.renderDetailsTableView(markushList, discreteList)
        : `${renderMarkushStream(markushList)}${renderDiscreteGrid(discreteList)}`;

      // 3. Assemble Toolbar and Layout
      this.el.stageCompound.innerHTML = `
        <div class="stage-toolbar" style="padding:10px 16px; justify-content:space-between; flex-wrap:wrap; gap:12px; flex-shrink:0;">
          <div style="display:flex; gap:12px; align-items:center; flex-wrap:wrap;">
            <span style="font-weight:700; font-size:15px; color:var(--text-main); display:flex; align-items:center; gap:6px;">
              <span>🧪</span> <span>${t('stage.compound.title', '化合物提取与装配', 'Compound Extraction & Assembly')}</span>
            </span>
            <div style="display:flex; gap:6px; font-size:11.5px;">
              <span class="badge" style="background:rgba(59,130,246,0.15); color:var(--accent-blue); border:1px solid rgba(59,130,246,0.35); border-radius:4px; padding:2px 8px;">${t('stage.compound.discreteComp', '独立化合物', 'Discrete')}: <b>${discreteList.length}</b></span>
              <span class="badge" style="background:rgba(168,85,247,0.15); color:var(--accent-purple, #a855f7); border:1px solid rgba(168,85,247,0.35); border-radius:4px; padding:2px 8px;">${t('stage.compound.markushScaffolds', '马库什骨架', 'Scaffolds')}: <b>${markushList.length}</b></span>
              <span class="badge" style="background:rgba(245,158,11,0.15); color:var(--accent-amber); border:1px solid rgba(245,158,11,0.35); border-radius:4px; padding:2px 8px;">${t('stage.compound.derivatives', '实测衍生物', 'Derivatives')}: <b>${totalDerivs}</b></span>
            </div>
          </div>

          <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
            <div class="compound-view-switcher" role="group">
              <button type="button" class="compound-view-btn ${!isDetailsMode ? 'active' : ''}" id="btn-compound-view-grid">🔲 ${t('stage.compound.viewGrid', '平铺视图', 'Tiled Grid')}</button>
              <button type="button" class="compound-view-btn ${isDetailsMode ? 'active' : ''}" id="btn-compound-view-details">📋 ${t('stage.compound.viewDetails', '详细信息', 'Details List')}</button>
            </div>
            <input type="text" id="compound-search-input" class="form-input" style="width:220px; padding:4px 10px; font-size:12px;" placeholder="${t('stage.compound.searchPlaceholder', '搜索代号 / SMILES / 取代基...', 'Search ID / SMILES / R-Group...')}" />
            <button class="btn btn-secondary btn-sm" id="btn-copy-all-tsv" title="${t('stage.compound.copyAllTsvTip', '一键复制全表数据 (TSV)', 'Copy all table data (TSV)')}" style="display:flex; align-items:center; gap:4px;">
              <span>📋</span> <span>${t('stage.compound.copyAllTsv', '复制全表 (TSV)', 'Copy All (TSV)')}</span>
            </button>
          </div>
        </div>

        <div class="stage-compound-workspace" id="stage-compound-workspace">
          <div class="stage-compound-scroll-container" id="compound-cards-grid">
            ${emptyHintHtml}
            ${bodyContentHtml}
          </div>
        </div>
      `;

      const cardsContainer = document.getElementById('sidebar-inspector-cards');
      if (cardsContainer) {
        cardsContainer.innerHTML = `
          <div class="pip-minimap-container inspector-card" id="compound-pip-container">
            <div class="card-header pip-minimap-header" id="compound-pip-header">
              <span class="pip-title dock-header-title">
                <span>${t('stage.compound.pipTitle', '全图分子定位', 'Page Locator')}</span>
                <span id="compound-pip-zoom-badge" class="pip-zoom-badge" style="display:none;">100%</span>
              </span>
            </div>
            <div class="pip-minimap-body card-body" id="compound-pip-body" style="padding:0;">
              <canvas id="compound-pip-canvas" class="pip-minimap-canvas" width="280" height="150"></canvas>
              <div class="pip-resize-handle" id="compound-pip-resize-handle">⤢</div>
            </div>
          </div>
          <div class="inspector-card" id="compound-overview-card">
            <div class="card-header">
              <span class="dock-header-title" data-i18n="stage.compound.overviewTitle">${t('stage.compound.overviewTitle', '提取结果统计', 'Extraction Overview')}</span>
            </div>
            <div class="card-body" id="compound-overview-body">
              <div class="info-row"><span class="info-label">${t('stage.compound.discreteComp', '独立化合物', 'Discrete')}:</span><span class="info-val font-mono" style="font-weight:700; color:var(--accent-blue);">${discreteList.length}</span></div>
              <div class="info-row"><span class="info-label">${t('stage.compound.markushScaffolds', '马库什骨架', 'Scaffolds')}:</span><span class="info-val font-mono" style="font-weight:700; color:var(--accent-purple, #a855f7);">${markushList.length}</span></div>
              <div class="info-row"><span class="info-label">${t('stage.compound.derivatives', '实测衍生物', 'Derivatives')}:</span><span class="info-val font-mono" style="font-weight:700; color:var(--accent-amber);">${totalDerivs}</span></div>
              <div style="margin-top:12px; display:flex; flex-direction:column; gap:6px;">
                <button type="button" class="btn btn-secondary btn-sm" id="btn-copy-tsv-sidebar" style="width:100%; display:flex; align-items:center; justify-content:center; gap:6px;">
                  <span>📋</span> <span>${t('stage.compound.copyAllTsv', '复制全表 (TSV)', 'Copy All (TSV)')}</span>
                </button>
              </div>
            </div>
          </div>
        `;
      }

      if (this.el?.sidebarRight) {
        this.el.sidebarRight.style.display = 'flex';
        this.el.sidebarRight.classList.toggle('collapsed', this.isRightSidebarCollapsed);
        const sashMain = document.getElementById('ide-split-sash-main');
        if (sashMain) sashMain.style.display = this.isRightSidebarCollapsed ? 'none' : 'block';
        window.UnifiedWorkbench?.initSplitResizer(sashMain, this.el.sidebarRight);
      }

      if (window.StageCompoundMap) {
        const curTask = this.getCurrentTask ? this.getCurrentTask() : (data.task || {});
        window.StageCompoundMap.init(data, curTask);
      }
      if (window.StageCompoundMagnifier) {
        window.StageCompoundMagnifier.bindMagnifiers(this.el.stageCompound);
      }

      this.bindCompoundEvents(discreteList, markushList);
    },

    _resolveCompoundDetailKey(k, discreteList, markushList) {
      if (!k) return null;
      if (k.startsWith('disc-')) return { item: discreteList[parseInt(k.slice(5), 10)], parentScaffold: null };
      if (k.startsWith('scaf-')) return { item: markushList[parseInt(k.slice(5), 10)], parentScaffold: null };
      if (k.startsWith('deriv-')) {
        const parts = k.split('-');
        const ms = markushList[parseInt(parts[1], 10)];
        return { item: ms?.derivatives?.[parseInt(parts[2], 10)], parentScaffold: ms || null };
      }
      return null;
    },

    bindCompoundEvents(discreteList, markushList) {
      const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
      const t = (k, zhFb, enFb) => window.MRI18n ? window.MRI18n.t(k, isEn ? (enFb || zhFb) : zhFb) : (isEn ? (enFb || zhFb) : zhFb);
      const isMolExtract = this.pipelineMode === 'mol_extract' || this.currentSession?.mode === 'mol_extract';

      // 0. View Mode Switcher
      const switchMode = (m) => { if (this.compoundViewMode !== m) { this.compoundViewMode = m; this.renderCompoundStage(this.currentStageData); } };
      document.getElementById('btn-compound-view-grid')?.addEventListener('click', () => switchMode('grid'));
      document.getElementById('btn-compound-view-details')?.addEventListener('click', () => switchMode('details'));

      // 1. Markush Drawer Toggle
      document.querySelectorAll('.btn-toggle-markush-drawer').forEach(btn => {
        btn.addEventListener('click', () => {
          const panel = document.getElementById(btn.getAttribute('data-target'));
          if (!panel) return;
          const isHidden = (panel.style.display === 'none');
          panel.style.display = isHidden ? 'block' : 'none';
          const arrow = btn.querySelector('.drawer-arrow');
          if (arrow) arrow.textContent = isHidden ? '▼' : '▶';
        });
      });

      // 2. Real-time Search Filter
      document.getElementById('compound-search-input')?.addEventListener('input', (e) => {
        const q = e.target.value.trim().toLowerCase();
        document.querySelectorAll('.discrete-card, .derivative-sub-card, .markush-card, .compound-details-row').forEach(el => {
          el.style.display = (!q || el.textContent.toLowerCase().includes(q)) ? '' : 'none';
        });
      });

      // 3. One-Click TSV Export
      const handleCopyTsv = () => {
        const headers = isMolExtract ? ['Molecule_ID', 'SMILES', 'Formula', 'MW'] : ['Type', 'Compound_ID/Name', 'SMILES', 'Formula', 'MW', 'R_Groups', 'Assays'];
        const rows = [];
        discreteList.forEach(c => {
          const mw = c.mw ? (typeof c.mw === 'number' ? c.mw.toFixed(2) : c.mw) : '';
          rows.push(isMolExtract
            ? [c.label || c.name || c.id, c.smiles || '', c.formula || '', mw].join('\t')
            : ['Discrete', c.label || c.id, c.smiles || '', c.formula || '', mw, '-', Array.isArray(c.assays) ? c.assays.join('; ') : ''].join('\t'));
        });
        if (!isMolExtract) {
          markushList.forEach(ms => {
            (ms.derivatives || []).forEach(d => {
              const mw = d.mw ? (typeof d.mw === 'number' ? d.mw.toFixed(2) : d.mw) : '';
              const rStr = d.r_groups ? Object.entries(d.r_groups).map(([k, v]) => `${k}=${v}`).join('; ') : '';
              rows.push([`Derivative (${ms.name || ms.scaffold_id})`, d.name || d.id, d.expanded_smiles || d.smiles || '', d.formula || '', mw, rStr, Array.isArray(d.assays) ? d.assays.join('; ') : ''].join('\t'));
            });
          });
        }
        navigator.clipboard.writeText([headers.join('\t'), ...rows].join('\n')).then(() => {
          this.showToast(t('stage.compound.copyAllSuccess', '已成功复制全量 {count} 项化合物数据至剪贴板', 'Copied {count} compounds (TSV)').replace('{count}', rows.length), 'success', 2500);
        });
      };
      document.getElementById('btn-copy-all-tsv')?.addEventListener('click', handleCopyTsv);
      document.getElementById('btn-copy-tsv-sidebar')?.addEventListener('click', handleCopyTsv);

      // 4. Open Detailed Comparison Modal
      const openByKey = (key) => {
        const res = this._resolveCompoundDetailKey(key, discreteList, markushList);
        if (res?.item && window.StageCompoundMagnifier) {
          window.StageCompoundMagnifier.openCompoundCompareModal(res.item, res.parentScaffold, this);
        }
      };
      document.querySelectorAll('.btn-open-compare, .derivative-sub-card, .compound-details-row').forEach(el => {
        el.addEventListener('click', (e) => {
          if (window.getSelection && window.getSelection().toString().trim().length > 0) return;
          if (el.classList.contains('btn-open-compare')) e.stopPropagation();
          else if (e.target.closest('button, input, a')) return;
          openByKey(el.getAttribute('data-detail-key'));
        });
      });

      // 5. Card Click -> Highlight ROI in PIP Minimap
      document.querySelectorAll('.compound-card').forEach(card => {
        card.addEventListener('click', (e) => {
          if (window.getSelection && window.getSelection().toString().trim().length > 0) return;
          if (e.target.closest('button, input, a, select, textarea, .compound-svg-container, .btn-icon-copy, .derivative-sub-card')) return;
          const molId = card.getAttribute('data-mol-id');
          if (molId && window.StageCompoundMap) window.StageCompoundMap.focusMol(molId, false);
        });
      });
    },

    showCompoundLightbox(index) {
      const discreteList = this.currentStageData?.discrete_compounds || [];
      const cmpd = discreteList[index] || this.currentStageData?.compounds?.[index];
      if (!cmpd) return;
      if (window.StageCompoundMagnifier && typeof window.StageCompoundMagnifier.openCompoundCompareModal === 'function') {
        window.StageCompoundMagnifier.openCompoundCompareModal(cmpd, null, this);
      }
    },
  };

  window.PipelineStageCompoundModule = PipelineStageCompoundModule;
})(window);
