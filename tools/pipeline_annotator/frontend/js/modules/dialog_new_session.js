/**
 * MarkushReco Pipeline Annotator - Dialog: New Session & Project Setup
 * 管理新建会话弹窗、主屏项目创建、路径选择与校验、以及预设模式卡片切换
 */
(function (window) {
  'use strict';

  const isEn = () => (window.MRI18n ? window.MRI18n.currentLang !== 'zh-CN' : true);

  const DialogNewSession = {
    MODE_PRESET_CASES: {
      mol_only: 'data/journal',
      mol_extract: 'data/benchmark/jmc_annotated',
      full: 'data/benchmark/original_pdfs',
    },

    setPipelineMode(mode) {
      this.pipelineMode = mode || 'full';
      document.querySelectorAll('.welcome-view .mode-card').forEach((card) => {
        const r = card.querySelector('input[type="radio"]'), match = card.dataset.mode === this.pipelineMode;
        card.classList.toggle('active', match);
        if (r) r.checked = match;
      });
      const inputVal = this.el?.welcomeInputPath?.value?.trim();
      if (inputVal) this.validateInputPath(inputVal);
    },

    setModalPipelineMode(mode) {
      this.pipelineMode = mode || 'full';
      document.querySelectorAll('#modal-mode-selector .mode-card').forEach((card) => {
        const r = card.querySelector('input[type="radio"]'), match = card.dataset.mode === this.pipelineMode;
        card.classList.toggle('active', match);
        if (r) r.checked = match;
      });
      const inputVal = document.getElementById('modal-input-path')?.value?.trim();
      if (inputVal) this.validateModalInputPath(inputVal);
    },

    usePresetCase(mode, forModal = true) {
      const targetMode = mode || this.pipelineMode || 'mol_extract';
      const targetPath = this.MODE_PRESET_CASES[targetMode] || 'data/benchmark/original_pdfs';
      const inputEl = forModal ? document.getElementById('modal-input-path') : this.el?.welcomeInputPath;
      if (inputEl) {
        inputEl.value = targetPath;
        if (forModal) this.validateModalInputPath(targetPath);
        else this.validateInputPath(targetPath);
      }
    },

    async validateInputPathHelper(rawPath, feedbackEl) {
      if (!feedbackEl) return null;
      const clean = (rawPath || '').trim().replace(/^['"`“”‘’]+|['"`“”‘’]+$/g, '').trim();
      if (!clean) {
        feedbackEl.style.display = 'none'; feedbackEl.className = 'path-validation-feedback'; feedbackEl.innerHTML = '';
        return null;
      }
      const en = isEn();
      feedbackEl.style.display = 'flex'; feedbackEl.className = 'path-validation-feedback feedback-loading';
      feedbackEl.innerHTML = `<span class="feedback-icon spinner"></span><span class="feedback-text">${en ? 'Validating path validity and format...' : '正在校验路径有效性与文件格式...'}</span>`;
      try {
        const res = await API.validatePath(clean, this.pipelineMode || 'full');
        if (res && res.valid) {
          feedbackEl.className = 'path-validation-feedback feedback-success';
          let typeStr = en ? 'Valid Content' : '有效内容';
          if (res.is_pdf && res.is_file) typeStr = en ? `Valid PDF Document (${res.image_count} pages)` : `有效 PDF 文档 (含 ${res.image_count} 页)`;
          else if (res.is_dir && res.pdf_count > 0) typeStr = en ? `Valid Directory (${res.pdf_count} PDFs, ${res.image_count} tasks)` : `有效目录 (含 ${res.pdf_count} 个 PDF，共 ${res.image_count} 个任务)`;
          else if (res.is_dir) typeStr = en ? `Valid Directory (${res.image_count} images)` : `有效目录 (含 ${res.image_count} 张图像)`;
          else if (res.is_file) typeStr = en ? `Valid Single Image` : `有效单张图像`;
          const samplePrefix = en ? 'Samples:' : '示例:';
          const sampleText = (res.sample_images && res.sample_images.length > 0) ? `<span class="feedback-samples">${samplePrefix} ${res.sample_images.join(', ')}</span>` : '';
          feedbackEl.innerHTML = `<span class="feedback-icon">${window.MRIcons ? window.MRIcons.get('checkCircle', { class: 'mr-icon-sm' }) : ''}</span>
            <div class="feedback-text"><div><strong>${typeStr}</strong></div><div style="font-size:11px; opacity:0.85; font-family:monospace;">${res.resolved_path}</div>${sampleText}</div>`;
          this.selectedInputPath = res.resolved_path;
          return res;
        } else {
          feedbackEl.className = 'path-validation-feedback feedback-error';
          feedbackEl.innerHTML = `<span class="feedback-icon">${window.MRIcons ? window.MRIcons.get('xCircle', { class: 'mr-icon-sm' }) : ''}</span>
            <div class="feedback-text"><strong>${en ? 'Invalid Path or Format Mismatch' : '路径无效或格式不匹配'}</strong><div style="font-size:11px; opacity:0.9;">${res?.error || (en ? 'Cannot recognize path or no supported files' : '无法识别该路径或目录下无支持文件')}</div></div>`;
          return null;
        }
      } catch (err) {
        feedbackEl.className = 'path-validation-feedback feedback-error';
        feedbackEl.innerHTML = `<span class="feedback-icon">${window.MRIcons ? window.MRIcons.get('alertTriangle', { class: 'mr-icon-sm' }) : ''}</span><div class="feedback-text">${en ? 'Validation failed: ' : '校验请求失败: '}${err.message}</div>`;
        return null;
      }
    },

    validateInputPath(rawPath) { return this.validateInputPathHelper(rawPath, this.el?.welcomePathFeedback || document.getElementById('welcome-path-feedback')); },
    validateModalInputPath(rawPath) { return this.validateInputPathHelper(rawPath, document.getElementById('modal-path-feedback')); },

    async pickDirectory(forModal = false) {
      const targetInput = forModal ? document.getElementById('modal-input-path') : this.el?.welcomeInputPath;
      try {
        const en = isEn();
        this.showToast(en ? 'Opening folder picker...' : '正在打开系统文件夹选择窗口...', 'info', 1500);
        const res = await API.pickDirectory(this.selectedInputPath || '');
        if (res && res.path) {
          this.selectedInputPath = res.path; this.selectedInputPaths = null;
          if (targetInput) targetInput.value = res.path;
          if (forModal) await this.validateModalInputPath(res.path);
          else await this.validateInputPath(res.path);
          this.showToast(en ? `Selected directory: ${res.path}` : `已选择目录: ${res.path}`, 'success', 2000);
        } else if (res && res.cancelled) {
          if (targetInput) targetInput.focus();
          this.showToast(en ? 'Selection cancelled; you can paste path directly' : '已取消选择，可直接在输入框粘贴绝对路径', 'info', 2500);
        }
      } catch (err) {
        if (targetInput) targetInput.focus();
        this.showToast(isEn() ? 'Failed to open folder picker; you can paste path directly' : '未能调起系统文件夹弹窗，可直接粘贴路径', 'warning', 3500);
      }
    },

    pickDirectoryForModal() { return this.pickDirectory(true); },

    async pickFiles(forModal = false) {
      const targetInput = forModal ? document.getElementById('modal-input-path') : this.el?.welcomeInputPath;
      try {
        const en = isEn();
        this.showToast(en ? 'Opening file picker...' : '正在打开系统文件选择窗口...', 'info', 1500);
        const res = await API.pickFiles(this.selectedInputPath || '');
        if (res && res.paths && res.paths.length > 0) {
          if (res.paths.length === 1) {
            this.selectedInputPath = res.paths[0]; this.selectedInputPaths = null;
            if (targetInput) targetInput.value = res.paths[0];
            if (forModal) await this.validateModalInputPath(res.paths[0]);
            else await this.validateInputPath(res.paths[0]);
          } else {
            this.selectedInputPaths = res.paths; this.selectedInputPath = null;
            if (targetInput) targetInput.value = res.paths.join(';');
            const feedbackEl = forModal ? document.getElementById('modal-path-feedback') : (this.el?.welcomePathFeedback || document.getElementById('welcome-path-feedback'));
            const hasPdf = res.paths.some(p => p.toLowerCase().endsWith('.pdf'));
            if (feedbackEl) {
              feedbackEl.style.display = 'flex';
              feedbackEl.className = (hasPdf && this.pipelineMode === 'mol_only') ? 'path-validation-feedback feedback-error' : 'path-validation-feedback feedback-success';
              feedbackEl.innerHTML = (hasPdf && this.pipelineMode === 'mol_only')
                ? `<span class="feedback-icon">${window.MRIcons ? window.MRIcons.get('xCircle', { class: 'mr-icon-sm' }) : ''}</span><div class="feedback-text"><strong>${en ? 'Mode 1 (mol_only) only supports images, not PDF files' : '模式一 (mol_only) 仅支持单分子图片，不支持 PDF 文件'}</strong></div>`
                : `<span class="feedback-icon">${window.MRIcons ? window.MRIcons.get('checkCircle', { class: 'mr-icon-sm' }) : ''}</span><div class="feedback-text"><strong>${en ? `Selected ${res.paths.length} local files` : `已选择 ${res.paths.length} 个本地文件`}</strong><div class="feedback-samples">${en ? 'First:' : '首项:'} ${res.paths[0]}</div></div>`;
            }
          }
          this.showToast(en ? `Selected ${res.paths.length} files` : `已选择 ${res.paths.length} 个文件`, 'success', 2000);
        } else if (res && res.cancelled && targetInput) {
          targetInput.focus();
          this.showToast(en ? 'Selection cancelled; you can paste file path directly' : '已取消选择，可直接在输入框粘贴文件路径', 'info', 2500);
        }
      } catch (err) {
        if (targetInput) targetInput.focus();
        this.showToast(isEn() ? 'Failed to open file picker; you can paste path directly' : '未能调起系统文件弹窗，可直接粘贴文件路径', 'warning', 3500);
      }
    },

    pickFilesForModal() { return this.pickFiles(true); },

    async handleBrowserUpload(files) {
      if (!files || files.length === 0) return;
      const validExts = ['.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'];
      const imageFiles = Array.from(files).filter(f => validExts.some(ext => f.name.toLowerCase().endsWith(ext)));
      const en = isEn();
      if (imageFiles.length === 0) { this.showToast(en ? 'No supported image files selected (PNG/JPG/BMP/TIFF/WEBP)' : '未选择任何受支持的图像文件 (PNG/JPG/BMP/TIFF/WEBP)', 'warning', 3000); return; }
      const name = this.el?.welcomeSessionName?.value.trim() || 'Uploaded_Batch';
      const autoAdvance = this.el?.welcomeAutoAdvance?.checked ?? true;
      let mode = this.pipelineMode || 'mol_extract';
      const stageMap = { mol_only: ['mol'], mol_extract: ['separator', 'mol', 'compound'], full: ['separator', 'mol', 'doc', 'compound'] };
      const activeStages = stageMap[mode] || ['separator', 'mol', 'compound'];
      if (!stageMap[mode]) mode = 'mol_extract';
      const startBtn = document.getElementById('welcome-btn-start');
      const startLabel = window.MRI18n ? window.MRI18n.t('modal.newSession.start', '🚀 创建并启动任务', '🚀 Create & Start Task') : '🚀 Create & Start Task';
      try {
        if (startBtn) { startBtn.disabled = true; startBtn.innerHTML = `<span class="spinner"></span> ${en ? 'Uploading and creating session...' : '正在上传并创建会话...'}`; }
        this.showToast(en ? `Uploading ${imageFiles.length} files...` : `正在上传 ${imageFiles.length} 个文件...`, 'info', 2000);
        const session = await API.uploadBatch(imageFiles, { name, mode, active_stages: activeStages, auto_advance: autoAdvance });
        this.pipelineMode = mode; this.autoAdvance = autoAdvance;
        this.updateAutoAdvanceUI(autoAdvance);
        await this.selectSession(session.id);
        this.showToast(en ? `Session [${name}] created! Uploaded ${imageFiles.length} images` : `会话 [${name}] 创建成功！共上传 ${imageFiles.length} 张图像`, 'success', 3000);
      } catch (err) {
        this.showToast(en ? `Upload and create session failed: ${err.message}` : `上传创建会话失败: ${err.message}`, 'error', 4000);
      } finally {
        if (startBtn) { startBtn.disabled = false; startBtn.innerHTML = `${window.MRIcons ? window.MRIcons.get('play', { class: 'mr-icon-sm' }) : ''} ${startLabel}`; }
      }
    },

    openCreateSessionModal() {
      this.closeAllModals();
      const modal = document.getElementById('modal-create-session');
      if (!modal) return;
      this.selectedInputPath = null; this.selectedInputPaths = null;
      const pathInp = document.getElementById('modal-input-path');
      if (pathInp) pathInp.value = '';
      const pathFb = document.getElementById('modal-path-feedback');
      if (pathFb) { pathFb.style.display = 'none'; pathFb.className = 'path-validation-feedback'; pathFb.innerHTML = ''; }
      modal.querySelectorAll('.preset-chip').forEach(c => c.classList.remove('active'));
      const chkAuto = document.getElementById('modal-auto-advance');
      if (chkAuto) chkAuto.checked = true;
      const startBtn = document.getElementById('modal-btn-start-session');
      if (startBtn) startBtn.disabled = false;
      const now = new Date(), pad = n => String(n).padStart(2, '0');
      const freshName = `Batch_Review_${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}`;
      const inpName = document.getElementById('modal-session-name') || document.getElementById('new-session-name');
      if (inpName) { inpName.value = freshName; inpName.style.borderColor = ''; }
      const twinInp = document.getElementById('new-session-name');
      if (twinInp && twinInp !== inpName) twinInp.value = freshName;
      const nameFb = document.getElementById('modal-session-name-feedback');
      if (nameFb) { nameFb.style.display = 'none'; nameFb.textContent = ''; }
      this.setModalPipelineMode('mol_extract');
      modal.style.display = 'flex';
      if (inpName && inpName._validateUniqueness) inpName._validateUniqueness();
      if (pathInp) pathInp.focus();
    },

    closeCreateSessionModal() {
      const modal = document.getElementById('modal-create-session');
      if (modal) modal.style.display = 'none';
    },

    openNewSessionModal() { this.openCreateSessionModal(); },
    closeNewSessionModal() { this.closeCreateSessionModal(); },

    async _createSessionCore({ inputPath, inputPaths, name, exportPath, autoAdvance, mode, startBtn, onDone }) {
      const en = isEn();
      if (!inputPath && (!inputPaths || inputPaths.length === 0)) {
        this.showToast(en ? 'Please enter path or click button to select folder/files' : '请先输入待标注路径，或点击按钮打开文件夹/选择文件', 'warning', 3000);
        return;
      }
      const chkRes = await API.checkSessionName(name);
      if (chkRes && chkRes.exists) {
        this.showToast(window.MRI18n ? window.MRI18n.t('modal.newSession.nameDuplicate', '该会话名称已存在，请使用唯一名称', 'Session name already exists. Please use a unique name.') : 'Session name already exists. Please use a unique name.', 'warning', 3000);
        return;
      }
      let effectiveMode = mode || 'mol_extract';
      const stageMap = { mol_only: ['mol'], mol_extract: ['separator', 'mol', 'compound'], full: ['separator', 'mol', 'doc', 'compound'] };
      const activeStages = stageMap[effectiveMode] || ['separator', 'mol', 'compound'];
      if (!stageMap[effectiveMode]) effectiveMode = 'mol_extract';
      const startLabel = window.MRI18n ? window.MRI18n.t('modal.newSession.start', '🚀 创建并启动任务', '🚀 Create & Start Task') : '🚀 Create & Start Task';
      try {
        if (startBtn) { startBtn.disabled = true; startBtn.innerHTML = `<span class="spinner"></span> ${en ? 'Creating session...' : '正在创建会话...'}`; }
        this.showToast(en ? `Initializing session [${name}]...` : `正在初始化会话 [${name}]...`, 'info', 2000);
        const session = await API.createSession({
          name, input_path: inputPath, input_paths: inputPaths, export_path: exportPath || null,
          mode: effectiveMode, active_stages: activeStages, auto_advance: autoAdvance, async_tasks: true,
        });
        this.pipelineMode = effectiveMode; this.autoAdvance = autoAdvance;
        this.updateAutoAdvanceUI(autoAdvance);
        if (onDone) onDone();
        await this.selectSession(session.id);
        this.showToast(en ? `Session [${name}] created! Mode: ${effectiveMode}` : `会话 [${name}] 创建成功！模式: ${effectiveMode}`, 'success', 3000);
      } catch (err) {
        this.showToast(en ? `Create session failed: ${err.message}` : `创建会话失败: ${err.message}`, 'error', 4000);
      } finally {
        if (startBtn) { startBtn.disabled = false; startBtn.innerHTML = `${window.MRIcons ? window.MRIcons.get('play', { class: 'mr-icon-sm' }) : ''} ${startLabel}`; }
      }
    },

    async startSessionFromModal() {
      const startBtn = document.getElementById('modal-btn-start-session');
      if (startBtn && startBtn.disabled) return;
      const rawVal = (document.getElementById('modal-input-path')?.value || '').trim().replace(/^['"`“”‘’]+|['"`“”‘’]+$/g, '').trim();
      const isMultiList = this.selectedInputPaths && this.selectedInputPaths.length > 1 && rawVal === this.selectedInputPaths.join(';');
      let inputPath = isMultiList ? null : (rawVal || this.selectedInputPath);
      const inputPaths = isMultiList ? this.selectedInputPaths : null;
      if (inputPath) {
        const valRes = await this.validateModalInputPath(inputPath);
        if (!valRes || !valRes.valid) {
          this.showToast(isEn() ? `Path not found or invalid: ${valRes?.error || inputPath}` : `路径无法找到或无效: ${valRes?.error || inputPath}`, 'error', 3500);
          return;
        }
        inputPath = valRes.resolved_path;
      }
      const name = (document.getElementById('modal-session-name') || document.getElementById('new-session-name'))?.value.trim() || 'Batch_Review';
      const autoAdvance = document.getElementById('modal-auto-advance')?.checked ?? true;
      const activeRadio = document.querySelector('#modal-mode-selector input[name="modal-pipeline-mode"]:checked');
      const mode = activeRadio?.value || this.pipelineMode || 'mol_extract';

      await this._createSessionCore({
        inputPath, inputPaths, name, exportPath: null, autoAdvance, mode, startBtn,
        onDone: () => this.closeCreateSessionModal()
      });
    },

    async startSessionFromWelcome() {
      let inputPath = this.el?.welcomeInputPath?.value?.trim() || this.selectedInputPath;
      if (inputPath) inputPath = inputPath.replace(/^['"`“”‘’]+|['"`“”‘’]+$/g, '').trim();
      if (inputPath) {
        const checkRes = await this.validateInputPath(inputPath);
        if (!checkRes || !checkRes.valid) { this.showToast(isEn() ? `Path not found or invalid: ${checkRes?.error || inputPath}` : `路径无法找到或无效: ${checkRes?.error || inputPath}`, 'error', 3500); return; }
        inputPath = checkRes.resolved_path;
      }
      const name = this.el?.welcomeSessionName?.value.trim() || 'Patent_Batch_Review_01';
      const exportPath = this.el?.welcomeExportPath?.value.trim() || null;
      const autoAdvance = this.el?.welcomeAutoAdvance?.checked ?? true;
      const startBtn = document.getElementById('welcome-btn-start');

      await this._createSessionCore({
        inputPath, inputPaths: this.selectedInputPaths, name, exportPath, autoAdvance, mode: this.pipelineMode, startBtn
      });
    }
  };

  window.DialogNewSession = DialogNewSession;
})(window);
