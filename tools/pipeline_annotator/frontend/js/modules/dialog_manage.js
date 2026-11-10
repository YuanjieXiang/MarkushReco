/**
 * MarkushReco Pipeline Annotator - Dialog: Session Manager & Batch Cleanup
 * 管理历史标注会话列表、批量删除/清理磁盘缓存、以及会话快速切换
 */
(function (window) {
  'use strict';

  const DialogManage = {
    async openManageSessionsModal() {
      this.closeAllModals();
      const modal = document.getElementById('modal-manage-sessions');
      if (!modal) return;
      modal.style.display = 'flex';
      this.selectedManageSessions = new Set();
      const chkAll = document.getElementById('chk-select-all-sessions');
      if (chkAll) chkAll.checked = false;
      this.updateManageSelectionUI();

      const tbody = document.getElementById('manage-sessions-tbody');
      if (!tbody) return;
      const t = (k, fb, enFb) => (window.MRI18n ? window.MRI18n.t(k, fb, enFb) : (enFb || fb));
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; padding:16px;"><span class="spinner"></span> ${t('common.loading', '正在加载历史会话列表...', 'Loading sessions list...')}</td></tr>`;

      try {
        const sessions = await API.listSessions();
        this._manageSessionsCache = sessions || [];
        if (!sessions || sessions.length === 0) {
          tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; padding:16px; color:var(--text-dim);">${t('modal.manage.empty', '暂无历史会话', 'No historical sessions')}</td></tr>`;
          return;
        }

        tbody.innerHTML = sessions.map(s => {
          const isCurrent = this.currentSession && this.currentSession.id === s.id;
          const createdDate = s.created_at ? new Date(s.created_at * 1000).toLocaleString() : '-';
          const modeBadge = {
            'mol_only': `<span class="badge-mode-mol_only">${t('mode.mol_only', '单分子识别', 'Single Mol OCSR')}</span>`,
            'mol_extract': `<span class="badge-mode-mol_extract">${t('mode.mol_extract', '分子提取识别', 'Mol Detection+OCSR')}</span>`,
            'full': `<span class="badge-mode-full">${t('mode.full', '全流程马库什', 'Full Pipeline')}</span>`,
          }[s.mode] || s.mode || 'full';

          return `
            <tr class="${isCurrent ? 'current-session-row' : ''}" data-id="${s.id}">
              <td style="text-align:center;">
                <input type="checkbox" class="chk-session-item" data-id="${s.id}" ${isCurrent ? `title="${t('modal.manage.currentDeleteTip', '当前活动会话也可选中删除', 'Active session can also be selected for deletion')}"` : ''}>
              </td>
              <td style="font-weight:600;">
                ${s.name} ${isCurrent ? `<span style="color:var(--accent-blue); font-size:11px;">${t('common.current', '(当前)', '(Current)')}</span>` : ''}
                <div style="font-size:11px; color:var(--text-dim); max-width:260px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${s.input_path || ''}</div>
              </td>
              <td>${modeBadge}</td>
              <td>${s.total_tasks || 0} ${t('common.image', '图', 'imgs')}</td>
              <td style="font-size:12px; color:var(--text-muted);">${createdDate}</td>
              <td style="text-align:center;">
                <div style="display:flex; gap:6px; justify-content:center;">
                  ${!isCurrent ? `<button type="button" class="btn btn-secondary btn-xs" onclick="window.app.switchSessionFromModal('${s.id}')">${t('modal.manage.openBtn', '打开', 'Open')}</button>` : ''}
                  <button type="button" class="btn btn-danger btn-xs" onclick="window.app.deleteSessionPrompt('${s.id}', '${(s.name || '').replace(/'/g, "\\'")}')" title="${t('common.delete', '删除会话并清除磁盘缓存', 'Delete session and purge disk cache')}">${window.MRIcons ? window.MRIcons.get('trash', { class: 'mr-icon-xs' }) : t('modal.manage.deleteBtn', '删除', 'Delete')}</button>
                </div>
              </td>
            </tr>
          `;
        }).join('');

        tbody.querySelectorAll('.chk-session-item').forEach((chk) => {
          chk.addEventListener('change', (e) => {
            const sid = e.target.dataset.id;
            if (e.target.checked) this.selectedManageSessions.add(sid);
            else this.selectedManageSessions.delete(sid);
            this.updateManageSelectionUI();
          });
        });
      } catch (err) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; color:var(--accent-red); padding:16px;">${t('common.loadFailed', '加载失败: ', 'Load failed: ')}${err.message}</td></tr>`;
      }
    },

    closeManageSessionsModal() {
      const modal = document.getElementById('modal-manage-sessions');
      if (modal) modal.style.display = 'none';
    },

    toggleSelectAllSessions(checked) {
      const tbody = document.getElementById('manage-sessions-tbody');
      if (!tbody) return;
      this.selectedManageSessions = new Set();
      tbody.querySelectorAll('.chk-session-item').forEach((chk) => {
        chk.checked = checked;
        if (checked) {
          this.selectedManageSessions.add(chk.dataset.id);
        }
      });
      this.updateManageSelectionUI();
    },

    updateManageSelectionUI() {
      const count = this.selectedManageSessions ? this.selectedManageSessions.size : 0;
      const countEl = document.getElementById('manage-selected-count');
      const t = (k, fb, enFb) => (window.MRI18n ? window.MRI18n.t(k, fb, enFb) : (enFb || fb));
      if (countEl) countEl.textContent = `${t('common.selected', '已选', 'Selected')} ${count} ${t('common.items', '项', 'items')}`;
      const btnBatch = document.getElementById('btn-batch-delete-sessions');
      if (btnBatch) {
        btnBatch.disabled = count === 0;
        const isEn = window.MRI18n ? window.MRI18n.currentLang !== 'zh-CN' : true;
        const btnLabel = isEn
          ? (count > 0 ? `Delete ${count} Selected Sessions & Cache` : 'Delete Selected Sessions & Cache')
          : (count > 0 ? `批量删除选中的 ${count} 个会话及缓存` : '批量删除选中会话及缓存');
        btnBatch.innerHTML = `${window.MRIcons ? window.MRIcons.get('trash', { class: 'mr-icon-sm' }) : ''} ${btnLabel}`;
      }
    },

    async batchDeleteSelectedSessions() {
      const count = this.selectedManageSessions ? this.selectedManageSessions.size : 0;
      if (count === 0) return;

      const isEn = window.MRI18n ? window.MRI18n.currentLang !== 'zh-CN' : true;
      const confirmMsg = isEn
        ? `[Warning] Are you sure you want to delete ${count} selected sessions?\nThis will permanently purge database records and associated local crop/cache files to free disk space.`
        : `【警告】确定要批量删除选中的 ${count} 个历史会话吗？\n将永久清除数据库记录及所有关联的本地切图与缓存文件，彻底释放磁盘空间！`;
      if (!confirm(confirmMsg)) return;

      const ids = Array.from(this.selectedManageSessions);
      try {
        this.showToast(isEn ? `Purging ${count} sessions and disk cache...` : `正在批量清理 ${count} 个会话及磁盘缓存...`, 'info', 2000);
        const res = await API.batchDeleteSessions(ids);
        this.showToast(isEn ? `Successfully deleted ${res.deleted_count || count} sessions and cache!` : `成功批量删除 ${res.deleted_count || count} 个会话及磁盘缓存！`, 'success', 3000);

        if (this.currentSession && ids.includes(this.currentSession.id)) {
          this.currentSession = null;
          this.tasks = [];
          this.showWelcomeView();
        }

        await this.openManageSessionsModal();
        this.loadRecentSessions();
      } catch (err) {
        this.showToast(isEn ? `Batch delete failed: ${err.message}` : `批量删除失败: ${err.message}`, 'error', 3500);
      }
    },

    async switchSessionFromModal(sessionId) {
      this.closeManageSessionsModal();
      await this.selectSession(sessionId);
      const isEn = window.MRI18n ? window.MRI18n.currentLang !== 'zh-CN' : true;
      this.showToast(isEn ? 'Switched to selected session' : '已切换至选定会话', 'success', 2000);
    },

    async deleteSessionPrompt(sessionId, sessionName) {
      const isEn = window.MRI18n ? window.MRI18n.currentLang !== 'zh-CN' : true;
      const delMsg = isEn
        ? `[Warning] Permanently delete session [${sessionName}]?\nThis will remove database records and local crops/cache to reclaim disk space.`
        : `【警告】确定要彻底删除任务会话 [${sessionName}] 吗？\n将永久清除数据库记录及对应的本地切图与缓存文件 (释放磁盘空间)！`;
      if (!confirm(delMsg)) return;

      try {
        await API.deleteSession(sessionId);
        this.showToast(isEn ? `Deleted session [${sessionName}] and cleaned cache!` : `已成功删除会话 [${sessionName}] 并清理磁盘缓存！`, 'success', 2500);
        if (this.currentSession && this.currentSession.id === sessionId) {
          this.currentSession = null;
          this.tasks = [];
          this.showWelcomeView();
        }
        this.openManageSessionsModal();
        this.loadRecentSessions();
      } catch (err) {
        this.showToast(isEn ? `Delete session failed: ${err.message}` : `删除会话失败: ${err.message}`, 'error', 3500);
      }
    },

    deleteSession(sessionId, sessionName) {
      return this.deleteSessionPrompt(sessionId, sessionName);
    }
  };

  window.DialogManage = DialogManage;
})(window);
