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
    const inter = Math.max(0, Math.min(b1[2], b2[2]) - Math.max(b1[0], b2[0])) * Math.max(0, Math.min(b1[3], b2[3]) - Math.max(b1[1], b2[1]));
    if (inter <= 0) return 0;
    return inter / (Math.max(1, (b1[2] - b1[0]) * (b1[3] - b1[1])) + Math.max(1, (b2[2] - b2[0]) * (b2[3] - b2[1])) - inter);
  }

  const UnifiedInspector = {
    findLinkedMolecule(box, app) {
      if (!box || !app) return { mol: null, molIndex: -1, molecules: [] };
      const task = typeof app.getCurrentTask === 'function' ? app.getCurrentTask() : null;
      const mols = app.stageData?.mol?.molecules || app.taskMolecules?.[task?.id] || (app.currentStage === 'mol' ? app.currentStageData?.molecules : null) || [];
      if (!Array.isArray(mols) || mols.length === 0) return { mol: null, molIndex: -1, molecules: [] };

      let idx = box.crop_path ? mols.findIndex(m => m?.crop_path === box.crop_path) : -1;
      if (idx < 0 && Array.isArray(box.bbox)) {
        let bestIoU = 0.4;
        mols.forEach((m, i) => { const iou = computeIoU(box.bbox, m?.crop_box || m?.bbox); if (iou > bestIoU) { bestIoU = iou; idx = i; } });
      }
      if (idx < 0 && (box.mol_id || box.label)) {
        const tid = box.mol_id || box.label;
        const cands = mols.map((m, i) => (m && (m.mol_id === tid || m.label === tid)) ? i : -1).filter(i => i >= 0);
        if (cands.length === 1) idx = cands[0];
        else if (cands.length > 1) {
          let maxIou = -1;
          cands.forEach(ci => { const iou = computeIoU(box.bbox, mols[ci]?.crop_box || mols[ci]?.bbox); if (iou > maxIou) { maxIou = iou; idx = ci; } });
        }
      }
      if (idx < 0 && typeof box.id === 'number' && box.id >= 0 && box.id < mols.length) idx = box.id;
      return { mol: idx >= 0 ? mols[idx] : null, molIndex: idx, molecules: mols };
    },

    getDirtyBannerHtml(editor, selectedBoxes) {
      const selDirty = (selectedBoxes || []).filter(b => b && b.is_dirty);
      const allDirty = editor && typeof editor.getDirtyBoxes === 'function' ? editor.getDirtyBoxes() : [];
      if (selDirty.length === 0 && allDirty.length === 0) return '';
      return `<div class="inspector-dirty-banner" id="inspector-dirty-banner"><div><span data-i18n="inspector.dirtyWarning">${t('inspector.dirtyWarning', '当前检测框已移动或调整，识别结果可能已过期', 'Box modified; recognition results may be outdated')}</span></div><div class="inspector-dirty-banner-actions"><button type="button" class="btn-dirty-rerecognize" id="btn-inspector-rerecognize-dirty" data-i18n="inspector.reRecognizeNow">${t('inspector.reRecognizeNow', '立即重新识别', 'Re-recognize Now')}</button></div></div>`;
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
                <button type="button" class="btn-icon-xs btn-crop-action" id="btn-crop-fit-mode" title="${t('inspector.fitModeTip', '切换铺满/适应', 'Toggle Cover / Contain')}" style="padding:1px 4px; font-size:11px; line-height:1; color:var(--text-muted); cursor:pointer;">⤢</button>
                <button type="button" class="btn-icon-xs btn-crop-action" id="btn-crop-peek-bg" title="${t('inspector.peekBgTip', '透视原图 (查看无标注原图 / 快捷键 Alt)', 'Peek Original Image (Alt)')}" style="padding:1px 4px; font-size:11px; line-height:1; color:var(--text-muted); cursor:pointer;">👁</button>
                <button type="button" class="btn-icon-xs btn-crop-action" id="btn-crop-jump-topology" title="${t('inspector.enterTopologyTip', '进入分子拓扑精修', 'Edit Graph Topology')}" style="padding:1px 4px; font-size:11px; line-height:1; color:var(--text-muted); cursor:pointer;">✎</button>
              </div>
            </div>
            <div class="accordion-body mol-crop-preview-body" style="padding:0 !important; margin:0 !important; border:0; overflow:hidden;">
              <canvas id="inspector-mol-crop-canvas" style="display:block; width:100%; height:100%; margin:0; padding:0; border:none; border-radius:0; box-shadow:none;"></canvas>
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

    renderMoleculeCropPreview(canvas, box, editor, mol, zoomBadgeEl, peekBtnEl, fitBtnEl) {
      if (!canvas || !box) return;
      const molBox = mol?.crop_box || mol?.bbox || box.bbox;
      if (!Array.isArray(molBox) || molBox.length < 4) { canvas.style.display = 'none'; return; }
      canvas.style.display = 'block';

      const bx1 = Math.max(0, Math.round(molBox[0])), by1 = Math.max(0, Math.round(molBox[1]));
      const bx2 = Math.max(bx1 + 1, Math.round(molBox[2])), by2 = Math.max(by1 + 1, Math.round(molBox[3]));
      const molW = Math.max(1, bx2 - bx1), molH = Math.max(1, by2 - by1);

      if (!canvas._cropState) canvas._cropState = { zoom: 1.0, panX: 0, panY: 0, isPeeking: false, fitMode: 'contain' };
      const st = canvas._cropState;

      const updateBadge = () => {
        if (zoomBadgeEl) zoomBadgeEl.textContent = `${Math.round(st.zoom * 100)}%`;
        if (peekBtnEl) peekBtnEl.classList.toggle('active', !!st.isPeeking);
        if (fitBtnEl) {
          fitBtnEl.textContent = st.fitMode === 'cover' ? '⊡' : '⤢';
          fitBtnEl.classList.toggle('active', st.fitMode === 'cover');
        }
      };

      const drawWithImage = (loadedImg, isCropOnly) => {
        const cw = canvas.parentElement?.clientWidth || canvas.clientWidth || 280;
        const ch = canvas.parentElement?.clientHeight || canvas.clientHeight || 180;
        canvas.width = cw; canvas.height = ch;
        const ctx = canvas.getContext('2d');
        if (!ctx) return;

        const isLight = document.body.classList.contains('theme-light');
        ctx.fillStyle = isLight ? '#e6ebf2' : '#181b22';
        ctx.fillRect(0, 0, cw, ch);

        const nw = isCropOnly ? (loadedImg.naturalWidth || molW) : molW;
        const nh = isCropOnly ? (loadedImg.naturalHeight || molH) : molH;
        const sx = isCropOnly ? 0 : bx1, sy = isCropOnly ? 0 : by1;
        const isCover = st.fitMode === 'cover';
        const baseScale = isCover ? Math.max(cw / nw, ch / nh) : Math.min(cw / nw, ch / nh);
        const dw = nw * baseScale, dh = nh * baseScale;
        const ox = (cw - dw) / 2, oy = (ch - dh) / 2;

        const maxPanX = Math.max(0, (dw * st.zoom - cw) / 2) + cw * 0.45;
        const maxPanY = Math.max(0, (dh * st.zoom - ch) / 2) + ch * 0.45;
        st.panX = Math.max(-maxPanX, Math.min(maxPanX, st.panX));
        st.panY = Math.max(-maxPanY, Math.min(maxPanY, st.panY));

        ctx.save();
        ctx.translate(cw / 2, ch / 2);
        ctx.scale(st.zoom, st.zoom);
        ctx.translate(-cw / 2 + st.panX, -ch / 2 + st.panY);
        ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';

        try {
          ctx.drawImage(loadedImg, sx, sy, nw, nh, ox, oy, dw, dh);
        } catch (_) {}

        if (!st.isPeeking && mol && Array.isArray(mol.atoms) && mol.atoms.length > 0 && window.MolRenderer) {
          const atomScaleX = (molW > 0) ? (nw / molW) : 1.0;
          const atomScaleY = (molH > 0) ? (nh / molH) : 1.0;

          ctx.save();
          ctx.translate(ox, oy);
          ctx.scale(baseScale * atomScaleX, baseScale * atomScaleY);

          const effScale = baseScale * Math.min(atomScaleX, atomScaleY) * st.zoom;
          const fontBoost = Math.max(1.0, Math.pow(st.zoom, 0.45));
          const renderScale = effScale / (1.4 * fontBoost);

          const fakeAtoms = (mol.atoms || []).map(a => {
            const ax = (a.x <= 1.0 && molW > 1.0) ? (a.x * molW) : a.x;
            const ay = (a.y <= 1.0 && molH > 1.0) ? (a.y * molH) : a.y;
            return { ...a, x: ax, y: ay };
          });
          const normalizedBonds = (mol.bonds || []).map(b => Array.isArray(b) ? b : [parseInt(b.u ?? b.atom1 ?? 0) || 0, parseInt(b.v ?? b.atom2 ?? 1) || 0, parseInt(b.type ?? b.order ?? 1) || 1, !!b.is_human]);
          const fakeEd = {
            atoms: fakeAtoms, bonds: normalizedBonds, brackets: mol.brackets || [], position_variations: mol.position_variations || [],
            selectedAtoms: new Set(), selectedBonds: new Set(), hoverAtomIdx: null, hoverBondIdx: null, selectedBracket: null, hoverBracketIdx: null, diffHighlightEnabled: false, invalidAtomIndices: new Set()
          };
          if (window.MolBrackets?.drawBrackets && mol.brackets?.length > 0) window.MolBrackets.drawBrackets(ctx, renderScale, fakeEd);
          if (window.MolRenderer?.drawBonds) window.MolRenderer.drawBonds(ctx, renderScale, fakeEd);
          if (window.MolRenderer?.drawPositionVariations) window.MolRenderer.drawPositionVariations(ctx, renderScale, fakeEd);
          if (window.MolRenderer?.drawAtoms) window.MolRenderer.drawAtoms(ctx, renderScale, fakeEd);
          ctx.restore();
        }
        ctx.restore();
        updateBadge();
      };

      const loadImageAndDraw = () => {
        const taskImg = (window.app && typeof window.app.getCurrentTask === 'function') ? window.app.getCurrentTask()?.image_path : null;
        const cropPath = box.crop_path || mol?.crop_path;
        const hasDedicatedCrop = Boolean(cropPath && cropPath !== taskImg);

        const tryFullFallback = () => {
          const fullImg = editor?.image;
          if (fullImg?.complete && fullImg.naturalWidth > 0) drawWithImage(fullImg, false);
          else if (fullImg) fullImg.addEventListener('load', () => drawWithImage(fullImg, false), { once: true });
        };

        if (hasDedicatedCrop && window.API?.getImageUrl) {
          const cropImg = new Image();
          cropImg.onload = () => drawWithImage(cropImg, true);
          cropImg.onerror = () => tryFullFallback();
          cropImg.src = window.API.getImageUrl(cropPath);
          return;
        }
        tryFullFallback();
      };

      if (!canvas._listenersBound) {
        canvas._listenersBound = true;
        canvas.addEventListener('wheel', (e) => {
          e.preventDefault(); e.stopPropagation();
          const factor = e.deltaY < 0 ? 1.2 : (1 / 1.2);
          st.zoom = Math.min(10.0, Math.max(1.0, st.zoom * factor));
          if (st.zoom <= 1.02) { st.zoom = 1.0; st.panX = 0; st.panY = 0; }
          loadImageAndDraw();
        }, { passive: false });

        let isDragging = false, dragStart = { x: 0, y: 0, origX: 0, origY: 0 };
        canvas.addEventListener('mousedown', (e) => {
          if (e.button !== 0) return;
          isDragging = true;
          dragStart = { x: e.clientX, y: e.clientY, origX: st.panX, origY: st.panY };
          canvas.style.cursor = 'grabbing';
          const onMove = (mv) => {
            if (!isDragging || (st.zoom <= 1.0 && st.fitMode !== 'cover')) return;
            st.panX = dragStart.origX + (mv.clientX - dragStart.x) / st.zoom;
            st.panY = dragStart.origY + (mv.clientY - dragStart.y) / st.zoom;
            loadImageAndDraw();
          };
          const onUp = () => {
            isDragging = false;
            canvas.style.cursor = (st.zoom > 1.0 || st.fitMode === 'cover') ? 'grab' : 'default';
            window.removeEventListener('mousemove', onMove);
            window.removeEventListener('mouseup', onUp);
          };
          window.addEventListener('mousemove', onMove);
          window.addEventListener('mouseup', onUp);
        });

        canvas.addEventListener('dblclick', () => {
          st.zoom = 1.0; st.panX = 0; st.panY = 0;
          loadImageAndDraw();
        });
      }

      loadImageAndDraw();
    },

    _bindMoleculeInspectorEvents(container, box, mol, molIndex, app, editor, cbs) {
      const isLocked = !!(box.locked || (editor?.isBoxLocked && editor.isBoxLocked(box)));
      const persistMolData = async () => {
        const taskId = app?.getCurrentTask?.()?.id || app?.state?.currentTaskId;
        const molList = app?.stageData?.mol?.molecules || app?.taskMolecules?.[taskId];
        if (taskId && Array.isArray(molList)) await app?.autoSaveStageIfEnabled?.(taskId, 'mol', { molecules: molList });
        if (taskId && editor?.getBoxes) {
          const st = app?.currentStage === 'separator' ? 'separator' : 'doc';
          await app?.autoSaveStageIfEnabled?.(taskId, st, st === 'separator' ? { boxes: editor.getBoxes() } : { regions: editor.getBoxes() });
        }
      };

      const canvas = container.querySelector('#inspector-mol-crop-canvas');
      const zoomBadge = container.querySelector('#inspector-crop-zoom-badge');
      const peekBtn = container.querySelector('#btn-crop-peek-bg');
      const fitBtn = container.querySelector('#btn-crop-fit-mode');
      const refreshCrop = () => this.renderMoleculeCropPreview(canvas, box, editor, mol, zoomBadge, peekBtn, fitBtn);

      refreshCrop();

      zoomBadge?.addEventListener('click', (e) => {
        e.stopPropagation();
        if (canvas?._cropState) { canvas._cropState.zoom = 1.0; canvas._cropState.panX = 0; canvas._cropState.panY = 0; refreshCrop(); }
      });
      fitBtn?.addEventListener('click', (e) => {
        e.stopPropagation();
        if (canvas?._cropState) {
          canvas._cropState.fitMode = canvas._cropState.fitMode === 'cover' ? 'contain' : 'cover';
          canvas._cropState.zoom = 1.0; canvas._cropState.panX = 0; canvas._cropState.panY = 0;
          refreshCrop();
        }
      });

      if (peekBtn) {
        const togglePeek = (forced) => {
          if (!canvas?._cropState) return;
          canvas._cropState.isPeeking = (typeof forced === 'boolean') ? forced : !canvas._cropState.isPeeking;
          this.renderMoleculeCropPreview(canvas, box, editor, mol, zoomBadge, peekBtn, fitBtn);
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
      container.querySelector('#btn-mol-box-rerecognize')?.addEventListener('click', () => { if (!isLocked) cbs.onReRecognize?.([box]); });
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
