/**
 * MarkushReco Pipeline Annotator - Dialog: Workspace Settings & Input Validation
 * 处理工作区属性设置 (会话名称、输出路径、自动递进、阶段模式) 及名称唯一性校验
 */
(function (window) {
  'use strict';

  const DialogSettings = {
    _initSettingsNav() {
      const nav = document.getElementById('settings-sidebar-nav');
      const scrollBody = document.getElementById('settings-scroll-body');
      if (!nav || nav._initialized) return;
      nav._initialized = true;

      nav.querySelectorAll('.settings-nav-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          nav.querySelectorAll('.settings-nav-btn').forEach(b => b.classList.remove('active'));
          btn.classList.add('active');
          const sec = document.getElementById(btn.dataset.section);
          if (sec && scrollBody) {
            scrollBody.scrollTo({ top: sec.offsetTop - scrollBody.offsetTop - 12, behavior: 'smooth' });
          }
        });
      });

      if (scrollBody) {
        scrollBody.addEventListener('scroll', () => {
          const secs = scrollBody.querySelectorAll('.settings-section-block');
          let activeId = secs[0]?.id;
          const scrollPos = scrollBody.scrollTop + scrollBody.offsetTop + 48;
          secs.forEach((s) => { if (s.offsetTop <= scrollPos) activeId = s.id; });
          if (activeId) {
            nav.querySelectorAll('.settings-nav-btn').forEach(b => b.classList.toggle('active', b.dataset.section === activeId));
          }
        });
      }

      const chkUnlimited = document.getElementById('settings-prefetch-unlimited');
      const inpPages = document.getElementById('settings-prefetch-pages');
      const warnBox = document.getElementById('settings-prefetch-warning');
      if (chkUnlimited && inpPages) {
        chkUnlimited.addEventListener('change', () => {
          inpPages.disabled = chkUnlimited.checked;
          inpPages.style.opacity = chkUnlimited.checked ? '0.45' : '1';
          if (warnBox) warnBox.style.display = chkUnlimited.checked ? 'block' : 'none';
          if (chkUnlimited.checked) {
            const warnMsg = window.MRI18n ? window.MRI18n.t('modal.settings.prefetchWarningToast', '⚠️ 开启后台任务无上限可能会占用较多计算资源与显存，造成界面卡顿', '⚠️ Unlimited background tasks may consume heavy compute and GPU memory, causing UI slowdown.') : '⚠️ Unlimited background tasks may consume heavy compute and GPU memory, causing UI slowdown.';
            this.showToast?.(warnMsg, 'warning', 3200);
          } else if (!inpPages.value || parseInt(inpPages.value, 10) <= 0) {
            inpPages.value = '3';
          }
        });
      }

      const sliderCpu = document.getElementById('settings-cpu-cores-slider');
      const inpCpu = document.getElementById('settings-cpu-cores');
      if (sliderCpu && inpCpu) {
        sliderCpu.addEventListener('input', () => { inpCpu.value = sliderCpu.value; });
        inpCpu.addEventListener('input', () => {
          const max = parseInt(inpCpu.max, 10) || 16;
          const v = Math.max(1, Math.min(max, parseInt(inpCpu.value, 10) || 1));
          sliderCpu.value = String(v);
        });
      }
    },

    async openWorkspaceSettings() {
      this.closeAllModals();
      const modal = document.getElementById('modal-workspace-settings') || document.getElementById('modal-settings');
      if (!modal) return;
      if (this.el) this.el.modalWorkspaceSettings = modal;

      this._initSettingsNav();

      const nav = document.getElementById('settings-sidebar-nav');
      const scrollBody = document.getElementById('settings-scroll-body');
      if (nav) {
        nav.querySelectorAll('.settings-nav-btn').forEach((b, idx) => b.classList.toggle('active', idx === 0));
      }
      if (scrollBody) scrollBody.scrollTop = 0;

      const hasSession = !!this.currentSession;
      const inpName = document.getElementById('settings-session-name');
      const feedbackEl = document.getElementById('settings-session-name-feedback');
      const saveBtn = document.getElementById('btn-save-workspace-settings');
      if (feedbackEl) { feedbackEl.style.display = 'none'; feedbackEl.textContent = ''; }
      if (saveBtn) saveBtn.disabled = false;

      if (inpName) {
        inpName.style.borderColor = '';
        inpName.value = hasSession ? (this.currentSession.name || '') : '';
        inpName.disabled = !hasSession;
        const t = (k, fb) => (window.MRI18n ? window.MRI18n.t(k, fb) : fb);
        inpName.placeholder = hasSession
          ? t('settings.sessionNamePlaceholder', 'Session Name')
          : t('settings.noSessionPlaceholder', '(No active session)');
      }

      const scContainer = document.getElementById('shortcuts-settings-container');
      if (scContainer && window.ShortcutsConfig) window.ShortcutsConfig.renderUI(scContainer);

      try {
        const sys = await API.getSystemSettings();
        if (sys) {
          const maxPages = typeof sys.max_prefetch_pages === 'number' ? sys.max_prefetch_pages : 3;
          const isUnlimited = maxPages <= 0;
          const chkUnlim = document.getElementById('settings-prefetch-unlimited');
          const inpPages = document.getElementById('settings-prefetch-pages');
          const warnBox = document.getElementById('settings-prefetch-warning');
          if (chkUnlim) chkUnlim.checked = isUnlimited;
          if (warnBox) warnBox.style.display = isUnlimited ? 'block' : 'none';
          if (inpPages) {
            inpPages.value = String(isUnlimited ? 3 : maxPages);
            inpPages.disabled = isUnlimited;
            inpPages.style.opacity = isUnlimited ? '0.45' : '1';
          }
          const chkIdle = document.getElementById('settings-idle-bg-inference');
          if (chkIdle) chkIdle.checked = sys.idle_background_inference !== false;
          const chkArchive = document.getElementById('settings-auto-archive-empty');
          if (chkArchive) chkArchive.checked = sys.auto_archive_empty !== false;
          const chkAutoSaveProps = document.getElementById('settings-auto-save-props');
          if (chkAutoSaveProps) chkAutoSaveProps.checked = sys.auto_save_props !== false;
          const inpPre = document.getElementById('settings-pre-infer-limit');
          if (inpPre) inpPre.value = String(sys.pre_infer_limit || 10);

          const maxCpu = Math.max(1, parseInt(sys.max_cpu_cores, 10) || 8);
          const curCpu = Math.max(1, Math.min(maxCpu, parseInt(sys.cpu_cores, 10) || maxCpu));
          const sliderCpu = document.getElementById('settings-cpu-cores-slider'), inpCpu = document.getElementById('settings-cpu-cores'), hintCpu = document.getElementById('settings-cpu-max-hint');
          if (sliderCpu) { sliderCpu.max = String(maxCpu); sliderCpu.value = String(curCpu); }
          if (inpCpu) { inpCpu.max = String(maxCpu); inpCpu.value = String(curCpu); }
          if (hintCpu) hintCpu.textContent = `(1 ~ ${maxCpu})`;
        }
      } catch (err) {
        console.warn('Failed to load system settings from backend:', err);
      }

      const chkAutoSaveFallback = document.getElementById('settings-auto-save-props');
      if (chkAutoSaveFallback && typeof this.autoSaveProps === 'boolean') chkAutoSaveFallback.checked = this.autoSaveProps;
      const chkNav = document.getElementById('settings-auto-save-nav');
      if (chkNav) chkNav.checked = this.autoSaveOnNav !== false;
      const selLang = document.getElementById('settings-language');
      if (selLang) selLang.value = window.MRI18n?.currentLang || 'en-US';
      const selTheme = document.getElementById('settings-theme');
      if (selTheme) selTheme.value = document.body.classList.contains('theme-light') ? 'light' : 'dark';
      modal.style.display = 'flex';
    },

    closeWorkspaceSettings() {
      const modal = document.getElementById('modal-workspace-settings') || document.getElementById('modal-settings');
      if (modal) modal.style.display = 'none';
    },

    async saveWorkspaceSettings() {
      const hasSession = !!this.currentSession;
      try {
        if (hasSession) {
          const inpName = document.getElementById('settings-session-name');
          const name = inpName?.value.trim() || this.currentSession.name;
          const updated = await API.updateSession(this.currentSession.id, { name });
          this.currentSession = updated;
          if (typeof this.updateSessionNameUI === 'function') this.updateSessionNameUI(updated.name);
          else if (this.el?.sessionName) this.el.sessionName.textContent = updated.name;
          this.updateStepTabs();
        }
        const scContainer = document.getElementById('shortcuts-settings-container');
        if (scContainer && window.ShortcutsConfig) window.ShortcutsConfig.saveFromUI(scContainer);

        const chkUnlim = document.getElementById('settings-prefetch-unlimited'), inpPages = document.getElementById('settings-prefetch-pages');
        const chkIdle = document.getElementById('settings-idle-bg-inference'), chkArchive = document.getElementById('settings-auto-archive-empty');
        const chkAutoSaveProps = document.getElementById('settings-auto-save-props'), inpCpu = document.getElementById('settings-cpu-cores');
        const inpPre = document.getElementById('settings-pre-infer-limit');
        const maxPrefetchPages = (chkUnlim && chkUnlim.checked) ? 0 : Math.max(1, parseInt(inpPages?.value, 10) || 3);
        const preInferLimit = inpPre ? Math.max(1, Math.min(100, parseInt(inpPre.value, 10) || 10)) : 10;
        const cpuCores = Math.max(1, parseInt(inpCpu?.value, 10) || 4);
        const autoSaveProps = chkAutoSaveProps ? chkAutoSaveProps.checked : true;
        this.autoSaveProps = autoSaveProps;
        localStorage.setItem('pipeline_auto_save_props', String(autoSaveProps));
        const autoSaveNav = document.getElementById('settings-auto-save-nav') ? document.getElementById('settings-auto-save-nav').checked : true;
        this.autoSaveOnNav = autoSaveNav;
        localStorage.setItem('pipeline_auto_save_nav', String(autoSaveNav));

        await API.updateSystemSettings({
          max_prefetch_pages: maxPrefetchPages,
          pre_infer_limit: preInferLimit,
          idle_background_inference: chkIdle ? chkIdle.checked : true,
          auto_archive_empty: chkArchive ? chkArchive.checked : true,
          auto_save_props: autoSaveProps,
          cpu_cores: cpuCores,
        }).catch(err => console.warn('Failed to update system settings:', err));

        const selLang = document.getElementById('settings-language');
        if (selLang && window.MRI18n && selLang.value !== window.MRI18n.currentLang) window.MRI18n.setLanguage(selLang.value);
        const selTheme = document.getElementById('settings-theme');
        if (selTheme) {
          const isLight = selTheme.value === 'light';
          document.body.classList.toggle('theme-light', isLight);
          localStorage.setItem('theme', isLight ? 'light' : 'dark');
          localStorage.setItem('pipeline_theme', isLight ? 'theme-light' : 'theme-dark');
        }
        this.closeWorkspaceSettings();
        const msg = window.MRI18n ? window.MRI18n.t('toast.settingsSaved', '设置已成功保存并同步！', 'Settings saved and synced successfully!') : 'Settings saved and synced successfully!';
        this.showToast(msg, 'success', 2000);
      } catch (err) {
        const failMsg = window.MRI18n ? window.MRI18n.t('toast.settingsSaveFailed', '保存设置失败: ', 'Failed to save settings: ') : 'Failed to save settings: ';
        this.showToast(`${failMsg}${err.message}`, 'error', 3000);
      }
    },

    initSessionNameValidators() {
      const attachValidator = (inputEl, feedbackEl, submitBtns, getExcludeId) => {
        if (!inputEl) return;
        let debounceTimer = null;

        const validate = async () => {
          const val = inputEl.value.trim();
          if (!val) {
            inputEl.style.borderColor = '';
            if (feedbackEl) { feedbackEl.style.display = 'none'; feedbackEl.textContent = ''; }
            submitBtns.forEach(btn => { if (btn) btn.disabled = true; });
            return;
          }

          const excludeId = typeof getExcludeId === 'function' ? getExcludeId() : null;
          try {
            const res = await API.checkSessionName(val, excludeId);
            if (res && res.exists) {
              inputEl.style.borderColor = 'var(--accent-red)';
              if (feedbackEl) {
                feedbackEl.style.display = 'block';
                feedbackEl.style.color = 'var(--accent-red)';
                feedbackEl.style.fontSize = '12px';
                feedbackEl.style.marginTop = '4px';
                feedbackEl.textContent = window.MRI18n ? window.MRI18n.t('modal.newSession.nameDuplicate', '该会话名称已存在，请使用唯一名称', 'Session name already exists. Please use a unique name.') : 'Session name already exists. Please use a unique name.';
              }
              submitBtns.forEach(btn => { if (btn) btn.disabled = true; });
            } else {
              inputEl.style.borderColor = '';
              if (feedbackEl) { feedbackEl.style.display = 'none'; feedbackEl.textContent = ''; }
              submitBtns.forEach(btn => { if (btn) btn.disabled = false; });
            }
          } catch (err) {
            console.warn('API.checkSessionName failed:', err);
          }
        };

        inputEl.addEventListener('input', () => { clearTimeout(debounceTimer); debounceTimer = setTimeout(validate, 300); });
        inputEl._validateUniqueness = validate;
      };

      // 1. New Session Modal (#modal-session-name & #new-session-name)
      const modalInp = document.getElementById('modal-session-name') || document.getElementById('new-session-name');
      let modalFeedback = document.getElementById('modal-session-name-feedback');
      if (!modalFeedback && modalInp && modalInp.parentNode) {
        modalFeedback = document.createElement('div');
        modalFeedback.id = 'modal-session-name-feedback';
        modalFeedback.className = 'session-name-feedback';
        modalFeedback.style.display = 'none';
        modalInp.parentNode.appendChild(modalFeedback);
      }
      const modalSubmitBtns = [document.getElementById('modal-btn-start-session'), document.getElementById('btn-create-session')].filter(Boolean);
      attachValidator(modalInp, modalFeedback, modalSubmitBtns, () => null);

      const twinInp = document.getElementById('new-session-name');
      if (twinInp && modalInp && twinInp !== modalInp) {
        modalInp.addEventListener('input', () => { twinInp.value = modalInp.value; });
        twinInp.addEventListener('input', () => { modalInp.value = twinInp.value; });
        attachValidator(twinInp, modalFeedback, modalSubmitBtns, () => null);
      }

      // 2. Welcome Page Session Name (welcomeSessionName / #welcome-session-name)
      const welcomeInp = document.getElementById('welcome-session-name') || document.getElementById('welcomeSessionName') || this.el?.welcomeSessionName;
      let welcomeFeedback = document.getElementById('welcome-session-name-feedback');
      if (!welcomeFeedback && welcomeInp && welcomeInp.parentNode) {
        welcomeFeedback = document.createElement('div');
        welcomeFeedback.id = 'welcome-session-name-feedback';
        welcomeFeedback.className = 'session-name-feedback';
        welcomeFeedback.style.display = 'none';
        welcomeInp.parentNode.appendChild(welcomeFeedback);
      }
      const welcomeSubmitBtns = [document.getElementById('welcome-btn-start'), document.getElementById('welcome-btn-new-modal')].filter(Boolean);
      attachValidator(welcomeInp, welcomeFeedback, welcomeSubmitBtns, () => null);

      // 3. Workspace Settings (#settings-session-name)
      const settingsInp = document.getElementById('settings-session-name');
      let settingsFeedback = document.getElementById('settings-session-name-feedback');
      if (!settingsFeedback && settingsInp && settingsInp.parentNode) {
        settingsFeedback = document.createElement('div');
        settingsFeedback.id = 'settings-session-name-feedback';
        settingsFeedback.className = 'session-name-feedback';
        settingsFeedback.style.display = 'none';
        settingsInp.parentNode.appendChild(settingsFeedback);
      }
      const settingsSubmitBtns = [document.getElementById('btn-save-workspace-settings'), document.getElementById('settings-btn-save')].filter(Boolean);
      attachValidator(settingsInp, settingsFeedback, settingsSubmitBtns, () => this.currentSession?.id || null);
    }
  };

  window.DialogSettings = DialogSettings;
})(window);
