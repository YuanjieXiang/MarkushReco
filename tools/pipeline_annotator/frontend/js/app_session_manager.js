/**
 * MarkushReco Pipeline Annotator - App: Session Manager & Lifecycle Sync
 * Handles session selection, initialization, mode badge updates, autoAdvance background worker, and stage tabs.
 */
(function (window) {
  'use strict';
  const AppSessionManager = {
    _initSSE() {
      API.listenEvents((eventType, data) => {
        if (eventType === 'sync') {
          if (!this.currentSession && typeof this.loadRecentSessions === 'function') { this.loadRecentSessions(); }
          return;
        }
        if (eventType === 'stage_progress') {
          if (data.stage === 'compound') return;
          const curTask = this.getCurrentTask();
          const isMatch = data.stage === this.currentStage || (this.currentStage === 'doc' && ['separator', 'mol', 'doc'].includes(data.stage));
          if (curTask && curTask.id === data.task_id && isMatch) this.handleRealStageProgress?.(data);
        } else if (eventType === 'stage_status') {
          this.updateTaskPill(data.task_id, data.stage, data.status);
          const curTask = this.getCurrentTask();
          if (curTask && curTask.id === data.task_id) {
            this.updateFooterStatus(curTask, this.currentStage);
            if (data.status === 'awaiting_review') {
              if (data.stage !== 'compound') {
                const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
                this._stopProgressTracker?.(isEn ? `✅ Stage [${data.stage}] model inference ready` : `✅ 阶段 [${data.stage}] 模型识别就绪`, true);
                this.showToast(isEn ? `Task ${curTask.image_name} stage [${data.stage}] inference complete!` : `任务 ${curTask.image_name} 阶段 [${data.stage}] 推理完成！`, 'success');
              }
              const isDocWorkbench = this.currentStage === 'doc' && ['separator', 'mol', 'doc'].includes(data.stage);
              if (!this._isConfirmingStage && !this._isInPlaceReRecognizing && (data.stage === this.currentStage || isDocWorkbench)) {
                this.loadStageData(data.task_id, this.currentStage);
              } else if (!this.currentStage && this.currentSession?.active_stages?.includes(data.stage)) {
                this.switchStage(this.pipelineMode === 'mol_only' ? 'mol' : 'doc');
              }
            } else if (data.status === 'failed' && data.stage !== 'compound') {
              const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
              this._stopProgressTracker?.(`❌ ${data.error || (isEn ? 'Model inference failed' : '模型推理失败')}`, false);
              if (this.showErrorDialog) {
                const det = data.details || {};
                this.showErrorDialog({
                  code: data.error_code || 'INFERENCE_FAILED',
                  title: isEn ? `Stage [${data.stage}] Execution Failed` : `阶段 [${data.stage}] 推理失败`,
                  message: data.error || (isEn ? 'Model inference failed' : '模型推理失败'),
                  details: data.details || data.error, suggestion: (isEn ? det.guide_en : det.guide_zh) || det.guide || '',
                  target_path: det.target_path || '', name: det.name || '', name_zh: det.name_zh, name_en: det.name_en,
                  asset_id: det.asset_id || '', can_auto_download: Boolean(det.can_auto_download),
                });
              }
            }
          }
        } else if (eventType === 'task_archived') {
          const task = this.tasks?.find(t => t.id === data.task_id);
          if (task) {
            const prevArchived = Boolean(task.is_archived);
            task.is_archived = Boolean(data.is_archived);
            this.scheduleRenderTaskTree ? this.scheduleRenderTaskTree(300) : this.renderTaskTree();
            const curTask = this.getCurrentTask();
            if (prevArchived !== task.is_archived && !this._isConfirmingStage && curTask && curTask.id === data.task_id && (this.currentStage === 'separator' || this.currentStage === 'doc')) { this.loadStageData(data.task_id, this.currentStage); }
          }
        } else if (eventType === 'task_review_status') {
          const task = this.tasks?.find(t => t.id === data.task_id);
          if (task && data.review_status) {
            task.review_status = data.review_status;
            this.scheduleRenderTaskTree ? this.scheduleRenderTaskTree(300) : this.renderTaskTree();
            this.scheduleUpdateProgressSummary ? this.scheduleUpdateProgressSummary(300) : this.updateProgressSummary();
          }
        } else if (eventType === 'session_status') {
          if (this.currentSession && data.session_id === this.currentSession.id) {
            if (data.name) {
              this.currentSession.name = data.name;
              this.updateSessionNameUI(data.name);
            }
            if (data.auto_advance !== undefined) {
              this.currentSession.auto_advance = data.auto_advance;
              this.autoAdvance = data.auto_advance;
              this.updateAutoAdvanceUI(data.auto_advance);
            }
            if (data.active_stages) {
              this.currentSession.active_stages = data.active_stages;
              this.updateStepTabs();
            }
          }
        } else if (eventType === 'queue_updated') {
          const curTask = this.getCurrentTask();
          if (curTask && curTask.id === data.task_id && data.stage === this.currentStage) {
            if (typeof this.handleQueueStatusUpdate === 'function') { this.handleQueueStatusUpdate(data); }
          }
        } else if (eventType === 'tasks_discovered' || eventType === 'tree_updated') {
          if (this.currentSession && data.session_id === this.currentSession.id) {
            this.scheduleRefreshTaskList ? this.scheduleRefreshTaskList(500) : this.refreshTaskList();
          }
        } else if (eventType === 'asset_progress' || eventType === 'asset_installed') {
          window.ResourceMonitor?.handleAssetEvent?.(eventType, data);
        }
      });
    },
    async loadInitialSession() {
      const params = new URLSearchParams(window.location.search);
      const sidParam = params.get('session_id') || params.get('session');
      if (sidParam) {
        try {
          await this.selectSession(sidParam);
          return;
        } catch (err) {
          console.warn('URL 指定会话不存在，降级为欢迎界面:', err);
        }
      }
      this.showWelcomeView();
    },
    resetSessionUIState() {
      this.tasks = [];
      this.currentTaskId = null;
      this.currentTaskIndex = -1;
      this.currentTask = null;
      this.currentMolecules = [];
      this.currentMolIndex = 0;
      this.taskMolecules = {};
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (this.el?.taskTree) {
        this.el.taskTree.innerHTML = `<div style="padding:16px; font-size:12px; color:var(--text-dim); text-align:center;">${isEn ? 'Loading tasks...' : '正在加载任务...'}</div>`;
      }
      if (this.boxEditor) {
        this.boxEditor.boxes = [];
        this.boxEditor.selectedBox = null;
        this.boxEditor.image = null;
        if (typeof this.boxEditor.render === 'function') this.boxEditor.render();
      }
      if (this.molEditor) {
        if (typeof this.molEditor.destroy === 'function') this.molEditor.destroy();
        this.molEditor.atoms = [];
        this.molEditor.bonds = [];
        this.molEditor.brackets = [];
        this.molEditor.positionVariations = [];
        if (typeof this.molEditor.render === 'function') this.molEditor.render();
      }
      // Reset Doc editor
      if (this.docBoxEditor) {
        this.docBoxEditor.boxes = [];
        this.docBoxEditor.selectedBox = null;
        this.docBoxEditor.image = null;
        if (typeof this.docBoxEditor.render === 'function') this.docBoxEditor.render();
      }
      // Reset Canvas Engine
      if (this.canvasEngine && typeof this.canvasEngine.clear === 'function') { this.canvasEngine.clear(); }
      // Clear Inspector & SMILES
      const inspectorContent = document.getElementById('inspector-body') || document.getElementById('inspector-content') || this.el?.inspectorBody;
      if (inspectorContent) inspectorContent.innerHTML = '';
      const smilesInp = document.getElementById('mol-smiles-input');
      if (smilesInp) smilesInp.value = '';
      const crumbFileName = document.getElementById('crumb-file-name');
      if (crumbFileName) crumbFileName.textContent = window.MRI18n ? window.MRI18n.t('crumb.noFile', '未选文件', 'No File Selected') : 'No File Selected';
      if (this.el?.crumbFile) this.el.crumbFile.style.display = 'none';
      const sepFileEl = document.getElementById('crumb-sep-file');
      if (sepFileEl) sepFileEl.style.display = 'none';
      if (this.el?.crumbMol) this.el.crumbMol.style.display = 'none';
    },
    async selectSession(sessionId) {
      this.resetSessionUIState();
      try {
        API.activateSession(sessionId).catch(e => console.warn('Failed to activate session:', e));
        const session = await API.getSession(sessionId);
        this.currentSession = session;
        if (session.mode) this.pipelineMode = session.mode;
        this.currentStage = this.pipelineMode === 'mol_only' ? 'mol' : 'doc';
        this.updateModeBadge(this.pipelineMode);
        this.updateSessionNameUI(session.name);
        this.autoAdvance = !!session.auto_advance;
        this.updateAutoAdvanceUI(this.autoAdvance);
        this.updateStepTabs();
        this.hideWelcomeView();
        await this.refreshTaskList();
        if (this.tasks && this.tasks.length > 0) {
          const awaitingIdx = this.tasks.findIndex((t) => t.status === 'awaiting_review');
          this.selectTask(awaitingIdx >= 0 ? awaitingIdx : 0);
        }
      } catch (err) {
        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        this.showToast(isEn ? `Failed to load session: ${err.message}` : `无法加载任务会话: ${err.message}`, 'error');
        if (!this.currentSession) this.showWelcomeView();
      }
    },
    updateModeBadge(mode) {
      if (!this.el.modeBadge) return;
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const t = (k, fb, ef) => (window.MRI18n ? window.MRI18n.t(k, fb, ef) : (isEn ? (ef || fb) : fb));
      const modeLabels = {
        'mol_only': t('mode.mol_only', '单分子识别', 'Single Mol OCSR'),
        'mol_extract': t('mode.mol_extract', '分子提取识别', 'Mol Extraction & OCSR'),
        'full': t('mode.full', '全流程马库什', 'Full Pipeline Markush'),
      };
      if (mode) {
        this.el.modeBadge.removeAttribute('data-i18n');
        const iconName = mode === 'mol_only' ? 'microscope' : (mode === 'mol_extract' ? 'crop' : 'flask');
        const iconHtml = window.MRIcons ? window.MRIcons.get(iconName, { class: 'mr-icon-xs' }) + ' ' : '';
        this.el.modeBadge.innerHTML = iconHtml + (modeLabels[mode] || mode);
        this.el.modeBadge.className = `topbar-badge badge-mode-${mode}`;
        this.el.modeBadge.style.display = 'inline-flex';
      } else {
        this.el.modeBadge.setAttribute('data-i18n', 'topbar.noMode');
        this.el.modeBadge.textContent = t('topbar.noMode', '未选模式', 'No Mode Selected');
        this.el.modeBadge.className = 'topbar-badge';
        this.el.modeBadge.style.display = 'none';
      }
    },
    async toggleAutoAdvance() {
      this.autoAdvance = !this.autoAdvance;
      this.updateAutoAdvanceUI(this.autoAdvance);
      if (this.currentSession) {
        try {
          await API.updateSession(this.currentSession.id, { auto_advance: this.autoAdvance });
          this.currentSession.auto_advance = this.autoAdvance;
        } catch (err) { console.warn('Failed to update session auto_advance on backend:', err); }
      }
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const msg = this.autoAdvance
        ? (window.MRI18n ? window.MRI18n.t('toast.autoAdvanceEnabled', '已开启自动连续推理 (自动连续执行各阶段模型预测)', 'Auto-advance enabled (runs consecutive stage models automatically)') : 'Auto-advance enabled')
        : (window.MRI18n ? window.MRI18n.t('toast.autoAdvanceDisabled', '已关闭自动连续推理 (每步等待人工确认后再执行)', 'Auto-advance disabled (pauses for manual review at each step)') : 'Auto-advance disabled');
      this.showToast(msg, this.autoAdvance ? 'success' : 'info', 2500);
    },
    updateSessionNameUI(name) {
      if (!this.el.sessionName) return;
      if (name) {
        delete this.el.sessionName.dataset.i18n;
        this.el.sessionName.removeAttribute('data-i18n');
        this.el.sessionName.textContent = name;
        this.el.sessionName.classList.add('has-session');
      } else {
        this.el.sessionName.dataset.i18n = 'topbar.noSession';
        this.el.sessionName.textContent = window.MRI18n ? window.MRI18n.t('topbar.noSession', '未加载会话', 'No Active Session') : 'No Active Session';
        this.el.sessionName.classList.remove('has-session');
      }
    },
    updateAutoAdvanceUI(enabled) {
      const onText = window.MRI18n ? window.MRI18n.t('common.on', '开', 'ON') : 'ON';
      const offText = window.MRI18n ? window.MRI18n.t('common.off', '关', 'OFF') : 'OFF';
      if (this.el.autoAdvanceStatusText) this.el.autoAdvanceStatusText.textContent = enabled ? onText : offText;
      const menuLabel = document.getElementById('menu-auto-advance-label');
      if (menuLabel) menuLabel.textContent = enabled ? onText : offText;
      if (this.el.btnToggleAutoAdvance) this.el.btnToggleAutoAdvance.classList.toggle('active', enabled);
      const welcomeChk = document.getElementById('welcome-auto-advance');
      if (welcomeChk) welcomeChk.checked = enabled;
      const settingsChk = document.getElementById('settings-auto-advance');
      if (settingsChk) settingsChk.checked = enabled;
    },
    destroyBoxEditor() {
      if (this.boxEditor) {
        try { this.boxEditor.destroy?.(); } catch (err) { console.warn('Error destroying BoxEditor:', err); }
        this.boxEditor = null;
      }
    },
    updateStepTabs() {
      const stepBar = document.getElementById('stage-step-bar');
      if (!stepBar) return;
      if (this.pipelineMode === 'mol_only') {
        stepBar.style.display = 'none';
        return;
      }

      stepBar.style.display = 'flex';
      const task = this.getCurrentTask();
      const active = this.currentSession ? this.currentSession.active_stages : ['separator', 'mol', 'doc', 'compound'];
      const hasCompound = active.includes('compound');

      stepBar.querySelectorAll('.step-tab').forEach((tab) => {
        const stage = tab.dataset.stage;
        if (stage !== 'doc' && (stage !== 'compound' || !hasCompound)) {
          tab.style.display = 'none';
          return;
        }
        tab.style.display = 'inline-block';
        const isCurrent = stage === 'doc' ? (this.currentStage !== 'compound') : (this.currentStage === 'compound');
        tab.classList.toggle('active', isCurrent);
        if (tab.dataset.i18n && window.MRI18n) tab.textContent = window.MRI18n.t(tab.dataset.i18n);

        const st = task?.stage_statuses?.[stage] || task?.stage_statuses?.['separator'] || null;
        tab.classList.remove('disabled');
        const stLabel = st && window.MRI18n ? window.MRI18n.t(`status.${st}`, st) : (st || (window.MRI18n ? window.MRI18n.t('status.ready') : '就绪'));
        tab.onclick = () => {
          if (this.currentStage === 'mol' && stage === 'doc') return window.UnifiedWorkbench?.returnToWorkbench ? window.UnifiedWorkbench.returnToWorkbench(this) : this.switchStage('doc');
          this.switchStage(stage);
        };
      });

      stepBar.querySelectorAll('.step-tab-arrow').forEach((arrow) => {
        arrow.style.display = (arrow.dataset.after === 'doc' && hasCompound) ? 'inline-block' : 'none';
      });

      this.updateBreadcrumbs();
    }
  };

  window.AppSessionManager = AppSessionManager;
})(window);
