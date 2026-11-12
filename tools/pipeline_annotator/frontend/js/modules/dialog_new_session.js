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
      this._updateDocTierNotice(this.pipelineMode, false);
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
      this._updateDocTierNotice(this.pipelineMode, true);
      if (this._pendingBrowserFiles && this._pendingBrowserFiles.length > 0) {
        this._renderStagedFileFeedback(this._pendingBrowserFiles[0]);
      } else {
        const inputVal = document.getElementById('modal-input-path')?.value?.trim();
        if (inputVal) this.validateModalInputPath(inputVal);
      }
    },

    async _updateDocTierNotice(mode, forModal = true) {
      const containerId = forModal ? 'modal-doc-tier-notice' : 'welcome-doc-tier-notice';
      let noticeEl = document.getElementById(containerId);
      if (mode !== 'full') {
        if (noticeEl) noticeEl.style.display = 'none';
        return;
      }
      let doc = window.ResourceMonitor?._doctor;
      if (!doc && window.API?.getSystemDoctor) {
        try { doc = await window.API.getSystemDoctor(); } catch (_) {}
      }
      if (!doc || doc.doc_ready) {
        if (noticeEl) noticeEl.style.display = 'none';
        return;
      }
      const anchor = forModal ? document.getElementById('modal-mode-selector') : document.querySelector('.welcome-view .mode-selector');
      if (!anchor) return;
      if (!noticeEl) {
        noticeEl = document.createElement('div');
        noticeEl.id = containerId;
        noticeEl.className = 'path-validation-feedback feedback-warning';
        noticeEl.style.marginTop = '8px';
        anchor.insertAdjacentElement('afterend', noticeEl);
      }
      const en = isEn();
      const missDocPub = doc.summary?.missing_doc_public || [];
      const missDocPkg = doc.summary?.missing_doc_packages || [];
      const msg = en
        ? 'Full-page document parsing requires optional Tier 2 (Doc) models/packages. Mode 1 & Mode 2 work out of the box with Tier 1 Core.'
        : '整页文献解析模式需加载第二档文档扩展组件 (OXR 版面 / MinerU ONNX)；若仅需分子框选与识别，推荐使用上方前两种核心模式。';
      const pkgHint = missDocPkg.length > 0
        ? `<div style="font-size:11px;margin-top:3px;font-family:monospace;">pip install -r requirements-doc.txt</div>`
        : '';
      const dlBtn = missDocPub.length > 0
        ? `<button type="button" class="btn btn-xs btn-secondary" style="margin-left:auto;white-space:nowrap;" data-action="install-doc-tier">${en ? 'Install Doc Models' : '一键下载文档模型'}</button>`
        : '';
      noticeEl.style.display = 'flex';
      noticeEl.innerHTML = `<div class="feedback-text" style="flex:1;"><strong>${en ? 'Optional Document Tier Not Installed' : '第二档整页文档扩展未安装'}</strong><div style="font-size:11px;opacity:0.9;">${msg}</div>${pkgHint}</div>${dlBtn}`;
      const btn = noticeEl.querySelector('[data-action="install-doc-tier"]');
      if (btn) {
        btn.onclick = async () => {
          btn.disabled = true;
          btn.textContent = en ? 'Downloading...' : '后台下载中...';
          try {
            await window.API.installAssets(null, 'doc');
            this.showToast(en ? 'Started downloading Document Tier models in background...' : '已在后台启动第二档文档扩展模型下载...', 'info', 3000);
          } catch (e) {
            btn.disabled = false;
            this.showToast(String(e.message || e), 'error', 3000);
          }
        };
      }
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
        if (res && res.remote_unsupported) {
          this.showToast(en ? 'Remote mode: please enter the server folder path directly or upload a single file.' : '远程访问请直接在路径输入框填写服务端文件夹路径，或上传单文件。', 'info', 3000);
          if (targetInput) targetInput.focus();
          return;
        }
        if (res && res.path) {
          this._pendingBrowserFiles = null;
          this.selectedInputPath = res.path; this.selectedInputPaths = null;
          if (targetInput) targetInput.value = res.path;
          if (forModal) await this.validateModalInputPath(res.path);
          else await this.validateInputPath(res.path);
          this.showToast(en ? `Selected directory: ${res.path}` : `已选择目录: ${res.path}`, 'success', 2000);
        } else if (res && res.cancelled) {
          if (targetInput) targetInput.focus();
          this.showToast(en ? 'Selection cancelled; you can paste path directly' : '已取消选择，可直接在输入框粘贴绝对路径', 'info', 2500);
        }
      } catch (_) {
        if (targetInput) targetInput.focus();
        this.showToast(isEn() ? 'Failed to open folder picker; you can paste path directly' : '未能调起系统文件夹弹窗，可直接粘贴路径', 'warning', 3500);
      }
    },

    syncLocalityUI() {
      const isLocal = window.DialogAuth?.authStatus?.is_localhost !== false;
      const btnBrowseDir = document.getElementById('modal-btn-browse-dir');
      const pathInput = document.getElementById('modal-input-path');
      const remoteHint = document.getElementById('modal-remote-path-hint');
      if (btnBrowseDir) btnBrowseDir.style.display = isLocal ? '' : 'none';
      if (remoteHint) remoteHint.style.display = isLocal ? 'none' : 'block';
      if (pathInput && window.MRI18n) {
        pathInput.placeholder = isLocal
          ? window.MRI18n.t('modal.newSession.pathPlaceholder', '选择本地文件夹（多文件）、上传单文件，或粘贴路径...', 'Select folder (multi-file), upload a single file, or paste path...')
          : window.MRI18n.t('modal.newSession.remotePathPlaceholder', '输入服务端文件夹路径（多文件），或点击右侧上传单文件...', 'Enter server folder/file path (multi-file), or upload a single file...');
      }
    },

    pickDirectoryForModal() {
      this.initModalPickers();
      return this.pickDirectory(true);
    },

    pickFilesForModal() {
      const picker = document.getElementById('modal-file-picker');
      if (picker) {
        this.initModalPickers();
        picker.value = '';
        picker.click();
        return;
      }
      return this.pickFiles(true);
    },

    clearStagedLocalFile(clearInput = true) {
      this._pendingBrowserFiles = null;
      const picker = document.getElementById('modal-file-picker');
      if (picker) picker.value = '';
      if (clearInput) {
        const inp = document.getElementById('modal-input-path');
        if (inp) inp.value = '';
        this.selectedInputPath = null;
        this.selectedInputPaths = null;
        const fb = document.getElementById('modal-path-feedback');
        if (fb) { fb.style.display = 'none'; fb.className = 'path-validation-feedback'; fb.innerHTML = ''; }
      }
    },

    _renderStagedFileFeedback(file) {
      const feedbackEl = document.getElementById('modal-path-feedback');
      if (!feedbackEl || !file) return true;
      const en = isEn();
      const mode = document.querySelector('#modal-mode-selector input[name="modal-pipeline-mode"]:checked')?.value || this.pipelineMode || 'mol_extract';
      const isPdf = file.name.toLowerCase().endsWith('.pdf');
      const safeName = file.name.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
      feedbackEl.style.display = 'flex';
      if (mode === 'mol_only' && isPdf) {
        feedbackEl.className = 'path-validation-feedback feedback-error';
        feedbackEl.innerHTML = `<span class="feedback-icon">${window.MRIcons ? window.MRIcons.get('xCircle', { class: 'mr-icon-sm' }) : '✕'}</span>
          <div class="feedback-text" style="flex:1;"><div><strong>${en ? 'Mode 1 Rejects PDF Files' : '模式一仅支持单张图片，不支持 PDF'}</strong></div>
          <div style="font-size:11px; opacity:0.9;">${en ? 'Switch to Mode 2 / Mode 3, or choose an image file.' : '请切换至模式二 / 模式三，或重新选择图片文件。'}</div></div>
          <button type="button" class="btn btn-xs btn-secondary" id="btn-clear-staged-file">${en ? 'Clear' : '清除'}</button>`;
        feedbackEl.querySelector('#btn-clear-staged-file')?.addEventListener('click', () => this.clearStagedLocalFile(true));
        return false;
      }
      const badge = isPdf
        ? (en ? 'Local PDF Ready to Upload' : '待上传本地 PDF 文档')
        : (en ? 'Local Single Image Ready to Upload' : '待上传本地单张图像');
      feedbackEl.className = 'path-validation-feedback feedback-success';
      feedbackEl.innerHTML = `<span class="feedback-icon">${window.MRIcons ? window.MRIcons.get('checkCircle', { class: 'mr-icon-sm' }) : '✓'}</span>
        <div class="feedback-text" style="flex:1;"><div><strong>${badge}</strong></div>
        <div style="font-size:11px; opacity:0.85; font-family:monospace;">${safeName} (${(file.size / 1024).toFixed(1)} KB)</div></div>
        <button type="button" class="btn btn-xs btn-secondary" id="btn-clear-staged-file">${en ? 'Clear' : '清除'}</button>`;
      feedbackEl.querySelector('#btn-clear-staged-file')?.addEventListener('click', () => this.clearStagedLocalFile(true));
      return true;
    },

    _stageSingleLocalFile(file) {
      const en = isEn();
      const validExts = ['.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp', '.pdf'];
      if (!file || !validExts.some(ext => file.name.toLowerCase().endsWith(ext))) {
        this.showToast(en ? 'Unsupported file type. Supported: PNG, JPG, BMP, TIFF, WEBP, PDF' : '不支持的文件格式，仅支持单张图像 (PNG/JPG/BMP/TIFF/WEBP) 或 PDF', 'warning', 3200);
        return false;
      }
      this._pendingBrowserFiles = [file];
      this.selectedInputPath = null;
      this.selectedInputPaths = null;
      const targetInput = document.getElementById('modal-input-path');
      if (targetInput) targetInput.value = file.name;
      const nameInput = document.getElementById('modal-session-name') || document.getElementById('new-session-name');
      if (nameInput && (!nameInput.value.trim() || nameInput.value.trim().startsWith('Batch_Review'))) {
        const stem = file.name.replace(/\.[^/.]+$/, '').replace(/[^\w.-]/g, '_');
        nameInput.value = stem || 'Single_File_Review';
      }
      const ok = this._renderStagedFileFeedback(file);
      this.showToast(
        ok
          ? (en ? `Staged single file for upload: ${file.name}` : `已选定待上传单文件: ${file.name}`)
          : (en ? 'Mode 1 only supports images; switch to Mode 2 or 3 for PDF.' : '模式一仅支持图像，上传 PDF 请切换至模式二或模式三'),
        ok ? 'success' : 'warning',
        2600
      );
      return ok;
    },

    initModalPickers() {
      const filePicker = document.getElementById('modal-file-picker');
      const en = isEn();

      if (filePicker && !filePicker._mrBound) {
        filePicker._mrBound = true;
        filePicker.addEventListener('change', (e) => {
          const files = Array.from(e.target.files || []);
          if (files.length === 0) return;
          if (files.length > 1) {
            this.showToast(en ? 'Upload only supports 1 file. For multiple files, enter a server folder path.' : '上传仅支持 1 个文件；多个文件请输入服务端文件夹路径。', 'warning', 3500);
            filePicker.value = '';
            return;
          }
          this._stageSingleLocalFile(files[0]);
        });
      }

      const dropTarget = document.querySelector('#modal-create-session .path-input-group');
      if (dropTarget && !dropTarget._mrDropBound) {
        dropTarget._mrDropBound = true;
        dropTarget.addEventListener('dragover', (e) => { e.preventDefault(); e.stopPropagation(); dropTarget.classList.add('dragover'); });
        dropTarget.addEventListener('dragleave', (e) => { e.preventDefault(); e.stopPropagation(); dropTarget.classList.remove('dragover'); });
        dropTarget.addEventListener('drop', (e) => {
          e.preventDefault(); e.stopPropagation(); dropTarget.classList.remove('dragover');
          const dropped = Array.from(e.dataTransfer?.files || []);
          if (dropped.length === 0) return;
          if (dropped.length > 1) {
            this.showToast(en ? 'Drag-and-drop only supports a single file. For multiple files, enter a server folder path.' : '拖放上传仅支持单个文件；多个文件请输入服务端文件夹路径。', 'warning', 3800);
            return;
          }
          this._stageSingleLocalFile(dropped[0]);
        });
      }
    },

    async handleBrowserUpload(files) {
      if (!files || files.length === 0) return false;
      const en = isEn();
      if (files.length > 1) {
        this.showToast(en ? 'Remote upload only supports 1 file. Please enter a server folder path for batches.' : '远程上传仅支持单个文件；多个文件请输入服务端文件夹路径。', 'warning', 3500);
        return false;
      }
      const f = files[0];
      const activeRadio = document.querySelector('#modal-mode-selector input[name="modal-pipeline-mode"]:checked');
      let mode = activeRadio?.value || this.pipelineMode || 'mol_extract';
      const stageMap = { mol_only: ['mol'], mol_extract: ['separator', 'mol', 'compound'], full: ['separator', 'mol', 'doc', 'compound'] };
      const activeStages = stageMap[mode] || ['separator', 'mol', 'compound'];
      if (!stageMap[mode]) mode = 'mol_extract';
      if (mode === 'mol_only' && f.name.toLowerCase().endsWith('.pdf')) {
        this._renderStagedFileFeedback(f);
        this.showToast(en ? 'Mode 1 rejects PDFs. Switch to Mode 2 or Mode 3 first.' : '模式一不支持 PDF，请切换至模式二或模式三。', 'warning', 3500);
        return false;
      }

      const modalName = (document.getElementById('modal-session-name') || document.getElementById('new-session-name'))?.value.trim();
      let name = modalName || this.el?.welcomeSessionName?.value.trim() || 'Uploaded_File';
      try {
        const chk = await API.checkSessionName(name);
        if (chk && chk.exists) name = `${name}_${Date.now().toString().slice(-4)}`;
      } catch (_) {}
      const autoAdvance = document.getElementById('modal-auto-advance')?.checked ?? (this.el?.welcomeAutoAdvance?.checked ?? true);
      const startBtn = document.getElementById('modal-btn-start-session') || document.getElementById('welcome-btn-start');
      const startLabel = window.MRI18n ? window.MRI18n.t('modal.newSession.start', '🚀 创建并启动任务', '🚀 Create & Start Task') : '🚀 Create & Start Task';
      try {
        if (startBtn) { startBtn.disabled = true; startBtn.innerHTML = `<span class="spinner"></span> ${en ? 'Uploading file...' : '正在上传文件并创建会话...'}`; }
        this.showToast(en ? `Uploading ${f.name}...` : `正在上传 ${f.name}...`, 'info', 2000);
        const formData = new FormData();
        formData.append('files', f);
        formData.append('name', name);
        formData.append('mode', mode);
        formData.append('active_stages', JSON.stringify(activeStages));
        formData.append('auto_advance', String(autoAdvance));
        formData.append('async_tasks', 'false');
        const session = await API.uploadSession(formData);
        this.pipelineMode = mode; this.autoAdvance = autoAdvance;
        this.updateAutoAdvanceUI(autoAdvance);
        this._pendingBrowserFiles = null;
        this.closeCreateSessionModal();
        await this.selectSession(session.id);
        this.showToast(en ? `Session [${name}] created from ${f.name}` : `会话 [${name}] 创建成功！已载入 ${f.name}`, 'success', 3000);
        return true;
      } catch (err) {
        this.showToast(en ? `Upload failed: ${err.message}` : `上传创建会话失败: ${err.message}`, 'error', 4000);
        return false;
      } finally {
        if (startBtn) { startBtn.disabled = false; startBtn.innerHTML = `${window.MRIcons ? window.MRIcons.get('play', { class: 'mr-icon-sm' }) : ''} ${startLabel}`; }
      }
    },

    openCreateSessionModal() {
      this.closeAllModals();
      const modal = document.getElementById('modal-create-session');
      if (!modal) return;
      this.clearStagedLocalFile(true);
      this.initModalPickers();
      this.syncLocalityUI();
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
      document.getElementById('modal-input-path')?.focus();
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
        this.showToast(en ? 'Please enter a folder/file path or upload a single file' : '请先输入文件夹/文件路径或上传单个文件', 'warning', 3000);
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
      if (window.DialogAuth && typeof window.DialogAuth.checkCanEdit === 'function' && !window.DialogAuth.checkCanEdit()) return;
      const startBtn = document.getElementById('modal-btn-start-session');
      if (startBtn && startBtn.disabled) return;
      if (this._pendingBrowserFiles && this._pendingBrowserFiles.length > 0) {
        await this.handleBrowserUpload(this._pendingBrowserFiles);
        return;
      }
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
