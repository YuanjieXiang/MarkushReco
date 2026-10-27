/**
 * Application Actions & Breadcrumbs Mixin for PipelineApp
 * Modular prototype extension handling navigation breadcrumbs, undo/redo, and clean-slate resets.
 */
(function() {
  const AppActions = {
    updateBreadcrumbs() {
      const sessionNameEl = document.getElementById('crumb-session-name');
      const sepFileEl = document.getElementById('crumb-sep-file'), fileEl = document.getElementById('crumb-file'), fileNameEl = document.getElementById('crumb-file-name');
      const sepMolEl = document.getElementById('crumb-sep-mol'), molEl = document.getElementById('crumb-mol'), molNameEl = document.getElementById('crumb-mol-name'), molBadgeEl = document.getElementById('crumb-mol-badge');
      const stageBadgeEl = document.getElementById('subtopbar-stage-badge'), stageLabelEl = document.getElementById('subtopbar-stage-label');

      if (!sessionNameEl) return;
      const sessionName = this.currentSession?.name || this.currentSessionName || '';
      if (!sessionName) {
        sessionNameEl.setAttribute('data-i18n', 'crumb.noSession');
        sessionNameEl.textContent = window.MRI18n ? window.MRI18n.t('crumb.noSession', '未加载会话') : '未加载会话';
        if (sepFileEl) sepFileEl.style.display = 'none';
        if (fileEl) fileEl.style.display = 'none';
        if (sepMolEl) sepMolEl.style.display = 'none';
        if (molEl) molEl.style.display = 'none';
        if (stageBadgeEl) stageBadgeEl.style.display = 'none';
        return;
      }

      sessionNameEl.removeAttribute('data-i18n');
      sessionNameEl.textContent = sessionName;
      const task = this.getCurrentTask();
      if (!task) {
        if (fileNameEl) {
          fileNameEl.setAttribute('data-i18n', 'crumb.noFile');
          fileNameEl.textContent = window.MRI18n ? window.MRI18n.t('crumb.noFile', '未选文件') : '未选文件';
        }
        if (sepFileEl) sepFileEl.style.display = 'none';
        if (fileEl) fileEl.style.display = 'none';
        if (sepMolEl) sepMolEl.style.display = 'none';
        if (molEl) molEl.style.display = 'none';
        if (stageBadgeEl) stageBadgeEl.style.display = 'none';
        return;
      }

      if (sepFileEl) sepFileEl.style.display = 'inline';
      if (fileEl) fileEl.style.display = 'inline-flex';
      let targetFileNameEl = fileNameEl;
      if (!targetFileNameEl && fileEl) {
        fileEl.innerHTML = `<span class="crumb-icon"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><polyline points="14 2 14 8 20 8"/></svg></span><span class="crumb-text" id="crumb-file-name"></span>`;
        targetFileNameEl = document.getElementById('crumb-file-name');
      }
      if (targetFileNameEl) {
        targetFileNameEl.removeAttribute('data-i18n');
        const displayLabel = (task.source_doc && (task.source_doc.toLowerCase().endsWith('.pdf') || task.page_index > 1))
          ? `${task.source_doc} › Page ${task.page_index}`
          : (task.image_name || this.getFileName(task.image_path) || task.id);
        targetFileNameEl.textContent = displayLabel;
        if (fileEl) fileEl.title = displayLabel;
      }

      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const t = (k, fb, ef) => (window.MRI18n ? window.MRI18n.t(k, fb, ef) : (isEn ? (ef || fb) : fb));
      const stageLabels = {
        separator: t('stage.separator', '1. 分子选区分割', '1. ROI Separation'),
        mol: t('stage.mol', '2. 分子结构纠错', '2. Mol Structure Refinement'),
        doc_layout: t('stage.docLayout', '3a. 版面分析分块', '3a. Layout Analysis'),
        doc_ocr: t('stage.docOcr', '3b. 表格内容识别', '3b. Table OCR'),
        doc: t('stage.doc', '3. 文档版面与识别', '3. Document Recognition'),
        compound: t('stage.compound', '4. 综合关联展开', '4. Markush Expansion'),
      };
      const stageIcons = { separator: '✂️', mol: '⚗️', doc_layout: '📄', doc_ocr: '📊', doc: '📄', compound: '📑' };

      if (stageBadgeEl && stageLabelEl && this.currentStage && stageLabels[this.currentStage]) {
        stageBadgeEl.style.display = 'inline-flex';
        stageLabelEl.textContent = `${stageIcons[this.currentStage] || ''} ${stageLabels[this.currentStage]}`;
      } else if (stageBadgeEl) {
        stageBadgeEl.style.display = 'none';
      }

      if (this.currentStage === 'mol') {
        const mols = (this.currentStageData?.molecules?.length ? this.currentStageData.molecules : this.taskMolecules[task.id]) || [];
        const total = mols.length;
        const currIdx = Math.min(Math.max(0, this.selectedMolIndex || 0), Math.max(0, total - 1));
        const currMol = mols[currIdx];
        const molId = currMol?.mol_id || (total > 0 ? `MOL_${String(currIdx).padStart(2, '0')}` : 'MOL_00');

        if (sepMolEl) sepMolEl.style.display = 'inline';
        if (molEl) {
          molEl.style.display = 'inline-flex';
          if (!molNameEl) {
            molEl.innerHTML = `<span class="crumb-text font-mono" id="crumb-mol-name"></span><span class="crumb-badge" id="crumb-mol-badge" style="margin-left:4px;"></span>`;
          }
        }
        const targetMolNameEl = document.getElementById('crumb-mol-name');
        const targetMolBadgeEl = document.getElementById('crumb-mol-badge');
        if (targetMolNameEl) targetMolNameEl.textContent = molId;

        if (targetMolBadgeEl) {
          if (total > 1) {
            targetMolBadgeEl.style.display = 'inline-block';
            targetMolBadgeEl.textContent = `${currIdx + 1}/${total}`;
            if (molEl) molEl.title = isEn ? `${molId} (${currIdx + 1}/${total}) - Click to switch next molecule` : `${molId} (${currIdx + 1}/${total}) - 点击切换下一分子`;
          } else {
            targetMolBadgeEl.style.display = 'none';
            if (molEl) molEl.title = `${molId}`;
          }
        }
      } else {
        if (sepMolEl) sepMolEl.style.display = 'none';
        if (molEl) molEl.style.display = 'none';
      }
    },

    getFileName(path) {
      if (!path) return '';
      const clean = path.replace(/\\/g, '/');
      const parts = clean.split('/');
      return parts[parts.length - 1] || path;
    },

    undo() {
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (this.currentStage === 'mol' && this.molEditor) {
        this.molEditor.undo();
        this.showToast(isEn ? 'Undone (Mol)' : '已撤销 (Mol)', 'info', 1000);
      } else {
        this.showToast(isEn ? 'Generic undo not supported in current stage' : '当前阶段暂未提供通用撤销', 'info', 1200);
      }
    },

    redo() {
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (this.currentStage === 'mol' && this.molEditor) {
        this.molEditor.redo();
        this.showToast(isEn ? 'Redone (Mol)' : '已重做 (Mol)', 'info', 1000);
      } else {
        this.showToast(isEn ? 'Generic redo not supported in current stage' : '当前阶段暂未提供通用重做', 'info', 1200);
      }
    },

    cleanSlate() {
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const stageNames = isEn ? {
        separator: 'Molecule ROI Separation',
        mol: 'Molecular Structure',
        doc: 'Document Regions',
        doc_layout: 'Layout Regions',
        doc_ocr: 'Table & Text OCR',
        compound: 'Compound List',
      } : {
        separator: '分子选区分割',
        mol: '单分子结构图',
        doc: '版面区域',
        doc_layout: '版面选区',
        doc_ocr: '表格与文本识别',
        compound: '化合物列表',
      };
      if (typeof DialogAuth !== 'undefined' && !DialogAuth.checkCanEdit('cleanSlate')) {
        return;
      }
      const sName = stageNames[this.currentStage] || this.currentStage;
      const confirmPrompt = isEn
        ? `[Caution - Destructive Action]\nAre you sure you want to clear all model predictions for stage [${sName}] and start manual annotation from a blank canvas?`
        : `【高危操作确认】\n确定要清空当前阶段 [${sName}] 的所有模型预测结果，从空白画板开始纯手工标注？`;
      if (!confirm(confirmPrompt)) {
        return;
      }

      if (this.currentStage === 'separator' && this.boxEditor) {
        this.boxEditor.setBoxes([]);
        const countEl = document.getElementById('sep-box-count');
        if (countEl) countEl.textContent = '0';
        const curTask = this.getCurrentTask();
        if (curTask) {
          this.taskMolecules[curTask.id] = [];
          this.renderTaskTree();
        }
        this.showToast(isEn ? 'Cleared all molecule regions. Press [R] to draw boxes manually' : '已清空所有分子选区，请按 [R] 键拉框进行纯手工选区分割', 'warning', 3000);
      } else if (this.currentStage === 'mol') {
        if (this.molEditor) {
          if (typeof this.molEditor.clearAll === 'function') {
            this.molEditor.clearAll();
          } else {
            this.molEditor.atoms = [];
            this.molEditor.bonds = [];
            this.molEditor.brackets = [];
            this.molEditor.selectedAtoms.clear();
            this.molEditor.selectedBonds.clear();
            this.molEditor.selectedBracket = null;
            this.molEditor.pushHistory();
            if (this.canvasEngine) this.canvasEngine.render();
          }
        }
        if (this.currentStageData?.molecules?.[this.selectedMolIndex]) {
          this.currentStageData.molecules[this.selectedMolIndex].atoms = [];
          this.currentStageData.molecules[this.selectedMolIndex].bonds = [];
          this.currentStageData.molecules[this.selectedMolIndex].brackets = [];
          this.currentStageData.molecules[this.selectedMolIndex].smiles = '';
          this.currentStageData.molecules[this.selectedMolIndex].cxsmiles = '';
        }
        this.updateMolSelectionInspector(this.currentStageData?.molecules?.[this.selectedMolIndex]);
        const preview = document.getElementById('mol-smiles-preview');
        if (preview) preview.textContent = isEn ? 'None' : '无';
        this.showToast(isEn ? 'Cleared all atoms and bonds. Use [A]/[B] to draw manually' : '已清空当前分子图的所有原子和键，请使用 [A]/[B] 工具进行手工绘制', 'warning', 3000);
      } else if ((this.currentStage === 'doc' || this.currentStage === 'doc_layout') && this.docBoxEditor) {
        this.docBoxEditor.setBoxes([]);
        const regionEditor = document.getElementById('region-editor-container');
        if (regionEditor) regionEditor.innerHTML = `<div style="padding:20px; color:#64748b; text-align:center;">${isEn ? 'Cleared all layout regions. Click [Draw Box (R)] to annotate manually' : '已清空所有版面选区，请点击【➕ 拉框选区 (R)】手动绘制区域'}</div>`;
        this.showToast(isEn ? 'Cleared all layout regions. Please annotate manually' : '已清空所有版面选区，请手动拉框标注', 'warning', 3000);
      } else if (this.currentStage === 'compound') {
        if (this.currentStageData) {
          this.currentStageData.compounds = [];
          this.renderCompoundStage(this.currentStageData);
        }
        this.showToast(isEn ? 'Cleared compound list. Click [+ Add Compound] to input manually' : '已清空化合物列表，可点击右上角【➕ 新增化合物】手动录入', 'warning', 3000);
      }
    }
  };

  window.AppActions = AppActions;
})();
