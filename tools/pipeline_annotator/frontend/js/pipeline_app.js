/**
 * Main Application Orchestrator for Pipeline Annotator
 * High-Cohesion Domain Architecture with Modular Prototype Extension
 * Features: Classic Desktop Topbar, Dual Canvas GAUSSIAN, SSE Realtime Poll, Zero-Latency Navigation
 */
class PipelineApp {
  constructor() {
    this.currentSession = null;
    this.tasks = [];
    this.currentTaskIndex = -1;
    this.currentStage = 'separator'; // 'separator' | 'mol' | 'doc' | 'compound'
    this.currentStageData = null;

    // Sub-editors
    this.boxEditor = null;
    this.molEditor = null;
    this.canvasEngine = null;
    this.docBoxEditor = null;
    this.selectedMolIndex = 0;
    this.selectedDocRegionId = null;

    // Stage 3 Table Editor State
    this.tableEditorMode = 'grid'; // 'grid' | 'md'

    // Workspace & Session configuration state
    this.selectedInputPath = null;
    this.selectedInputPaths = null;
    this.pipelineMode = 'full'; // 'full' | 'mol_extract' | 'mol_only'
    this.autoAdvance = true;
    this.autoSaveProps = localStorage.getItem('pipeline_auto_save_props') !== 'false';
    this.autoSaveOnNav = localStorage.getItem('pipeline_auto_save_nav') !== 'false';
    this._isLoadingStageData = false;
    this._compoundDirtyTasks = new Set();

    // Theme state
    this.theme = localStorage.getItem('pipeline_theme') || 'theme-dark';
    document.body.className = this.theme;

    this._initElements();
    this._bindEvents();
    this._initSSE();
    window.addEventListener('beforeunload', (e) => {
      const isDirty = (this.boxEditor && this.boxEditor.isDirty) ||
                      (this.molEditor && this.molEditor.isDirty) ||
                      (this.docBoxEditor && this.docBoxEditor.isDirty) ||
                      (this._compoundDirtyTasks && this._compoundDirtyTasks.size > 0);
      if (isDirty) {
        e.preventDefault();
        e.returnValue = '';
        return '';
      }
    });
    if (typeof DialogAuth !== 'undefined' && DialogAuth.init) {
      DialogAuth.init();
    }
    if (typeof window !== 'undefined' && window.ResourceMonitor && window.ResourceMonitor.init) {
      window.ResourceMonitor.init();
    }
    this.loadInitialSession();
    API.getSystemSettings?.().then((sys) => {
      if (sys && typeof sys.auto_save_props === 'boolean') {
        this.autoSaveProps = sys.auto_save_props;
        localStorage.setItem('pipeline_auto_save_props', String(sys.auto_save_props));
      }
    }).catch(() => {});
  }

  autoSaveStageIfEnabled(taskId, stageName, payload) {
    if (taskId && this._compoundDirtyTasks) this._compoundDirtyTasks.add(taskId);
    if (this.autoSaveProps === false) return Promise.resolve(null);
    if (!taskId || !window.API?.saveStageData) return Promise.resolve(null);
    return window.API.saveStageData(taskId, stageName, payload, false).catch(() => null);
  }

  toggleTheme() {
    this.theme = this.theme === 'theme-dark' ? 'theme-light' : 'theme-dark';
    document.body.className = this.theme;
    localStorage.setItem('pipeline_theme', this.theme);
    const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
    const msg = this.theme === 'theme-light'
      ? (window.MRI18n ? window.MRI18n.t('toast.themeLight', '已切换至浅色主题', 'Switched to Light theme') : 'Switched to Light theme')
      : (window.MRI18n ? window.MRI18n.t('toast.themeDark', '已切换至深色主题', 'Switched to Dark theme') : 'Switched to Dark theme');
    this.showToast(msg, 'info', 1500);
  }

