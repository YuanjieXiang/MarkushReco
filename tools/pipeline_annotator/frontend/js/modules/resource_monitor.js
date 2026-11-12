/**
 * MarkushReco Pipeline Annotator - Topbar Resource Monitor
 * Real-time CPU, RAM, GPU/VRAM & background inference activity indicator.
 */

(function () {
  'use strict';

  const ResourceMonitor = {
    _intervalId: null,
    _metrics: null,
    _doctor: null,
    _downloadingAssets: {},
    _popoverVisible: false,
    _hideTimeout: null,
    _cleaning: false,

    init() {
      const container = document.getElementById('topbar-resource-container');
      if (!container) return;
      this._bindEvents(container);
      this.fetchMetrics();
      this.startPolling();

      if (window.MRI18n?.onLanguageChange) window.MRI18n.onLanguageChange(() => this.render());
      document.addEventListener('visibilitychange', () => {
        if (document.hidden) this.stopPolling();
        else { this.fetchMetrics(); this.startPolling(); }
      });
    },

    _bindEvents(container) {
      container.addEventListener('mouseenter', () => {
        clearTimeout(this._hideTimeout); this.fetchMetrics(); this._showPopover();
      });
      container.addEventListener('mouseleave', () => {
        this._hideTimeout = setTimeout(() => this._hidePopover(), 220);
      });
      document.getElementById('btn-res-clean-memory')?.addEventListener('click', (e) => {
        e.stopPropagation(); this._handleCleanMemory();
      });
      document.getElementById('btn-res-doctor')?.addEventListener('click', (e) => {
        e.stopPropagation(); this._hidePopover();
        window.app?.checkSystemHealth?.(true);
      });
      document.getElementById('res-pop-asset-list')?.addEventListener('click', (e) => {
        const btn = e.target.closest('.res-asset-btn');
        if (!btn) return;
        e.stopPropagation();
        if (btn.dataset.action === 'download') this._startDownloadAsset(btn.dataset.assetId);
        else if (btn.dataset.action === 'manual') this._showManualGuide(btn.dataset.assetId);
      });
    },

    startPolling() { if (!this._intervalId) this._intervalId = setInterval(() => this.fetchMetrics(), 5000); },
    stopPolling() { if (this._intervalId) { clearInterval(this._intervalId); this._intervalId = null; } },
    _showPopover() {
      const pop = document.getElementById('resource-popover');
      if (pop) { pop.style.display = 'block'; this._popoverVisible = true; }
    },
    _hidePopover() {
      const pop = document.getElementById('resource-popover');
      if (pop) { pop.style.display = 'none'; this._popoverVisible = false; }
    },

    async fetchMetrics() {
      if (!window.API?.getSystemMetrics) return;
      try {
        const data = await window.API.getSystemMetrics();
        if (data && typeof data === 'object') this._metrics = data;
        if (window.API?.getSystemDoctor) {
          const doc = await window.API.getSystemDoctor();
          if (doc && typeof doc === 'object') this._doctor = doc;
        }
        this.render();
      } catch (_) {}
    },

    handleAssetEvent(eventType, data) {
      if (!data?.asset_id) return;
      const isEn = window.MRI18n?.currentLang === 'en-US';
      if (eventType === 'asset_progress') {
        this._downloadingAssets[data.asset_id] = data.percent;
        this.render();
      } else if (eventType === 'asset_installed') {
        delete this._downloadingAssets[data.asset_id];
        const msg = data.status === 'ok' ? (isEn ? 'Model weights downloaded and ready!' : '模型权重下载完成并已就绪！') : (data.error || (isEn ? 'Download failed' : '模型下载失败'));
        window.app?.showToast?.(msg, data.status === 'ok' ? 'success' : 'error');
        this.fetchMetrics();
      }
    },

    async _startDownloadAsset(aid) {
      if (!aid || this._downloadingAssets[aid]) return;
      this._downloadingAssets[aid] = 0; this.render();
      const isEn = window.MRI18n?.currentLang === 'en-US';
      const t = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, zh, en) : (isEn ? en : zh));
      window.app?.showToast?.(t('resource.downloadStarted', '已在后台启动模型权重下载...', 'Model weight download started in background...'), 'info');
      try { await window.API.installAssets([aid]); } catch (err) {
        delete this._downloadingAssets[aid]; this.render();
        window.app?.showToast?.(String(err.message || err), 'error');
      }
    },

    _showManualGuide(aid) {
      const a = this._doctor?.assets?.[aid];
      if (!a) return;
      this._hidePopover();
      const isEn = window.MRI18n?.currentLang === 'en-US';
      window.PipelineDiagnosticModule?.showErrorDialog?.({
        code: 'CUSTOM_MODEL_MISSING',
        name: isEn ? (a.name_en || a.name) : (a.name_zh || a.name),
        name_zh: a.name_zh, name_en: a.name_en, target_path: a.target_display,
        suggestion: isEn ? (a.guide_en || a.guide) : (a.guide_zh || a.guide),
        can_auto_download: false, asset_id: a.id,
      });
    },
    _missingCoreCount(sum) {
      return (sum?.missing_proprietary?.length || 0) + (sum?.missing_core_public?.length ?? sum?.missing_public?.length ?? 0) + (sum?.missing_packages?.length || 0) + (sum?.incompatible_packages?.length || 0) + (sum?.missing_core_components?.length || 0);
    },
    render() {
      if (!this._metrics) return;
      const m = this._metrics;
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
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
        const docSum = this._doctor?.summary || {};
        const missingCore = this._missingCoreCount(docSum);
        if (isInferring) dotEl.classList.add('dot-inferring');
        else if (missingCore > 0 || isHighLoad) dotEl.classList.add('dot-warning');
        else if (hasModels || this._doctor?.core_ready) dotEl.classList.add('dot-ready');
        else dotEl.classList.add('dot-idle');
      }
      if (iconEl) iconEl.classList.toggle('icon-inferring', isInferring);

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
      if (btn) btn.title = `[${statusStr}] ${gpuLoadStr}${vramSummary} | CPU: ${m.cpu_percent ?? 0}% | RAM: ${m.ram_percent ?? 0}%`;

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
        if (vram.gpu_utilization != null) gpuTitle += ` (${vram.gpu_utilization}% Load)`;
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
            return `<span class="res-model-tag tag-${mod.ready ? 'ready' : 'warming'}">${this._escape(name)}</span>`;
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

      // Model Asset Registry Section
      const assetBadgeEl = document.getElementById('res-pop-asset-badge');
      const assetListEl = document.getElementById('res-pop-asset-list');
      if (assetBadgeEl && this._doctor) {
        const sum = this._doctor.summary || {};
        const missCore = this._missingCoreCount(sum);
        const missDoc = (sum.missing_doc_public?.length ?? 0) + (sum.missing_doc_packages?.length ?? 0);
        if (missCore === 0 && missDoc === 0) {
          assetBadgeEl.textContent = t('resource.assetAllReady', '全部就绪', 'All Ready');
          assetBadgeEl.style.color = 'var(--accent-green, #10b981)';
        } else if (missCore === 0) {
          assetBadgeEl.textContent = t('resource.assetCoreReady', '核心就绪 (文档可选)', 'Core Ready (Doc Optional)');
          assetBadgeEl.style.color = 'var(--accent-green, #10b981)';
        } else {
          assetBadgeEl.textContent = t('resource.assetMissing', `${missCore} 项核心未就绪`, `${missCore} Core Missing`);
          assetBadgeEl.style.color = 'var(--accent-red, #ef4444)';
        }
      }
      if (assetListEl && this._doctor?.assets) {
        assetListEl.innerHTML = Object.values(this._doctor.assets).map((a) => {
          const isDocTier = a.tier === 'doc';
          const optTag = isDocTier ? (isEn ? ' [Optional]' : ' [可选]') : '';
          const aName = (isEn ? (a.name_en || a.name) : (a.name_zh || a.name)) + (a.ready ? '' : optTag);
          const pct = typeof this._downloadingAssets[a.id] === 'number' && this._downloadingAssets[a.id] > 0 ? ` ${this._downloadingAssets[a.id]}%` : '';
          let actionHtml = '';
          if (a.ready) {
            actionHtml = `<span class="res-asset-badge badge-ready">${t('resource.ready', '已就绪', 'Ready')}</span>`;
          } else if (this._downloadingAssets[a.id]) {
            actionHtml = `<span class="res-asset-badge badge-downloading">${t('resource.downloading', '下载中...', 'Downloading...')}${pct}</span>`;
          } else if (a.category === 'proprietary') {
            actionHtml = `<button type="button" class="res-asset-btn btn-manual" data-action="manual" data-asset-id="${a.id}">${t('resource.manualPlacement', '需手动放置', 'Manual Placement')}</button>`;
          } else {
            const btnLabel = isDocTier
              ? t('resource.optionalDownload', '按需下载', 'Install (Optional)')
              : t('resource.autoDownload', '自动下载', 'Auto Download');
            actionHtml = `<button type="button" class="res-asset-btn btn-download" data-action="download" data-asset-id="${a.id}">${btnLabel}</button>`;
          }
          return `<div class="res-asset-item"><span class="res-asset-name" title="${this._escape(aName)}">${this._escape(aName)}</span>${actionHtml}</div>`;
        }).join('');
      }
    },


    async _handleCleanMemory() {
      if (this._cleaning) return;
      const btn = document.getElementById('btn-res-clean-memory');
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const t = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, zh, en) : (isEn ? en : zh));

      this._cleaning = true;
      if (btn) { btn.disabled = true; btn.textContent = t('resource.cleaning', '正在清理...', 'Cleaning...'); }
      try {
        if (window.API?.cleanMemory) await window.API.cleanMemory(false);
        await this.fetchMetrics();
        window.app?.showToast?.(t('resource.cleanSuccess', '已完成显存与内存清理！', 'Memory cleaned!'), 'success');
      } catch (err) {
        window.app?.showToast?.(String(err.message || err), 'error');
      } finally {
        this._cleaning = false;
        if (btn) { btn.disabled = false; btn.textContent = t('resource.cleanMemory', '清理显存与缓存', 'Trim Memory'); }
      }
    },

    _escape(str) {
      return String(str || '').replace(/[&<>"']/g, (s) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[s]));
    },
  };

  window.ResourceMonitor = ResourceMonitor;
})();
