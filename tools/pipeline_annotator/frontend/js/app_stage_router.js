/**
 * MarkushReco Pipeline Annotator - App: Stage Router & Stage Lifecycle
 * Stage router: annotation workbench, molecular topology refinement, data merge, and stage approvals.
 */
(function (window) {
  'use strict';

  function boxIoU(a, b) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length < 4 || b.length < 4) return 0;
    const iw = Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]));
    const ih = Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
    const inter = iw * ih;
    if (inter <= 0) return 0;
    const areaA = Math.max(0, a[2] - a[0]) * Math.max(0, a[3] - a[1]);
    const areaB = Math.max(0, b[2] - b[0]) * Math.max(0, b[3] - b[1]);
    return inter / Math.max(1e-6, areaA + areaB - inter);
  }

  const AppStageRouter = {
    _getDocContainer(stageName = this.currentStage) {
      if (stageName === 'doc_ocr') return this.el?.stageDocOcr || this.el?.stageDoc;
      if (stageName === 'doc_layout') return this.el?.stageDocLayout || this.el?.stageDoc;
      return this.el?.stageDoc || this.el?.stageDocLayout;
    },

    async buildUnifiedWorkbenchData(taskId) {
      const task = this.tasks?.find(t => t.id === taskId) || this.getCurrentTask();
      const sepSt = task?.stage_statuses?.separator;
      const sepStageReady = !sepSt || ['awaiting_review', 'confirmed'].includes(sepSt);
      const molSt = task?.stage_statuses?.mol;
      const molStageReady = !molSt || ['awaiting_review', 'confirmed'].includes(molSt);
      const docSt = task?.stage_statuses?.doc || task?.stage_statuses?.doc_ocr || task?.stage_statuses?.doc_layout;
      const docStageReady = !docSt || ['awaiting_review', 'confirmed'].includes(docSt);
      const active = this.currentSession ? (this.currentSession.active_stages || []) : ['separator', 'mol', 'doc', 'compound'];
      const hasDoc = active.includes('doc') || active.includes('doc_ocr') || active.includes('doc_layout');
      const [docData, sepData, molData] = await Promise.all([
        (hasDoc && docStageReady) ? API.getStageData(taskId, 'doc').catch(() => null) : Promise.resolve(null),
        (active.includes('separator') && sepStageReady) ? API.getStageData(taskId, 'separator').catch(() => null) : Promise.resolve(null),
        (active.includes('mol') && molStageReady) ? API.getStageData(taskId, 'mol').catch(() => null) : Promise.resolve(null),
      ]);
      this.stageData = {
        doc: docData || null,
        separator: sepData || null,
        mol: null,
      };
      if (molStageReady && molData && Array.isArray(molData.molecules)) {
        this.stageData.mol = molData;
        this.taskMolecules[taskId] = molData.molecules;
      } else if (sepData && Array.isArray(sepData.boxes)) {
        this.taskMolecules[taskId] = sepData.boxes.map((b, idx) => ({
          mol_id: b.label || `MOL_${String(idx).padStart(2, '0')}`,
          crop_path: b.crop_path || '',
          bbox: b.bbox || b.box,
          smiles: '',
          cxsmiles: '',
          atoms: [],
          bonds: [],
        }));
      } else {
        delete this.taskMolecules[taskId];
      }

      const rawDoc = Array.isArray(docData?.regions) ? docData.regions : [];
      const isMolExtract = this.pipelineMode === 'mol_extract' || this.currentSession?.mode === 'mol_extract';
      const nonMolRegions = isMolExtract ? [] : rawDoc.filter(r => r && r.category !== 'molecule' && r.category !== 'mol');
      const docMolRegions = rawDoc.filter(r => r && (r.category === 'molecule' || r.category === 'mol'));
      const sepBoxes = Array.isArray(sepData?.boxes) ? sepData.boxes : [];

      let molRegions = [];
      if (sepBoxes.length > 0) {
        molRegions = sepBoxes.map((b, idx) => {
          const bbox = b.bbox || b.box || [0, 0, 100, 100];
          const label = b.label || b.mol_id || `MOL_${String(idx).padStart(2, '0')}`;
          const matchedDoc = docMolRegions.find(dr => (dr.label && dr.label === label) || boxIoU(dr.bbox || dr.box, bbox) > 0.5);
          const merged = { ...(matchedDoc || {}), ...b, id: b.id ?? idx, category: 'molecule', bbox, label, mol_id: b.mol_id || label };
          if (!this.stageData.mol) {
            merged.smiles = '';
            merged.cxsmiles = '';
            merged.text = '';
            merged.crop_path = b.crop_path || '';
          }
          return merged;
        });
        docMolRegions.forEach((dr) => {
          const dbbox = dr.bbox || dr.box;
          const exists = molRegions.some(mr => (dr.label && mr.label === dr.label) || boxIoU(mr.bbox, dbbox) > 0.5);
          if (!exists) {
            const copy = { ...dr, category: 'molecule', bbox: dbbox };
            if (!this.stageData.mol) { copy.smiles = ''; copy.cxsmiles = ''; copy.text = ''; }
            molRegions.push(copy);
          }
        });
      } else if (docMolRegions.length > 0) {
        molRegions = docMolRegions.map((dr, idx) => {
          const copy = {
            ...dr, id: dr.id ?? idx, category: 'molecule',
            bbox: dr.bbox || dr.box || [0, 0, 100, 100],
            label: dr.label || dr.mol_id || `MOL_${String(idx).padStart(2, '0')}`,
          };
          if (!this.stageData.mol) { copy.smiles = ''; copy.cxsmiles = ''; copy.text = ''; }
          return copy;
        });
      } else if (this.stageData.mol && Array.isArray(molData?.molecules)) {
        molRegions = molData.molecules.filter(m => Array.isArray(m?.bbox) && m.bbox.length >= 4).map((m, idx) => ({
          id: idx, category: 'molecule', bbox: m.bbox,
          label: m.mol_id || `MOL_${String(idx).padStart(2, '0')}`,
          mol_id: m.mol_id || `MOL_${String(idx).padStart(2, '0')}`,
          crop_path: m.crop_path || '', smiles: m.smiles || '', cxsmiles: m.cxsmiles || m.smiles || '',
          role: m.role || (m.is_scaffold ? 'scaffold' : 'general'),
          is_scaffold: !!(m.is_scaffold || m.role === 'scaffold'),
        }));
      }

      if (isMolExtract) {
        molRegions.forEach(mr => {
          mr.category = 'molecule';
          mr.role = 'general';
          mr.is_scaffold = false;
        });
      }

      const regions = [...molRegions, ...nonMolRegions].map((r, idx) => ({ ...r, id: idx, bbox: r.bbox || r.box || [0, 0, 100, 100] }));
      window.UnifiedWorkbench?.syncMoleculesToBoxes?.(this, regions);
      const has_any_data = Boolean(
        (docData && Array.isArray(docData.regions)) ||
        (sepData && Array.isArray(sepData.boxes)) ||
        (this.stageData.mol && Array.isArray(molData?.molecules))
      );
      return {
        regions,
        image_path: docData?.image_path || sepData?.image_path || task?.image_path || '',
        has_any_data,
      };
    },

    async switchStage(stageName) {
      const task = this.getCurrentTask();
      if (this.currentStage !== stageName) {
        if (stageName === 'compound' && task?.id && window.API?.saveStageData) {
          if (window.StageDocMarkush?._pendingRecalcPromise) {
            await window.StageDocMarkush._pendingRecalcPromise.catch(() => {});
          }
          const hasDirtyBoxes = Boolean(this.docBoxEditor?.boxes?.some(b => b?.is_dirty) || this.boxEditor?.boxes?.some(b => b?.is_dirty));
          const isDirty = Boolean(this._compoundDirtyTasks?.has(task.id) || hasDirtyBoxes);
          this._forceCompoundRefresh = isDirty;
          if (isDirty) {
            this._compoundDirtyTasks?.delete(task.id);
            if (this.currentStage === 'mol' && this.molEditor && this.currentStageData?.molecules?.[this.selectedMolIndex]) {
              const curMol = this.currentStageData.molecules[this.selectedMolIndex];
              const savedRole = curMol.role, savedScaf = curMol.is_scaffold;
              Object.assign(curMol, this.molEditor.getData());
              if (savedRole) curMol.role = savedRole;
              if (savedScaf !== undefined) curMol.is_scaffold = savedScaf;
              await window.API.saveStageData(task.id, 'mol', { molecules: this.currentStageData.molecules }, true).catch(() => {});
            } else if ((this.currentStage === 'doc' || this.currentStage === 'doc_layout' || this.currentStage === 'doc_ocr') && this.docBoxEditor) {
              await window.API.saveStageData(task.id, 'doc', { regions: this.docBoxEditor.getBoxes() }, true).catch(() => {});
            }
          }
        }
        if (this.currentStage === 'mol') this.destroyMolEditor();
        if (this.currentStage === 'separator') this.destroyBoxEditor();
        if (this.currentStage === 'doc' || this.currentStage === 'doc_layout' || this.currentStage === 'doc_ocr') this.destroyDocBoxEditor();
      }
      this.currentStage = stageName;
      this.updateStepTabs();
      this.updateBreadcrumbs?.();

      if (this.el?.welcomeView) this.el.welcomeView.style.display = 'none';
      if (this.el?.stageSeparator) this.el.stageSeparator.style.display = 'none';
      if (this.el?.stageMol) this.el.stageMol.style.display = 'none';
      if (this.el?.stageDoc) this.el.stageDoc.style.display = 'none';
      if (this.el?.stageDocLayout) this.el.stageDocLayout.style.display = 'none';
      if (this.el?.stageDocOcr) this.el.stageDocOcr.style.display = 'none';
      if (this.el?.stageCompound) this.el.stageCompound.style.display = 'none';

      if (stageName === 'separator') this.el.stageSeparator.style.display = 'flex';
      else if (stageName === 'mol') this.el.stageMol.style.display = 'flex';
      else if (stageName === 'doc_layout') (this.el.stageDocLayout || this.el.stageDoc).style.display = 'flex';
      else if (stageName === 'doc_ocr') (this.el.stageDocOcr || this.el.stageDoc).style.display = 'flex';
      else if (stageName === 'doc') (this.el.stageDoc || this.el.stageDocLayout).style.display = 'flex';
      else if (stageName === 'compound') this.el.stageCompound.style.display = 'flex';

      if (this.el?.sidebarRight) {
        this.el.sidebarRight.style.display = 'flex';
        this.el.sidebarRight.classList.toggle('collapsed', this.isRightSidebarCollapsed);
        const sashMain = document.getElementById('ide-split-sash-main');
        if (sashMain) sashMain.style.display = this.isRightSidebarCollapsed ? 'none' : 'block';
      }

      this.updateProgressSummary?.();
      if (task) return this.loadStageData(task.id, stageName);
    },

    updateFooterStatus(task, stageName) {
      if (!this.el?.footerStatusPill) return;
      const t = (k, fb) => (window.MRI18n ? window.MRI18n.t(k, fb) : fb);
      if (!task) {
        this.el.footerStatusPill.className = 'footer-status-pill';
        this.el.footerStatusPill.textContent = t('status.ready', '未加载');
        if (this.el.btnConfirm) this.el.btnConfirm.disabled = true;
        return;
      }

      const stage = stageName || this.currentStage;
      const pill = this.el.footerStatusPill;
      pill.className = 'footer-status-pill';
      const active = this.currentSession ? this.currentSession.active_stages : ['separator', 'mol', 'doc', 'compound'];
      const annotStages = ['separator', 'mol', 'doc'].filter(s => active.includes(s));

      let st = task.stage_statuses ? task.stage_statuses[stage] : null;
      let canConfirm = (st === 'awaiting_review' || st === 'confirmed' || st === 'failed' || st === 'skipped');

      const isDone = (s) => s === 'awaiting_review' || s === 'confirmed' || s === 'skipped';
      let coreStages;
      if (Array.isArray(this.currentSession?.active_stages) && this.currentSession.active_stages.length > 0) {
        coreStages = this.currentSession.active_stages.filter(s => s !== 'compound');
      } else if (this.pipelineMode === 'mol_only') {
        coreStages = ['mol'];
      } else if (this.pipelineMode === 'mol_extract') {
        coreStages = ['separator', 'mol'];
      } else {
        coreStages = ['separator', 'mol', 'doc'];
      }
      const allCorePredicted = coreStages.length > 0 && coreStages.every(s => isDone(task.stage_statuses?.[s]));
      const allCoreConfirmed = coreStages.length > 0 && coreStages.every(s => task.stage_statuses?.[s] === 'confirmed' || task.stage_statuses?.[s] === 'skipped');

      if (stage === 'doc') {
        const statuses = annotStages.map(s => task.stage_statuses?.[s]).filter(Boolean);
        canConfirm = statuses.some(s => s === 'awaiting_review' || s === 'confirmed') || Boolean(this.docBoxEditor?.boxes?.length);
        if (statuses.some(s => s === 'running')) st = 'running';
        else if (allCoreConfirmed) st = 'confirmed';
        else if (allCorePredicted) st = 'predicted';
        else if (statuses.some(s => s === 'awaiting_review')) st = 'awaiting_review';
        else if (statuses.some(s => s === 'failed')) st = 'failed';
        else st = statuses[0] || 'pending';
      }

      if (this._isLoadingStageData && st !== 'confirmed' && !canConfirm) {
        pill.classList.add('pill-running');
        pill.innerHTML = `<span class="spinner-small" style="width:10px;height:10px;border-width:1.5px;"></span> ${t('status.running', '推理中')}`;
        if (this.el.btnConfirm) this.el.btnConfirm.disabled = true;
        return;
      }

      const rev = window.TreeHierarchy?.getTaskReviewStatus?.(task) || task.review_status;
      if (rev === 'rejected') {
        pill.classList.add('pill-rejected');
        pill.textContent = t('status.rejected', '已拒绝 / 废弃');
      } else if (st === 'running') {
        pill.classList.add('pill-running');
        pill.innerHTML = `<span class="spinner-small" style="width:10px;height:10px;border-width:1.5px;"></span> ${t('status.running', '推理中')}`;
      } else if (st === 'confirmed' || allCoreConfirmed) {
        pill.classList.add('pill-confirmed');
        pill.textContent = t('status.confirmed', '已确认');
      } else if (st === 'predicted' || allCorePredicted) {
        pill.classList.add('pill-predicted');
        pill.textContent = t('status.dotPredicted', '已预测 (待复核)');
      } else if (st === 'awaiting_review') {
        pill.classList.add('pill-awaiting');
        pill.textContent = t('status.awaiting_review', '待审查');
      } else if (st === 'failed') {
        pill.classList.add('pill-failed');
        pill.textContent = t('status.failed', '异常 (需重试)');
      } else if (st === 'skipped') {
        pill.classList.add('pill-skipped');
        pill.textContent = t('status.skipped', '已跳过');
      } else {
        pill.classList.add('pill-pending');
        pill.textContent = t('status.pending', '待推理');
      }
      if (this.el.btnConfirm) this.el.btnConfirm.disabled = !canConfirm;

      const btnRetry = this.el?.btnRetry || document.getElementById('footer-btn-retry');
      if (btnRetry) {
        const hasResult = (st === 'awaiting_review' || st === 'confirmed' || st === 'failed' || canConfirm);
        btnRetry.textContent = hasResult ? t('action.retry_infer', '↺ 重新推理') : t('action.start_infer', '▶ 开始推理');
        btnRetry.title = hasResult ? t('footer.retryTip', '重新触发当前阶段后台推理') : t('footer.startTip', '触发当前阶段后台推理');
      }
    },

    _renderStageView(stageName, data) {
      if (stageName === 'separator') this.renderSeparatorStage(data);
      else if (stageName === 'mol') this.renderMolStage(data);
      else if (stageName === 'doc_layout' || stageName === 'doc_ocr' || stageName === 'doc') this.renderDocStage(data);
      else if (stageName === 'compound') this.renderCompoundStage(data);
    },

    async confirmCurrentStage() {
      const task = this.getCurrentTask();
      if (!task) return;
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;

      this._isConfirmingStage = true;
      try {
        this.el.btnConfirm.disabled = true;
        this.el.btnConfirm.innerHTML = `<span class="spinner"></span> ${isEn ? 'Saving...' : '正在保存...'}`;

        const activeBoxEditor = this.currentStage === 'separator'
          ? this.boxEditor
          : ((this.currentStage === 'doc' || this.currentStage === 'doc_layout' || this.currentStage === 'doc_ocr') ? this.docBoxEditor : null);
        if (activeBoxEditor && window.UnifiedWorkbench?.checkDirtyBeforeSave) {
          await window.UnifiedWorkbench.checkDirtyBeforeSave(this, activeBoxEditor, this.currentStage);
        }

        if ((this.currentStage === 'doc' || this.currentStage === 'doc_layout' || this.currentStage === 'doc_ocr') && this.docBoxEditor) {
          const allBoxes = this.docBoxEditor.getBoxes().map(b => {
            const copy = { ...b, is_dirty: false };
            delete copy.force_re_recognize;
            return copy;
          });
          const molBoxes = allBoxes.filter(b => !b.category || b.category === 'molecule' || b.category === 'mol');
          const active = this.currentSession ? this.currentSession.active_stages : ['separator', 'mol', 'doc', 'compound'];
          const molList = this.stageData?.mol?.molecules || this.taskMolecules?.[task.id];
          const hasMolSave = active.includes('mol') && Array.isArray(molList) && Boolean(this.stageData?.mol);
          if (active.includes('separator')) {
            await API.confirmStage(task.id, 'separator', { boxes: molBoxes }, false).catch(() => {});
            this.updateTaskPill(task.id, 'separator', 'confirmed');
          }
          if (hasMolSave) {
            await API.confirmStage(task.id, 'mol', { molecules: molList }, false).catch(() => {});
            this.updateTaskPill(task.id, 'mol', 'confirmed');
          }
          if (active.includes('doc')) {
            await API.confirmStage(task.id, 'doc', { regions: allBoxes }, true);
            this.updateTaskPill(task.id, 'doc', 'confirmed');
          }
          if (!this.stageData) this.stageData = {};
          this.stageData.doc = { ...(this.stageData.doc || {}), regions: allBoxes, is_confirmed: true };
          this.stageData.separator = { ...(this.stageData.separator || {}), boxes: molBoxes, is_confirmed: true };
          this.currentStageData = this.stageData.doc;
          if (this.docBoxEditor.commitCheckpoint) this.docBoxEditor.commitCheckpoint();
          this.selectDocRegion?.(this.docBoxEditor.selectedBox, allBoxes, this.docBoxEditor.getSelectedBoxes?.());
        } else {
          let payload = {};
          if (this.currentStage === 'separator' && this.boxEditor) {
            payload = { boxes: this.boxEditor.getBoxes() };
          } else if (this.currentStage === 'mol') {
            if (this.molEditor && this.currentStageData?.molecules?.[this.selectedMolIndex]) {
              const curMol = this.currentStageData.molecules[this.selectedMolIndex];
              const savedRole = curMol.role;
              const savedIsScaffold = curMol.is_scaffold;
              Object.assign(curMol, this.molEditor.getData());
              if (savedRole) curMol.role = savedRole;
              if (savedIsScaffold !== undefined) curMol.is_scaffold = savedIsScaffold;
              curMol.is_confirmed = true;
            }
            payload = { molecules: this.currentStageData?.molecules || [] };
            if (!this.stageData) this.stageData = {};
            this.stageData.mol = payload;
            this.taskMolecules[task.id] = payload.molecules;
          } else if (this.currentStage === 'compound') {
            payload = { compounds: this.currentStageData?.compounds || [] };
          }
          await API.confirmStage(task.id, this.currentStage, payload, true);
          this.updateTaskPill(task.id, this.currentStage, 'confirmed');
        }
        this._compoundDirtyTasks?.delete(task.id);

        if (activeBoxEditor) {
          (activeBoxEditor.boxes || []).forEach(b => { if (b) b.is_dirty = false; });
          activeBoxEditor.commitCheckpoint?.();
          const badgeEl = document.getElementById(this.currentStage === 'separator' ? 'sep-dirty-badge' : 'doc-dirty-badge');
          window.UnifiedWorkbench?.updateDirtyBadge(activeBoxEditor, badgeEl);
          activeBoxEditor.render?.();
        }
        this.updateFooterStatus(task, this.currentStage);
        this.showToast(isEn ? `Stage [${this.currentStage}] saved successfully!` : `阶段 [${this.currentStage}] 保存成功！`, 'success', 2000);
      } catch (err) {
        this.showToast(isEn ? `Save failed: ${err.message}` : `保存失败: ${err.message}`, 'error', 3500);
      } finally {
        this._isConfirmingStage = false;
        this.el.btnConfirm.disabled = false;
        this.el.btnConfirm.textContent = isEn ? 'Save (Ctrl+S)' : '保存 (Ctrl+S)';
      }
    },

    async retryCurrentStage() {
      const task = this.getCurrentTask();
      if (!task) return;
      const active = this.currentSession ? this.currentSession.active_stages : ['separator', 'mol', 'doc', 'compound'];
      let stage = this.currentStage;
      if (stage === 'doc') {
        const sepSt = task.stage_statuses?.separator;
        if (!sepSt || sepSt === 'pending' || sepSt === 'failed' || sepSt === 'invalidated' || !active.includes('doc')) {
          stage = 'separator';
        }
      }
      const st = task.stage_statuses ? task.stage_statuses[stage] : null;
      const isStart = (st === 'pending' || st === 'invalidated' || !st);
      if (!isStart) {
        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        const t = (k, fb, ef) => (window.MRI18n ? window.MRI18n.t(k, fb, ef) : (isEn ? (ef || fb) : fb));
        if (!window.confirm(t('action.retry_confirm_prompt', '将清空当前页所有标注并重新推理，是否继续？', 'This will clear all annotations for current page and re-infer. Continue?'))) {
          return;
        }
      }
      try {
        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        const actionText = isStart ? (isEn ? 'Starting' : '开始') : (isEn ? 'Restarting' : '重新');
        const toastMsg = isEn ? `${actionText} inference for task ${task.image_name} stage [${stage}]...` : `正在${actionText}触发任务 ${task.image_name} 的阶段 [${stage}] 推理...`;
        this.showToast(toastMsg, 'info', 2000);
        await API.retryStage(task.id, stage);
        if (task.stage_statuses) task.stage_statuses[stage] = 'running';
        this.updateFooterStatus(task, this.currentStage);
        this.renderWaitingStage(this.currentStage);
      } catch (err) {
        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        this.showToast(isEn ? `Failed to trigger inference: ${err.message}` : `触发推理失败: ${err.message}`, 'error', 3000);
      }
    }
  };

  window.AppStageRouter = AppStageRouter;
})(window);
