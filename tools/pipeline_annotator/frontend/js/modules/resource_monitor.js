/**
 * MarkushReco Pipeline Annotator - Topbar Resource Monitor
 * Real-time CPU, RAM, GPU/VRAM & background inference activity indicator.
 */

(function () {
  'use strict';

  const ResourceMonitor = {
    _intervalId: null,
    _metrics: null,
    _popoverVisible: false,
    _hideTimeout: null,
    _cleaning: false,

    init() {
      const container = document.getElementById('topbar-resource-container');
      if (!container) return;

      this._bindEvents(container);
      this.fetchMetrics();
      this.startPolling();

      if (window.MRI18n && typeof window.MRI18n.onLanguageChange === 'function') {
        window.MRI18n.onLanguageChange(() => this.render());
      }

      document.addEventListener('visibilitychange', () => {
        if (document.hidden) {
          this.stopPolling();
        } else {
          this.fetchMetrics();
          this.startPolling();
        }
      });
    },

    _bindEvents(container) {
      container.addEventListener('mouseenter', () => {
        clearTimeout(this._hideTimeout);
        this.fetchMetrics();
        this._showPopover();
      });

      container.addEventListener('mouseleave', () => {
        this._hideTimeout = setTimeout(() => this._hidePopover(), 220);
      });

      const btnClean = document.getElementById('btn-res-clean-memory');
      if (btnClean) {
        btnClean.addEventListener('click', (e) => {
          e.stopPropagation();
          this._handleCleanMemory();
        });
      }
    },

    startPolling() {
      if (this._intervalId) return;
      this._intervalId = setInterval(() => this.fetchMetrics(), 5000);
    },

    stopPolling() {
      if (this._intervalId) {
        clearInterval(this._intervalId);
        this._intervalId = null;
      }
    },

    async fetchMetrics() {
      if (!window.API || typeof window.API.getSystemMetrics !== 'function') return;
      try {
        const data = await window.API.getSystemMetrics();
        if (data && typeof data === 'object') {
          this._metrics = data;
          this.render();
        }
      } catch (err) {
        // Silently skip transient network glitches
      }
    },

    render() {
      if (!this._metrics) return;
      const m = this._metrics;
      const isEn = typeof window !== 'undefined' && window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const t = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, zh, en) : (isEn ? en : zh));

      const dotEl = document.getElementById('res-status-dot');
      const iconEl = document.getElementById('res-status-icon');
      const btn = document.getElementById('btn-resource-indicator');

      const isInferring = Boolean(m.is_inferring || (m.running_tasks && m.running_tasks > 0));
      const vram = m.vram || {};
      const models = Array.isArray(vram.loaded_models) ? vram.loaded_models : [];
      const atomicMods = Array.isArray(vram.atomic_modules) ? vram.atomic_modules : [];
      const hasModels = models.length > 0 || atomicMods.length > 0;
      const vramUsedMb = vram.used_mb ?? vram.allocated_mb ?? 0;
      const vramPercent = vram.total_mb > 0 ? (vramUsedMb / vram.total_mb) * 100 : 0;
      const isHighLoad = vramPercent > 85 || (m.ram_percent && m.ram_percent > 85);

      if (dotEl) {
        dotEl.className = 'resource-status-dot';
        if (isInferring) {
          dotEl.classList.add('dot-inferring');
        } else if (isHighLoad) {
          dotEl.classList.add('dot-warning');
        } else if (hasModels) {
          dotEl.classList.add('dot-ready');
        } else {
          dotEl.classList.add('dot-idle');
        }
      }

      if (iconEl) {
        iconEl.classList.toggle('icon-inferring', isInferring);
      }

      // Compact Native Title
      let statusStr = t('resource.statusIdle', '后台空闲', 'System Idle');
      if (isInferring) {
        statusStr = t('resource.statusInferring', `正在推理 (${m.running_tasks} 执行中)`, `Inferring (${m.running_tasks} active)`);
      } else if (hasModels) {
        statusStr = t('resource.statusReady', '后台就绪 (已加载模型)', 'Ready (Models Loaded)');
      }

      const vramUsedGb = (vramUsedMb / 1024).toFixed(1);
      const vramTotGb = ((vram.total_mb || 0) / 1024).toFixed(1);
      const gpuLoadStr = vram.gpu_utilization != null ? `GPU: ${vram.gpu_utilization}% | ` : '';
      const vramSummary = vram.cuda_available ? `VRAM: ${vramUsedGb}/${vramTotGb}GB (${Math.round(vramPercent)}%)` : 'CPU Mode';
      const tooltip = `[${statusStr}] ${gpuLoadStr}${vramSummary} | CPU: ${m.cpu_percent ?? 0}% | RAM: ${m.ram_percent ?? 0}%`;

      if (btn) btn.title = tooltip;

      // Update Popover contents
      this._renderPopoverDetails(m, statusStr, isInferring, hasModels, vram, models, atomicMods, vramUsedMb, isEn, t);
    },

    _renderPopoverDetails(m, statusStr, isInferring, hasModels, vram, models, atomicMods, vramUsedMb, isEn, t) {
      const popover = document.getElementById('resource-popover');
      if (!popover) return;

      const badgeEl = document.getElementById('res-pop-status-badge');
      if (badgeEl) {
        badgeEl.textContent = statusStr;
        badgeEl.className = 'res-pop-badge';
        if (isInferring) badgeEl.classList.add('badge-inferring');
        else if (hasModels) badgeEl.classList.add('badge-ready');
        else badgeEl.classList.add('badge-idle');
      }

      // GPU & VRAM
      const gpuNameEl = document.getElementById('res-pop-gpu-name');
      const vramTextEl = document.getElementById('res-pop-vram-text');
      const vramBarEl = document.getElementById('res-pop-vram-bar');
      const modelsEl = document.getElementById('res-pop-models');

      if (vram.cuda_available) {
        let gpuTitle = vram.device_name || 'NVIDIA GPU';
        if (vram.gpu_utilization != null) {
          gpuTitle += ` (${vram.gpu_utilization}% Load)`;
        }
        if (gpuNameEl) gpuNameEl.textContent = gpuTitle;
        const usedGb = (vramUsedMb / 1024).toFixed(1);
        const totGb = ((vram.total_mb || 0) / 1024).toFixed(1);
        const pct = vram.total_mb > 0 ? Math.min(100, Math.round((vramUsedMb / vram.total_mb) * 100)) : 0;
        if (vramTextEl) vramTextEl.textContent = `${usedGb} / ${totGb} GB (${pct}%)`;
        if (vramBarEl) vramBarEl.style.width = `${pct}%`;
      } else {
        if (gpuNameEl) gpuNameEl.textContent = t('resource.noGpu', 'CPU 模式 (无可用 CUDA)', 'CPU Mode (No CUDA)');
        if (vramTextEl) vramTextEl.textContent = '—';
        if (vramBarEl) vramBarEl.style.width = '0%';
      }

      if (modelsEl) {
        if (atomicMods && atomicMods.length > 0) {
          modelsEl.innerHTML = atomicMods.map((mod) => {
            const name = isEn ? (mod.name_en || mod.name) : mod.name;
            const badgeClass = mod.ready ? 'ready' : 'warming';
            return `<span class="res-model-tag tag-${badgeClass}">${this._escape(name)}</span>`;
          }).join('');
        } else if (models.length > 0) {
          modelsEl.innerHTML = models.map((mod) => `<span class="res-model-tag">${this._escape(mod)}</span>`).join('');
        } else {
          modelsEl.innerHTML = `<span class="res-model-none">${t('resource.noModels', '暂无模型常驻', 'No models loaded')}</span>`;
        }
      }

      // CPU & RAM
      const cpuTextEl = document.getElementById('res-pop-cpu-text');
      const cpuBarEl = document.getElementById('res-pop-cpu-bar');
      const ramTextEl = document.getElementById('res-pop-ram-text');
      const ramBarEl = document.getElementById('res-pop-ram-bar');

      const cpuPct = Math.min(100, Math.round(m.cpu_percent || 0));
      if (cpuTextEl) cpuTextEl.textContent = `${cpuPct}%`;
      if (cpuBarEl) cpuBarEl.style.width = `${cpuPct}%`;

      const ramUsedGb = ((m.ram_used_mb || 0) / 1024).toFixed(1);
      const ramTotGb = ((m.ram_total_mb || 0) / 1024).toFixed(1);
      const ramPct = Math.min(100, Math.round(m.ram_percent || 0));
      if (ramTextEl) ramTextEl.textContent = `${ramUsedGb} / ${ramTotGb} GB (${ramPct}%)`;
      if (ramBarEl) ramBarEl.style.width = `${ramPct}%`;
    },

    _showPopover() {
      const popover = document.getElementById('resource-popover');
      if (popover) {
        popover.style.display = 'block';
        this._popoverVisible = true;
      }
    },

    _hidePopover() {
      const popover = document.getElementById('resource-popover');
      if (popover) {
        popover.style.display = 'none';
        this._popoverVisible = false;
      }
    },

    async _handleCleanMemory() {
      if (this._cleaning) return;
      const btn = document.getElementById('btn-res-clean-memory');
      const isEn = typeof window !== 'undefined' && window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const t = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, zh, en) : (isEn ? en : zh));

      this._cleaning = true;
      if (btn) {
        btn.disabled = true;
        btn.textContent = t('resource.cleaning', '正在清理...', 'Cleaning...');
      }

      try {
        if (window.API && typeof window.API.cleanMemory === 'function') {
          await window.API.cleanMemory(false);
        }
        await this.fetchMetrics();
        if (window.app && typeof window.app.showToast === 'function') {
          window.app.showToast(t('resource.cleanSuccess', '已完成显存与内存清理！', 'Memory cleaned!'), 'success');
        }
      } catch (err) {
        if (window.app && typeof window.app.showToast === 'function') {
          window.app.showToast(String(err.message || err), 'error');
        }
      } finally {
        this._cleaning = false;
        if (btn) {
          btn.disabled = false;
          btn.textContent = t('resource.cleanMemory', '清理显存与缓存', 'Trim Memory');
        }
      }
    },

    _escape(str) {
      return String(str || '').replace(/[&<>"']/g, (s) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
      }[s]));
    },
  };

  window.ResourceMonitor = ResourceMonitor;
})();
