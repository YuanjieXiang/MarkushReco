/**
 * MarkushReco Pipeline Annotator - Auth Lease (single-operator heartbeat)
 *
 * 单操作者租约的"续租/闲置释放"策略集中在这里:
 *   - 只有检测到真实用户输入(mouse/key/wheel/touch)才算"在操作";
 *   - 无输入超过 ACTIVE_WINDOW_MS(2 分钟)后停止心跳, 让服务端按
 *     ANNOTATOR_IDLE_TIMEOUT_SECONDS(默认 480s)自动释放租约 —— 净效果 ≈ 10 分钟不操作掉线;
 *   - 心跳被拒或租约失效时通知调用方重新同步状态(徽标会退回访客)。
 *
 * 与 dialog_auth.js 解耦: 对方只需提供 getStatus()/onResync() 两个钩子。
 */
(function (window) {
  'use strict';

  const HEARTBEAT_INTERVAL_MS = 15000;
  const ACTIVE_WINDOW_MS = 2 * 60 * 1000;
  const ACTIVITY_EVENTS = ['mousemove', 'mousedown', 'keydown', 'wheel', 'touchstart'];

  const AuthLease = {
    intervalId: null,
    lastActivityAt: 0,
    idleWarned: false,
    getStatus: null,
    onResync: null,

    init(hooks) {
      const opts = hooks || {};
      this.getStatus = typeof opts.getStatus === 'function' ? opts.getStatus : null;
      this.onResync = typeof opts.onResync === 'function' ? opts.onResync : null;
      this.lastActivityAt = Date.now();
      this.idleWarned = false;

      const onActivity = () => this.markActivity();
      ACTIVITY_EVENTS.forEach((evt) => {
        document.addEventListener(evt, onActivity, { passive: true });
      });
    },

    _status() {
      return (this.getStatus && this.getStatus()) || {};
    },

    _holdsLease(status) {
      return Boolean(status && status.role === 'operator' && !status.is_localhost && window.API && API.getToken());
    },

    _toast(key, zhMsg, enMsg, level) {
      const text = window.MRI18n ? window.MRI18n.t(key, zhMsg, enMsg) : enMsg;
      if (typeof window.Toast !== 'undefined' && typeof window.Toast[level] === 'function') {
        window.Toast[level](text);
      }
    },

    /** 用户有输入: 若刚从闲置中恢复, 重新续租或刷新状态。 */
    markActivity() {
      const wasIdle = Date.now() - this.lastActivityAt > ACTIVE_WINDOW_MS;
      this.lastActivityAt = Date.now();
      if (!wasIdle) return;
      this.idleWarned = false;
      if (this._holdsLease(this._status())) {
        this.update(this._status());
      } else if (this.onResync) {
        this.onResync();
      }
    },

    /** 根据最新鉴权状态决定是否续租(幂等: 可反复调用)。 */
    update(status) {
      this.stop();
      if (!this._holdsLease(status)) return;
      this._tick();
      this.intervalId = setInterval(() => this._tick(), HEARTBEAT_INTERVAL_MS);
    },

    stop() {
      if (this.intervalId) {
        clearInterval(this.intervalId);
        this.intervalId = null;
      }
    },

    async _tick() {
      if (Date.now() - this.lastActivityAt > ACTIVE_WINDOW_MS) {
        // 人已离开: 停止续租, 交给服务端在空闲上限后自动释放, 不再长期占坑
        if (!this.idleWarned) {
          this.idleWarned = true;
          this._toast(
            'auth.idleReleaseWarning',
            '你已有一段时间未操作，编辑权将在空闲超时后自动释放（其他同事届时可接手）。',
            'No activity detected for a while — edit control will be auto-released when the lease times out.',
            'warning'
          );
        }
        this.stop();
        return;
      }

      try {
        const res = await API.sendHeartbeat();
        if (!res || res.renewed === false) {
          this.stop();
          if (this.onResync) await this.onResync();
          this._toast(
            'auth.leaseLost',
            '编辑权已释放（长时间未操作或被他人接管），如需继续编辑请重新登录。',
            'Edit control was released (idle timeout or taken over). Please log in again to continue editing.',
            'warning'
          );
        }
      } catch (e) {
        if (this.onResync) this.onResync();
      }
    },
  };

  window.AuthLease = AuthLease;
})(window);