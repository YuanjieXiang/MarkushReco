/**
 * MarkushReco Pipeline Annotator - Stage 1: Separator Module
 * Handles molecular bounding box segmentation, marquee multi-selection,
 * lock-all toggle, dirty badge, split sash resizing, and incremental re-recognition.
 */
(function (window) {
  'use strict';

  const PipelineStageSeparatorModule = {
    renumberSeparatorBoxes(boxes) {
      boxes.sort((a, b) => {
        const dy = a.bbox[1] - b.bbox[1];
        if (Math.abs(dy) > 15) return dy;
        return a.bbox[0] - b.bbox[0];
      });

      boxes.forEach((b, idx) => {
        b.id = idx;
        if (!b.label || /^MOL_\d+$/.test(b.label)) {
          b.label = `MOL_${String(idx).padStart(2, '0')}`;
        }
        if (!b.mol_id || /^MOL_\d+$/i.test(b.mol_id)) b.mol_id = b.label;
        if (!b.category) b.category = 'molecule';
      });
      return boxes;
    },

    renderSeparatorStage(data) {
      this.destroyBoxEditor();
      const boxes = this.renumberSeparatorBoxes(data.boxes || []);
      if (window.UnifiedWorkbench) window.UnifiedWorkbench.syncMoleculesToBoxes(this, boxes);
      data.boxes = boxes;

      const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
      const t = (k, zhFb, enFb) => {
        const fb = isEn ? (enFb || zhFb) : zhFb;
        return window.MRI18n ? window.MRI18n.t(k, fb) : fb;
      };
      const curTask = this.getCurrentTask();
      const isArchived = !!curTask?.is_archived;

      const cursorSvg = window.MRIcons ? window.MRIcons.get('cursor', { className: 'mr-icon mr-icon-sm', size: 14 }) : '↖';
      const handSvg = window.MRIcons ? window.MRIcons.get('hand', { className: 'mr-icon mr-icon-sm', size: 14 }) : '✋';

      this.el.stageSeparator.innerHTML = `
        <div class="stage-toolbar">
          <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
            <span style="font-weight:700; font-size:13px; color:var(--text-main);" data-i18n="stage.separator.title">${t('stage.separator.title', '分子结构选区提取 (MolDet)', 'Molecule ROI Separation')}</span>
            <div class="tool-btn-group" style="display:inline-flex; gap:2px; background:var(--bg-input); padding:2px; border-radius:5px; border:1px solid var(--border-color);">
              <button type="button" class="btn btn-secondary btn-xs active" id="btn-sep-select" title="${t('workbench.toolSelectTip', '选择与框选工具 (默认鼠标光标)', 'Select & Marquee Tool (Pointer)')}">${cursorSvg}</button>
              <button type="button" class="btn btn-secondary btn-xs" id="btn-sep-pan" title="${t('workbench.toolPanTip', '抓手平移画布 (长按空格 Space)', 'Pan Canvas (Hold Space)')}">${handSvg}</button>
            </div>
            <button class="btn btn-secondary btn-sm" id="btn-sep-draw" title="${t('stage.separator.drawBtnTip', '拉框添加新分子 (快捷键 R)', 'Draw Box (Shortcut R)')}" data-i18n-title="stage.separator.drawBtnTip">
              <span data-i18n="stage.separator.drawBtn">${t('stage.separator.drawBtn', '拉框添加 (R)', 'Draw Box (R)')}</span>
            </button>
            <button class="btn btn-secondary btn-sm btn-lock-toggle" id="btn-box-lock-all" title="${t('workbench.lockAllTip', '一键锁定/解锁所有检测框防止误触', 'Lock/Unlock all boxes')}" data-i18n-title="workbench.lockAllTip">
              <span data-lock-label data-i18n="workbench.lockAll">${t('workbench.lockAll', '锁定所有框', 'Lock All')}</span>
            </button>
            <button class="btn btn-secondary btn-sm" id="btn-sep-del" title="${t('stage.separator.delBtnTip', '删除选中框 (快捷键 Del)', 'Delete Selected Box (Del)')}" data-i18n-title="stage.separator.delBtnTip">
              <span data-i18n="stage.separator.delBtn">${t('stage.separator.delBtn', '删除选中框 (Del)', 'Delete Box (Del)')}</span>
            </button>
            <button class="btn ${isArchived ? 'btn-warning' : 'btn-secondary'} btn-sm" id="btn-sep-toggle-archive" title="${isArchived ? t('storageBox.unarchiveTip', '移出收纳箱', 'Restore from Box') : t('storageBox.archiveTip', '移入收纳箱', 'Move to Box')}">
              <span>${isArchived ? t('storageBox.btnUnarchive', '移出收纳箱', 'Restore from Box') : t('storageBox.btnArchive', '收纳此页', 'Move to Box')}</span>
            </button>
            <button class="btn btn-primary btn-sm" id="btn-sep-re-recognize" style="font-weight:600;" title="${t('stage.separator.reRecognizeTip', '保存修改后的选区，仅重新识别新增或修改的选框', 'Confirm and re-recognize modified boxes')}">
              <span data-i18n="stage.separator.reRecognizeBtn">${t('stage.separator.reRecognizeBtn', '确认选区并重新识别', 'Confirm & Re-recognize')}</span>
            </button>
            <span class="dirty-warning-badge" id="sep-dirty-badge" style="display:none;" title="${t('workbench.dirtyBadgeTip', '点击立即增量重新识别已修改的检测框', 'Click to re-recognize modified boxes')}"></span>
          </div>
          <div style="display:flex; gap:12px; align-items:center;">
            <div class="zoom-controls">
              <button class="btn btn-xs btn-secondary" id="btn-sep-fit" title="${t('stage.separator.fitTip', '自适应窗口大小', 'Fit to screen')}" data-i18n-title="stage.separator.fitTip">
                <span data-i18n="action.fit">${t('action.fit', '适应', 'Fit')}</span>
              </button>
              <button class="btn btn-xs btn-secondary" id="btn-sep-100" title="${t('stage.separator.actualTip', '1:1 实际像素', '1:1 Actual size')}" data-i18n-title="stage.separator.actualTip">1:1</button>
              <button class="btn btn-xs btn-secondary" id="btn-sep-zoomout" title="${t('footer.zoomOutTip', '缩小', 'Zoom Out')}" data-i18n-title="footer.zoomOutTip">-</button>
              <span class="zoom-badge" id="sep-zoom-badge">100%</span>
              <button class="btn btn-xs btn-secondary" id="btn-sep-zoomin" title="${t('footer.zoomInTip', '放大', 'Zoom In')}" data-i18n-title="footer.zoomInTip">+</button>
            </div>
            <div style="font-size:12px; color:var(--text-muted);">
              <span data-i18n="stage.separator.detectedCount">${t('stage.separator.detectedCount', '已检测分子:', 'Detected Molecules:')}</span> <b id="sep-box-count" style="color:var(--accent-blue);">${boxes.length}</b> <span data-i18n="stage.separator.countUnit">${t('stage.separator.countUnit', '个', 'items')}</span>
            </div>
          </div>
        </div>
        ${isArchived ? `<div class="storage-box-banner"><span>${t('storageBox.bannerNotice', '当前页面未检出分子，已收纳至折叠箱。可手动移回或在此直接拉框添加。', 'No molecular content detected on this page; moved to storage box.')}</span></div>` : ''}
        <div class="canvas-container stage-body" id="canvas-sep-container">
          <canvas id="canvas-sep" class="canvas-viewport"></canvas>
          <div class="shortcuts-banner shortcuts-banner-minimal">
            <span><kbd>R</kbd> <span data-i18n="shortcuts.sep.draw">${t('shortcuts.sep.draw', '拉框', 'Draw Box')}</span></span>
            <span><kbd>Space</kbd> <span data-i18n="shortcuts.mol.pan">${t('shortcuts.mol.pan', '平移', 'Pan')}</span></span>
            <span><kbd>Ctrl+A</kbd> <span data-i18n="shortcuts.common.selectAll">${t('shortcuts.common.selectAll', '全选', 'Select All')}</span></span>
            <span><kbd>Ctrl+Z</kbd> <span data-i18n="shortcuts.common.undo">${t('shortcuts.common.undo', '撤销', 'Undo')}</span></span>
            <span><kbd>Del</kbd> <span data-i18n="shortcuts.sep.delete">${t('shortcuts.sep.delete', '删除选框', 'Delete Box')}</span></span>
          </div>
        </div>
      `;

      const sashMain = document.getElementById('ide-split-sash-main');
      if (this.el?.sidebarRight) {
        this.el.sidebarRight.style.display = 'flex';
        this.el.sidebarRight.classList.remove('collapsed');
        if (sashMain) sashMain.style.display = 'block';
        window.UnifiedWorkbench?.initSplitResizer(sashMain, this.el.sidebarRight, () => this.boxEditor);
      }

      const cardsContainer = document.getElementById('sidebar-inspector-cards');
      if (cardsContainer) {
        cardsContainer.innerHTML = `
          <div class="inspector-card" id="sep-box-props-card">
            <div class="card-header">
              <span class="dock-header-title" data-i18n="stage.separator.boxPropsTitle">${t('stage.separator.boxPropsTitle', '选中项属性', 'Selected Box Properties')}</span>
              <span id="sep-sel-badge" class="brand-badge" style="background:var(--bg-input); color:var(--text-muted); border:1px solid var(--border-color); margin-left:6px;">${t('inspector.unselected', '未选', 'None')}</span>
            </div>
            <div class="card-body" id="sep-props-body" style="padding:10px;">
              <div style="font-size:12px; color:var(--text-muted); text-align:center; padding:16px 0;">
                ${t('inspector.boxUnselectedHint', '在画布上点击选框查看与修改属性，或使用 R 键拉框添加', 'Click a box on canvas to inspect/edit, or press R to draw')}
              </div>
            </div>
          </div>
          <div class="inspector-card" id="sep-img-base-card">
            <div class="card-header">
              <span class="dock-header-title" data-i18n="stage.separator.imgBaseTitle">${t('stage.separator.imgBaseTitle', '图像基础属性', 'Image Base Attributes')}</span>
            </div>
            <div class="card-body" id="sep-img-base-body" style="padding:10px;"></div>
          </div>
        `;
      }

      const dirtyBadge = document.getElementById('sep-dirty-badge');

      const triggerIncrementalReRec = (targetBoxes) => {
        if (!window.UnifiedWorkbench) return;
        window.UnifiedWorkbench.reRecognizeBoxes(this, this.boxEditor, targetBoxes, 'separator', () => {
          window.UnifiedWorkbench.updateDirtyBadge(this.boxEditor, dirtyBadge);
          updateInspector(this.boxEditor?.selectedBox, this.boxEditor?.getSelectedBoxes?.());
        });
      };

      const updateInspector = (selectedBox, selectedBoxes) => {
        const propsBody = document.getElementById('sep-props-body');
        const imgBaseBody = document.getElementById('sep-img-base-body');
        const selBadge = document.getElementById('sep-sel-badge');
        if (!propsBody) return;

        if (imgBaseBody && window.StageSeparatorInspector) {
          window.StageSeparatorInspector.renderImageBaseCard(imgBaseBody, this, curTask, this.boxEditor);
        }

        const selList = Array.isArray(selectedBoxes)
          ? selectedBoxes
          : (this.boxEditor?.getSelectedBoxes ? this.boxEditor.getSelectedBoxes() : (selectedBox ? [selectedBox] : []));

        if (selList.length > 1 && window.UnifiedInspector) {
          if (selBadge) {
            selBadge.textContent = `${selList.length} ${t('inspector.boxesUnit', '项', 'items')}`;
            selBadge.style.background = 'var(--accent-blue)';
            selBadge.style.color = '#ffffff';
          }
          window.UnifiedInspector.renderMultiSelect(propsBody, this.boxEditor, selList, {
            onReRecognize: (bList) => triggerIncrementalReRec(bList),
            onCategoryChange: () => {
              window.UnifiedWorkbench?.updateDirtyBadge(this.boxEditor, dirtyBadge);
              if (imgBaseBody && window.StageSeparatorInspector) window.StageSeparatorInspector.renderImageBaseCard(imgBaseBody, this, curTask, this.boxEditor);
            },
            onDelete: () => {
              window.UnifiedWorkbench?.updateDirtyBadge(this.boxEditor, dirtyBadge);
              updateInspector(null, []);
            },
            onDeselect: () => updateInspector(null, [])
          });
        } else if (selectedBox && window.StageSeparatorInspector) {
          if (selBadge) {
            selBadge.textContent = selectedBox.label || `#${selectedBox.id}`;
            selBadge.style.background = 'var(--accent-blue)';
            selBadge.style.color = '#ffffff';
          }
          window.StageSeparatorInspector.renderBoxSelected(propsBody, selectedBox, curTask, this.boxEditor, (updated) => {
            if (!updated) updateInspector(null, []);
          }, this, triggerIncrementalReRec);
        } else {
          if (selBadge) {
            selBadge.textContent = t('inspector.unselected', '未选', 'None');
            selBadge.style.background = 'var(--bg-input)';
            selBadge.style.color = 'var(--text-muted)';
          }
          const dirtyBanner = window.UnifiedInspector ? window.UnifiedInspector.getDirtyBannerHtml(this.boxEditor, []) : '';
          propsBody.innerHTML = `
            ${dirtyBanner}
            <div style="font-size:12px; color:var(--text-muted); text-align:center; padding:16px 0;">
              ${t('inspector.boxUnselectedHint', '在画布上点击选框查看与修改属性，或使用 R 键拉框添加', 'Click a box on canvas to inspect/edit, or press R to draw')}
            </div>
          `;
          if (dirtyBanner && window.UnifiedInspector) {
            window.UnifiedInspector.bindDirtyBanner(propsBody, this.boxEditor, [], () => triggerIncrementalReRec(this.boxEditor?.getDirtyBoxes?.()));
          }
        }
      };

      const canvas = document.getElementById('canvas-sep');
      this.boxEditor = new BoxEditor(canvas, {
        boxColor: '#3b82f6',
        selectedColor: '#f43f5e',
        defaultCategory: 'molecule',
        onSelect: (box, selectedBoxes) => {
          updateInspector(box, selectedBoxes);
        },
        onChange: (updatedBoxes) => {
          const renumbered = this.renumberSeparatorBoxes(updatedBoxes);
          data.boxes = renumbered;
          const countEl = document.getElementById('sep-box-count');
          if (countEl) countEl.textContent = renumbered.length;
          window.UnifiedWorkbench?.updateDirtyBadge(this.boxEditor, dirtyBadge);
          updateInspector(this.boxEditor.selectedBox, this.boxEditor.getSelectedBoxes?.());
        },
        onZoomChange: (scale) => {
          const badge = document.getElementById('sep-zoom-badge');
          if (badge) badge.textContent = `${Math.round(scale * 100)}%`;
        },
      });

      this.boxEditor.setBoxes(data.boxes || []);
      window.UnifiedWorkbench?.updateDirtyBadge(this.boxEditor, dirtyBadge);
      updateInspector(null, []);
      if (window.InspectorDockManager) window.InspectorDockManager.init('stage_separator');

      const targetPath = data.image_path || curTask?.image_path;
      if (targetPath) {
        this.boxEditor.loadImage(API.getImageUrl(targetPath)).then(() => {
          this.boxEditor?.render?.();
          updateInspector(this.boxEditor?.selectedBox, this.boxEditor?.getSelectedBoxes?.());
        }).catch(() => {});
      }

      const btnSelect = document.getElementById('btn-sep-select');
      const btnPan = document.getElementById('btn-sep-pan');
      const btnDraw = document.getElementById('btn-sep-draw');
      const btnLockAll = document.getElementById('btn-box-lock-all');

      window.UnifiedWorkbench?.bindToolbarAndContext(this, this.boxEditor, {
        selectBtn: btnSelect, panBtn: btnPan, drawBtn: btnDraw, lockAllBtn: btnLockAll, dirtyBadge,
        contextStage: 'separator',
        onRefreshInspector: () => updateInspector(this.boxEditor?.selectedBox, this.boxEditor?.getSelectedBoxes?.())
      });

      btnDraw?.addEventListener('click', () => {
        const isDrawing = (this.boxEditor.mode || this.boxEditor.options?.mode) === 'draw';
        this.boxEditor.setMode(isDrawing ? 'select' : 'draw');
        this.showToast(isDrawing ? t('toast.sepDrawExit', '已退出拉框模式', 'Exited drawing mode') : t('toast.sepDrawEnter', '进入拉框添加模式: 在画布拖拽框选分子', 'Entered drawing mode'), 'info', 1300);
      });

      document.getElementById('btn-sep-del')?.addEventListener('click', () => {
        const deleted = this.boxEditor.deleteSelectedBoxes ? this.boxEditor.deleteSelectedBoxes() : this.boxEditor.deleteSelectedBox();
        if (deleted > 0) this.showToast(t('toast.sepDeletedBox', '已删除选中分子框', 'Deleted selected molecule box'), 'info', 1200);
      });

      document.getElementById('btn-sep-toggle-archive')?.addEventListener('click', () => {
        if (curTask) this.archiveTask(curTask.id, !curTask.is_archived);
      });

      document.getElementById('btn-sep-re-recognize')?.addEventListener('click', () => {
        const currentBoxes = this.boxEditor ? this.boxEditor.getBoxes() : (data.boxes || []);
        window.UnifiedWorkbench?.openSeparatorReRecognizeModal?.(this, curTask, currentBoxes);
      });

      document.getElementById('btn-sep-fit')?.addEventListener('click', () => this.boxEditor.fitToScreen());
      document.getElementById('btn-sep-100')?.addEventListener('click', () => this.boxEditor.resetZoom());
      document.getElementById('btn-sep-zoomin')?.addEventListener('click', () => this.boxEditor.zoomIn());
      document.getElementById('btn-sep-zoomout')?.addEventListener('click', () => this.boxEditor.zoomOut());

      if (window.MRI18n) window.MRI18n.applyTranslations(this.el?.stageSeparator || document);
    },
  };

  window.PipelineStageSeparatorModule = PipelineStageSeparatorModule;
})(window);
