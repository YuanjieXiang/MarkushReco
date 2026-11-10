/**
 * MarkushReco Demo Space - Main Controller
 */
(function () {
  'use strict';

  const state = {
    presets: [],
    selectedPresetId: null,
    currentFile: null,
    currentImageUrl: null,
    isProcessing: false,
    activeTab: 'mol',
  };

  const el = {};

  async function init() {
    cacheElements();
    bindEvents();
    MRDemo.applyI18n();
    applyThemeFromStorage();

    MRDemo.initInput(
      (file, blobUrl) => {
        state.currentFile = file;
        state.currentImageUrl = blobUrl;
        state.selectedPresetId = null;
        el.btnSubmit.disabled = false;
        highlightActivePreset(null);
      },
      () => {
        state.currentFile = null;
        state.currentImageUrl = null;
        state.selectedPresetId = null;
        el.btnSubmit.disabled = true;
        highlightActivePreset(null);
        MRDemo.renderOutput(null, null);
      }
    );

    await checkServerInfo();
    await loadPresets();
  }

  function cacheElements() {
    el.runPill = document.getElementById('run-pill');
    el.statusText = document.getElementById('status-text');
    el.btnSubmit = document.getElementById('btn-submit');
    el.btnClear = document.getElementById('btn-clear');
    el.examplesTbody = document.getElementById('examples-tbody');
    el.outBlock = document.getElementById('out-block');
    el.blockEta = document.getElementById('block-eta');
    el.apiDialog = document.getElementById('api-dialog');
    el.settingsDialog = document.getElementById('settings-dialog');
    el.btnOpenApi = document.getElementById('open-api');
    el.btnOpenApiFooter = document.getElementById('open-api-footer');
    el.btnOpenSettings = document.getElementById('open-settings');
  }

  function bindEvents() {
    el.btnSubmit.addEventListener('click', () => runLiveInference());
    el.btnClear.addEventListener('click', () => MRDemo.clearInputView());

    // Tabs delegation with keyboard support
    const tabs = [...document.querySelectorAll('.tab-btn')];
    tabs.forEach((tab, idx) => {
      tab.addEventListener('click', () => switchTab(tab.dataset.tab));
      tab.addEventListener('keydown', (e) => {
        let nextIdx = -1;
        if (e.key === 'ArrowRight') nextIdx = (idx + 1) % tabs.length;
        if (e.key === 'ArrowLeft') nextIdx = (idx - 1 + tabs.length) % tabs.length;
        if (nextIdx !== -1) {
          tabs[nextIdx].focus();
          switchTab(tabs[nextIdx].dataset.tab);
        }
      });
    });

    // Copy buttons delegation
    document.addEventListener('click', (e) => {
      const copyBtn = e.target.closest('[data-copy-target]');
      if (copyBtn) {
        const targetId = copyBtn.dataset.copyTarget;
        const targetEl = document.getElementById(targetId);
        if (targetEl) {
          MRDemo.copyText(targetEl.textContent, copyBtn);
        }
      }
    });

    // Dialogs
    el.btnOpenApi?.addEventListener('click', () => el.apiDialog?.showModal());
    el.btnOpenApiFooter?.addEventListener('click', () => el.apiDialog?.showModal());
    el.btnOpenSettings?.addEventListener('click', () => el.settingsDialog?.showModal());

    document.querySelectorAll('.btn-dialog-close').forEach((btn) => {
      btn.addEventListener('click', (e) => e.target.closest('dialog')?.close());
    });

    // Theme selector
    const themeSelect = document.getElementById('select-theme');
    if (themeSelect) {
      themeSelect.value = localStorage.getItem('mr_demo_theme') || 'system';
      themeSelect.addEventListener('change', (e) => setTheme(e.target.value));
    }

    // Language selector
    const langSelect = document.getElementById('select-lang');
    if (langSelect) {
      langSelect.value = MRDemo.getLang();
      langSelect.addEventListener('change', (e) => {
        MRDemo.setLang(e.target.value);
        renderExamplesTable();
      });
    }

    window.addEventListener('mr-demo-lang-changed', () => renderExamplesTable());
  }

  async function checkServerInfo() {
    try {
      const res = await fetch('/api/demo/info');
      if (res.ok) {
        const data = await res.json();
        const dev = data.device === 'cuda:0' ? 'GPU' : 'CPU';
        el.runPill.dataset.state = data.busy ? 'busy' : 'running';
        el.statusText.textContent = data.busy ? `${MRDemo.t('status.busy')} (${dev})` : `${MRDemo.t('status.running')} (${dev})`;
      }
    } catch (_) {
      el.runPill.dataset.state = 'error';
      el.statusText.textContent = MRDemo.t('status.error');
    }
  }

  async function loadPresets() {
    try {
      const res = await fetch('/api/demo/presets');
      if (!res.ok) return;
      state.presets = await res.json();
      renderExamplesTable();
      if (state.presets.length > 0) {
        await pickPreset(state.presets[0].id);
      }
    } catch (e) {
      console.error('Failed to load presets:', e);
    }
  }

  function renderExamplesTable() {
    const isZh = MRDemo.getLang() === 'zh';
    el.examplesTbody.innerHTML = '';

    state.presets.forEach((p) => {
      const title = isZh ? (p.title || p.title_en) : (p.title_en || p.title);
      const desc = isZh ? (p.description || p.description_en) : (p.description_en || p.description);

      const row = MRDemo.h('tr', {
        class: state.selectedPresetId === p.id ? 'active' : '',
        dataset: { id: p.id },
        onclick: () => pickPreset(p.id),
      },
        MRDemo.h('td', { style: 'width: 56px;' },
          MRDemo.h('img', { class: 'example-thumb', src: p.image_url, alt: title })
        ),
        MRDemo.h('td', {},
          MRDemo.h('div', { class: 'example-meta' },
            MRDemo.h('div', { class: 'example-title' }, title),
            MRDemo.h('div', { class: 'example-desc' }, desc)
          )
        )
      );
      el.examplesTbody.appendChild(row);
    });
  }

  function highlightActivePreset(id) {
    el.examplesTbody.querySelectorAll('tr').forEach((r) => {
      r.classList.toggle('active', r.dataset.id === id);
    });
  }

  async function pickPreset(presetId) {
    state.selectedPresetId = presetId;
    highlightActivePreset(presetId);
    el.btnSubmit.disabled = false;

    const preset = state.presets.find((p) => p.id === presetId);
    if (!preset) return;

    state.currentImageUrl = preset.image_url;
    MRDemo.setInputFromUrl(preset.image_url, preset.title);

    // 1. Instantly fetch precomputed cached JSON and render (0ms blocking, zero GPU overhead)
    try {
      const res = await fetch(`/api/demo/presets/${encodeURIComponent(presetId)}`);
      if (res.ok) {
        const detail = await res.json();
        MRDemo.renderOutput(detail, preset.image_url);
      }
    } catch (err) {
      MRDemo.toast((MRDemo.t('err.load_preset') || 'Failed to load preset data') + ': ' + err.message, 'error');
    }

    // 2. Asynchronously prepare File in background in case user clicks Submit
    fetch(preset.image_url)
      .then((r) => (r.ok ? r.blob() : null))
      .then((blob) => {
        if (blob && state.selectedPresetId === presetId) {
          state.currentFile = new File([blob], `${presetId}.png`, { type: blob.type || 'image/png' });
        }
      })
      .catch(() => {});
  }

  async function runLiveInference() {
    if (state.isProcessing || !state.currentFile) return;

    state.isProcessing = true;
    el.btnSubmit.disabled = true;
    el.outBlock.classList.add('pending');

    const startTime = performance.now();
    const timer = setInterval(() => {
      const sec = ((performance.now() - startTime) / 1000).toFixed(1);
      const isZh = MRDemo.getLang() === 'zh';
      el.blockEta.textContent = `${isZh ? '推理中' : 'processing'} | ${sec}s`;
    }, 100);

    try {
      const formData = new FormData();
      formData.append('file', state.currentFile);

      const res = await fetch('/api/demo/upload', {
        method: 'POST',
        body: formData,
      });

      const data = await res.json();
      if (res.status === 429) {
        throw new Error(MRDemo.t('err.busy'));
      }
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }

      MRDemo.renderOutput(data, state.currentImageUrl);
      const isZh = MRDemo.getLang() === 'zh';
      MRDemo.toast(isZh ? `识别完成，耗时 ${data.stats?.inference_time_ms || 0}ms` : `Completed in ${data.stats?.inference_time_ms || 0}ms`, 'info');
    } catch (err) {
      MRDemo.toast(err.message, 'error');
    } finally {
      clearInterval(timer);
      el.outBlock.classList.remove('pending');
      el.blockEta.textContent = '';
      state.isProcessing = false;
      el.btnSubmit.disabled = false;
    }
  }

  function switchTab(tabId) {
    state.activeTab = tabId;
    document.querySelectorAll('.tab-btn').forEach((btn) => {
      const active = btn.dataset.tab === tabId;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    document.querySelectorAll('.tab-panel').forEach((panel) => {
      panel.classList.toggle('active', panel.id === `tab-${tabId}`);
    });
    if (tabId === 'mol') {
      const view = MRDemo.getMolCanvasView();
      if (view?.canvasEngine) {
        view.canvasEngine.render();
      }
    }
  }

  function applyThemeFromStorage() {
    const saved = localStorage.getItem('mr_demo_theme') || 'system';
    setTheme(saved);
  }

  function setTheme(mode) {
    localStorage.setItem('mr_demo_theme', mode);
    const isDark = mode === 'dark' || (mode === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches);
    document.documentElement.setAttribute('data-theme', isDark ? 'dark' : 'light');
    document.body.classList.toggle('theme-dark', isDark);

    const view = MRDemo.getMolCanvasView();
    if (view?.canvasEngine) view.canvasEngine.render();
  }

  // Auto initialize on DOMContentLoaded
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
