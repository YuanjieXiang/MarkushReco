/**
 * MarkushReco Pipeline Annotator - Stage 3: Document & Table Unified Workbench Module
 * Handles layout analysis, table grid editing, markdown export, text region OCR,
 * marquee multi-selection, split sash resizing, and unified molecule quick inspection.
 */
(function (window) {
  'use strict';

  function t(key, zhFb, enFb) {
    const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
    const fb = isEn ? (enFb || zhFb) : zhFb;
    return window.MRI18n ? window.MRI18n.t(key, fb) : fb;
  }

  const PipelineStageDocModule = {
    renderDocStage(data) {
      this.destroyDocBoxEditor();
      const regions = data.regions || [];
      if (window.UnifiedWorkbench) window.UnifiedWorkbench.syncMoleculesToBoxes(this, regions);

      const container = this._getDocContainer();
      if (!container) return;

      const isLayoutOnly = this.currentStage === 'doc_layout';
      const isMolExtract = this.pipelineMode === 'mol_extract' || this.currentSession?.mode === 'mol_extract';
      const stageTitle = isMolExtract
        ? t('stage.separator.title', '分子结构选区提取 (MolDet)', 'Molecule ROI Separation')
        : (isLayoutOnly
          ? t('stage.docLayout', '文档版面分析与分块', '3a. Layout Analysis')
          : t('stage.docOcr', '检测与识别标注工作台', 'Detection & Recognition Workbench'));
      const cursorSvg = window.MRIcons ? window.MRIcons.get('cursor', { className: 'mr-icon mr-icon-sm', size: 14 }) : '↖';
      const handSvg = window.MRIcons ? window.MRIcons.get('hand', { className: 'mr-icon mr-icon-sm', size: 14 }) : '✋';

      container.innerHTML = `
        <div class="stage-toolbar">
          <div style="display:flex; gap:6px; align-items:center; flex-wrap:wrap;">
            <span style="font-weight:700; font-size:13px; color:var(--text-main);">
              <span>${stageTitle}</span>
            </span>
            <div class="tool-btn-group" style="display:inline-flex; gap:2px; background:var(--bg-input); padding:2px; border-radius:5px; border:1px solid var(--border-color);">
              <button type="button" class="btn btn-secondary btn-xs active" id="btn-doc-select" title="${t('workbench.toolSelectTip', '选择与框选工具 (默认鼠标光标)', 'Select & Marquee Tool (Pointer)')}">${cursorSvg}</button>
              <button type="button" class="btn btn-secondary btn-xs" id="btn-doc-pan" title="${t('workbench.toolPanTip', '抓手平移画布 (长按空格 Space)', 'Pan Canvas (Hold Space)')}">${handSvg}</button>
            </div>
            <button class="btn btn-secondary btn-sm" id="btn-doc-draw" title="${t('shortcuts.quick.selection', '拉框添加选区 (R)', 'Draw Box (R)')}">
              <span data-i18n="stage.doc.drawBtn">${t('stage.doc.drawBtn', '拉框选区 (R)', 'Draw Box (R)')}</span>
            </button>
            <button class="btn btn-secondary btn-sm btn-lock-toggle" id="btn-doc-lock-all" title="${t('workbench.lockAllTip', '一键锁定/解锁所有检测框防止误触', 'Lock/Unlock all boxes')}">
              <span data-lock-label data-i18n="workbench.lockAll">${t('workbench.lockAll', '锁定所有框', 'Lock All')}</span>
            </button>
            <button class="btn btn-secondary btn-sm" id="btn-doc-del" title="${t('stage.separator.delBtnTip', '删除当前选区 (Del)', 'Delete Selected (Del)')}">
              <span data-i18n="stage.doc.delBtn">${t('stage.doc.delBtn', '删除选区 (Del)', 'Delete (Del)')}</span>
            </button>
            <button class="btn btn-primary btn-sm" id="btn-doc-rerun" style="font-weight:600;" title="${t('workbench.rerunDocTip', '增量重识别已修改或选中的检测框', 'Re-recognize dirty or selected boxes')}">
              <span data-i18n="workbench.rerunBtn">${t('workbench.rerunBtn', '增量重识', 'Re-recognize')}</span>
            </button>
            <span class="dirty-warning-badge" id="doc-dirty-badge" style="display:none;" title="${t('workbench.dirtyBadgeTip', '点击立即增量重新识别已修改的检测框', 'Click to re-recognize modified boxes')}"></span>
          </div>
          <div style="display:flex; gap:8px; align-items:center;">
            <div class="zoom-controls">
              <button class="btn btn-xs btn-secondary" id="btn-doc-fit" title="${t('footer.fitTip', '适应窗口', 'Fit to Screen')}">
                <span data-i18n="action.fit">${t('action.fit', '适应', 'Fit')}</span>
              </button>
              <button class="btn btn-xs btn-secondary" id="btn-doc-100" title="${t('footer.actualSizeTip', '1:1 像素', '1:1 Actual Size')}">1:1</button>
              <span class="zoom-badge" id="doc-zoom-badge">100%</span>
            </div>
          </div>
        </div>
        <div class="canvas-container stage-body" id="canvas-doc-container">
          <canvas id="canvas-doc" class="canvas-viewport"></canvas>
          <div class="shortcuts-banner shortcuts-banner-minimal">
            <span><kbd>R</kbd> ${t('shortcuts.sep.draw', '拉框', 'Draw')}</span>
            ${isMolExtract ? '' : `<span><kbd>1</kbd> ${t('inspector.catMol', '分子', 'Molecule')}</span><span><kbd>2</kbd> ${t('inspector.catText', '文本', 'Text')}</span><span><kbd>3</kbd> ${t('inspector.catTable', '表格', 'Table')}</span>`}
            <span><kbd>Space</kbd> ${t('shortcuts.mol.pan', '平移', 'Pan')}</span>
            <span><kbd>Ctrl+A</kbd> ${t('shortcuts.common.selectAll', '全选', 'Select All')}</span>
            <span><kbd>Ctrl+Z</kbd> ${t('shortcuts.common.undo', '撤销', 'Undo')}</span>
            <span><kbd>Del</kbd> ${t('common.delete', '删除', 'Delete')}</span>
          </div>
        </div>
      `;

      const cardsContainer = document.getElementById('sidebar-inspector-cards');
      if (cardsContainer) {
        cardsContainer.innerHTML = `
          <div class="inspector-card" id="doc-region-props-card">
            <div class="card-header">
              <span class="dock-header-title" data-i18n="stage.doc.regionPropsTitle">${t('stage.doc.regionPropsTitle', '实体属性', 'Entity Properties')}</span>
              <span id="region-type-badge" class="brand-badge" style="background:var(--bg-input); color:var(--text-muted); border:1px solid var(--border-color); margin-left:6px;">${t('inspector.unselected', '未选', 'None')}</span>
            </div>
            <div class="card-body" style="padding:10px;">
              <div style="display:flex; align-items:center; gap:8px; margin-bottom:8px;">
                <span id="region-title" style="font-weight:700; font-size:13px; color:var(--text-main);">${t('stage.doc.noRegion', '未选择实体', 'No Entity Selected')}</span>
                <div id="region-scaffold-wrap" style="display:none; align-items:center; gap:4px; flex-wrap:wrap; margin-left:4px;"></div>
              </div>
              <div class="region-body" id="region-editor-container" style="padding:0;"></div>
            </div>
          </div>
          <div class="inspector-card" id="doc-img-base-card">
            <div class="card-header">
              <span class="dock-header-title" data-i18n="stage.doc.imgBaseTitle">${t('stage.doc.imgBaseTitle', '图像基础属性', 'Image Base Attributes')}</span>
            </div>
            <div class="card-body" id="image-base-inspector-section" style="padding:10px;"></div>
          </div>
        `;
      }

      if (this.el?.sidebarRight) {
        this.el.sidebarRight.style.display = 'flex';
        this.el.sidebarRight.classList.toggle('collapsed', this.isRightSidebarCollapsed);
        const sashMain = document.getElementById('ide-split-sash-main');
        if (sashMain) sashMain.style.display = this.isRightSidebarCollapsed ? 'none' : 'block';
        window.UnifiedWorkbench?.initSplitResizer(sashMain, this.el.sidebarRight, () => this.docBoxEditor);
      }
      if (window.InspectorDockManager) window.InspectorDockManager.init('stage_doc');

      const dirtyBadge = document.getElementById('doc-dirty-badge');
      const canvas = document.getElementById('canvas-doc');
      this.docBoxEditor = new BoxEditor(canvas, {
        boxColor: '#3b82f6',
        tableColor: '#f59e0b',
        selectedColor: '#f43f5e',
        textColor: '#10b981',
        defaultCategory: 'text',
        onSelect: (box, selectedBoxes) => {
          this.selectDocRegion(box, data.regions, selectedBoxes);
        },
        onChange: (boxes) => {
          data.regions = boxes;
          if (this.stageData?.doc) this.stageData.doc.regions = boxes;
          if (this.currentStageData) this.currentStageData.regions = boxes;
          window.UnifiedWorkbench?.updateDirtyBadge(this.docBoxEditor, dirtyBadge);
          this.selectDocRegion(this.docBoxEditor.selectedBox, data.regions, this.docBoxEditor.getSelectedBoxes?.());
        },
        onZoomChange: (scale) => {
          const badge = document.getElementById('doc-zoom-badge');
          if (badge) badge.textContent = `${Math.round(scale * 100)}%`;
        },
      });

      this.docBoxEditor.setBoxes(data.regions || []);
      window.UnifiedWorkbench?.updateDirtyBadge(this.docBoxEditor, dirtyBadge);
      if (data.regions && data.regions.length > 0) {
        const first = data.regions[0];
        this.docBoxEditor.setSelectedBoxIds([first.id], false);
        this.selectDocRegion(first, data.regions, [first]);
      } else {
        this.selectDocRegion(null, data.regions, []);
      }

      const docImgPath = data.image_path || data.doc_image_path || this.getCurrentTask()?.image_path;
      if (docImgPath) {
        this.docBoxEditor.loadImage(API.getImageUrl(docImgPath)).then(() => {
          this.docBoxEditor?.render?.();
          window.StageSeparatorInspector?.renderImageBaseCard?.(document.getElementById('image-base-inspector-section'), this, this.getCurrentTask(), this.docBoxEditor);
        }).catch(() => {});
      }

      window.UnifiedWorkbench?.bindToolbarAndContext(this, this.docBoxEditor, {
        selectBtn: document.getElementById('btn-doc-select'),
        panBtn: document.getElementById('btn-doc-pan'),
        drawBtn: document.getElementById('btn-doc-draw'),
        lockAllBtn: document.getElementById('btn-doc-lock-all'),
        dirtyBadge,
        contextStage: 'doc',
        onRefreshInspector: () => this.selectDocRegion(this.docBoxEditor?.selectedBox, data.regions, this.docBoxEditor?.getSelectedBoxes?.())
      });

      document.getElementById('btn-doc-draw')?.addEventListener('click', () => {
        const isDrawing = (this.docBoxEditor.mode || this.docBoxEditor.options?.mode) === 'draw';
        this.docBoxEditor.setMode(isDrawing ? 'select' : 'draw');
        this.showToast(isDrawing ? t('toast.sepDrawExit', '已退出拉框模式', 'Exited drawing mode') : t('toast.sepDrawEnter', '进入拉框选区模式: 在文档上拖拽框选待识别区域', 'Entered drawing mode'), 'info', 1400);
      });
      document.getElementById('btn-doc-del')?.addEventListener('click', () => {
        const deleted = this.docBoxEditor.deleteSelectedBoxes ? this.docBoxEditor.deleteSelectedBoxes() : this.docBoxEditor.deleteSelectedBox();
        if (deleted > 0) {
          window.UnifiedWorkbench?.updateDirtyBadge(this.docBoxEditor, dirtyBadge);
          this.selectDocRegion(null, data.regions, []);
          this.showToast(t('toast.sepDeletedBox', '已删除选中区域', 'Deleted selected region'), 'info', 1200);
        }
      });
      document.getElementById('btn-doc-rerun')?.addEventListener('click', () => {
        const dirty = this.docBoxEditor?.getDirtyBoxes?.() || [], sel = this.docBoxEditor?.getSelectedBoxes?.() || [];
        window.UnifiedWorkbench?.reRecognizeBoxes(this, this.docBoxEditor, dirty.length > 0 ? dirty : sel, 'doc', () => {
          window.UnifiedWorkbench?.updateDirtyBadge(this.docBoxEditor, dirtyBadge);
          this.selectDocRegion(this.docBoxEditor?.selectedBox, data.regions, this.docBoxEditor?.getSelectedBoxes?.());
        });
      });
      document.getElementById('btn-doc-fit')?.addEventListener('click', () => this.docBoxEditor.fitToScreen());
      document.getElementById('btn-doc-100')?.addEventListener('click', () => this.docBoxEditor.resetZoom());
    },

    selectDocRegion(box, regions, selectedBoxes) {
      const container = document.getElementById('region-editor-container');
      const baseContainer = document.getElementById('image-base-inspector-section');
      const badge = document.getElementById('region-type-badge');
      const title = document.getElementById('region-title');
      const dirtyBadge = document.getElementById('doc-dirty-badge');
      if (!container || !badge || !title) return;

      window.StageSeparatorInspector?.renderImageBaseCard?.(baseContainer, this, this.getCurrentTask(), this.docBoxEditor);
      const isLocked = Boolean(box && (box.locked || this.docBoxEditor?.isBoxLocked?.(box)));

      const selList = Array.isArray(selectedBoxes)
        ? selectedBoxes
        : (this.docBoxEditor?.getSelectedBoxes ? this.docBoxEditor.getSelectedBoxes() : (box ? [box] : []));

      const triggerReRec = (targetBoxes, opts) => {
        window.UnifiedWorkbench?.reRecognizeBoxes(this, this.docBoxEditor, targetBoxes, 'doc', () => {
          window.UnifiedWorkbench?.updateDirtyBadge(this.docBoxEditor, dirtyBadge);
          this.selectDocRegion(this.docBoxEditor?.selectedBox, regions, this.docBoxEditor?.getSelectedBoxes?.());
        }, opts);
      };

      if (selList.length > 1 && window.UnifiedInspector) {
        title.textContent = t('inspector.batchSelectedTitle', `已选中 ${selList.length} 个检测框`, `${selList.length} Boxes Selected`);
        badge.textContent = t('inspector.multiBadge', '多选', 'Multi-select');
        badge.style.background = 'var(--accent-blue)';
        badge.style.color = '#ffffff';
        const scaffoldWrap = document.getElementById('region-scaffold-wrap');
        if (scaffoldWrap) scaffoldWrap.style.display = 'none';
        window.UnifiedInspector.renderMultiSelect(container, this.docBoxEditor, selList, {
          onReRecognize: (bList, opts) => triggerReRec(bList, opts),
          onCategoryChange: () => {
            window.UnifiedWorkbench?.updateDirtyBadge(this.docBoxEditor, dirtyBadge);
            window.StageSeparatorInspector?.renderImageBaseCard?.(baseContainer, this, this.getCurrentTask(), this.docBoxEditor);
          },
          onDelete: () => {
            window.UnifiedWorkbench?.updateDirtyBadge(this.docBoxEditor, dirtyBadge);
            this.selectDocRegion(null, regions, []);
          },
          onDeselect: () => this.selectDocRegion(null, regions, [])
        });
        return;
      }

      if (!box) {
        title.textContent = t('stage.doc.noRegion', '未选择实体', 'No Entity Selected');
        badge.textContent = t('inspector.unselected', '未选', 'None');
        badge.style.background = 'var(--bg-input)';
        badge.style.color = 'var(--text-muted)';
        const scaffoldWrap = document.getElementById('region-scaffold-wrap');
        if (scaffoldWrap) scaffoldWrap.style.display = 'none';
        const dirtyBanner = window.UnifiedInspector ? window.UnifiedInspector.getDirtyBannerHtml(this.docBoxEditor, []) : '';
        container.innerHTML = `
          ${dirtyBanner}
          <div style="flex:1; display:flex; flex-direction:column; align-items:center; justify-content:center; color:var(--text-muted); text-align:center; padding:16px;">
            <div style="font-size:12px; font-weight:600; color:var(--text-muted);">${t('stage.doc.emptyPrompt', '请在左侧画布点击或拉框选中一个实体以编辑属性', 'Click or draw a box on the canvas to edit entity attributes')}</div>
          </div>
        `;
        window.UnifiedInspector?.bindDirtyBanner(container, this.docBoxEditor, [], triggerReRec);
        return;
      }

      const isTable = box.category === 'table', isMol = box.category === 'molecule' || box.category === 'mol';
      const isMolExtract = this.pipelineMode === 'mol_extract' || this.currentSession?.mode === 'mol_extract';
      const paneRight = document.getElementById('sidebar-right') || document.getElementById('split-pane-right');
      if (isTable) window.UnifiedWorkbench?.autoExpandForTable(paneRight, this.docBoxEditor, true);

      badge.style.background = 'var(--accent-blue)';
      badge.style.color = '#ffffff';
      if (isMol) {
        const isScaffold = box.is_scaffold || box.role === 'scaffold';
        const isSub = box.role === 'substituent' || box.role === 'substituent_fragment';
        title.textContent = `Molecule #${box.id}`;
        badge.textContent = isScaffold
          ? t('inspector.attrMolScaffold', '骨架结构 (Scaffold)', 'Scaffold Structure')
          : (isSub ? t('inspector.attrMolSub', '取代基结构 (Substituent)', 'Substituent Structure') : t('inspector.attrMolGeneral', '普通结构 (General)', 'General Structure'));
      } else if (isTable) {
        title.textContent = `Table #${box.id}`;
        badge.textContent = t('inspector.catTable', '表格 (Table)', 'Table');
      } else {
        const txtType = box.text_type || box.role || (box.is_caption ? 'label_text' : 'other_text');
        const txtBadgeMap = {
          label_text: t('inspector.attrTxtLabel', '标签文本 (Label)', 'Label Text'),
          substituent_text: t('inspector.attrTxtSub', '取代基文本 (Substituent)', 'Substituent Text'),
          supplementary_text: t('inspector.attrTxtSupp', '补充信息文本 (Supplementary)', 'Supplementary Text'),
          other_text: t('inspector.attrTxtOther', '其它文本 (Text)', 'Other Text (Text)')
        };
        title.textContent = `Text #${box.id}`;
        badge.textContent = txtBadgeMap[txtType] || txtBadgeMap.other_text;
      }

      const scaffoldWrap = document.getElementById('region-scaffold-wrap');
      if (scaffoldWrap) {
        if (isMolExtract) scaffoldWrap.style.display = 'none';
        else this._renderRegionPairingControl(scaffoldWrap, box, regions, isLocked, isMol, isTable);
      }

      if (isMol) {
        this.renderMoleculeRegionPreview(container, box, triggerReRec);
      } else if (isTable) {
        this.renderTableRegionEditor(container, box);
        this._prependEntityAttrsAndDirtyBanner(container, box, triggerReRec);
      } else {
        this.renderTextRegionEditor(container, box);
        this._prependEntityAttrsAndDirtyBanner(container, box, triggerReRec);
      }
    },

    _renderRegionPairingControl(scaffoldWrap, box, regions, isLocked, isMol, isTable) {
      const task = this.getCurrentTask();
      const allBoxes = this.docBoxEditor?.boxes || regions || [];
      const disAttr = isLocked ? 'disabled' : '';
      const getIds = (b) => window.StageDocMarkush?.getLinkedMolIds ? window.StageDocMarkush.getLinkedMolIds(b) : (Array.isArray(b.linked_mol_ids) && b.linked_mol_ids.length ? b.linked_mol_ids : (b.linked_mol_id ? [b.linked_mol_id] : []));
      const setIds = (b, ids) => window.StageDocMarkush?.setLinkedMolIds ? window.StageDocMarkush.setLinkedMolIds(b, ids) : (b.linked_mol_ids = ids, b.linked_mol_id = ids[0] || null, ids);
      const persistAndRefresh = (recalcBox) => {
        if (this.docBoxEditor) this.docBoxEditor.render();
        if (task?.id && this.docBoxEditor) this.autoSaveStageIfEnabled?.(task.id, 'doc', { regions: this.docBoxEditor.getBoxes() });
        if (recalcBox) window.StageDocMarkush?.recalcStructuredMarkush?.(this, recalcBox, { useLlm: false });
        this._renderRegionPairingControl(scaffoldWrap, box, regions, isLocked, isMol, isTable);
      };

      if (isMol) {
        if (box.role === 'substituent' || box.role === 'substituent_fragment') { scaffoldWrap.style.display = 'none'; return; }
        const molId = box.mol_id || box.label || `MOL_${String(box.id ?? 0).padStart(2, '0')}`;
        const srcBoxes = allBoxes.filter(b => b && (b.category === 'table' || (b.category === 'text' && (b.text_type || b.role) !== 'label_text' && !b.is_caption)));
        if (!srcBoxes.length) { scaffoldWrap.style.display = 'none'; return; }
        scaffoldWrap.style.display = 'inline-flex';
        const linkedSrcs = srcBoxes.filter(b => getIds(b).includes(molId));
        const unlinkedSrcs = srcBoxes.filter(b => !getIds(b).includes(molId));
        const srcTag = (b) => {
          const cleanLbl = (b.label && !/^MOL_?\d+$/i.test(b.label)) ? b.label : '';
          return b.category === 'table' ? (cleanLbl || `Table #${b.id}`) : (cleanLbl || `Text #${b.id}`);
        };
        const chipsHtml = linkedSrcs.length ? linkedSrcs.map(b => `<span class="paired-mol-chip font-mono">${srcTag(b)}${!isLocked ? `<button type="button" class="paired-mol-chip-del" data-unlink-box-id="${b.id}" title="${t('common.remove', '移除关联', 'Unlink')}">×</button>` : ''}</span>`).join('')
          : `<span style="font-size:11px; color:var(--text-dim);">${t('stage.doc.unpairedShort', '未关联', 'None')}</span>`;
        scaffoldWrap.innerHTML = `<span style="font-size:12px; color:var(--text-muted); font-weight:600;">${t('stage.doc.pairedSources', '关联表/文本:', 'Linked Info:')}</span>
          <div class="paired-mol-chips">${chipsHtml}</div>
          <select id="region-linked-src-select" class="form-select form-select-xs font-mono" style="padding:2px 6px; font-size:11px; max-width:140px;" ${disAttr}>
            <option value="">${t('stage.doc.addPairedSrc', '+ 关联表/文本...', '+ Link Table/Text...')}</option>
            ${unlinkedSrcs.length > 0 ? `<option value="__ALL_SRCS__">${t('stage.doc.linkAllSrcs', '★ 关联全部表与文本', '★ Link All Tables/Texts')}</option>` : ''}
            ${linkedSrcs.length > 0 ? `<option value="__CLEAR_SRCS__">${t('stage.doc.clearPaired', '✕ 清空关联', '✕ Clear All')}</option>` : ''}
            ${unlinkedSrcs.map(b => `<option value="${b.id}">${srcTag(b)}</option>`).join('')}
          </select>`;
        scaffoldWrap.querySelectorAll('[data-unlink-box-id]').forEach(btn => btn.addEventListener('click', () => {
          if (isLocked) return;
          const target = srcBoxes.find(b => String(b.id) === btn.getAttribute('data-unlink-box-id'));
          if (target) { setIds(target, getIds(target).filter(id => id !== molId)); persistAndRefresh(target); }
        }));
        scaffoldWrap.querySelector('#region-linked-src-select')?.addEventListener('change', (e) => {
          if (isLocked || !e.target.value) return;
          const v = e.target.value;
          if (v === '__ALL_SRCS__') unlinkedSrcs.forEach(b => setIds(b, [...getIds(b), molId]));
          else if (v === '__CLEAR_SRCS__') linkedSrcs.forEach(b => setIds(b, getIds(b).filter(id => id !== molId)));
          else { const target = srcBoxes.find(b => String(b.id) === v); if (target) setIds(target, [...getIds(target), molId]); }
          persistAndRefresh(null);
        });
        return;
      }

      scaffoldWrap.style.display = 'inline-flex';
      const rawMols = [...(this.taskMolecules?.[task?.id] || this.stageData?.mol?.molecules || [])];
      allBoxes.forEach(b => {
        if (b && (b.category === 'molecule' || b.category === 'mol')) {
          const bid = b.mol_id || b.label || `MOL_${String(b.id ?? 0).padStart(2, '0')}`;
          if (!rawMols.some(m => (m.mol_id || m.label) === bid)) {
            rawMols.push({ mol_id: bid, role: b.role || (b.is_scaffold ? 'scaffold' : 'general'), is_scaffold: Boolean(b.is_scaffold || b.role === 'scaffold') });
          }
        }
      });
      const mols = rawMols
        .filter(m => m.role !== 'substituent' && m.role !== 'substituent_fragment')
        .map((m, idx) => ({ ...m, mol_id: m.mol_id || m.label || ('MOL_' + idx) }));
      const txtType = box.text_type || box.role || (box.is_caption ? 'label_text' : 'other_text');
      const isLabel = !isTable && txtType === 'label_text';

      if (isLabel) {
        const curId = getIds(box)[0] || '';
        const opts = [`<option value="">${t('stage.doc.noPairing', '-- 无配对关联 --', '-- Unpaired --')}</option>`];
        mols.forEach((m) => {
          const mid = m.mol_id;
          const roleTag = (m.role === 'scaffold' || m.is_scaffold) ? t('inspector.roleScaffold', '骨架通式', 'Scaffold') : t('inspector.roleGeneral', '普通结构', 'Compound');
          opts.push(`<option value="${mid}" ${curId === mid ? 'selected' : ''}>${mid} (${roleTag})</option>`);
        });
        scaffoldWrap.innerHTML = `<span style="font-size:12px; color:var(--text-muted); font-weight:600;">${t('stage.doc.pairedMol1to1', '配对分子 (1:1):', 'Linked Mol (1:1):')}</span>
          <select id="region-linked-mol-select" class="form-select form-select-xs font-mono" style="padding:2px 6px; font-size:12px; max-width:150px;" ${disAttr}>${opts.join('')}</select>`;
        scaffoldWrap.querySelector('#region-linked-mol-select')?.addEventListener('change', (e) => {
          if (isLocked) return;
          const nextMolId = e.target.value || null;
          setIds(box, nextMolId ? [nextMolId] : []);
          if (nextMolId) {
            allBoxes.forEach(other => {
              if (!other || other === box || other.id === box.id) return;
              const oType = other.text_type || other.role || (other.is_caption ? 'label_text' : 'other_text');
              if (other.category === 'text' && oType === 'label_text' && (other.linked_mol_id === nextMolId || (other.linked_mol_ids || []).includes(nextMolId))) {
                setIds(other, []);
              }
            });
            const pairedMol = allBoxes.find(b => b && (b.category === 'molecule' || b.category === 'mol') && (b.mol_id === nextMolId || b.label === nextMolId));
            if (pairedMol && !pairedMol.label && box.text) pairedMol.label = box.text.trim();
          }
          persistAndRefresh(box);
        });
      } else {
        const linkedIds = getIds(box);
        const scaffoldIds = mols.filter(m => m.role === 'scaffold' || m.is_scaffold).map(m => m.mol_id);
        const unlinkedMols = mols.filter(m => !linkedIds.includes(m.mol_id));
        const chipsHtml = linkedIds.length ? linkedIds.map(mid => `<span class="paired-mol-chip font-mono">${mid}${!isLocked ? `<button type="button" class="paired-mol-chip-del" data-unlink-mol="${mid}" title="${t('common.remove', '移除关联', 'Unlink')}">×</button>` : ''}</span>`).join('')
          : `<span style="font-size:11px; color:var(--text-dim);">${t('stage.doc.unpairedShort', '未关联', 'None')}</span>`;
        scaffoldWrap.innerHTML = `<span style="font-size:12px; color:var(--text-muted); font-weight:600;">${t('stage.doc.pairedMolsMany', '关联骨架/分子:', 'Linked Mols:')}</span>
          <div class="paired-mol-chips">${chipsHtml}</div>
          <select id="region-linked-mol-select" class="form-select form-select-xs font-mono" style="padding:2px 6px; font-size:11px; max-width:145px;" ${disAttr}>
            <option value="">${t('stage.doc.addPairedMol', '+ 添加关联分子...', '+ Link Mol...')}</option>
            ${scaffoldIds.length > 0 ? `<option value="__ALL_SCAFFOLDS__">${t('stage.doc.linkAllScaffolds', '★ 关联全部骨架', '★ Link All Scaffolds')}</option>` : ''}
            ${linkedIds.length > 0 ? `<option value="__CLEAR_ALL__">${t('stage.doc.clearPaired', '✕ 清空关联', '✕ Clear All')}</option>` : ''}
            ${unlinkedMols.map(m => `<option value="${m.mol_id}">${m.mol_id} (${(m.role === 'scaffold' || m.is_scaffold) ? t('inspector.roleScaffold', '骨架通式', 'Scaffold') : t('inspector.roleGeneral', '普通结构', 'Compound')})</option>`).join('')}
          </select>`;
        scaffoldWrap.querySelectorAll('[data-unlink-mol]').forEach(btn => btn.addEventListener('click', () => {
          if (!isLocked) { setIds(box, linkedIds.filter(id => id !== btn.getAttribute('data-unlink-mol'))); persistAndRefresh(box); }
        }));
        scaffoldWrap.querySelector('#region-linked-mol-select')?.addEventListener('change', (e) => {
          if (isLocked || !e.target.value) return;
          const v = e.target.value;
          setIds(box, v === '__ALL_SCAFFOLDS__' ? [...linkedIds, ...scaffoldIds] : (v === '__CLEAR_ALL__' ? [] : [...linkedIds, v]));
          persistAndRefresh(box);
        });
      }
    },

    _prependEntityAttrsAndDirtyBanner(container, box, triggerReRec) {
      if (!container) return;
      const dirtyBadge = document.getElementById('doc-dirty-badge');
      const basicHtml = window.StageSeparatorInspector?.getEntityBasicPropsHtml?.(box, this.docBoxEditor) || '';
      const dirtyHtml = window.UnifiedInspector?.getDirtyBannerHtml?.(this.docBoxEditor, box ? [box] : []) || '';
      if (basicHtml || dirtyHtml) {
        container.insertAdjacentHTML('afterbegin', `${dirtyHtml}${basicHtml}`);
        window.UnifiedInspector?.bindDirtyBanner(container, this.docBoxEditor, box ? [box] : [], triggerReRec);
        window.StageSeparatorInspector?.bindEntityBasicPropsEvents?.(container, box, this.docBoxEditor, this, (updatedBox) => {
          window.UnifiedWorkbench?.updateDirtyBadge(this.docBoxEditor, dirtyBadge);
          this.selectDocRegion(updatedBox, this.docBoxEditor?.getBoxes?.() || [], updatedBox ? [updatedBox] : []);
        }, triggerReRec);
        if (window.InspectorDockManager) window.InspectorDockManager.bindSubAccordions(container);
      }
    },

    renderMoleculeRegionPreview(container, box, triggerReRec) {
      const dirtyBadge = document.getElementById('doc-dirty-badge');
      window.UnifiedInspector?.renderMoleculeInspector(container, box, this, this.docBoxEditor, {
        onReRecognize: (bList) => triggerReRec?.(bList),
        onUpdate: (updated) => {
          window.UnifiedWorkbench?.updateDirtyBadge(this.docBoxEditor, dirtyBadge);
          if (updated) this.selectDocRegion(updated, this.docBoxEditor?.getBoxes?.() || [], [updated]);
        },
        onDelete: () => this.selectDocRegion(null, this.docBoxEditor?.getBoxes?.() || [], []),
        onDeselect: () => this.selectDocRegion(null, this.docBoxEditor?.getBoxes?.() || [], [])
      });
    },

    renderTextRegionEditor(container, box) {
      const textVal = box.text || '', isLocked = Boolean(box?.locked || this.docBoxEditor?.isBoxLocked?.(box)), isMolExtract = this.pipelineMode === 'mol_extract' || this.currentSession?.mode === 'mol_extract';
      container.innerHTML = `<div style="margin-bottom:8px; display:flex; justify-content:space-between; align-items:center;">
          <span style="font-size:12px; color:var(--text-muted); font-weight:600;">${t('stage.doc.textContentLabel', '文本识别内容:', 'Recognized Text Content:')}</span>
          <span id="text-char-count" style="font-size:12px; color:var(--text-dim);">${t('stage.doc.charCount', '字符数:', 'Chars:')} ${textVal.length}</span>
        </div>
        <textarea id="text-editor" class="form-input" style="flex:1; min-height:110px; font-size:12px; line-height:1.6; resize:none;" ${isLocked ? 'disabled' : ''}>${textVal}</textarea>
        <div id="region-markush-structured-section"></div>`;
      const markushEl = container.querySelector('#region-markush-structured-section');
      if (!isMolExtract && window.StageDocMarkush && markushEl) {
        window.StageDocMarkush.renderMarkushSection(markushEl, this, box);
        if (!Array.isArray(box.markush_entries)) window.StageDocMarkush.recalcStructuredMarkush(this, box, { useLlm: false, container: markushEl });
      }
      const textarea = document.getElementById('text-editor');
      textarea?.addEventListener('input', (e) => {
        if (isLocked) return;
        box.text = box.ocr_text = e.target.value;
        const countEl = document.getElementById('text-char-count');
        if (countEl) countEl.textContent = `${t('stage.doc.charCount', '字符数:', 'Chars:')} ${e.target.value.length}`;
      });
      textarea?.addEventListener('change', async () => {
        const prevType = box.text_type;
        await window.StageDocMarkush?.recalcStructuredMarkush?.(this, box, { useLlm: false, forceRule: true, container: markushEl });
        const taskId = this.getCurrentTask?.()?.id;
        if (taskId && this.docBoxEditor) this.autoSaveStageIfEnabled?.(taskId, 'doc', { regions: this.docBoxEditor.getBoxes() });
        if (box.text_type !== prevType) {
          this.selectDocRegion(box, this.docBoxEditor?.getBoxes?.() || [], [box]);
        }
      });
    },

    destroyDocBoxEditor() {
      if (!this.docBoxEditor) return;
      try { this.docBoxEditor.destroy?.(); } catch (err) { console.warn('Error destroying DocBoxEditor:', err); }
      this.docBoxEditor = null;
    },
  };

  if (window.StageDocTable) Object.assign(PipelineStageDocModule, window.StageDocTable);
  window.PipelineStageDocModule = PipelineStageDocModule;
})(window);

