/**
 * Floating Context Menu for BoxEditor Canvas (#box-context-menu)
 * Supports single/multi-box operations, category switching, lock toggles, and i18n.
 */

const BoxContextMenu = {
  _menuEl: null,
  _boundClose: null,
  _boundKeyDown: null,

  _isEn() {
    return Boolean(window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US');
  },

  _t(key, zhFallback, enFallback) {
    const isEn = this._isEn();
    if (window.MRI18n && typeof window.MRI18n.t === 'function') {
      const val = window.MRI18n.t(key);
      if (val && val !== key) return val;
    }
    return isEn ? enFallback : zhFallback;
  },

  _ensureMenuEl() {
    let el = document.getElementById('box-context-menu');
    if (!el) {
      el = document.createElement('div');
      el.id = 'box-context-menu';
      el.className = 'box-context-menu';
      Object.assign(el.style, {
        position: 'fixed', zIndex: '9999', minWidth: '210px',
        background: 'var(--bg-card)', border: '1px solid var(--border-color)',
        borderRadius: '6px', padding: '5px', boxShadow: '0 8px 24px rgba(0, 0, 0, 0.25)',
        color: 'var(--text-main)', fontSize: '12px',
        userSelect: 'none', display: 'none',
      });
      document.body.appendChild(el);
    }
    this._menuEl = el;
    return el;
  },

  _createItem(label, onClick, options = {}) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'box-ctx-item' + (options.danger ? ' danger' : '');
    btn.disabled = Boolean(options.disabled);
    btn.textContent = label;
    Object.assign(btn.style, {
      display: 'flex', alignItems: 'center', width: '100%', padding: '6px 10px',
      border: 'none', borderRadius: '4px', background: 'transparent',
      color: options.disabled ? 'var(--text-dim)' : (options.danger ? 'var(--accent-red)' : 'var(--text-main)'),
      fontSize: '12px', fontWeight: options.bold ? '600' : '400', textAlign: 'left',
      cursor: options.disabled ? 'not-allowed' : 'pointer', transition: 'background 0.1s ease',
    });
    if (!options.disabled) {
      btn.addEventListener('mouseenter', () => {
        btn.style.background = options.danger ? 'rgba(239, 68, 68, 0.12)' : 'var(--bg-hover)';
      });
      btn.addEventListener('mouseleave', () => { btn.style.background = 'transparent'; });
      btn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        this.close();
        onClick(ev);
      });
    }
    return btn;
  },

  _createDivider() {
    const hr = document.createElement('div');
    Object.assign(hr.style, { height: '1px', margin: '4px 2px', background: 'var(--border-color)' });
    return hr;
  },

  open(e, editor, hitBox, selectedBoxes, callbacks = {}) {
    if (!editor) return;
    const cb = Object.assign({}, editor.options || {}, callbacks || {});
    const sel = Array.isArray(selectedBoxes) ? selectedBoxes : editor.getSelectedBoxes();
    const targetBox = hitBox || sel[0] || null;
    const menu = this._ensureMenuEl();
    menu.innerHTML = '';

    const isMolExtract = window.app?.pipelineMode === 'mol_extract' || window.app?.currentSession?.mode === 'mol_extract';

    if (sel.length > 0) {
      const count = sel.length;
      const allEffLocked = Boolean(editor.lockAllBoxes) || sel.every(b => editor.isBoxLocked(b));
      const reRecLabel = count === 1
        ? this._t('ctx_re_recognize_one', '重新识别此框', 'Re-recognize Box')
        : `${this._t('ctx_re_recognize_batch', '批量重新识别', 'Batch Re-recognize')} (${count})`;
      menu.appendChild(this._createItem(reRecLabel, () => {
        if (allEffLocked) return;
        const unlocked = sel.filter(b => !editor.isBoxLocked(b));
        if (typeof cb.onReRecognizeBoxes === 'function') cb.onReRecognizeBoxes(unlocked, { useVlm: false });
        else if (typeof cb.onReRecognize === 'function') cb.onReRecognize(unlocked, { useVlm: false });
      }, { bold: true, disabled: allEffLocked }));

      const hasDocBox = !isMolExtract && sel.some(b => b && (b.category === 'text' || b.category === 'table'));
      if (hasDocBox) {
        const vlmLabel = count === 1
          ? this._t('ctx_re_recognize_vlm_one', 'MinerU VLM 重新识别', 'MinerU VLM Re-recognize')
          : `${this._t('ctx_re_recognize_vlm_batch', '批量 MinerU VLM 重识', 'Batch MinerU VLM Re-recognize')} (${count})`;
        menu.appendChild(this._createItem(vlmLabel, () => {
          if (allEffLocked) return;
          const unlocked = sel.filter(b => !editor.isBoxLocked(b));
          if (typeof cb.onReRecognizeBoxes === 'function') cb.onReRecognizeBoxes(unlocked, { useVlm: true });
          else if (typeof cb.onReRecognize === 'function') cb.onReRecognize(unlocked, { useVlm: true });
        }, { disabled: allEffLocked }));
      }

      if (count === 1 && targetBox && (targetBox.category === 'molecule' || targetBox.category === 'mol' || !targetBox.category)) {
        const topoLabel = this._t('ctx_edit_mol_topology', '进入分子拓扑精修', 'Edit 2D Molecule Topology');
        menu.appendChild(this._createItem(topoLabel, () => {
          if (typeof cb.onOpenMolDetail === 'function') cb.onOpenMolDetail(targetBox);
          else if (typeof cb.onEditTopology === 'function') cb.onEditTopology(targetBox);
          else if (typeof cb.onDblClickBox === 'function') cb.onDblClickBox(targetBox);
        }));
      }

      const allLocked = sel.every(b => Boolean(b.locked));
      const lockLabel = allLocked
        ? this._t('ctx_unlock_selected', '解锁选中框', 'Unlock Selected')
        : this._t('ctx_lock_selected', '锁定选中框', 'Lock Selected');
      menu.appendChild(this._createItem(lockLabel, () => {
        const nextLock = !allLocked;
        for (const b of sel) {
          b.locked = nextLock;
          const linked = window.UnifiedInspector?.findLinkedMolecule?.(b, window.app);
          if (linked?.mol) linked.mol.locked = nextLock;
        }
        editor.render();
        editor._notifySelect();
        editor._notifyChange();
        if (typeof cb.onToggleLock === 'function') cb.onToggleLock(sel);
      }));

      if (!isMolExtract) {
        const catRow = document.createElement('div');
        Object.assign(catRow.style, {
          display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          gap: '6px', padding: '5px 10px', fontSize: '12px', color: 'var(--text-muted)',
          opacity: allEffLocked ? '0.5' : '1',
        });
        const catTitle = document.createElement('span');
        catTitle.textContent = this._t('ctx_switch_category', '切换类别:', 'Category:');
        catRow.appendChild(catTitle);

        const pillWrap = document.createElement('div');
        Object.assign(pillWrap.style, { display: 'flex', gap: '4px' });
        const cats = [
          { key: 'molecule', zh: '分子', en: 'Molecule' },
          { key: 'text', zh: '文本', en: 'Text' },
          { key: 'table', zh: '表格', en: 'Table' },
        ];
        for (const c of cats) {
          const pill = document.createElement('button');
          pill.type = 'button';
          pill.disabled = allEffLocked;
          pill.className = `box-ctx-cat-pill cat-${c.key}`;
          pill.textContent = this._isEn() ? c.en : c.zh;
          const isActive = sel.every(b => ((b.category === 'mol' || !b.category) ? 'molecule' : b.category) === c.key);
          Object.assign(pill.style, {
            padding: '2px 8px', borderRadius: '4px', fontSize: '12px',
            cursor: allEffLocked ? 'not-allowed' : 'pointer',
            fontWeight: isActive ? '600' : '400',
            border: `1px solid ${isActive ? 'var(--accent-blue)' : 'var(--border-color)'}`,
            background: isActive ? 'var(--accent-blue)' : 'var(--bg-input)',
            color: isActive ? '#ffffff' : 'var(--text-main)',
          });
          if (!allEffLocked) {
            pill.addEventListener('click', (ev) => {
              ev.stopPropagation();
              this.close();
              editor.pushHistory?.();
              const unlocked = sel.filter(b => !editor.isBoxLocked(b));
              for (const b of unlocked) {
                b.category = c.key;
                window.UnifiedWorkbench?.normalizeBoxCategoryLabel?.(b, c.key);
                if (editor.syncBoxDirty) editor.syncBoxDirty(b);
                else b.is_dirty = true;
              }
              editor.render();
              editor._notifySelect();
              editor._notifyChange();
              if (typeof cb.onCategoryChange === 'function') cb.onCategoryChange(unlocked, c.key);
              else if (typeof cb.onChangeCategory === 'function') cb.onChangeCategory(unlocked, c.key);
            });
          }
          pillWrap.appendChild(pill);
        }
        catRow.appendChild(pillWrap);
        menu.appendChild(catRow);
      }

      const delLabel = `${this._t('ctx_delete_selected', '删除选中框', 'Delete Selected')} (${count})`;
      menu.appendChild(this._createItem(delLabel, () => {
        editor.deleteSelectedBoxes();
      }, { danger: true, disabled: allEffLocked }));

      menu.appendChild(this._createDivider());
    }

    const globalLockLabel = editor.lockAllBoxes
      ? this._t('ctx_unlock_all', '解锁所有检测框', 'Unlock All Boxes')
      : this._t('ctx_lock_all', '锁定所有检测框', 'Lock All Boxes');
    menu.appendChild(this._createItem(globalLockLabel, () => {
      editor.setLockAllBoxes(!editor.lockAllBoxes);
    }));

    const selectAllLabel = this._t('ctx_select_all', '全选所有框', 'Select All Boxes');
    menu.appendChild(this._createItem(selectAllLabel, () => {
      editor.setSelectedBoxIds((editor.boxes || []).map(b => b.id), true);
    }, { disabled: !editor.boxes || editor.boxes.length === 0 }));

    menu.style.display = 'block';
    const rect = menu.getBoundingClientRect();
    const cx = e?.clientX ?? 120, cy = e?.clientY ?? 120;
    const left = Math.min(cx, Math.max(8, window.innerWidth - rect.width - 8));
    const top = Math.min(cy, Math.max(8, window.innerHeight - rect.height - 8));
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;

    this._bindGlobalDismiss();
  },

  _bindGlobalDismiss() {
    this._unbindGlobalDismiss();
    this._boundClose = (ev) => {
      if (this._menuEl && !this._menuEl.contains(ev.target)) this.close();
    };
    this._boundKeyDown = (ev) => {
      if (ev.key === 'Escape') this.close();
    };
    setTimeout(() => {
      window.addEventListener('mousedown', this._boundClose, true);
      window.addEventListener('wheel', this._boundClose, true);
      window.addEventListener('keydown', this._boundKeyDown, true);
    }, 0);
  },

  _unbindGlobalDismiss() {
    if (this._boundClose) {
      window.removeEventListener('mousedown', this._boundClose, true);
      window.removeEventListener('wheel', this._boundClose, true);
      this._boundClose = null;
    }
    if (this._boundKeyDown) {
      window.removeEventListener('keydown', this._boundKeyDown, true);
      this._boundKeyDown = null;
    }
  },

  close() {
    if (this._menuEl) this._menuEl.style.display = 'none';
    this._unbindGlobalDismiss();
  },
};

if (typeof window !== 'undefined') {
  window.BoxContextMenu = BoxContextMenu;
}