  _initElements() {
    this.taskMolecules = {};
    this.expandedTasks = new Set();
    this.isLeftSidebarCollapsed = false;
    this.isRightSidebarCollapsed = false;

    this.el = {
      sessionName: document.getElementById('topbar-session-name') || document.getElementById('session-name'),
      modeBadge: document.getElementById('topbar-mode-badge'),
      btnAutoAdvance: document.getElementById('topbar-btn-auto-advance'),
      autoAdvanceStatusText: document.getElementById('topbar-auto-status'),
      btnThemeToggle: document.getElementById('topbar-btn-theme'),

      workbenchSubtopbar: document.getElementById('workbench-subtopbar'),
      btnExpandLeft: document.getElementById('btn-expand-left'), btnExpandRight: document.getElementById('btn-expand-right'),
      btnCollapseLeft: document.getElementById('btn-collapse-left'), btnCollapseRight: document.getElementById('btn-collapse-right'),
      crumbSession: document.getElementById('crumb-session'), crumbSessionName: document.getElementById('crumb-session-name'),
      crumbSepFile: document.getElementById('crumb-sep-file'), crumbFile: document.getElementById('crumb-file'),
      crumbFileName: document.getElementById('crumb-file-name'), crumbSepMol: document.getElementById('crumb-sep-mol'),
      crumbMol: document.getElementById('crumb-mol'), crumbMolName: document.getElementById('crumb-mol-name'),
      crumbMolBadge: document.getElementById('crumb-mol-badge'), subtopbarStageBadge: document.getElementById('subtopbar-stage-badge'),
      subtopbarStageLabel: document.getElementById('subtopbar-stage-label'),

      sidebarLeft: document.getElementById('sidebar-left'), sidebarRight: document.getElementById('sidebar-right'),
      taskTreeContainer: document.getElementById('task-tree-container'), taskFilterInput: document.getElementById('task-filter-input'),
      taskCountBadge: document.getElementById('task-count-badge'), btnRefreshTasks: document.getElementById('btn-refresh-tasks'),

      stageStepBar: document.getElementById('stage-step-bar'), workbenchFooter: document.getElementById('workbench-footer'),
      footerStatusPill: document.getElementById('footer-status-pill'), footerMetaText: document.getElementById('footer-meta-text'),
      btnConfirm: document.getElementById('btn-confirm-stage'), btnRetry: document.getElementById('footer-btn-retry'),

      workbench: document.getElementById('workbench-container'), welcomeView: document.getElementById('welcome-view'),
      stageSeparator: document.getElementById('stage-separator-view'), stageMol: document.getElementById('stage-mol-view'),
      stageDocLayout: document.getElementById('stage-doc-layout-view') || document.getElementById('stage-doc-view'),
      stageDocOcr: document.getElementById('stage-doc-ocr-view') || document.getElementById('stage-doc-view'),
      stageDoc: document.getElementById('stage-doc-view'), stageCompound: document.getElementById('stage-compound-view'),

      inspectorBadge: document.getElementById('inspector-badge'), inspectorBody: document.getElementById('inspector-body'),
      btnCleanSlate: document.getElementById('toolbox-btn-clean-slate'), progressBarFill: document.getElementById('progress-bar-fill'),
      progressStatsText: document.getElementById('progress-stats-text'),

      modalCreateSession: document.getElementById('modal-create-session'), modalRecentSessions: document.getElementById('modal-recent-sessions'),
      modalManageSessions: document.getElementById('modal-manage-sessions'), modalExport: document.getElementById('modal-export'),
      modalShortcuts: document.getElementById('modal-shortcuts'), modalWorkspaceSettings: document.getElementById('modal-workspace-settings'),

      modalInputPath: document.getElementById('modal-input-path'), modalPathFeedback: document.getElementById('modal-path-feedback'),
      modalSessionName: document.getElementById('modal-session-name') || document.getElementById('new-session-name'),
      modalAutoAdvance: document.getElementById('modal-auto-advance'), modalBtnStart: document.getElementById('modal-btn-start-session'),
      welcomeSessionName: document.getElementById('welcomeSessionName') || document.getElementById('welcome-session-name'),
    };
  }

