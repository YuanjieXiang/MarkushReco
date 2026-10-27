/**
 * MarkushReco Pipeline Annotator - Modular Inspector & Docking Manager
 * Dual-state lifecycle (Docked in sidebar vs Floating over canvas),
 * Handle-only drag-to-reorder, header dragging for floating windows,
 * vertical height resizer, sub-accordion persistence, and layout serialization.
 * Strictly <= 500 lines (< 300 lines gold standard).
 */
(function (window) {
  'use strict';

  const STORAGE_KEY = 'mri_dock_workspace_v1';
  const SUB_ACCORDION_KEY = 'mri_sub_accordions_v1';
  const DOCK_SLOT = 'sidebar-inspector-cards';
  const cfg = (id, title, pos, floatId, order, docked = true) => ({
    id, title, docked, collapsed: false, order, pos, dockId: DOCK_SLOT, floatId
  });

  const isEn = () => (window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true);
  const DEFAULT_CONFIGS = {
    'stage_separator': { 'sep-box-props-card': cfg('sep-box-props-card', isEn() ? 'Selection Properties' : '选中项属性', { top: 12, left: 12, width: 280 }, 'canvas-sep-container', 0), 'sep-img-base-card': cfg('sep-img-base-card', isEn() ? 'Image Properties' : '图像基础属性', { top: 320, left: 12, width: 280 }, 'canvas-sep-container', 1) },
    'stage_mol': { 'pip-minimap-container': cfg('pip-minimap-container', isEn() ? 'Overview Minimap (PIP)' : '全图缩略 (PIP)', { top: 12, right: 12 }, 'canvas-mol-container', 0, false), 'mol-inspector-card': cfg('mol-inspector-card', isEn() ? 'Selection Properties' : '选中项属性', { top: 12, left: 12, width: 280 }, 'canvas-mol-container', 1), 'mol-overview-card': cfg('mol-overview-card', isEn() ? 'Molecule Overview' : '分子概览', { top: 320, left: 12, width: 280 }, 'canvas-mol-container', 2) },
    'stage_doc': { 'doc-region-props-card': cfg('doc-region-props-card', isEn() ? 'Entity Properties' : '实体属性', { top: 12, left: 12, width: 290 }, 'canvas-doc-container', 0), 'doc-img-base-card': cfg('doc-img-base-card', isEn() ? 'Image Properties' : '图像基础属性', { top: 340, left: 12, width: 290 }, 'canvas-doc-container', 1) },
    'stage_compound': { 'compound-pip-container': cfg('compound-pip-container', isEn() ? 'Molecule Locator' : '全图分子定位', { top: 12, right: 12 }, 'stage-compound-workspace', 0), 'compound-overview-card': cfg('compound-overview-card', isEn() ? 'Extraction Summary' : '提取结果统计', { top: 220, right: 12, width: 280 }, 'stage-compound-workspace', 1) }
  };

  const InspectorDockManager = {
    _states: {},
    _highestZIndex: 50,
    _loadState(stageKey) {
      try {
        const all = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
        this._states[stageKey] = Object.assign({}, DEFAULT_CONFIGS[stageKey] || {}, all[stageKey] || {});
      } catch (err) { this._states[stageKey] = Object.assign({}, DEFAULT_CONFIGS[stageKey] || {}); }
      return this._states[stageKey];
    },
    _saveState(stageKey) {
      try {
        const all = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
        all[stageKey] = this._states[stageKey] || {};
        localStorage.setItem(STORAGE_KEY, JSON.stringify(all));
      } catch (e) {}
    },

    init(stageKey, options = {}) {
      const stateMap = this._loadState(stageKey);
      const panels = Object.keys(stateMap).map(k => stateMap[k]).sort((a, b) => (a.order || 0) - (b.order || 0));
      panels.forEach(pConfig => {
        const el = document.getElementById(pConfig.id);
        if (el) this._setupPanel(stageKey, el, pConfig, options);
      });
      this.bindSubAccordions(document.body);

      const resetBtn = document.getElementById('btn-reset-sidebar-layout');
      if (resetBtn && !resetBtn._resetBound) {
        resetBtn._resetBound = true;
        resetBtn.addEventListener('click', () => {
          const curStage = window.app?.currentStage || stageKey;
          const mapped = (curStage === 'doc_layout' || curStage === 'doc_ocr') ? 'stage_doc' : (curStage.startsWith('stage_') ? curStage : `stage_${curStage}`);
          this.resetLayout(mapped);
          window.app?.showToast?.(isEn() ? 'Restored default panel layout and collapsed states' : '已恢复默认面板排版与折叠状态', 'info', 1500);
        });
      }
    },

    _setupPanel(stageKey, el, config) {
      el.classList.add('dockable-panel');
      const header = el.querySelector('.card-header') || el.querySelector('.pip-minimap-header');
      if (!header) return;
      this._decorateHeader(stageKey, el, header, config);
      this._applyDockState(stageKey, el, config, false);
      this._applyCollapseState(el, config);
      this._bindDragging(stageKey, el, header, config); this._bindReorder(stageKey, el, config); this._bindVerticalResizer(stageKey, el, config);
    },

    _bindVerticalResizer(stageKey, el, config) {
      let resizer = el.querySelector('.card-dock-resizer');
      if (!resizer) {
        resizer = Object.assign(document.createElement('div'), {
          className: 'card-dock-resizer',
          title: isEn() ? 'Drag to resize card height / Double click to auto-fit' : '按住上下拖动调节卡片高度 / 双击恢复自适应内容'
        });
        el.insertBefore(resizer, el.firstChild);
      }
      if (resizer._resizerBound) return;
      resizer._resizerBound = true;
      resizer.addEventListener('mousedown', (e) => {
        if (!config.docked || config.collapsed || e.button !== 0) return;
        e.preventDefault();
        resizer.classList.add('dragging');
        const startY = e.clientY, startH = el.offsetHeight;
        const onMove = (mv) => {
          const newH = Math.max(80, Math.min(650, startH + (startY - mv.clientY)));
          el.style.height = `${newH}px`; el.style.maxHeight = 'none'; el.style.flex = '0 0 auto';
          config.height = newH;
          if (el.id.includes('pip')) window.dispatchEvent(new CustomEvent('mri:sidebar-resize'));
        };
        const onUp = () => {
          resizer.classList.remove('dragging');
          window.removeEventListener('mousemove', onMove); window.removeEventListener('mouseup', onUp);
          this._saveState(stageKey);
        };
        window.addEventListener('mousemove', onMove); window.addEventListener('mouseup', onUp);
      });
      resizer.addEventListener('dblclick', (e) => {
        e.stopPropagation();
        el.style.height = ''; el.style.maxHeight = ''; el.style.flex = '';
        delete config.height; this._saveState(stageKey);
        if (el.id.includes('pip')) window.dispatchEvent(new CustomEvent('mri:sidebar-resize'));
      });
    },

    _decorateHeader(stageKey, el, header, config) {
      if (header._dockDecorated) return;
      header._dockDecorated = true;
      header.classList.add('dockable-header');
      if (!header.querySelector('.dock-handle')) {
        header.insertBefore(Object.assign(document.createElement('span'), { className: 'dock-handle', textContent: '⋮⋮', title: isEn() ? 'Drag handle to reorder / drag floating window' : '按住手柄拖拽排序 / 拖动悬浮窗' }), header.firstChild);
      }
      let actionsWrap = header.querySelector('.dock-header-actions');
      if (!actionsWrap) {
        actionsWrap = Object.assign(document.createElement('div'), { className: 'dock-header-actions' });
        header.appendChild(actionsWrap);
      }
      const createBtn = (cls, txt, title, fn) => {
        const b = Object.assign(document.createElement('button'), { type: 'button', className: cls, textContent: txt, title });
        b.addEventListener('click', fn);
        return b;
      };
      if (config.dockId !== config.floatId && !actionsWrap.querySelector('.btn-dock-action')) {
        actionsWrap.appendChild(createBtn('btn-dock-action', config.docked ? '⧉' : '📌', config.docked ? (isEn() ? 'Float as Window' : '浮出为独立窗口 (Float)') : (isEn() ? 'Dock to Sidebar' : '停靠至右侧属性栏 (Dock)'), (e) => { e.stopPropagation(); this.toggleDock(stageKey, config.id); }));
      }
      if (!actionsWrap.querySelector('.btn-card-collapse')) {
        actionsWrap.appendChild(createBtn('btn-card-collapse', config.collapsed ? '▶' : '▼', config.collapsed ? (isEn() ? 'Expand Card' : '展开卡片') : (isEn() ? 'Collapse Card' : '折叠卡片'), (e) => { e.stopPropagation(); this.toggleCollapse(stageKey, config.id); }));
      }
      header.querySelectorAll('.dock-arrow, .pip-arrow').forEach(a => a.remove());
      header.addEventListener('dblclick', (e) => {
        if (!e.target.closest('button, input, select, textarea, .dock-handle')) this.toggleCollapse(stageKey, config.id);
      });
    },

    _applyDockState(stageKey, el, config, notify = true) {
      const btnDock = el.querySelector('.btn-dock-action'), isDocked = Boolean(config.docked), handle = el.querySelector('.dock-handle');
      if (isDocked) {
        el.classList.remove('dockable-panel-floating'); el.classList.add('dockable-panel-docked');
        if (el.id.includes('pip')) el.classList.add('pip-minimap-docked');
        if (btnDock) { btnDock.textContent = '⧉'; btnDock.title = isEn() ? 'Float as Window' : '浮出为独立窗口 (Float)'; }
        el.style.left = ''; el.style.right = ''; el.style.top = ''; el.style.bottom = ''; el.style.width = '100%';
        if (config.height && !config.collapsed) { el.style.height = `${config.height}px`; el.style.maxHeight = 'none'; el.style.flex = '0 0 auto'; }
        else { el.style.height = ''; el.style.maxHeight = ''; el.style.flex = ''; }
        el.removeAttribute('draggable');
        if (handle) handle.setAttribute('draggable', 'true');
        const dockTarget = document.getElementById(config.dockId) || document.getElementById(DOCK_SLOT) || document.getElementById('sidebar-right');
        if (dockTarget && el.parentElement !== dockTarget) dockTarget.appendChild(el);
      } else {
        el.classList.remove('dockable-panel-docked', 'pip-minimap-docked'); el.classList.add('dockable-panel-floating');
        if (btnDock) { btnDock.textContent = '📌'; btnDock.title = isEn() ? 'Dock to Sidebar' : '停靠至右侧属性栏 (Dock)'; }
        el.removeAttribute('draggable');
        if (handle) handle.removeAttribute('draggable');
        this._applyFloatingPos(el, config.pos);
        let floatTarget = document.getElementById(config.floatId);
        if (floatTarget && floatTarget.tagName === 'CANVAS') floatTarget = floatTarget.parentElement;
        if (!floatTarget) floatTarget = document.querySelector('.canvas-container') || document.querySelector('.stage-compound-workspace') || document.body;
        if (floatTarget && el.parentElement !== floatTarget) floatTarget.appendChild(el);
      }
      if (notify) window.dispatchEvent(new CustomEvent('mri:panel-dock-change', { detail: { id: config.id, docked: isDocked } }));
    },

    _applyFloatingPos(el, pos) {
      if (!pos) return;
      Object.assign(el.style, { position: 'absolute', left: typeof pos.left === 'number' ? `${pos.left}px` : 'auto', right: typeof pos.right === 'number' ? `${pos.right}px` : 'auto', top: typeof pos.top === 'number' ? `${pos.top}px` : 'auto', width: pos.width ? `${pos.width}px` : '' });
    },

    _applyCollapseState(el, config) {
      const isCollapsed = Boolean(config.collapsed);
      el.classList.toggle('dockable-panel-collapsed', isCollapsed);
      if (el.id.includes('pip')) el.classList.toggle('pip-minimap-collapsed', isCollapsed);
      if (isCollapsed || !config.docked || !config.height) {
        el.style.height = ''; el.style.maxHeight = ''; el.style.flex = '';
      } else {
        el.style.height = `${config.height}px`; el.style.maxHeight = 'none'; el.style.flex = '0 0 auto';
      }
      const btnCol = el.querySelector('.btn-card-collapse');
      if (btnCol) {
        btnCol.textContent = isCollapsed ? '▶' : '▼';
        btnCol.title = isCollapsed ? (isEn() ? 'Expand Card' : '展开卡片') : (isEn() ? 'Collapse Card' : '折叠卡片');
      }
    },

    toggleCollapse(stageKey, panelId) {
      const config = (this._states[stageKey] || {})[panelId], el = document.getElementById(panelId);
      if (!config || !el) return;
      config.collapsed = !config.collapsed; this._applyCollapseState(el, config); this._saveState(stageKey);
    },

    toggleDock(stageKey, panelId) {
      const config = (this._states[stageKey] || {})[panelId], el = document.getElementById(panelId);
      if (!config || !el) return;
      config.docked = !config.docked; this._applyDockState(stageKey, el, config, true); this._saveState(stageKey);
    },

    _bindDragging(stageKey, el, header, config) {
      header.addEventListener('mousedown', (e) => {
        if (config.docked || e.button !== 0 || e.target.closest('button, input, select, textarea')) return;
        let isDragging = false;
        const startX = e.clientX, startY = e.clientY;
        const pRect = (el.offsetParent || document.body).getBoundingClientRect(), rect = el.getBoundingClientRect();
        const startLeft = rect.left - pRect.left, startTop = rect.top - pRect.top;
        this._bringToFront(el);
        const onMouseMove = (ev) => {
          const dx = ev.clientX - startX, dy = ev.clientY - startY;
          if (!isDragging && Math.hypot(dx, dy) > 4) isDragging = true;
          if (isDragging) {
            const par = (el.offsetParent || document.body).getBoundingClientRect();
            el.style.left = `${Math.round(Math.min(Math.max(8, par.width - el.offsetWidth - 8), Math.max(8, startLeft + dx)))}px`;
            el.style.top = `${Math.round(Math.min(Math.max(8, par.height - el.offsetHeight - 8), Math.max(8, startTop + dy)))}px`;
            el.style.right = 'auto'; el.style.bottom = 'auto';
          }
        };
        const onMouseUp = () => {
          window.removeEventListener('mousemove', onMouseMove); window.removeEventListener('mouseup', onMouseUp);
          if (isDragging) {
            config.pos = { left: parseInt(el.style.left, 10) || 12, top: parseInt(el.style.top, 10) || 12, width: el.offsetWidth };
            this._saveState(stageKey);
          }
        };
        window.addEventListener('mousemove', onMouseMove); window.addEventListener('mouseup', onMouseUp);
      });
    },

    _bindReorder(stageKey, el, config) {
      const handle = el.querySelector('.dock-handle');
      if (handle) {
        handle.addEventListener('dragstart', (e) => {
          if (!config.docked) return;
          el.classList.add('dock-dragging');
          e.dataTransfer.setData('text/plain', config.id); e.dataTransfer.effectAllowed = 'move';
        });
        handle.addEventListener('dragend', () => {
          el.classList.remove('dock-dragging');
          document.querySelectorAll('.dock-drag-over-top, .dock-drag-over-bottom').forEach(n => n.classList.remove('dock-drag-over-top', 'dock-drag-over-bottom'));
        });
      }
      const setDropInd = (e, on) => {
        if (!config.docked) return;
        const isTop = (e.clientY - el.getBoundingClientRect().top) < (el.offsetHeight / 2);
        el.classList.toggle('dock-drag-over-top', on && isTop);
        el.classList.toggle('dock-drag-over-bottom', on && !isTop);
      };
      el.addEventListener('dragover', (e) => { e.preventDefault(); setDropInd(e, true); });
      el.addEventListener('dragleave', () => setDropInd(null, false));
      el.addEventListener('drop', (e) => {
        if (!config.docked) return;
        e.preventDefault(); setDropInd(e, false);
        const srcId = e.dataTransfer.getData('text/plain');
        if (!srcId || srcId === config.id) return;
        const srcEl = document.getElementById(srcId), parent = el.parentElement;
        if (!srcEl || !parent) return;
        parent.insertBefore(srcEl, (e.clientY - el.getBoundingClientRect().top) < (el.offsetHeight / 2) ? srcEl : el.nextSibling);
        const stateMap = this._states[stageKey] || {};
        Array.from(parent.querySelectorAll('.dockable-panel-docked')).forEach((c, idx) => { if (stateMap[c.id]) stateMap[c.id].order = idx; });
        this._saveState(stageKey);
      });
    },

    _bringToFront(el) {
      this._highestZIndex += 1;
      el.style.zIndex = this._highestZIndex;
    },
    bindSubAccordions(container = document.body) {
      let saved = {};
      try { saved = JSON.parse(localStorage.getItem(SUB_ACCORDION_KEY) || '{}'); } catch (e) {}
      container.querySelectorAll('.inspector-sub-accordion').forEach(acc => {
        const accId = acc.getAttribute('data-accordion-id');
        if (accId && saved[accId] !== undefined) acc.classList.toggle('collapsed', Boolean(saved[accId]));
        const head = acc.querySelector('.accordion-header');
        if (head && !head._accBound) {
          head._accBound = true;
          head.addEventListener('click', (e) => {
            if (e.target.closest('button, input, select, a, textarea, .review-status-btn, .review-status-segment, .preview-zoom-badge, .btn-crop-action')) return;
            const isCol = acc.classList.toggle('collapsed');
            if (accId) { saved[accId] = isCol; try { localStorage.setItem(SUB_ACCORDION_KEY, JSON.stringify(saved)); } catch (err) {} }
          });
        }
      });
    },
    resetLayout(stageKey) {
      try {
        const all = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
        delete all[stageKey];
        localStorage.setItem(STORAGE_KEY, JSON.stringify(all));
        localStorage.removeItem(SUB_ACCORDION_KEY);
      } catch (e) {}
      this._states[stageKey] = JSON.parse(JSON.stringify(DEFAULT_CONFIGS[stageKey] || {}));
      this.init(stageKey);
      window.dispatchEvent(new CustomEvent('mri:layout-reset', { detail: { stageKey } }));
    }
  };
  window.InspectorDockManager = InspectorDockManager;
})(window);
