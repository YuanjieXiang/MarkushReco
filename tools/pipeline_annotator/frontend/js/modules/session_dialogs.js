/**
 * MarkushReco Pipeline Annotator - Session & Dialogs Management Module
 * 主协调器：负责欢迎主屏、最近会话悬浮面板与全部弹窗的聚合装配
 */
(function (window) {
  'use strict';

  const PipelineSessionDialogsModule = {
    showWelcomeView() {
      this.destroyMolEditor();
      this.destroyBoxEditor();
      this.destroyDocBoxEditor();
      if (this._waitingPollTimer) {
        clearInterval(this._waitingPollTimer);
        this._waitingPollTimer = null;
      }

      this.currentSession = null;
      this.tasks = [];
      this.currentTaskIndex = -1;
      this.currentStageData = null;

      if (typeof this.updateSessionNameUI === 'function') {
        this.updateSessionNameUI(null);
      } else if (this.el.sessionName) {
        this.el.sessionName.dataset.i18n = 'topbar.noSession';
        this.el.sessionName.textContent = window.MRI18n ? window.MRI18n.t('topbar.noSession', '未加载会话', 'No Session Loaded') : 'No Session Loaded';
      }
      if (this.el.modeBadge) {
        this.el.modeBadge.textContent = window.MRI18n ? window.MRI18n.t('topbar.noMode', '未选模式', 'No Mode Selected') : 'No Mode Selected';
        this.el.modeBadge.className = 'topbar-badge';
        this.el.modeBadge.style.display = 'none';
      }

      const container = document.getElementById('task-tree-container');
      if (container) {
        const noSessionMsg = window.MRI18n ? window.MRI18n.t('taskTree.noOpenSession', '未打开任务会话') : '未打开任务会话';
        container.innerHTML = `<div style="padding:24px 16px; text-align:center; color:var(--text-dim); font-size:12px; line-height:1.6;" data-i18n="taskTree.noOpenSession">${noSessionMsg}</div>`;
      }
      if (this.el.taskCountBadge) this.el.taskCountBadge.textContent = '0';

      if (this.el.welcomeView) this.el.welcomeView.style.display = 'flex';
      if (this.el.stageSeparator) this.el.stageSeparator.style.display = 'none';
      if (this.el.stageMol) this.el.stageMol.style.display = 'none';
      if (this.el.stageDoc) this.el.stageDoc.style.display = 'none';
      if (this.el.stageDocLayout) this.el.stageDocLayout.style.display = 'none';
      if (this.el.stageDocOcr) this.el.stageDocOcr.style.display = 'none';
      if (this.el.stageCompound) this.el.stageCompound.style.display = 'none';
      if (this.el.stageStepBar) this.el.stageStepBar.style.display = 'none';
      if (this.el.workbenchFooter) this.el.workbenchFooter.style.display = 'none';
      if (this.el.sidebarRight) this.el.sidebarRight.style.display = 'none';

      this.updateBreadcrumbs();
      this.loadRecentSessions();
    },

    hideWelcomeView() {
      if (this.el.welcomeView) this.el.welcomeView.style.display = 'none';
      if (this.el.workbenchFooter) this.el.workbenchFooter.style.display = 'flex';
      if (this.currentStage !== 'mol' && this.currentStage !== 'doc' && this.currentStage !== 'doc_layout' && this.currentStage !== 'doc_ocr') {
        if (this.el.sidebarRight) {
          this.el.sidebarRight.style.display = 'flex';
          this.el.sidebarRight.classList.toggle('collapsed', this.isRightSidebarCollapsed);
        }
      } else {
        if (this.el.sidebarRight) this.el.sidebarRight.style.display = 'none';
      }
      this.updateBreadcrumbs();
    },

    async loadRecentSessions(retryCount = 3) {
      const listEl = document.getElementById('welcome-recent-sessions');
      if (!listEl) return;

      try {
        const sessions = await API.listSessions();
        if (!sessions || sessions.length === 0) {
          if (retryCount > 0 && !this._hasLoadedSessionsOnce) {
            setTimeout(() => {
              if (!this.currentSession) this.loadRecentSessions(retryCount - 1);
            }, 400);
          }
          const emptyText = window.MRI18n ? window.MRI18n.t('welcome.noRecentSessions', '暂无历史任务会话，可在左侧创建新项目') : '暂无历史任务会话，可在左侧创建新项目';
          listEl.innerHTML = `<div class="recent-session-empty" data-i18n="welcome.noRecentSessions">${emptyText}</div>`;
          return;
        }
        this._hasLoadedSessionsOnce = true;

        const t = (k, fb) => (window.MRI18n ? window.MRI18n.t(k, fb) : fb);
        listEl.innerHTML = sessions.slice(0, 8).map((s) => {
          const modeLabel = s.mode === 'mol_only' ? t('mode.mol_only', '单分子识别') : (s.mode === 'mol_extract' ? t('mode.mol_extract', '分子提取识别') : (s.active_stages?.length === 1 ? t('mode.mol_only', '单分子识别') : (s.active_stages?.length === 2 || s.mode === 'mol_extract' ? t('mode.mol_extract', '分子提取识别') : t('mode.full', '全流程马库什'))));
          const dateStr = s.created_at ? new Date(s.created_at).toLocaleDateString() : '';
          return `
            <div class="recent-session-item" data-id="${s.id}">
              <div>
                <div class="recent-session-name">${s.name}</div>
                <div class="recent-session-meta">${s.total_tasks} ${t('common.image', '图')} · ${modeLabel} · ${dateStr}</div>
              </div>
              <span class="pill pill-${s.status === 'active' ? 'running' : 'pending'}">${s.status}</span>
            </div>
          `;
        }).join('');

        listEl.querySelectorAll('.recent-session-item').forEach((item) => {
          item.addEventListener('click', () => {
            const sid = item.dataset.id;
            this.selectSession(sid);
          });
        });
      } catch (err) {
        console.warn('Failed to load recent sessions:', err);
        if (retryCount > 0) {
          setTimeout(() => {
            if (!this.currentSession) this.loadRecentSessions(retryCount - 1);
          }, 500);
        }
      }
    },

    closeAllModals() {
      const ids = ['modal-create-session', 'modal-recent-sessions', 'modal-manage-sessions', 'modal-export', 'modal-shortcuts', 'modal-workspace-settings', 'modal-settings', 'modal-error-diagnostic'];
      ids.forEach(id => {
        const el = document.getElementById(id);
        if (el) el.style.display = 'none';
      });
    },

    showErrorDialog({ title, code, message, suggestion, details, showSettingsBtn = false } = {}) {
      const modal = document.getElementById('modal-error-diagnostic');
      if (!modal) {
        alert(`${title || 'Error'}\n\n${message || ''}\n\n${suggestion || ''}`);
        return;
      }
      const titleEl = document.getElementById('error-diag-title');
      const codeEl = document.getElementById('error-diag-code');
      const msgEl = document.getElementById('error-diag-message');
      const suggEl = document.getElementById('error-diag-suggestion');
      const detailsEl = document.getElementById('error-diag-details');
      const detailsWrap = document.getElementById('error-diag-details-wrap');
      const settingsBtn = document.getElementById('error-diag-settings');

      if (titleEl) titleEl.textContent = title || (window.MRI18n ? window.MRI18n.t('error.title', '操作失败与诊断') : '操作失败与诊断');
      if (codeEl) {
        codeEl.textContent = code || 'ERROR';
        codeEl.style.display = code ? 'inline-block' : 'none';
      }
      if (msgEl) msgEl.textContent = message || '';
      if (suggEl) suggEl.textContent = suggestion || (window.MRI18n ? window.MRI18n.t('error.defaultSuggestion', '请检查模型服务状态与网络配置。') : '请检查模型服务状态与网络配置。');

      if (details) {
        if (detailsEl) detailsEl.textContent = typeof details === 'object' ? JSON.stringify(details, null, 2) : String(details);
        if (detailsWrap) detailsWrap.style.display = '';
      } else {
        if (detailsWrap) detailsWrap.style.display = 'none';
      }

      if (settingsBtn) {
        settingsBtn.style.display = showSettingsBtn ? 'inline-flex' : 'none';
      }

      modal.style.display = 'flex';
      this._lastErrorDialogPayload = { title, code, message, suggestion, details };
    },

    closeErrorDialog() {
      const modal = document.getElementById('modal-error-diagnostic');
      if (modal) modal.style.display = 'none';
    },

    async openRecentSessionsModal() {
      this.closeAllModals();
      const modal = document.getElementById('modal-recent-sessions');
      if (!modal) return;
      modal.style.display = 'flex';
      const listEl = document.getElementById('recent-sessions-palette-list');
      const searchInp = document.getElementById('recent-search-input');
      if (searchInp) {
        searchInp.value = '';
        searchInp.focus();
      }
      if (listEl) {
        const loadingText = window.MRI18n ? window.MRI18n.t('common.loading', '正在加载最近会话...', 'Loading recent sessions...') : 'Loading recent sessions...';
        listEl.innerHTML = `<div style="padding:20px; text-align:center; color:var(--text-dim); font-size:12px;"><span class="spinner"></span> ${loadingText}</div>`;
      }

      try {
        const sessions = await API.listSessions();
        this._recentSessionsCache = sessions || [];
        this.renderRecentSessionsPalette(this._recentSessionsCache);
      } catch (err) {
        if (listEl) {
          const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
          listEl.innerHTML = `<div style="padding:16px; color:var(--accent-red); text-align:center; font-size:12px;">${isEn ? 'Failed to load:' : '加载失败:'} ${err.message}</div>`;
        }
      }
    },

    closeRecentSessionsModal() {
      const modal = document.getElementById('modal-recent-sessions');
      if (modal) modal.style.display = 'none';
    },

    filterRecentSessions(keyword) {
      const kw = (keyword || '').trim().toLowerCase();
      const filtered = (this._recentSessionsCache || []).filter(s => {
        return (s.name || '').toLowerCase().includes(kw) || (s.input_path || '').toLowerCase().includes(kw);
      });
      this.renderRecentSessionsPalette(filtered);
    },

    renderRecentSessionsPalette(sessions) {
      const listEl = document.getElementById('recent-sessions-palette-list');
      if (!listEl) return;

      if (!sessions || sessions.length === 0) {
        const emptyText = window.MRI18n ? window.MRI18n.t('welcome.noRecentSessions', '没有匹配的最近任务会话') : '没有匹配的最近任务会话';
        listEl.innerHTML = `<div style="padding:24px; text-align:center; color:var(--text-dim); font-size:12px;" data-i18n="welcome.noRecentSessions">${emptyText}</div>`;
        return;
      }

      const t = (k, fb) => (window.MRI18n ? window.MRI18n.t(k, fb) : fb);
      listEl.innerHTML = sessions.map((s, idx) => {
        const isCur = this.currentSession && this.currentSession.id === s.id;
        const createdDate = s.created_at ? new Date(s.created_at * 1000).toLocaleString() : '';
        const modeLabel = {
          'mol_only': t('mode.mol_only', '单分子识别'),
          'mol_extract': t('mode.mol_extract', '分子提取识别'),
          'full': t('mode.full', '全流程马库什'),
        }[s.mode] || s.mode || t('mode.full', '全流程马库什');

        const curLabel = t('common.current', '(当前)');
        const noPathLabel = t('common.noPath', '无路径');
        return `
          <div class="recent-palette-item ${isCur ? 'active' : ''}" data-id="${s.id}" data-index="${idx}">
            <div style="flex:1; overflow:hidden;">
              <div class="recent-palette-title">
                <span>${s.name}</span>
                <span class="topbar-badge badge-mode-${s.mode || 'full'}" style="font-size:10px; padding:1px 6px;">${modeLabel}</span>
                ${isCur ? `<span style="font-size:11px; color:var(--accent-cyan); font-weight:600;">${curLabel}</span>` : ''}
              </div>
              <div class="recent-palette-desc" title="${s.input_path || ''}">${s.input_path || noPathLabel} · ${s.total_tasks || 0} ${t('common.image', '图')} · ${createdDate}</div>
            </div>
            <span style="font-size:13px; color:var(--text-dim); margin-left:12px;">↵</span>
          </div>
        `;
      }).join('');

      listEl.querySelectorAll('.recent-palette-item').forEach((item) => {
        item.addEventListener('click', async () => {
          const sid = item.dataset.id;
          this.closeRecentSessionsModal();
          await this.selectSession(sid);
          const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
          const sTitle = item.querySelector('.recent-palette-title span')?.textContent || sid;
          this.showToast(isEn ? `Loaded session: ${sTitle}` : `已加载会话: ${sTitle}`, 'success', 2000);
        });
      });
    }
  };

  // 组装所有子弹窗模块
  Object.assign(
    PipelineSessionDialogsModule,
    window.DialogNewSession || {},
    window.DialogServerBrowser || {},
    window.DialogExport || {},
    window.DialogSettings || {},
    window.DialogManage || {}
  );

  window.PipelineSessionDialogsModule = PipelineSessionDialogsModule;
  window.SessionDialogs = PipelineSessionDialogsModule;
})(window);
