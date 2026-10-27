/**
 * MarkushReco Pipeline Annotator - Shortcuts Configuration & Customization Module
 * Manages customizable shortcut mapping across stages and general views.
 */
(function (window) {
  'use strict';

  const STORAGE_KEY = 'mr_custom_shortcuts';

  const DEFAULT_SHORTCUTS = {
    // Global Navigation (Q / E)
    'global.prev': { key: 'q', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.prevItem', label: '上一页/上一分子 (同类快速切换)', labelEn: 'Previous Page / Molecule', group: 'global' },
    'global.next': { key: 'e', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.nextItem', label: '下一页/下一分子 (同类快速切换)', labelEn: 'Next Page / Molecule', group: 'global' },

    // Box Annotation Workbench (doc / separator)
    'stage1.draw': { key: 'r', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.draw', label: '拉框添加选区', labelEn: 'Draw Box Region', group: 'stage1' },
    'stage_doc.catMol': { key: '1', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.catMol', label: '分类：分子框', labelEn: 'Category: Molecule', group: 'stage1' },
    'stage_doc.catText': { key: '2', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.catText', label: '分类：文本框', labelEn: 'Category: Text', group: 'stage1' },
    'stage_doc.catTable': { key: '3', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.catTable', label: '分类：表格框', labelEn: 'Category: Table', group: 'stage1' },

    // Stage 2: Molecular Editor
    'stage2.select': { key: 'v', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.molSelect', label: '指针选择模式', labelEn: 'Select Mode', group: 'stage2' },
    'stage2.atom': { key: 'a', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.molAtom', label: '原子编辑模式', labelEn: 'Atom Tool', group: 'stage2' },
    'stage2.bond': { key: 'b', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.molBond', label: '化学键连线模式', labelEn: 'Bond Tool', group: 'stage2' },
    'stage2.varPos': { key: 'p', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.molVarPos', label: '变位虚线连接', labelEn: 'Variable Attachment', group: 'stage2' },
    'stage2.diffHighlight': { key: 'h', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.molDiff', label: '留痕着色切换', labelEn: 'Toggle Diff Highlight', group: 'stage2' },
    'stage2.bracketLeft': { key: '[', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.molBracketL', label: '添加左括号', labelEn: 'Left Bracket', group: 'stage2' },
    'stage2.bracketRight': { key: ']', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.molBracketR', label: '添加右括号', labelEn: 'Right Bracket', group: 'stage2' },
    'stage2.bracketSub': { key: 's', ctrl: false, alt: false, shift: false, labelKey: 'shortcuts.cfg.molBracketSub', label: '添加聚合下标', labelEn: 'Polymer Subscript', group: 'stage2' },
  };

  const GROUP_NAMES = {
    global: { key: 'shortcuts.cfg.groupGlobal', zh: '全局快速流转 (同类页面/分子切换)', en: 'Global Navigation' },
    stage1: { key: 'shortcuts.cfg.groupBox', zh: '标注工作台 (拉框与分类)', en: 'Annotation Workbench (Draw & Category)' },
    stage2: { key: 'shortcuts.cfg.groupMol', zh: '分子拓扑精修 (OCSR 编辑)', en: '2D Molecule Editor (OCSR)' },
  };

  function tr(key, zhFb, enFb) {
    const isEn = window.MRI18n && typeof window.MRI18n.getLanguage === 'function' && window.MRI18n.getLanguage() === 'en-US';
    const fb = isEn ? (enFb || zhFb) : zhFb;
    return window.MRI18n ? window.MRI18n.t(key, fb) : fb;
  }

  const ShortcutsConfig = {
    _shortcuts: null,

    init() {
      this._shortcuts = this.load();
      return this;
    },

    load() {
      const merged = {};
      Object.entries(DEFAULT_SHORTCUTS).forEach(([id, def]) => {
        merged[id] = { ...def };
      });
      try {
        const raw = localStorage.getItem(STORAGE_KEY);
        if (raw) {
          const parsed = JSON.parse(raw);
          Object.keys(DEFAULT_SHORTCUTS).forEach((id) => {
            if (parsed[id] && parsed[id].key) {
              merged[id] = {
                ...DEFAULT_SHORTCUTS[id],
                key: parsed[id].key,
                ctrl: !!parsed[id].ctrl,
                alt: !!parsed[id].alt,
                shift: !!parsed[id].shift,
              };
            }
          });
        }
      } catch (e) {
        console.warn('Failed to parse custom shortcuts:', e);
      }
      return merged;
    },

    save(shortcuts) {
      this._shortcuts = { ...shortcuts };
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(this._shortcuts));
      } catch (e) {
        console.warn('Failed to save custom shortcuts:', e);
      }
    },

    resetDefaults() {
      this._shortcuts = {};
      Object.entries(DEFAULT_SHORTCUTS).forEach(([id, def]) => {
        this._shortcuts[id] = { ...def };
      });
      try {
        localStorage.removeItem(STORAGE_KEY);
      } catch (e) {}
    },

    get(id) {
      if (!this._shortcuts) this.init();
      return this._shortcuts[id] || DEFAULT_SHORTCUTS[id] || null;
    },

    formatShortcut(sc) {
      if (!sc) return '';
      const parts = [];
      if (sc.ctrl) parts.push('Ctrl');
      if (sc.alt) parts.push('Alt');
      if (sc.shift) parts.push('Shift');
      parts.push(sc.key ? sc.key.toUpperCase() : '');
      return parts.join('+');
    },

    parseShortcut(str) {
      if (!str || typeof str !== 'string') return null;
      const tokens = str.split('+').map(t => t.trim());
      const res = { ctrl: false, alt: false, shift: false, key: '' };
      tokens.forEach(t => {
        const lower = t.toLowerCase();
        if (lower === 'ctrl' || lower === 'control') res.ctrl = true;
        else if (lower === 'alt') res.alt = true;
        else if (lower === 'shift') res.shift = true;
        else res.key = t;
      });
      return res;
    },

    matches(e, id) {
      const sc = this.get(id);
      if (!sc) return false;
      const keyMatches = (e.key || '').toLowerCase() === (sc.key || '').toLowerCase();
      const ctrlMatches = !!e.ctrlKey === !!sc.ctrl;
      const altMatches = !!e.altKey === !!sc.alt;
      const shiftMatches = !!e.shiftKey === !!sc.shift;
      return keyMatches && ctrlMatches && altMatches && shiftMatches;
    },

    renderUI(container) {
      if (!container) return;
      if (!this._shortcuts) this.init();

      const grouped = {};
      Object.keys(GROUP_NAMES).forEach(g => { grouped[g] = []; });

      Object.entries(this._shortcuts).forEach(([id, sc]) => {
        const g = sc.group || 'stage1';
        if (!grouped[g]) grouped[g] = [];
        grouped[g].push({ id, ...sc });
      });

      const hintTxt = tr('shortcuts.cfg.hint', '点击输入框可直接按下单键或组合键修改（通用快捷键 Ctrl+A / Ctrl+S / Ctrl+Z 固定不可改）', 'Click input box and press a key to customize (General shortcuts Ctrl+A / Ctrl+S / Ctrl+Z are fixed)');
      const resetTxt = tr('shortcuts.cfg.resetBtn', '恢复默认设置', 'Reset Defaults');

      let html = '<div class="shortcuts-config-editor" style="display:flex; flex-direction:column; gap:12px;">';
      html += '<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">';
      html += `  <span style="font-size:12px; color:var(--text-dim);">${hintTxt}</span>`;
      html += `  <button type="button" id="btn-reset-shortcuts" class="btn btn-secondary btn-xs" style="font-size:11.5px;">${resetTxt}</button>`;
      html += '</div>';

      Object.entries(grouped).forEach(([gKey, items]) => {
        if (!items.length) return;
        const gMeta = GROUP_NAMES[gKey] || { key: gKey, zh: gKey, en: gKey };
        const gTitle = tr(gMeta.key, gMeta.zh, gMeta.en);
        html += `<div class="shortcut-group" style="background:var(--bg-panel); border:1px solid var(--border-color); border-radius:6px; padding:10px 14px;">`;
        html += `  <div style="font-size:12px; font-weight:600; color:var(--text-main); margin-bottom:8px; border-bottom:1px solid var(--border-color); padding-bottom:4px;">${gTitle}</div>`;
        html += `  <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px 16px;">`;

        items.forEach(item => {
          const formatted = this.formatShortcut(item);
          const itemLabel = tr(item.labelKey || item.id, item.label || item.id, item.labelEn || item.label || item.id);
          html += `    <div style="display:flex; align-items:center; justify-content:space-between; font-size:12px;">`;
          html += `      <span style="color:var(--text-muted);">${itemLabel}</span>`;
          html += `      <input type="text" class="shortcut-input font-mono" data-sc-id="${item.id}" value="${formatted}" style="width:84px; text-align:center; padding:2px 6px; font-size:11.5px; background:var(--bg-canvas); border:1px solid var(--border-color); border-radius:4px; color:var(--accent-blue);" />`;
          html += `    </div>`;
        });

        html += `  </div>`;
        html += `</div>`;
      });

      html += '</div>';
      container.innerHTML = html;

      const resetBtn = container.querySelector('#btn-reset-shortcuts');
      if (resetBtn) {
        resetBtn.addEventListener('click', () => {
          this.resetDefaults();
          this.renderUI(container);
          const app = window.app || window.PipelineAnnotatorApp;
          if (app && typeof app.showToast === 'function') {
            app.showToast(tr('shortcuts.cfg.resetDone', '快捷键已恢复为默认设置', 'Shortcuts reset to defaults'), 'info', 1500);
          }
        });
      }

      container.querySelectorAll('.shortcut-input').forEach(inp => {
        inp.addEventListener('keydown', (e) => {
          if (['Tab', 'Escape'].includes(e.key)) return;
          e.preventDefault();
          e.stopPropagation();

          if (['Control', 'Alt', 'Shift', 'Meta'].includes(e.key)) return;

          const parts = [];
          if (e.ctrlKey) parts.push('Ctrl');
          if (e.altKey) parts.push('Alt');
          if (e.shiftKey) parts.push('Shift');
          parts.push(e.key.length === 1 ? e.key.toUpperCase() : e.key);
          inp.value = parts.join('+');
        });
      });
    },

    saveFromUI(container) {
      if (!container) return;
      const updated = { ...(this._shortcuts || DEFAULT_SHORTCUTS) };
      const seen = {};
      let hasConflict = false;
      container.querySelectorAll('.shortcut-input').forEach(inp => {
        inp.style.borderColor = '';
        const id = inp.dataset.scId;
        const val = inp.value.trim();
        if (id && val && updated[id]) {
          const parsed = this.parseShortcut(val);
          if (parsed && parsed.key) {
            const combo = `${updated[id].group || 'global'}:${parsed.ctrl ? 'c+' : ''}${parsed.alt ? 'a+' : ''}${parsed.shift ? 's+' : ''}${parsed.key.toLowerCase()}`;
            if (seen[combo]) {
              inp.style.borderColor = 'var(--text-danger, #ef4444)';
              hasConflict = true;
            } else {
              seen[combo] = id;
            }
            updated[id] = { ...updated[id], ...parsed };
          }
        }
      });
      if (hasConflict) {
        const app = window.app || window.PipelineAnnotatorApp;
        app?.showToast?.(tr('shortcuts.cfg.conflictWarn', '检测到同组内存在重复快捷键，请修改冲突标红项', 'Duplicate shortcut detected in the same group; please adjust highlighted keys'), 'warning', 2500);
      }
      this.save(updated);
    }
  };

  ShortcutsConfig.init();
  window.ShortcutsConfig = ShortcutsConfig;
})(window);
