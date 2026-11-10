/**
 * MarkushReco Pipeline Annotator - IDE Unified Workbench Coordinator
 * Manages Split Sash Resizing, Targeted Single/Batch Re-Recognition,
 * Lock-All Toggle, Dirty Box Warning Badge & Pre-Save Guard, and Viewport Swap.
 */
(function (window) {
  'use strict';

  function t(key, zhFb, enFb) {
    const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
    const fb = isEn ? (enFb || zhFb) : zhFb;
    return window.MRI18n ? window.MRI18n.t(key, fb) : fb;
  }

  function resolveApp(candidate) {
    if (candidate && typeof candidate.switchStage === 'function') return candidate;
    return window.app || window.App || window.pipelineApp || null;
  }

  const UnifiedWorkbench = {
    initSplitResizer(stageOrSashEl, paneEl, getEditor) {
      let sashEl = stageOrSashEl;
      let targetPane = paneEl;
      if (stageOrSashEl && !stageOrSashEl.classList?.contains('ide-split-sash')) {
        sashEl = stageOrSashEl.querySelector?.('.ide-split-sash') || document.getElementById('ide-split-sash-main');
        targetPane = targetPane || stageOrSashEl.querySelector?.('.inspector-pane, .split-pane-right') || document.getElementById('sidebar-right');
      }
      if (!sashEl || !targetPane || sashEl._sashBound) return;
      sashEl._sashBound = true;
      sashEl.addEventListener('mousedown', (e) => {
        e.preventDefault();
        sashEl.classList.add('dragging');
        const startX = e.clientX;
        const startW = targetPane.getBoundingClientRect().width || 360;
        const maxW = Math.floor(window.innerWidth * 0.65);

        const onMove = (mv) => {
          const delta = startX - mv.clientX;
          const nextW = Math.max(280, Math.min(maxW, Math.round(startW + delta)));
          targetPane.style.width = `${nextW}px`;
          targetPane.style.minWidth = `${nextW}px`;
          targetPane.style.flex = `0 0 ${nextW}px`;
          const app = resolveApp();
          const ed = typeof getEditor === 'function' ? getEditor() : (getEditor || app?.docBoxEditor || app?.boxEditor);
          if (ed) {
            if (typeof ed._resizeCanvas === 'function') ed._resizeCanvas();
            if (typeof ed.render === 'function') ed.render();
          }
          window.dispatchEvent(new CustomEvent('mri:sidebar-resize'));
        };

        const onUp = () => {
          sashEl.classList.remove('dragging');
          window.removeEventListener('mousemove', onMove);
          window.removeEventListener('mouseup', onUp);
          const app = resolveApp();
          const ed = typeof getEditor === 'function' ? getEditor() : (getEditor || app?.docBoxEditor || app?.boxEditor);
          if (ed && typeof ed.render === 'function') ed.render();
          window.dispatchEvent(new CustomEvent('mri:sidebar-resize'));
        };

        window.addEventListener('mousemove', onMove);
        window.addEventListener('mouseup', onUp);
      });
    },

    autoExpandForTable(paneEl, editor, isTable) {
      if (!paneEl || !isTable || paneEl.classList.contains('collapsed')) return;
      const curW = paneEl.getBoundingClientRect().width || 0;
      if (curW > 0 && curW < 480) {
        const targetW = Math.min(480, Math.floor(window.innerWidth * 0.6));
        paneEl.style.width = `${targetW}px`;
        paneEl.style.minWidth = `${targetW}px`;
        paneEl.style.flex = `0 0 ${targetW}px`;
        if (editor) {
          if (typeof editor._resizeCanvas === 'function') editor._resizeCanvas();
          if (typeof editor.render === 'function') editor.render();
        }
      }
    },

    syncMoleculesToBoxes(appOrBoxes, maybeBoxes) {
      const app = Array.isArray(appOrBoxes) ? resolveApp() : resolveApp(appOrBoxes);
      const boxes = Array.isArray(appOrBoxes) ? appOrBoxes : maybeBoxes;
      if (!app || !Array.isArray(boxes) || !window.UnifiedInspector) return;
      const molStageReady = Boolean(app.stageData?.mol && Array.isArray(app.stageData.mol.molecules));
      boxes.forEach(b => {
        if (!b) return;
        const isMol = !b.category || b.category === 'molecule' || b.category === 'mol' || app.currentStage === 'separator';
        if (!isMol) return;
        const { mol } = window.UnifiedInspector.findLinkedMolecule(b, app);
        if (!molStageReady) {
          b.smiles = '';
          b.cxsmiles = '';
          b.text = '';
          if (mol && mol.crop_path && !b.crop_path) b.crop_path = mol.crop_path;
          return;
        }
        if (mol) {
          let hasAp = false;
          if (Array.isArray(mol.atoms)) {
            mol.atoms.forEach(a => {
              if (!a) return;
              const s = String(a.symbol || '').trim();
              const l = String(a.label || '').trim();
              if (s === '*' && (!l || l === '*' || l === '[*]' || /^_?AP\d*$/i.test(l))) {
                a.label = '_AP';
                hasAp = true;
              }
            });
          }
          if (hasAp && !mol.is_scaffold && mol.role !== 'scaffold') {
            mol.role = 'substituent';
          }
          b.mol_id = mol.mol_id || b.mol_id || b.label;
          b.smiles = mol.smiles || b.smiles || '';
          b.cxsmiles = mol.cxsmiles || mol.smiles || b.cxsmiles || '';
          b.text = b.cxsmiles || b.smiles || b.text || '';
          b.role = mol.role || b.role || (mol.is_scaffold ? 'scaffold' : 'general');
          b.is_scaffold = !!(mol.is_scaffold || b.role === 'scaffold');
          if (mol.locked !== undefined) b.locked = Boolean(mol.locked);
          else if (b.locked !== undefined) mol.locked = Boolean(b.locked);
          if (!b.crop_path && mol.crop_path) b.crop_path = mol.crop_path;
        }
      });
    },

    updateDirtyBadge(editor, badgeEl) {
      if (!badgeEl) return;
      const dirtyList = editor?.getDirtyBoxes ? editor.getDirtyBoxes() : (editor?.getBoxes?.() || []).filter(b => b && b.is_dirty);
      const count = dirtyList.length;
      badgeEl.style.display = count > 0 ? 'inline-flex' : 'none';
      if (count > 0) badgeEl.textContent = t('workbench.dirtyBadge', `${count} 待重识`, `${count} Dirty`).replace('{count}', count);
    },

    async checkDirtyBeforeSave(editorOrApp, onReRecognizeOrEditor, contextStage, onUpdated) {
      const isFirstEditor = editorOrApp && (typeof editorOrApp.getDirtyBoxes === 'function' || typeof editorOrApp.getBoxes === 'function');
      const app = isFirstEditor ? resolveApp() : resolveApp(editorOrApp);
      const editor = isFirstEditor ? editorOrApp : onReRecognizeOrEditor;
      const onReRecognizeAll = isFirstEditor && typeof onReRecognizeOrEditor === 'function' ? onReRecognizeOrEditor : null;
      const dirtyList = editor?.getDirtyBoxes ? editor.getDirtyBoxes() : (editor?.getBoxes?.() || []).filter(b => b && b.is_dirty);
      if (dirtyList.length === 0) return true;
      const msg = t('workbench.dirtyConfirmPrompt',
        `检测到 ${dirtyList.length} 个检测框已移动或调整但尚未重新识别，是否立即重新识别后再保存？`,
        `${dirtyList.length} box(es) were modified without re-recognition. Re-recognize them now before saving?`);
      if (window.confirm(msg)) {
        if (onReRecognizeAll) await onReRecognizeAll(dirtyList);
        else await this.reRecognizeBoxes(app, editor, dirtyList, contextStage || app?.currentStage, onUpdated);
      }
      return true;
    },

    normalizeBoxCategoryLabel(box, nextCat) {
      if (!box) return;
      if (nextCat === 'molecule' || nextCat === 'mol') {
        const defaultMolId = `MOL_${String(box.id ?? 0).padStart(2, '0')}`;
        if (!box.mol_id || !/^MOL_?\d+$/i.test(box.mol_id)) box.mol_id = defaultMolId;
        if (box.label && (/^(Table|Text)\s*#/i.test(box.label) || /^MOL_?\d+$/i.test(box.label))) {
          box.label = '';
        }
      } else {
        if (box.label && /^MOL_?\d+$/i.test(box.label)) box.label = '';
        delete box.mol_id;
      }
    },

    setEntityLock(appOrBox, maybeBoxOrMol, maybeIsLocked) {
      const isFirstApp = appOrBox && (typeof appOrBox.switchStage === 'function' || appOrBox.stageData);
      const app = isFirstApp ? resolveApp(appOrBox) : resolveApp();
      const entity = isFirstApp ? maybeBoxOrMol : appOrBox;
      const isLocked = isFirstApp ? maybeIsLocked : maybeBoxOrMol;
      if (!entity) return false;
      const isBox = Array.isArray(entity.bbox);
      const targetLocked = (typeof isLocked === 'boolean') ? isLocked : !Boolean(entity.locked);
      let box = isBox ? entity : null;
      let mol = !isBox ? entity : null;
      if (box && !mol && window.UnifiedInspector) {
        mol = window.UnifiedInspector.findLinkedMolecule(box, app)?.mol || null;
      }
      if (mol && !box) {
        const allBoxes = app?.docBoxEditor?.getBoxes?.() || app?.boxEditor?.getBoxes?.() || app?.stageData?.doc?.regions || [];
        box = allBoxes.find(b => b && (b.id === mol.box_id || (mol.mol_id && (b.mol_id === mol.mol_id || b.label === mol.mol_id)) || (mol.label && b.label === mol.label))) || null;
      }
      if (box) box.locked = targetLocked;
      if (mol) {
        mol.locked = targetLocked;
        if (box && mol.box_id === undefined) mol.box_id = box.id;
        if (box && !box.mol_id) box.mol_id = mol.mol_id;
      }
      if (app?.currentStage === 'mol' && app.molEditor) {
        app.molEditor.locked = targetLocked;
        if (typeof app._applyMolLockUIState === 'function') app._applyMolLockUIState(targetLocked);
      }
      app?.docBoxEditor?.render?.();
      app?.boxEditor?.render?.();
      app?.molEditor?.render?.();
      const taskId = app?.getCurrentTask?.()?.id || app?.state?.currentTaskId;
      if (taskId && window.API?.saveStageData) {
        if (box && app?.currentStage !== 'separator') {
          const boxes = app?.docBoxEditor?.getBoxes?.() || app?.stageData?.doc?.regions;
          if (Array.isArray(boxes)) window.API.saveStageData(taskId, 'doc', { regions: boxes }, false).catch(() => {});
        }
        const mols = app?.stageData?.mol?.molecules || app?.taskMolecules?.[taskId];
        if (Array.isArray(mols)) window.API.saveStageData(taskId, 'mol', { molecules: mols }, false).catch(() => {});
      }
      return targetLocked;
    },

    async reRecognizeBoxes(appOrEditor, editorOrBoxes, boxesOrStage, stageOrCb, maybeCb, maybeOpts) {
      const isFirstEditor = appOrEditor && (typeof appOrEditor.getBoxes === 'function' || appOrEditor.canvas);
      const app = isFirstEditor ? resolveApp() : resolveApp(appOrEditor);
      const editor = isFirstEditor ? appOrEditor : editorOrBoxes;
      const boxesToRun = isFirstEditor ? editorOrBoxes : boxesOrStage;
      const contextStage = isFirstEditor ? (boxesOrStage || app?.currentStage) : (stageOrCb || app?.currentStage);
      const onComplete = isFirstEditor ? stageOrCb : maybeCb;
      const opts = (isFirstEditor ? maybeCb : maybeOpts) || {};
      const useVlm = Boolean(opts && opts.useVlm);
      if (!editor) return;

      const targets = Array.isArray(boxesToRun) && boxesToRun.length > 0
        ? boxesToRun
        : (editor.getDirtyBoxes?.().length > 0 ? editor.getDirtyBoxes() : (editor.getSelectedBoxes?.() || []));
      if (targets.length === 0) {
        app?.showToast?.(t('workbench.noTargetBoxes', '请先选择或调整需要重识别的检测框', 'Select or adjust boxes to re-recognize first'), 'warning', 1800);
        return;
      }
      const taskId = app?.getCurrentTask?.()?.id || app?.state?.currentTaskId;
      if (!taskId) return;

      const molBoxes = [], docBoxes = [];
      targets.forEach(b => {
        if (!b) return;
        const cat = b.category || (contextStage === 'separator' ? 'molecule' : 'text');
        if (contextStage === 'separator' || cat === 'molecule' || cat === 'mol') molBoxes.push(b);
        else docBoxes.push(b);
      });
      const statusMsg = useVlm
        ? t('workbench.reRecognizingVlmStatus', '正在使用 MinerU VLM 重新识别选区', 'Re-recognizing selected boxes with MinerU VLM')
        : t('workbench.reRecognizingStatus', '正在重新识别选区', 'Re-recognizing selected boxes');
      if (app?._showCanvasFloatingStatus) app._showCanvasFloatingStatus(null, statusMsg, false);
      if (app) app._isInPlaceReRecognizing = true;
      try {
        if (molBoxes.length > 0 && window.API?.reRecognizeSeparator) {
          const targetIds = new Set(molBoxes.map(b => b.id));
          const allCanvasBoxes = editor.getBoxes ? editor.getBoxes() : [];
          const allMolBoxes = allCanvasBoxes.filter(b => contextStage === 'separator' || !b.category || b.category === 'molecule' || b.category === 'mol');
          allMolBoxes.forEach(b => { if (targetIds.has(b.id)) { b.force_re_recognize = true; b.is_dirty = true; } });
          const res = await window.API.reRecognizeSeparator(taskId, { boxes: allMolBoxes.length > 0 ? allMolBoxes : molBoxes });
          if (res && Array.isArray(res.molecules) && app) {
            if (!app.stageData) app.stageData = {};
            app.stageData.mol = { ...(app.stageData.mol || {}), molecules: res.molecules };
            if (app.taskMolecules) app.taskMolecules[taskId] = res.molecules;
          }
          this.syncMoleculesToBoxes(app, editor.boxes || allCanvasBoxes);
          molBoxes.forEach(b => { b.is_dirty = false; delete b.force_re_recognize; });
          (editor.boxes || []).forEach(b => { if (targetIds.has(b.id)) { b.is_dirty = false; delete b.force_re_recognize; } });
          editor.markBoxesDirty?.(molBoxes.map(b => b.id), false);
        }
        if (docBoxes.length > 0 && window.API?.reOcr) {
          const allCanvasBoxes = editor.getBoxes ? editor.getBoxes() : (editor.boxes || []);
          const liveMols = allCanvasBoxes
            .filter(b => b && (!b.category || b.category === 'molecule' || b.category === 'mol'))
            .map((b, idx) => ({
              mol_id: b.mol_id || b.label || `MOL_${String(b.id ?? idx).padStart(2, '0')}`,
              label: b.label || b.mol_id || `MOL_${String(b.id ?? idx).padStart(2, '0')}`,
              bbox: b.bbox,
              role: b.role || (b.is_scaffold ? 'scaffold' : 'general'),
              is_scaffold: Boolean(b.is_scaffold || b.role === 'scaffold'),
              smiles: b.smiles || '',
              cxsmiles: b.cxsmiles || b.smiles || '',
            }));
          let hadVlmFallback = false, lastVlmDetails = '';
          for (const box of docBoxes) {
            const cat = box.category === 'table' ? 'table' : 'text';
            const res = await window.API.reOcr(taskId, box.bbox, cat, useVlm, liveMols);
            if (res && res.vlm_failed) { hadVlmFallback = true; lastVlmDetails = res.vlm_error_details || ''; }
            const liveBox = (editor.boxes || []).find(b => b.id === box.id) || box;
            if (res) {
              [box, liveBox].forEach(tb => {
                tb.text = res.text || res.ocr_text || ''; tb.ocr_text = tb.text;
                tb.table_html = res.table_html || res.html || ''; tb.html = tb.table_html;
                tb.table_md = res.table_md || '';
                if (res.cells) tb.cells = res.cells;
                if (res.cell_bboxes) tb.cell_bboxes = res.cell_bboxes;
                if (cat === 'text' && !tb.user_text_type_override && (!tb.text_type || tb.text_type === 'other_text') && res.text_type) {
                  tb.text_type = res.text_type; tb.role = res.text_type; tb.is_label = Boolean(res.is_label); tb.is_caption = (res.text_type === 'label_text');
                  const hasLink = Boolean(tb.linked_mol_id || (Array.isArray(tb.linked_mol_ids) && tb.linked_mol_ids.length));
                  if (!hasLink && (res.linked_mol_id || (Array.isArray(res.linked_mol_ids) && res.linked_mol_ids.length))) {
                    tb.linked_mol_ids = Array.isArray(res.linked_mol_ids) && res.linked_mol_ids.length ? [...res.linked_mol_ids] : [res.linked_mol_id];
                    tb.linked_mol_id = tb.linked_mol_ids[0] || null;
                  }
                }
                if (cat === 'text' && Array.isArray(res.markush_entries) && res.markush_entries.length > 0 && !tb.markush_manual_override) {
                  tb.markush_entries = res.markush_entries; tb.markush_r_groups = Array.isArray(res.markush_r_groups) ? res.markush_r_groups : [];
                }
              });
              box.is_dirty = false; liveBox.is_dirty = false;
              editor.markBoxesDirty?.([box.id], false);
              if (window.StageDocMarkush?.recalcStructuredMarkush) {
                await window.StageDocMarkush.recalcStructuredMarkush(app, liveBox, { useLlm: false, forceRule: true }).catch(() => {});
              }
            } else {
              box.is_dirty = false; liveBox.is_dirty = false;
              editor.markBoxesDirty?.([box.id], false);
            }
          }
          if (useVlm && hadVlmFallback) {
            const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
            app?.showErrorDialog?.({
              title: t('inspector.vlmMissingTitle', 'MinerU VLM 视觉大模型未就绪', 'MinerU VLM Engine Unavailable'),
              code: 'VLM_NOT_CONFIGURED',
              message: t('inspector.vlmMissingDesc', '当前服务器尚未安装 MinerU VLM 视觉模型权重或运行依赖，已为您自动降级至标准轻量 OCR 引擎。', 'MinerU VLM weights not found; fell back to standard OCR.'),
              suggestion: isEn ? '1. To enable MinerU Standard Tier VLM, ensure full weights are downloaded;\n2. Lightweight ONNX OCR has successfully processed this recognition.' : '1. 若需启用 MinerU Standard Tier 视觉大模型，请确保服务器已下载完整权重；\n2. 轻量版纯 ONNX 引擎已为您正常完成本次识别。',
              details: lastVlmDetails || null,
            });
          }
        }
        editor.commitCheckpoint?.();
        if (app?._compoundDirtyTasks) app._compoundDirtyTasks.add(taskId);
        if (contextStage !== 'separator' && window.API?.saveStageData) {
          window.API.saveStageData(taskId, 'doc', { regions: editor.getBoxes() }, false).catch(() => {});
        }
        editor.render?.();
        if (app?._stopProgressTracker) app._stopProgressTracker(t('workbench.reRecognizeDone', '✅ 选区增量重新识别已完成', '✅ Incremental re-recognition completed'), true);
        if (typeof onComplete === 'function') onComplete();
      } catch (err) {
        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        const errText = `${t('workbench.reRecognizeError', '重新识别失败:', 'Re-recognition failed:')} ${err.message || err}`;
        if (app?._stopProgressTracker) app._stopProgressTracker(errText, false);
        app?.showErrorDialog?.({
          title: t('workbench.reRecognizeError', '选区重新识别失败', 'Re-recognition Failed'),
          code: 'OCR_ERROR', message: err.message || String(err),
          suggestion: isEn ? 'Please check backend service logs and network connectivity.' : '请检查后端服务日志与网络连接。', details: err.stack,
        });
      } finally {
        setTimeout(() => { if (app) app._isInPlaceReRecognizing = false; }, 800);
      }
    },

    async openMolTopologyEditor(appOrBox, maybeBox, maybeMolIdx) {
      const isFirstApp = appOrBox && typeof appOrBox.switchStage === 'function';
      const app = isFirstApp ? appOrBox : resolveApp();
      const box = isFirstApp ? maybeBox : appOrBox;
      const molIdx = isFirstApp ? maybeMolIdx : maybeBox;
      if (!app) return;

      window._returnWorkbenchStage = app.currentStage || 'doc';
      let targetIdx = typeof molIdx === 'number' && molIdx >= 0 ? molIdx : -1;
      if (targetIdx < 0 && box && window.UnifiedInspector) {
        const linked = window.UnifiedInspector.findLinkedMolecule(box, app);
        targetIdx = linked.molIndex;
        if (linked.mol) {
          if (box.locked !== undefined) linked.mol.locked = Boolean(box.locked);
          if (box.crop_path && !linked.mol.crop_path) linked.mol.crop_path = box.crop_path;
        }
      }
      if (targetIdx >= 0) app.selectedMolIndex = targetIdx;
      await app.switchStage('mol');
      if (targetIdx >= 0 && typeof app.selectMolecule === 'function') {
        const mols = app.currentStageData?.molecules || app.stageData?.mol?.molecules || [];
        if (targetIdx < mols.length) app.selectMolecule(targetIdx, mols);
      }
    },

    returnToWorkbench(maybeApp) {
      const app = resolveApp(maybeApp);
      if (!app || typeof app.switchStage !== 'function') return;
      if (app.molEditor && app.currentStageData?.molecules?.[app.selectedMolIndex]) {
        const curMol = app.currentStageData.molecules[app.selectedMolIndex];
        const savedLocked = curMol.locked;
        Object.assign(curMol, app.molEditor.getData());
        if (savedLocked !== undefined) curMol.locked = savedLocked;
        if (!app.stageData) app.stageData = {};
        app.stageData.mol = app.currentStageData;
      }
      const active = app.currentSession?.active_stages || [];
      const fallback = active.includes('doc') ? 'doc' : (active.includes('doc_ocr') ? 'doc_ocr' : 'separator');
      return app.switchStage(window._returnWorkbenchStage || fallback);
    },

    bindToolbarAndContext(app, editor, cfg) {
      if (!editor || !cfg) return;
      const { marqueeBtn, drawBtn, selectBtn, panBtn, lockAllBtn, dirtyBadge, contextStage, onRefreshInspector } = cfg;
      const syncTools = (m) => {
        const cur = m || editor.mode || 'select';
        const isSpace = !!editor.spacePressed;
        selectBtn?.classList.toggle('active', cur === 'select' && !isSpace);
        panBtn?.classList.toggle('active', cur === 'pan' || isSpace);
        drawBtn?.classList.toggle('active', cur === 'draw' && !isSpace);
        marqueeBtn?.classList.toggle('active', cur === 'marquee' && !isSpace);
      };
      const updateLockUI = (locked) => {
        if (!lockAllBtn) return;
        lockAllBtn.classList.toggle('active', !!locked);
        const span = lockAllBtn.querySelector('[data-lock-label]') || lockAllBtn;
        span.textContent = locked ? t('workbench.unlockAll', '解锁所有框', 'Unlock All') : t('workbench.lockAll', '锁定所有框', 'Lock All');
      };
      selectBtn?.addEventListener('click', () => { editor.setMode('select'); syncTools('select'); });
      panBtn?.addEventListener('click', () => {
        const next = (editor.mode === 'pan' || editor.options?.mode === 'pan') ? 'select' : 'pan';
        editor.setMode(next); syncTools(next);
      });
      marqueeBtn?.addEventListener('click', () => {
        const next = (editor.mode === 'marquee' || editor.options?.mode === 'marquee') ? 'select' : 'marquee';
        editor.setMode(next); syncTools(next);
      });
      lockAllBtn?.addEventListener('click', () => {
        const nextLocked = !editor.lockAllBoxes;
        editor.setLockAllBoxes ? editor.setLockAllBoxes(nextLocked) : ((editor.lockAllBoxes = nextLocked), editor.render?.(), updateLockUI(nextLocked));
      });
      dirtyBadge?.addEventListener('click', () => {
        this.reRecognizeBoxes(app, editor, editor.getDirtyBoxes?.() || [], contextStage, () => {
          this.updateDirtyBadge(editor, dirtyBadge); onRefreshInspector?.();
        });
      });
      editor.options.onModeChange = (m) => syncTools(m);
      editor.options.onLockChange = (locked) => { updateLockUI(locked); onRefreshInspector?.(); };
      syncTools(editor.mode || 'select');
      editor.options.onDblClickBox = (box) => {
        if (box && (contextStage === 'separator' || box.category === 'molecule' || box.category === 'mol')) {
          this.openMolTopologyEditor(app, box);
        }
      };
      editor.options.onContextMenu = (e, hitBox, selectedBoxes) => {
        if (!window.BoxContextMenu?.open) return;
        const boxes = (selectedBoxes && selectedBoxes.length > 0) ? selectedBoxes : (hitBox ? [hitBox] : []);
        const runReRec = (bList, opts) => this.reRecognizeBoxes(app, editor, bList || boxes, contextStage, () => {
          this.updateDirtyBadge(editor, dirtyBadge); onRefreshInspector?.();
        }, opts);
        const onCatChange = (bList, cat) => {
          editor.pushHistory?.();
          (bList || boxes).forEach(b => {
            if (b) {
              b.category = cat;
              this.normalizeBoxCategoryLabel(b, cat);
              if (editor.syncBoxDirty) editor.syncBoxDirty(b);
              else b.is_dirty = true;
            }
          });
          editor.render?.(); this.updateDirtyBadge(editor, dirtyBadge); onRefreshInspector?.();
        };
        window.BoxContextMenu.open(e, editor, hitBox, boxes, {
          onReRecognizeBoxes: runReRec, onReRecognize: runReRec, reRecognize: runReRec,
          onOpenMolDetail: (b) => this.openMolTopologyEditor(app, b || hitBox),
          onEditTopology: (b) => this.openMolTopologyEditor(app, b || hitBox),
          openMolEditor: (b) => this.openMolTopologyEditor(app, b || hitBox),
          onDblClickBox: (b) => this.openMolTopologyEditor(app, b || hitBox),
          onCategoryChange: onCatChange, onChangeCategory: onCatChange,
          onToggleLock: (b) => { this.setEntityLock(app, b || hitBox); editor.render?.(); onRefreshInspector?.(); },
          onDelete: () => { this.updateDirtyBadge(editor, dirtyBadge); onRefreshInspector?.(); },
          onUpdate: () => { this.updateDirtyBadge(editor, dirtyBadge); onRefreshInspector?.(); }
        });
      };
    },

    openSeparatorReRecognizeModal(app, curTask, boxes) {
      if (!curTask) return;
      const modal = document.getElementById('modal-re-recognize');
      if (!modal) return;
      const countEl = document.getElementById('re-recognize-box-count');
      if (countEl) countEl.textContent = boxes ? boxes.length : 0;
      modal.style.display = 'flex';
      const confirmBtn = document.getElementById('btn-confirm-re-recognize');
      const hideModal = () => { modal.style.display = 'none'; if (confirmBtn) { confirmBtn.disabled = false; confirmBtn.textContent = t('common.confirm', '确认', 'Confirm'); } };
      document.getElementById('btn-close-re-recognize')?.addEventListener('click', hideModal, { once: true });
      document.getElementById('btn-cancel-re-recognize')?.addEventListener('click', hideModal, { once: true });
      if (confirmBtn) {
        confirmBtn.onclick = async () => {
          confirmBtn.disabled = true; confirmBtn.textContent = t('common.loading', '加载中...', 'Loading...');
          try {
            const res = await window.API.reRecognizeSeparator(curTask.id, { boxes });
            if (res?.molecules && app) {
              if (!app.stageData) app.stageData = {};
              app.stageData.mol = { ...(app.stageData.mol || {}), molecules: res.molecules };
              if (app.taskMolecules) app.taskMolecules[curTask.id] = res.molecules;
            }
            if (app.boxEditor) {
              (app.boxEditor.getBoxes() || []).forEach(b => { if (b) b.is_dirty = false; });
              app.boxEditor.markBoxesDirty?.((boxes || []).map(b => b.id), false);
              this.updateDirtyBadge(app.boxEditor, document.getElementById('sep-dirty-badge'));
            }
            hideModal();
            app.showToast(t('workbench.reRecognizeDone', '选区增量重新识别已完成！', 'Incremental re-recognition completed!'), 'success', 3000);
            app.updateTaskPill(curTask.id, 'separator', 'confirmed'); app.updateTaskPill(curTask.id, 'mol', 'pending');
            const activeStages = app.currentSession?.active_stages || [];
            if (activeStages.includes('mol')) app.switchStage('mol');
            else await app.loadStageData(curTask.id, app.currentStage);
          } catch (err) {
            app.showToast(`${t('workbench.reRecognizeError', '重新识别失败:', 'Re-recognition failed:')} ${err.message}`, 'error', 3500);
            confirmBtn.disabled = false; confirmBtn.textContent = t('common.confirm', '确认', 'Confirm');
          }
        };
      }
    }
  };

  window.UnifiedWorkbench = UnifiedWorkbench;
})(window);
