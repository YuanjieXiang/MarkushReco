/**
 * MarkushReco Pipeline Annotator - Smart Multi-Mode Right Inspector
 * Handles Dirty Box Banner (State A), Multi-Selection Batch Card (State B),
 * and Single Molecule Quick Metadata + Atom/Superatom Editor + Viewport Swap (State C).
 */
(function (window) {
  'use strict';

  function t(key, zhFb, enFb) {
    const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
    const fb = isEn ? (enFb || zhFb) : zhFb;
    return window.MRI18n ? window.MRI18n.t(key, fb) : fb;
  }

  function computeIoU(b1, b2) {
    if (!Array.isArray(b1) || !Array.isArray(b2) || b1.length < 4 || b2.length < 4) return 0;
    const xA = Math.max(b1[0], b2[0]);
    const yA = Math.max(b1[1], b2[1]);
    const xB = Math.min(b1[2], b2[2]);
    const yB = Math.min(b1[3], b2[3]);
    const inter = Math.max(0, xB - xA) * Math.max(0, yB - yA);
    if (inter <= 0) return 0;
    const area1 = Math.max(1, (b1[2] - b1[0]) * (b1[3] - b1[1]));
    const area2 = Math.max(1, (b2[2] - b2[0]) * (b2[3] - b2[1]));
    return inter / (area1 + area2 - inter);
  }

  const UnifiedInspector = {
    findLinkedMolecule(box, app) {
      if (!box || !app) return { mol: null, molIndex: -1, molecules: [] };
      const task = typeof app.getCurrentTask === 'function' ? app.getCurrentTask() : null;
      const mols = app.stageData?.mol?.molecules || app.taskMolecules?.[task?.id] || (app.currentStage === 'mol' ? app.currentStageData?.molecules : null) || [];
      if (!Array.isArray(mols) || mols.length === 0) return { mol: null, molIndex: -1, molecules: [] };

      let idx = mols.findIndex(m => m && m.mol_id && (m.mol_id === box.mol_id || m.mol_id === box.label));
      if (idx < 0 && Array.isArray(box.bbox)) {
        let bestIoU = 0.5;
        mols.forEach((m, i) => {
          const iou = computeIoU(box.bbox, m?.crop_box || m?.bbox);
          if (iou > bestIoU) { bestIoU = iou; idx = i; }
        });
      }
      if (idx < 0 && typeof box.id === 'number' && box.id >= 0 && box.id < mols.length) {
        idx = box.id;
      }
      return { mol: idx >= 0 ? mols[idx] : null, molIndex: idx, molecules: mols };
    },

    getDirtyBannerHtml(editor, selectedBoxes) {
      const selDirty = (selectedBoxes || []).filter(b => b && b.is_dirty);
      const allDirty = editor && typeof editor.getDirtyBoxes === 'function' ? editor.getDirtyBoxes() : [];
      if (selDirty.length === 0 && allDirty.length === 0) return '';
      return `
        <div class="inspector-dirty-banner" id="inspector-dirty-banner">
          <div>
            <span data-i18n="inspector.dirtyWarning">${t('inspector.dirtyWarning', '当前检测框已移动或调整，识别结果可能已过期', 'Box modified; recognition results may be outdated')}</span>
          </div>
          <div class="inspector-dirty-banner-actions">
            <button type="button" class="btn-dirty-rerecognize" id="btn-inspector-rerecognize-dirty" data-i18n="inspector.reRecognizeNow">
              ${t('inspector.reRecognizeNow', '立即重新识别', 'Re-recognize Now')}
            </button>
          </div>
        </div>
      `;
    },

    bindDirtyBanner(container, editor, selectedBoxes, onReRecognize) {
      const btn = container?.querySelector('#btn-inspector-rerecognize-dirty');
      if (!btn || typeof onReRecognize !== 'function') return;
      btn.addEventListener('click', () => {
        const selDirty = (selectedBoxes || []).filter(b => b && b.is_dirty);
        const allDirty = editor && typeof editor.getDirtyBoxes === 'function' ? editor.getDirtyBoxes() : [];
        const targets = selDirty.length > 0 ? selDirty : (allDirty.length > 0 ? allDirty : selectedBoxes);
        onReRecognize(targets || []);
      });
    },

    renderMultiSelect(container, editor, selectedBoxes, callbacks) {
      if (!container || !Array.isArray(selectedBoxes)) return;
      const cbs = callbacks || {};
      const n = selectedBoxes.length;
      let molCount = 0, tblCount = 0, txtCount = 0;
      selectedBoxes.forEach(b => {
        const cat = b?.category || 'molecule';
        if (cat === 'molecule' || cat === 'mol') molCount++;
        else if (cat === 'table') tblCount++;
        else txtCount++;
      });
      const allLocked = selectedBoxes.every(b => b?.locked || (editor?.isBoxLocked && editor.isBoxLocked(b)));
      const disBatch = allLocked ? 'disabled' : '';
      const isMolExtract = window.app?.pipelineMode === 'mol_extract' || window.app?.currentSession?.mode === 'mol_extract';

      container.innerHTML = `
        ${this.getDirtyBannerHtml(editor, selectedBoxes)}
        <div class="batch-select-card">
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <span style="font-size:13px; font-weight:700; color:var(--text-main);">
              ${t('inspector.batchSelectedTitle', `已选中 ${n} 个检测框`, `${n} Boxes Selected`)}
            </span>
            <button type="button" class="btn btn-secondary btn-xs" id="btn-batch-deselect">${t('inspector.deselect', '取消选择', 'Deselect')}</button>
          </div>
          <div class="batch-cat-badges">
            <span class="batch-cat-pill">${t('inspector.catMol', '分子', 'Molecule')}: <b>${molCount}</b></span>
            ${isMolExtract ? '' : `
            <span class="batch-cat-pill">${t('inspector.catTable', '表格', 'Table')}: <b>${tblCount}</b></span>
            <span class="batch-cat-pill">${t('inspector.catText', '文本', 'Text')}: <b>${txtCount}</b></span>
            `}
          </div>
          <div style="display:flex; gap:6px; flex-wrap:wrap;">
            <button type="button" class="btn btn-primary btn-sm" id="btn-batch-rerecognize" style="flex:1; font-weight:600;" ${disBatch}>
              ${t('inspector.batchReRecognize', '批量重新识别选中框', 'Batch Re-recognize Selected')} (${n})
            </button>
            ${(!isMolExtract && tblCount + txtCount > 0) ? `
            <button type="button" class="btn btn-secondary btn-sm" id="btn-batch-rerecognize-vlm" style="color:var(--accent-blue); font-weight:600;" title="${t('inspector.reRecognizeVlmTip', '使用 MinerU VLM 重新识别选中的文本/表格框', 'Re-recognize selected text/table boxes with MinerU VLM')}" ${disBatch}>
              ${t('inspector.reRecognizeVlmShort', 'VLM重识', 'VLM Re-OCR')}
            </button>` : ''}
          </div>
          <button type="button" class="btn btn-secondary btn-sm" id="btn-batch-toggle-lock">
            ${allLocked ? t('inspector.batchUnlock', '批量解锁选中框', 'Batch Unlock Selected') : t('inspector.batchLock', '批量锁定选中框', 'Batch Lock Selected')}
          </button>
          ${isMolExtract ? '' : `
          <div>
            <div style="font-size:12px; font-weight:600; color:var(--text-muted); margin-bottom:6px;">${t('inspector.batchSetCategory', '批量转换区域类别:', 'Batch Convert Category:')}</div>
            <div class="batch-cat-switcher">
              <button type="button" class="btn btn-secondary btn-xs" data-batch-cat="molecule" ${disBatch}>${t('inspector.setCatMol', '设为分子', 'Set Molecule')}</button>
              <button type="button" class="btn btn-secondary btn-xs" data-batch-cat="table" ${disBatch}>${t('inspector.setCatTable', '设为表格', 'Set Table')}</button>
              <button type="button" class="btn btn-secondary btn-xs" data-batch-cat="text" ${disBatch}>${t('inspector.setCatText', '设为文本', 'Set Text')}</button>
            </div>
          </div>
          `}
          <button type="button" class="btn btn-danger btn-sm" id="btn-batch-delete" ${disBatch}>
            ${t('inspector.batchDelete', '批量删除选中框', 'Batch Delete Selected')} (${n})
          </button>
        </div>
      `;

      this.bindDirtyBanner(container, editor, selectedBoxes, cbs.onReRecognize);
      container.querySelector('#btn-batch-deselect')?.addEventListener('click', () => {
        editor?.setSelectedBoxIds ? editor.setSelectedBoxIds([]) : (editor.selectedBoxId = null);
        editor?.render?.();
        cbs.onDeselect?.();
      });
      container.querySelector('#btn-batch-rerecognize')?.addEventListener('click', () => {
        if (allLocked) return;
        cbs.onReRecognize?.(selectedBoxes.filter(b => !(b?.locked || editor?.isBoxLocked?.(b))), { useVlm: false });
      });
      container.querySelector('#btn-batch-rerecognize-vlm')?.addEventListener('click', () => {
        if (allLocked) return;
        cbs.onReRecognize?.(selectedBoxes.filter(b => !(b?.locked || editor?.isBoxLocked?.(b))), { useVlm: true });
      });
      container.querySelector('#btn-batch-toggle-lock')?.addEventListener('click', () => {
        const nextLock = !allLocked;
        selectedBoxes.forEach(b => {
          if (b) {
            b.locked = nextLock;
            const linked = this.findLinkedMolecule(b, window.app);
            if (linked.mol) linked.mol.locked = nextLock;
          }
        });
        editor?.render?.();
        this.renderMultiSelect(container, editor, selectedBoxes, callbacks);
      });
      container.querySelectorAll('[data-batch-cat]').forEach(btn => {
        btn.addEventListener('click', () => {
          if (allLocked) return;
          const cat = btn.getAttribute('data-batch-cat');
          editor?.pushHistory?.();
          selectedBoxes.forEach(b => {
            if (b && !(b.locked || editor?.isBoxLocked?.(b))) {
              b.category = cat;
              window.UnifiedWorkbench?.normalizeBoxCategoryLabel?.(b, cat);
              if (editor?.syncBoxDirty) editor.syncBoxDirty(b);
              else b.is_dirty = true;
            }
          });
          editor?.render?.();
          cbs.onCategoryChange?.(selectedBoxes, cat);
          this.renderMultiSelect(container, editor, selectedBoxes, callbacks);
        });
      });
      container.querySelector('#btn-batch-delete')?.addEventListener('click', () => {
        if (allLocked) return;
        if (editor?.deleteSelectedBoxes) editor.deleteSelectedBoxes();
        else if (editor?.deleteSelectedBox) editor.deleteSelectedBox();
        cbs.onDelete?.(selectedBoxes);
      });
    },

    renderMoleculeInspector(container, box, app, editor, callbacks) {
      if (!container || !box) return;
      const cbs = callbacks || {};
      const { mol, molIndex } = this.findLinkedMolecule(box, app);
      const bbox = (box.bbox || [0, 0, 0, 0]).map(v => Math.round(v));
      const molStageReady = Boolean(app?.stageData?.mol && Array.isArray(app.stageData.mol.molecules));
      const smilesVal = molStageReady ? (mol?.cxsmiles || mol?.smiles || box.cxsmiles || box.smiles || '') : '';
      const smilesPlaceholder = molStageReady
        ? t('stage.mol.noMol', '无分子结构', 'No SMILES available')
        : t('stage.mol.pendingInfer', '⏳ 该分子结构正在等待推理或推理中...', '⏳ Molecule inference pending / running...');
      const isLocked = !!(box.locked || (editor?.isBoxLocked && editor.isBoxLocked(box)));
      const disAttr = isLocked ? 'disabled' : '';

      const basicPropsHtml = window.StageSeparatorInspector?.getEntityBasicPropsHtml
        ? window.StageSeparatorInspector.getEntityBasicPropsHtml(box, editor)
        : '';

      const bw = Math.max(1, bbox[2] - bbox[0]);
      const bh = Math.max(1, bbox[3] - bbox[1]);

      container.innerHTML = `
        ${this.getDirtyBannerHtml(editor, [box])}
        ${basicPropsHtml}
        <div class="mol-quick-inspector" style="display:flex; flex-direction:column; gap:8px;">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:2px; gap:6px; flex-wrap:wrap;">
            <span class="font-mono" style="font-size:11.5px; font-weight:600; color:var(--text-muted);">Molecule #${box.id ?? 0} [${bbox.join(', ')}]</span>
            <div style="display:flex; gap:4px; align-items:center;">
              <button type="button" class="btn btn-secondary btn-xs ${isLocked ? 'active' : ''}" id="btn-mol-box-lock">${isLocked ? t('inspector.unlockBox', '解锁', 'Unlock') : t('inspector.lockBox', '锁定', 'Lock')}</button>
              <button type="button" class="btn btn-secondary btn-xs" id="btn-mol-box-rerecognize" ${disAttr}>${t('inspector.reRecognizeShort', '重识', 'Re-run')}</button>
              <button type="button" class="btn btn-secondary btn-xs" id="btn-mol-box-delete" style="color:var(--accent-red);" ${disAttr}>${t('common.delete', '删除', 'Delete')}</button>
              <button type="button" class="btn btn-primary btn-xs btn-edit-topology" id="btn-enter-mol-topology" title="${t('inspector.enterTopologyTip', '进入分子拓扑精修 (双击分子框)', 'Edit 2D Graph Topology (Double-Click)')}" style="display:inline-flex; align-items:center; font-weight:600;">
                <span>${t('inspector.editTopology', '精修', 'Edit')}</span>
              </button>
            </div>
          </div>
          <div>
            <label style="font-size:11.5px; font-weight:600; color:var(--text-muted); display:block; margin-bottom:3px;">${t('inspector.molLabel', '化学标签 (Label):', 'Label / Numeral:')}</label>
            <input type="text" id="inspector-mol-label" class="form-input font-mono" value="${box.label || ''}" placeholder="${t('inspector.molLabelPlaceholder', '选填，如 1a, 2b...', 'Optional, e.g. 1a, 2b...')}" style="width:100%; padding:3px 7px; font-size:12px;" ${disAttr}>
          </div>
          <div>
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:3px;">
              <span style="font-size:11.5px; color:var(--text-muted); font-weight:600;">SMILES / CXSMILES (${t('inspector.readOnly', '只读自动同步', 'Read-only Auto-sync')}):</span>
              <button type="button" class="btn btn-secondary btn-xs" id="btn-copy-inspector-smiles" style="padding:1px 6px; font-size:11px;">${t('stage.mol.copySmiles', '复制', 'Copy')}</button>
            </div>
            <textarea id="inspector-mol-cxsmiles" class="cxsmiles-readonly-box font-mono" readonly placeholder="${smilesPlaceholder}" style="min-height:48px; max-height:80px; font-size:11.5px; padding:4px 6px;">${smilesVal}</textarea>
          </div>

          <div class="inspector-card inspector-sub-accordion" data-accordion-id="mol-crop-preview" style="background:var(--bg-card); border:1px solid var(--border-color); border-radius:6px; overflow:hidden;">
            <div class="accordion-header" style="display:flex; justify-content:space-between; align-items:center; padding:6px 10px; cursor:pointer;">
              <div style="display:flex; align-items:center; gap:6px;">
                <span class="accordion-arrow">▼</span>
                <span style="font-size:12px; font-weight:700; color:var(--text-main);">${t('inspector.cropPreviewTitle', '原图切片缩略', 'Original Crop Preview')}</span>
              </div>
              <div style="display:flex; align-items:center; gap:6px;">
                <span class="font-mono preview-zoom-badge" id="inspector-crop-zoom-badge" style="font-size:11px; color:var(--text-dim); cursor:pointer;" title="${t('common.doubleClickReset', '双击复位', 'Double-click to reset')}">100%</span>
                <button type="button" class="btn-icon-xs btn-crop-action" id="btn-crop-peek-bg" title="${t('inspector.peekBgTip', '透视原图 (查看无标注原图 / 快捷键 Alt)', 'Peek Original Image (Alt)')}" style="padding:1px 4px; font-size:11px; line-height:1; color:var(--text-muted); cursor:pointer;">👁</button>
                <button type="button" class="btn-icon-xs btn-crop-action" id="btn-crop-jump-topology" title="${t('inspector.enterTopologyTip', '进入分子拓扑精修', 'Edit Graph Topology')}" style="padding:1px 4px; font-size:11px; line-height:1; color:var(--text-muted); cursor:pointer;">✎</button>
              </div>
            </div>
            <div class="accordion-body mol-crop-preview-body">
              <canvas id="inspector-mol-crop-canvas"></canvas>
            </div>
          </div>
        </div>
      `;

      window.StageSeparatorInspector?.bindEntityBasicPropsEvents?.(container, box, editor, app, (updatedBox) => {
        cbs.onUpdate?.(updatedBox);
      });
      this.bindDirtyBanner(container, editor, [box], cbs.onReRecognize);
      this._bindMoleculeInspectorEvents(container, box, mol, molIndex, app, editor, cbs);
      if (window.InspectorDockManager) window.InspectorDockManager.bindSubAccordions(container);
    },

    renderMoleculeCropPreview(canvas, box, editor, mol, zoomBadgeEl, peekBtnEl) {
      if (!canvas || !box || !editor) return;
      const img = editor.image;
      const bbox = box.bbox;
      if (!img || !Array.isArray(bbox) || bbox.length < 4) {
        canvas.style.display = 'none';
        return;
      }
      const x1 = Math.max(0, Math.round(bbox[0]));
      const y1 = Math.max(0, Math.round(bbox[1]));
      const x2 = Math.min(img.naturalWidth || img.width || bbox[2], Math.round(bbox[2]));
      const y2 = Math.min(img.naturalHeight || img.height || bbox[3], Math.round(bbox[3]));
      const bw = Math.max(1, x2 - x1);
      const bh = Math.max(1, y2 - y1);

      if (!canvas._cropState) {
        canvas._cropState = { zoom: 1.0, panX: 0, panY: 0, isPeeking: false };
      }
      const st = canvas._cropState;

      const updateBadge = () => {
        if (zoomBadgeEl) zoomBadgeEl.textContent = `${Math.round(st.zoom * 100)}%`;
        if (peekBtnEl) peekBtnEl.classList.toggle('active', !!st.isPeeking);
      };

      const clampPan = () => {
        const maxPanX = (bw * st.zoom - bw) / 2;
        const maxPanY = (bh * st.zoom - bh) / 2;
        st.panX = Math.max(-maxPanX, Math.min(maxPanX, st.panX));
        st.panY = Math.max(-maxPanY, Math.min(maxPanY, st.panY));
      };

      const draw = () => {
        canvas.width = bw;
        canvas.height = bh;
        const ctx = canvas.getContext('2d');
        if (!ctx) return;
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';
        ctx.clearRect(0, 0, bw, bh);

        ctx.save();
        ctx.translate(bw / 2, bh / 2);
        ctx.scale(st.zoom, st.zoom);
        ctx.translate(-bw / 2 + st.panX, -bh / 2 + st.panY);

        try {
          ctx.drawImage(img, x1, y1, bw, bh, 0, 0, bw, bh);
        } catch (e) {
          console.warn('Crop drawImage error:', e);
        }

        if (!st.isPeeking && mol && Array.isArray(mol.atoms) && mol.atoms.length > 0 && window.MolRenderer) {
          const needsOffset = mol.atoms.some(a => a && a.x > bw * 1.5);
          const ox = needsOffset ? x1 : 0;
          const oy = needsOffset ? y1 : 0;
          const localAtoms = mol.atoms.map(a => ({ ...a, x: (a?.x ?? 0) - ox, y: (a?.y ?? 0) - oy }));
          const fakeEd = {
            atoms: localAtoms,
            bonds: mol.bonds || [],
            brackets: mol.brackets || [],
            selectedAtoms: new Set(),
            selectedBonds: new Set(),
            hoverAtomIdx: null,
            hoverBondIdx: null,
            selectedBracket: null,
            hoverBracketIdx: null,
            diffHighlightEnabled: false,
            invalidAtomIndices: new Set()
          };
          if (window.MolRenderer.drawBonds) window.MolRenderer.drawBonds(ctx, 1.8, fakeEd);
          if (window.MolRenderer.drawAtoms) window.MolRenderer.drawAtoms(ctx, 2.5, fakeEd);
          if (window.MolBrackets?.drawBrackets && Array.isArray(mol.brackets) && mol.brackets.length > 0) {
            window.MolBrackets.drawBrackets(ctx, 1.8, fakeEd);
          }
        }
        ctx.restore();
        updateBadge();
      };

      if (!canvas._listenersBound) {
        canvas._listenersBound = true;
        canvas.addEventListener('wheel', (e) => {
          e.preventDefault();
          e.stopPropagation();
          const factor = e.deltaY < 0 ? 1.2 : (1 / 1.2);
          st.zoom = Math.min(8.0, Math.max(1.0, st.zoom * factor));
          if (st.zoom <= 1.02) { st.zoom = 1.0; st.panX = 0; st.panY = 0; }
          clampPan();
          draw();
        }, { passive: false });

        let isDragging = false, dragStart = { x: 0, y: 0, origX: 0, origY: 0 };
        canvas.addEventListener('mousedown', (e) => {
          if (e.button !== 0) return;
          isDragging = true;
          dragStart = { x: e.clientX, y: e.clientY, origX: st.panX, origY: st.panY };
          canvas.style.cursor = 'grabbing';
          const onMove = (mv) => {
            if (!isDragging || st.zoom <= 1.0) return;
            const dx = (mv.clientX - dragStart.x) / st.zoom;
            const dy = (mv.clientY - dragStart.y) / st.zoom;
            st.panX = dragStart.origX + dx;
            st.panY = dragStart.origY + dy;
            clampPan();
            draw();
          };
          const onUp = () => {
            isDragging = false;
            canvas.style.cursor = st.zoom > 1.0 ? 'grab' : 'default';
            window.removeEventListener('mousemove', onMove);
            window.removeEventListener('mouseup', onUp);
          };
          window.addEventListener('mousemove', onMove);
          window.addEventListener('mouseup', onUp);
        });

        canvas.addEventListener('dblclick', () => {
          st.zoom = 1.0; st.panX = 0; st.panY = 0;
          clampPan();
          draw();
        });
      }

      if (img.complete) draw();
      else img.addEventListener('load', draw, { once: true });
    },

    _bindMoleculeInspectorEvents(container, box, mol, molIndex, app, editor, cbs) {
      const isLocked = !!(box.locked || (editor?.isBoxLocked && editor.isBoxLocked(box)));
      const persistMolData = async () => {
        const taskId = app?.getCurrentTask?.()?.id || app?.state?.currentTaskId;
        const molList = app?.stageData?.mol?.molecules || app?.taskMolecules?.[taskId];
        if (taskId && Array.isArray(molList)) {
          await app?.autoSaveStageIfEnabled?.(taskId, 'mol', { molecules: molList });
        }
        if (taskId && editor?.getBoxes) {
          const st = app?.currentStage === 'separator' ? 'separator' : 'doc';
          const payload = st === 'separator' ? { boxes: editor.getBoxes() } : { regions: editor.getBoxes() };
          await app?.autoSaveStageIfEnabled?.(taskId, st, payload);
        }
      };

      const canvas = container.querySelector('#inspector-mol-crop-canvas');
      const zoomBadge = container.querySelector('#inspector-crop-zoom-badge');
      const peekBtn = container.querySelector('#btn-crop-peek-bg');

      this.renderMoleculeCropPreview(canvas, box, editor, mol, zoomBadge, peekBtn);

      zoomBadge?.addEventListener('click', (e) => {
        e.stopPropagation();
        if (canvas?._cropState) {
          canvas._cropState.zoom = 1.0;
          canvas._cropState.panX = 0;
          canvas._cropState.panY = 0;
          this.renderMoleculeCropPreview(canvas, box, editor, mol, zoomBadge, peekBtn);
        }
      });

      if (peekBtn) {
        const togglePeek = (forced) => {
          if (!canvas?._cropState) return;
          canvas._cropState.isPeeking = (typeof forced === 'boolean') ? forced : !canvas._cropState.isPeeking;
          this.renderMoleculeCropPreview(canvas, box, editor, mol, zoomBadge, peekBtn);
        };
        peekBtn.addEventListener('click', (e) => { e.stopPropagation(); togglePeek(); });
        peekBtn.addEventListener('mousedown', (e) => { e.stopPropagation(); e.preventDefault(); togglePeek(true); });
        window.addEventListener('mouseup', () => { if (canvas?._cropState?.isPeeking) togglePeek(false); }, { once: true });
      }

      container.querySelector('#btn-crop-jump-topology')?.addEventListener('click', (e) => {
        e.stopPropagation();
        e.preventDefault();
        const acc = container.querySelector('.inspector-sub-accordion[data-accordion-id="mol-crop-preview"]');
        if (acc) {
          acc.classList.remove('collapsed');
          try {
            const saved = JSON.parse(localStorage.getItem('mri_sub_accordions_v1') || '{}');
            delete saved['mol-crop-preview'];
            localStorage.setItem('mri_sub_accordions_v1', JSON.stringify(saved));
          } catch (err) {}
        }
        window.UnifiedWorkbench?.openMolTopologyEditor(app, box, molIndex);
      });

      container.querySelector('#inspector-mol-label')?.addEventListener('change', async (e) => {
        if (isLocked) return;
        const val = e.target.value.trim();
        box.label = val;
        if (mol) mol.label = val;
        editor?.render?.();
        cbs.onUpdate?.(box);
        await persistMolData();
      });

      container.querySelector('#btn-copy-inspector-smiles')?.addEventListener('click', () => {
        const val = container.querySelector('#inspector-mol-cxsmiles')?.value || '';
        if (val && navigator.clipboard) navigator.clipboard.writeText(val);
        app?.showToast?.(t('toast.copiedSmiles', '已复制 SMILES 到剪贴板', 'Copied SMILES to clipboard'), 'success', 1200);
      });

      container.querySelector('#btn-mol-box-lock')?.addEventListener('click', () => {
        window.UnifiedWorkbench?.setEntityLock?.(app, box);
        this.renderMoleculeInspector(container, box, app, editor, cbs);
      });

      container.querySelector('#btn-mol-box-rerecognize')?.addEventListener('click', () => {
        if (isLocked) return;
        cbs.onReRecognize?.([box]);
      });
      container.querySelector('#btn-mol-box-delete')?.addEventListener('click', () => {
        if (isLocked) return;
        const deleted = editor?.deleteSelectedBoxes ? editor.deleteSelectedBoxes() : (editor?.deleteSelectedBox ? editor.deleteSelectedBox() : 0);
        if (deleted > 0) cbs.onDelete?.([box]);
      });

      container.querySelector('#btn-enter-mol-topology')?.addEventListener('click', () => {
        window.UnifiedWorkbench?.openMolTopologyEditor(app, box, molIndex);
      });
    }
  };

  window.UnifiedInspector = UnifiedInspector;
})(window);