  _bindEvents() {
    // Menu Dropdown Toggles
    document.querySelectorAll('.menu-item').forEach((item) => {
      const trigger = item.querySelector('.menu-trigger');
      if (trigger) {
        trigger.addEventListener('click', (e) => {
          e.stopPropagation();
          const wasActive = item.classList.contains('active');
          document.querySelectorAll('.menu-item').forEach(m => m.classList.remove('active'));
          if (!wasActive) item.classList.add('active');
        });
      }
    });

    document.addEventListener('click', () => {
      document.querySelectorAll('.menu-item').forEach(m => m.classList.remove('active'));
    });

    // Menubar Actions
    const bindClick = (id, fn) => { const el = document.getElementById(id); if (el) el.addEventListener('click', fn); };
    bindClick('menu-new-session', () => this.openCreateSessionModal());
    bindClick('menu-recent-sessions', () => this.openRecentSessionsModal());
    bindClick('menu-manage-sessions', () => this.openManageSessionsModal());
    bindClick('menu-export', () => this.openExportModal());
    bindClick('menu-close-session', () => this.closeCurrentSession());

    bindClick('menu-undo', () => this.undo());
    bindClick('menu-redo', () => this.redo());
    bindClick('menu-clean-slate', () => this.handleCleanSlate());
    bindClick('menu-reset-stage', () => this.retryCurrentStage());

    bindClick('menu-fit-screen', () => this.fitScreen());
    bindClick('menu-actual-size', () => this.actualSize());
    bindClick('menu-toggle-left-sidebar', () => this.toggleSidebar('left'));
    bindClick('menu-toggle-right-sidebar', () => this.toggleSidebar('right'));
    bindClick('menu-theme-toggle', () => this.toggleTheme());

    bindClick('menu-toggle-auto-advance', () => this.toggleAutoAdvance());
    bindClick('menu-calc-smiles', () => this.recalculateCurrentSmiles());
    bindClick('menu-retry-stage', () => this.retryCurrentStage());

    bindClick('menu-shortcuts-help', () => this.openShortcutsModal());
    bindClick('menu-about', () => this.showAbout());

    // Topbar Quick Buttons
    this.el.btnAutoAdvance?.addEventListener('click', () => this.toggleAutoAdvance());
    this.el.btnThemeToggle?.addEventListener('click', () => this.toggleTheme());

    // Footer Actions
    this.el.btnConfirm?.addEventListener('click', () => this.confirmCurrentStage());
    this.el.btnRetry?.addEventListener('click', () => this.retryCurrentStage());
    bindClick('footer-btn-fit', () => this.fitScreen());
    bindClick('footer-btn-100', () => this.actualSize());
    bindClick('footer-btn-zoomin', () => this.zoom(1.2));
    bindClick('footer-btn-zoomout', () => this.zoom(0.8));

    // Right Toolbox Actions
    this.el.btnCleanSlate?.addEventListener('click', () => this.handleCleanSlate());
    bindClick('toolbox-btn-calc-smiles', () => this.recalculateCurrentSmiles());
    bindClick('toolbox-btn-reocr', () => this.handleReOcrTrigger());

    // Tree Refresh & Filter
    this.el.btnRefreshTasks?.addEventListener('click', () => this.refreshTaskList());
    this.el.taskFilterInput?.addEventListener('input', () => this.renderTaskTree());

    // Sidebar Collapse / Expand buttons
    bindClick('btn-collapse-left', () => this.toggleSidebar('left', true));
    bindClick('btn-expand-left', () => this.toggleSidebar('left', false));
    bindClick('btn-collapse-right', () => this.toggleSidebar('right', true));
    bindClick('btn-expand-right', () => this.toggleSidebar('right', false));

    // Breadcrumbs Navigation Click Handlers
    bindClick('crumb-file', () => {
      const t = this.getCurrentTask();
      if (!t) return;
      this.scrollToTaskInTree(t.id);
      if (this.currentStage === 'mol' && this.pipelineMode !== 'mol_only') {
        if (window.UnifiedWorkbench?.returnToWorkbench) window.UnifiedWorkbench.returnToWorkbench(this);
        else this.switchStage('doc');
      } else if (this.currentStage === 'compound') {
        this.switchStage(this.pipelineMode === 'mol_only' ? 'mol' : 'doc');
      }
    });
    bindClick('crumb-mol', () => {
      const task = this.getCurrentTask();
      if (!task) return;
      const mols = (this.currentStageData?.molecules?.length ? this.currentStageData.molecules : this.taskMolecules[task.id]) || [];
      if (mols.length > 1) {
        const nextIdx = ((this.selectedMolIndex || 0) + 1) % mols.length;
        this.selectMolecule(nextIdx, mols);
      }
    });

    // Landing Welcome Screen Card Action Buttons
    bindClick('welcome-btn-new-modal', () => this.openCreateSessionModal());
    bindClick('welcome-btn-open-recent', () => this.openRecentSessionsModal());
    bindClick('welcome-btn-open-manage', () => this.openManageSessionsModal());

    // Workspace Settings Modal Event Listeners
    bindClick('menu-workspace-settings', () => this.openWorkspaceSettings());
    bindClick('menu-settings', () => this.openWorkspaceSettings());
    bindClick('topbar-btn-settings', () => this.openWorkspaceSettings());
    bindClick('btn-close-workspace-settings', () => this.closeWorkspaceSettings());
    bindClick('btn-close-settings', () => this.closeWorkspaceSettings());
    bindClick('btn-cancel-workspace-settings', () => this.closeWorkspaceSettings());
    bindClick('btn-save-workspace-settings', () => this.saveWorkspaceSettings());

    // Diagnostic & Error Feedback Modal Event Listeners
    bindClick('btn-close-error-diag', () => this.closeErrorDialog());
    bindClick('btn-error-diag-confirm', () => this.closeErrorDialog());
    bindClick('btn-error-diag-action', () => {
      const p = this._lastErrorDialogPayload || {};
      const t = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, zh, en) : (window.MRI18n?.currentLang === 'en-US' ? en : zh));
      if (p.can_auto_download && p.asset_id) {
        const btn = document.getElementById('btn-error-diag-action');
        if (btn) { btn.disabled = true; btn.textContent = t('errorDiag.downloading', '正在下载...', 'Downloading...'); }
        API.installAssets([p.asset_id]).then(() => {
          this.showToast?.(t('errorDiag.downloadStarted', '已在后台启动下载，请关注进度', 'Background download started'), 'info');
        }).catch(err => {
          this.showToast?.(String(err.message || err), 'error');
        }).finally(() => { if (btn) btn.disabled = false; });
      } else if (p.target_path) {
        navigator.clipboard?.writeText(p.target_path).then(() => {
          this.showToast?.(t('errorDiag.copied', '已复制目标路径', 'Target path copied'), 'success');
        });
      }
    });

    bindClick('btn-error-diag-settings', () => {
      this.closeErrorDialog();
      this.openWorkspaceSettings?.();
    });
    bindClick('btn-error-diag-copy', () => {
      const p = this._lastErrorDialogPayload || {};
      const txt = `[MarkushReco Diagnostic]\nTitle: ${p.title || ''}\nCode: ${p.code || ''}\nMessage: ${p.message || ''}\nSuggestion: ${p.suggestion || ''}\nDetails: ${typeof p.details === 'object' ? JSON.stringify(p.details) : (p.details || '')}`;
      navigator.clipboard?.writeText(txt).then(() => {
        const btnTxt = document.getElementById('btn-error-diag-copy-text');
        if (btnTxt) {
          const old = btnTxt.textContent;
          btnTxt.textContent = window.MRI18n ? window.MRI18n.t('common.copied', '已复制', 'Copied') : 'Copied';
          setTimeout(() => { btnTxt.textContent = old; }, 1500);
        }
      }).catch(() => {});
    });

    // Language Switching Event Listeners
    bindClick('menu-lang-zh', () => { if (window.MRI18n) window.MRI18n.setLanguage('zh-CN'); });
    bindClick('menu-lang-en', () => { if (window.MRI18n) window.MRI18n.setLanguage('en-US'); });

    if (window.MRI18n) {
      window.MRI18n.onLanguageChange(() => {
        this.updateStepTabs();
        this.updateFooterStatus(this.getCurrentTask(), this.currentStage);
        this.updateModeBadge(this.pipelineMode);
        this.renderTaskTree();
        this.renderProgress?.();
        this.updateBreadcrumbs();
        this.updateAutoAdvanceUI(this.autoAdvance);
        if (this.currentStage === 'compound' && this.currentStageData) {
          this.renderCompoundStage(this.currentStageData);
        }
        if (this.currentSession && this.currentSession.name) {
          if (typeof this.updateSessionNameUI === 'function') {
            this.updateSessionNameUI(this.currentSession.name);
          }
        } else {
          if (typeof this.updateSessionNameUI === 'function') {
            this.updateSessionNameUI(null);
          } else if (this.el.sessionName) {
            this.el.sessionName.textContent = window.MRI18n.t('topbar.noSession', '未加载会话', 'No Active Session');
          }
          if (this.el.modeBadge) this.el.modeBadge.textContent = window.MRI18n.t('topbar.noMode', '未选模式', 'No Mode Selected');
        }
      });
    }

    if (typeof this.initSessionNameValidators === 'function') {
      this.initSessionNameValidators();
    }

    // Create Session Modal Event Listeners
    bindClick('btn-close-create-session', () => this.closeCreateSessionModal());
    bindClick('btn-cancel-create-session', () => this.closeCreateSessionModal());
    bindClick('modal-btn-browse-dir', () => this.pickDirectoryForModal());
    bindClick('modal-btn-browse-files', () => this.pickFilesForModal());
    bindClick('modal-btn-start-session', () => this.startSessionFromModal());

    // Mode Selector in Create Modal
    document.querySelectorAll('#modal-mode-selector .mode-card').forEach((card) => {
      card.addEventListener('click', () => {
        document.querySelectorAll('#modal-mode-selector .mode-card').forEach(c => c.classList.remove('active'));
        card.classList.add('active');
        const radio = card.querySelector('input[type="radio"]');
        if (radio) radio.checked = true;
        this.pipelineMode = card.dataset.mode || 'mol_extract';
      });
    });

    // Real-time path input validation & debouncing in Modal
    let modalValidateDebounceTimer = null;
    this.el.modalInputPath?.addEventListener('input', (e) => {
      const val = e.target.value;
      this.selectedInputPath = val.trim();
      this.selectedInputPaths = null;
      clearTimeout(modalValidateDebounceTimer);
      modalValidateDebounceTimer = setTimeout(() => {
        this.validateModalInputPath(this.selectedInputPath);
      }, 350);
    });

    this.el.modalInputPath?.addEventListener('blur', (e) => {
      clearTimeout(modalValidateDebounceTimer);
      this.validateModalInputPath(e.target.value.trim());
    });

    // Quick dataset presets click in Modal
    document.querySelectorAll('#modal-create-session .preset-chip').forEach((chip) => {
      chip.addEventListener('click', () => {
        document.querySelectorAll('#modal-create-session .preset-chip').forEach((c) => c.classList.remove('active'));
        chip.classList.add('active');
        const p = chip.dataset.path, name = chip.dataset.name, mode = chip.dataset.mode;
        if (this.el.modalInputPath) this.el.modalInputPath.value = p;
        if (name && this.el.modalSessionName) this.el.modalSessionName.value = name;
        if (mode) this.setModalPipelineMode(mode);
        this.selectedInputPath = p; this.selectedInputPaths = null;
        this.validateModalInputPath(p);
        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        this.showToast(isEn ? `Loaded sample dataset: ${chip.textContent.trim()}` : `已加载预设数据集: ${chip.textContent.trim()}`, 'info', 1800);
      });
    });

    // Recent Sessions Palette
    bindClick('btn-close-recent-sessions', () => this.closeRecentSessionsModal());
    bindClick('btn-recent-to-manage', () => { this.closeRecentSessionsModal(); this.openManageSessionsModal(); });
    document.getElementById('recent-search-input')?.addEventListener('input', (e) => this.filterRecentSessions(e.target.value));

    // Manage Sessions & Batch Action Buttons
    bindClick('btn-close-manage-sessions', () => this.closeManageSessionsModal());
    bindClick('btn-cancel-manage-sessions', () => this.closeManageSessionsModal());
    document.getElementById('chk-select-all-sessions')?.addEventListener('change', (e) => this.toggleSelectAllSessions(e.target.checked));
    bindClick('btn-batch-delete-sessions', () => this.batchDeleteSelectedSessions());

    // Export Modal
    bindClick('btn-close-export', () => this.closeExportModal());
    bindClick('btn-cancel-export', () => this.closeExportModal());
    bindClick('btn-submit-export', () => this.submitExport());

    // Shortcuts Modal
    bindClick('btn-close-shortcuts', () => this.closeShortcutsModal());
    bindClick('btn-cancel-shortcuts', () => this.closeShortcutsModal());
    bindClick('topbar-brand-home', () => this.showWelcomeView());

    // Global Keyboard Shortcuts
    window.addEventListener('keydown', (e) => this.handleGlobalKeydown(e));
    window.addEventListener('keyup', (e) => this.handleGlobalKeyup(e));

    // Form Submissions
    document.getElementById('form-new-session')?.addEventListener('submit', (e) => { e.preventDefault(); this.submitNewSession(); });
    document.getElementById('form-export')?.addEventListener('submit', (e) => { e.preventDefault(); this.submitExport(); });
  }


  toggleSidebar(side, forceCollapse) {
    if (side === 'left') {
      this.isLeftSidebarCollapsed = typeof forceCollapse === 'boolean' ? forceCollapse : !this.isLeftSidebarCollapsed;
      if (this.el.sidebarLeft) this.el.sidebarLeft.classList.toggle('collapsed', this.isLeftSidebarCollapsed);
      const btn = document.getElementById('btn-expand-left');
      if (btn) btn.style.display = this.isLeftSidebarCollapsed ? 'inline-flex' : 'none';

      setTimeout(() => {
        window.dispatchEvent(new Event('resize'));
        if (this.currentStage === 'mol' && this.molEditor?.canvasEngine) this.molEditor.canvasEngine.fitToScreen();
        else if (this.currentStage === 'separator' && this.boxEditor?.canvasEngine) this.boxEditor.canvasEngine.fitToScreen();
      }, 220);
    } else if (side === 'right') {
      this.isRightSidebarCollapsed = typeof forceCollapse === 'boolean' ? forceCollapse : !this.isRightSidebarCollapsed;
      if (this.el.sidebarRight) this.el.sidebarRight.classList.toggle('collapsed', this.isRightSidebarCollapsed);
      document.getElementById('mol-inspector-right')?.classList.toggle('collapsed', this.isRightSidebarCollapsed);
      document.getElementById('split-pane-right')?.classList.toggle('collapsed', this.isRightSidebarCollapsed);
      const btn = document.getElementById('btn-expand-right');
      if (btn) btn.style.display = this.isRightSidebarCollapsed ? 'inline-flex' : 'none';

      setTimeout(() => {
        window.dispatchEvent(new Event('resize'));
        if (this.currentStage === 'mol' && this.molEditor?.canvasEngine) this.molEditor.canvasEngine.fitToScreen();
        else if (this.currentStage === 'separator' && this.boxEditor?.canvasEngine) this.boxEditor.canvasEngine.fitToScreen();
      }, 220);
    }
  }

  getCurrentTask() {
    return this.currentTask || (Array.isArray(this.tasks) && this.currentTaskIndex >= 0 ? this.tasks[this.currentTaskIndex] : null);
  }
}

// Assemble all modular feature prototypes into PipelineApp
Object.assign(
  PipelineApp.prototype,
  window.PipelineToastModule || {},
  window.PipelineSessionDialogsModule || {},
  window.PipelineStageSeparatorModule || {},
  window.PipelineStageMolModule || {},
  window.PipelineStageDocModule || {},
  window.PipelineStageCompoundModule || {},
  window.PipelineShortcutsModule || {},
  window.PipelineDiagnosticModule || {},
  window.AppSessionManager || {},
  window.AppTaskSync || {},
  window.AppStageRouter || {},
  window.AppStageData || {},
  window.AppActions || {}
);

window.PipelineApp = PipelineApp;

// Global Application Initialization
window.addEventListener('DOMContentLoaded', () => {
  window.app = new PipelineApp();
  setTimeout(() => window.app.checkSystemHealth?.(false), 600);
  window.App = window.app;
});
