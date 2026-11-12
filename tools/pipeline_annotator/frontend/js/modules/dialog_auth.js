/**
 * MarkushReco Pipeline Annotator - Dialog: LAN Authentication & Single-Operator Control
 * Handles local vs remote LAN detection, role badge, login modal and guest read-only guards.
 * 租约续期/闲置释放策略见 auth_lease.js (window.AuthLease)。
 */
(function (window) {
  'use strict';

  const DialogAuth = {
    authStatus: {
      role: 'operator',
      is_localhost: true,
      has_active_operator: false,
      operator_ip: null,
      current_client_ip: null,
    },

    init() {
      this._bindModalEvents();
      if (window.AuthLease && typeof window.AuthLease.init === 'function') {
        window.AuthLease.init({
          getStatus: () => this.authStatus,
          onResync: () => this.syncStatus(),
        });
      }
      if (typeof window !== 'undefined' && window.MRI18n && typeof window.MRI18n.onLanguageChange === 'function') {
        window.MRI18n.onLanguageChange(() => this._renderBadge());
      }
      this.syncStatus();
    },

    _bindModalEvents() {
      const modal = document.getElementById('modal-auth-login');
      const btnClose = document.getElementById('btn-close-auth-modal');
      const btnCancel = document.getElementById('btn-cancel-auth-modal');
      const btnSubmit = document.getElementById('btn-submit-auth-modal');
      const inputPass = document.getElementById('auth-operator-password');

      if (btnClose) btnClose.addEventListener('click', () => this.closeLoginModal());
      if (btnCancel) btnCancel.addEventListener('click', () => this.closeLoginModal());
      if (btnSubmit) btnSubmit.addEventListener('click', () => this.submitLogin());

      if (inputPass) {
        inputPass.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            this.submitLogin();
          } else if (e.key === 'Escape') {
            e.preventDefault();
            this.closeLoginModal();
          }
        });
      }

      if (modal) {
        modal.addEventListener('click', (e) => {
          if (e.target === modal) this.closeLoginModal();
        });
      }
    },

    async syncStatus() {
      try {
        const res = await API.getAuthStatus();
        // 后端 /api/auth/status 返回 {success, role, is_localhost, ...}（无 status 字段）。
        // 这里只以 role 是否存在为准，避免因响应封装字段不一致导致角色徽标与登录入口
        // 完全不渲染 —— 那样远端访客既看不到自己的身份，也找不到输入密码的入口。
        if (res && res.role) {
          this.authStatus = res;
          this._renderBadge();
          this._renderLeaseHolderHint();
          if (window.AuthLease && typeof window.AuthLease.update === 'function') {
            window.AuthLease.update(res);
          }
          window.DialogNewSession?.syncLocalityUI?.();
        }
      } catch (err) {
        console.error('Failed to sync auth status:', err);
      }
    },

    /** 登录框内展示"谁正在编辑 + 还剩多久自动释放", 让接手的人心里有数。 */
    _renderLeaseHolderHint() {
      const hint = document.getElementById('auth-lease-holder-hint');
      if (!hint) return;
      const { has_active_operator: hasOp, active_operator_ip: ip, role, is_localhost: isLocal } = this.authStatus;
      const show = Boolean(hasOp) && !isLocal && role !== 'operator';
      if (!show) {
        hint.style.display = 'none';
        hint.textContent = '';
        return;
      }
      const idle = this.authStatus.active_operator_idle_seconds;
      const remain = this.authStatus.lease_auto_release_in_seconds;
      const enTpl = `${ip || 'Another operator'} is editing (idle ${idle ?? 0}s, auto-release in ${remain ?? 0}s).`;
      const template = window.MRI18n
        ? window.MRI18n.t(
            'auth.leaseHolderHint',
            `当前 ${ip || '其他同事'} 正在编辑（已空闲 ${idle ?? 0}s，约 ${remain ?? 0}s 后自动释放）。`,
            enTpl
          )
        : enTpl;
      // 与仓库既有 i18n 约定一致: t() 不做插值, 字典里的 {ip}/{idle}/{remain} 由调用方替换
      const detail = template
        .replace('{ip}', String(ip || '—'))
        .replace('{idle}', String(idle ?? 0))
        .replace('{remain}', String(remain ?? 0));
      hint.textContent = `⚠️ ${detail}`;
      hint.style.display = 'block';
    },

    _renderBadge() {
      const { role, is_localhost: isLocal } = this.authStatus;

      // 隐藏旧版突兀的宽幅横幅，由顶栏轻量小点+微型标签提供清晰提示
      const banner = document.getElementById('auth-guest-banner');
      if (banner) banner.style.display = 'none';

      const container = document.getElementById('auth-role-container');
      if (!container) return;

      const isEn = typeof window !== 'undefined' && window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;

      if (isLocal) {
        const title = window.MRI18n ? window.MRI18n.t('auth.roleLocalhostTip', '操作员 (本机) - 具备完整控制权限', 'Operator (Local) - Full Edit Rights') : (isEn ? 'Operator (Local) - Full Edit Rights' : '操作员 (本机) - 具备完整控制权限');
        container.innerHTML = `
          <button type="button" class="btn-topbar-icon btn-auth-indicator is-local" id="btn-auth-status" title="${title}" aria-label="${title}">
            <span class="auth-status-dot dot-operator"></span>
            <svg class="auth-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
          </button>
        `;
        const btn = document.getElementById('btn-auth-status');
        if (btn && window.app && window.app.showToast) {
          btn.addEventListener('click', () => window.app.showToast(title, 'info'));
        }
        return;
      }

      if (role === 'operator') {
        const title = window.MRI18n ? window.MRI18n.t('auth.roleOperatorTip', '操作员 (已连接) - 点击可释放控制权', 'Operator (Active) - Click to release control') : (isEn ? 'Operator (Active) - Click to release control' : '操作员 (已连接) - 点击可释放控制权');
        container.innerHTML = `
          <button type="button" class="btn-topbar-icon btn-auth-indicator is-operator" id="btn-auth-status" title="${title}" aria-label="${title}">
            <span class="auth-status-dot dot-operator"></span>
            <svg class="auth-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
          </button>
        `;
        const btn = document.getElementById('btn-auth-status');
        if (btn) {
          btn.addEventListener('click', () => {
            const confirmMsg = isEn ? 'Release operator control?' : '是否释放操作员控制权？';
            if (window.confirm(confirmMsg)) {
              this.logout();
            }
          });
        }
      } else {
        const title = window.MRI18n ? window.MRI18n.t('auth.roleGuestTip', '访客模式 (只读) - 点击登录为操作员', 'Guest (Read-Only) - Click to login as Operator') : (isEn ? 'Guest (Read-Only) - Click to login as Operator' : '访客模式 (只读) - 点击登录为操作员');
        const guestLabel = window.MRI18n ? window.MRI18n.t('auth.guestPill', '访客', 'Guest') : (isEn ? 'Guest' : '访客');
        container.innerHTML = `
          <button type="button" class="btn-auth-indicator is-guest" id="btn-auth-status" title="${title}" aria-label="${title}">
            <span class="auth-status-dot dot-guest"></span>
            <span class="auth-guest-pill">${guestLabel}</span>
          </button>
        `;
        const btn = document.getElementById('btn-auth-status');
        if (btn) {
          btn.addEventListener('click', () => this.openLoginModal());
        }
      }
    },

    openLoginModal() {
      const modal = document.getElementById('modal-auth-login');
      const inputPass = document.getElementById('auth-operator-password');
      const errEl = document.getElementById('auth-login-error');
      if (errEl) errEl.textContent = '';
      if (inputPass) inputPass.value = '';
      this._renderLeaseHolderHint();
      // 拉一次最新状态, 让"谁在编辑 / 还剩多久释放"是实时的
      this.syncStatus();
      if (modal) {
        modal.style.display = 'flex';
        setTimeout(() => { if (inputPass) inputPass.focus(); }, 50);
      }
    },

    closeLoginModal() {
      const modal = document.getElementById('modal-auth-login');
      if (modal) modal.style.display = 'none';
    },

    async submitLogin() {
      const inputPass = document.getElementById('auth-operator-password');
      const errEl = document.getElementById('auth-login-error');
      const password = inputPass ? inputPass.value.trim() : '';

      if (!password) {
        if (errEl) {
          const isEn = typeof window !== 'undefined' && window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
          errEl.textContent = isEn ? 'Please enter the operator passcode.' : '请输入操作员访问密码。';
        }
        return;
      }

      try {
        const res = await API.loginOperator(password);
        if (res && res.token) {
          API.setToken(res.token);
          this.closeLoginModal();
          const succMsg = window.MRI18n ? window.MRI18n.t('auth.loginSuccess', '已成功认证为操作员！', 'Authenticated as Operator!') : 'Authenticated as Operator!';
          if (typeof Toast !== 'undefined') Toast.success(succMsg);
          await this.syncStatus();
        }
      } catch (err) {
        if (errEl) {
          errEl.textContent = err.message || (typeof err === 'string' ? err : 'Authentication failed');
        }
        // 被拒(409: 已有操作者)时刷新租约信息, 让提示里的"谁在编辑/剩余时间"即时更新
        await this.syncStatus();
      }
    },

    async logout() {
      try {
        await API.logoutOperator();
      } catch (e) {
        // Clear client state regardless
      }
      API.setToken(null);
      const succMsg = window.MRI18n ? window.MRI18n.t('auth.logoutSuccess', '已释放操作员控制权。', 'Operator control released.') : 'Operator control released.';
      if (typeof Toast !== 'undefined') Toast.info(succMsg);
      await this.syncStatus();
    },

    isOperator() {
      return this.authStatus.role === 'operator';
    },

    checkCanEdit() {
      if (this.isOperator()) return true;

      const isEn = typeof window !== 'undefined' && window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const warnMsg = window.MRI18n ? window.MRI18n.t('auth.guestActionBlocked', '当前为访客只读模式，请先登录为操作员后再执行编辑操作。', 'Guest mode is read-only. Please log in as an operator to edit.') : (isEn ? 'Guest mode is read-only. Please log in as an operator to edit.' : '当前为访客只读模式，请先登录为操作员后再执行编辑操作。');
      if (typeof Toast !== 'undefined') Toast.warning(warnMsg);
      this.openLoginModal();
      return false;
    },
  };

  window.DialogAuth = DialogAuth;
})(window);
