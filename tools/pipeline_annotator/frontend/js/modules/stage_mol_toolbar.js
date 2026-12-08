/**
 * Stage 2 Molecule Toolbar & Palette Handlers
 * Element and superatom panel, bond type toggling, tool selection, and chemical editing actions.
 */
(function (window) {
  'use strict';

  const StageMolToolbar = {
    getPaletteHtml(t) {
      const COMMON_ELEMS = ['C', 'N', 'O', 'S', 'P', 'F', 'Cl', 'Br', 'I', 'H', 'B', 'Si'];
      const elemBtnsHtml = COMMON_ELEMS.map(sym => `<button class="elem-btn ${sym === 'C' ? 'active' : ''}" data-symbol="${sym}">${sym}</button>`).join('');
      const COMMON_SAS = ['*', '_AP', 'R1', 'R2', 'Me', 'Et', 'Ph', 'Boc'];
      const saBtnsHtml = COMMON_SAS.map(sa => `<button class="elem-btn special" data-superatom="${sa}">${sa}</button>`).join('');
      const BOND_DEFS = [
        { b: 1, sym: '━', name: t('stage.mol.bondSingle', '单键 (1)') },
        { b: 2, sym: '═', name: t('stage.mol.bondDouble', '双键 (2)') },
        { b: 3, sym: '≡', name: t('stage.mol.bondTriple', '三键 (3)') },
        { b: 4, sym: '┄', name: t('stage.mol.bondAromatic', '芳香键 (4)') },
        { b: 5, sym: '▲', name: t('stage.mol.bondWedge', '实楔形键 (5)') },
        { b: 6, sym: '▤', name: t('stage.mol.bondHash', '虚楔形键 (6)') }
      ];
      const bondBtnsHtml = BOND_DEFS.map(d => `<button class="bond-type-btn ${d.b === 1 ? 'active' : ''}" data-bond="${d.b}"><span>${d.sym}</span> <span>${d.name}</span></button>`).join('');

      return `
        <aside class="mol-palette-left">
          <div class="tool-section">
            <div class="section-title" data-i18n="stage.mol.commonElements">${t('stage.mol.commonElements', '常用元素')}</div>
            <div class="elem-grid" id="mol-elem-grid">${elemBtnsHtml}</div>
          </div>
          <div class="tool-section">
            <div class="section-title" data-i18n="stage.mol.quickSuperatoms">${t('stage.mol.quickSuperatoms', '快捷超原子 / 取代基')}</div>
            <div class="elem-grid" id="mol-superatom-grid">${saBtnsHtml}</div>
            <div class="custom-input-group" style="margin-top:6px; display:flex; gap:4px;">
              <input type="text" id="mol-input-custom-sa" class="form-input font-mono" placeholder="${t('stage.mol.customPlaceholder', '自定义 (如 W, CF3)')}" data-i18n-placeholder="stage.mol.customPlaceholder" style="flex:1; padding:3px 6px; font-size:11px;">
              <button class="btn btn-secondary btn-xs" id="mol-btn-add-custom-sa" title="${t('stage.mol.add', '添加')}" data-i18n-title="stage.mol.add">+</button>
            </div>
          </div>
          <div class="tool-section">
            <div class="section-title" data-i18n="stage.mol.bondTypes">${t('stage.mol.bondTypes', '键类型 (1~6)')}</div>
            <div class="bond-type-list" id="mol-bond-list">${bondBtnsHtml}</div>
          </div>
        </aside>
      `;
    },

    bindToolbarEvents(container, app, curMol) {
      container.querySelectorAll('.tool-btn[data-tool]').forEach((btn) => {
        btn.addEventListener('click', () => app.setMolTool(btn.dataset.tool));
      });
      container.querySelectorAll('.bond-type-btn[data-bond]').forEach((btn) => {
        btn.addEventListener('click', () => app.setMolBondType(parseInt(btn.dataset.bond, 10)));
      });
      container.querySelectorAll('.elem-btn[data-symbol]').forEach((btn) => {
        btn.addEventListener('click', () => app.applyElementToSelection(btn.dataset.symbol, curMol));
      });
      container.querySelectorAll('.elem-btn[data-superatom]').forEach((btn) => {
        btn.addEventListener('click', () => app.applySuperatomToSelection(btn.dataset.superatom, curMol));
      });

      const btnAddCustomSa = container.querySelector('#mol-btn-add-custom-sa');
      const inputCustomSa = container.querySelector('#mol-input-custom-sa');
      if (btnAddCustomSa && inputCustomSa) {
        btnAddCustomSa.addEventListener('click', () => {
          const val = inputCustomSa.value.trim();
          if (val) {
            app.applySuperatomToSelection(val, curMol);
            inputCustomSa.value = '';
          }
        });
      }
    },

    setMolTool(tool) {
      if (!this.molEditor) return;
      if (this.molEditor.locked && tool !== 'select') return;
      if (tool === 'var-pos') {
        if (!this.molEditor.varPosEditing && typeof this.molEditor.startVarPosCreate === 'function') {
          this.molEditor.startVarPosCreate();
          return;
        }
      } else {
        if (this.molEditor.varPosEditing && typeof this.molEditor.cancelVarPosEdit === 'function') {
          this.molEditor.cancelVarPosEdit();
        }
      }
      this.molEditor.activeTool = tool;
      this.el.stageMol.querySelectorAll('.tool-btn[data-tool]').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.tool === tool);
      });
      this.molEditor.updateCursor();
    },

    setMolBondType(type) {
      if (!this.molEditor || this.molEditor.locked) return;
      const nextType = parseInt(type, 10) || 1;
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      // 有选中的键就直接改键（与数字快捷键同一入口）；没有选中时只作为后续绘制的默认键型
      if (typeof this.molEditor.applyBondType === 'function') {
        this.molEditor.applyBondType(nextType, isEn ? `Bond type set to ${nextType}` : `化学键变更为 ${nextType} 型`);
      } else {
        this.molEditor.activeBondType = nextType;
      }
      this.syncBondTypeButtons(nextType);
    },

    /**
     * 同步键型按钮高亮：显式类型 > 唯一选中键的键型 > 多选一致时的键型 > 当前默认键型
     * @param {number|null} type 已知的目标键型
     */
    syncBondTypeButtons(type = null) {
      const container = this.el && this.el.stageMol;
      if (!container) return;
      const ed = this.molEditor;
      let activeType = parseInt(type, 10) || null;
      if (activeType === null && ed) {
        const sel = ed.selectedBonds ? Array.from(ed.selectedBonds) : [];
        if (sel.length > 0) {
          const orders = new Set(sel.map((i) => (ed.bonds[i] ? (parseInt(ed.bonds[i][2], 10) || 1) : 1)));
          activeType = orders.size === 1 ? Array.from(orders)[0] : -1;
        } else {
          activeType = parseInt(ed.activeBondType, 10) || 1;
        }
      }
      container.querySelectorAll('.bond-type-btn[data-bond]').forEach((btn) => {
        btn.classList.toggle('active', parseInt(btn.dataset.bond, 10) === activeType);
      });
    },

    applyElementToSelection(sym, mol) {
      if (!this.molEditor || this.molEditor.locked || mol?.locked) return;
      this.molEditor.activeSymbol = sym;
      this.el.stageMol.querySelectorAll('.elem-btn[data-symbol]').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.symbol === sym);
      });
      if (this.molEditor.selectedAtoms.size > 0) {
        for (const idx of this.molEditor.selectedAtoms) {
          const a = this.molEditor.atoms[idx];
          if (a) {
            a.symbol = sym;
            a.label = null;
            a.is_human = true;
            if (window.ChemUtils) window.ChemUtils.normalizeAtom(a);
          }
        }
        this.molEditor.commitChange(true);
        this.updateMolSelectionInspector(mol);
      }
    },

    applySuperatomToSelection(sa, mol) {
      if (!this.molEditor || this.molEditor.locked || mol?.locked) return;
      if (this.molEditor.selectedAtoms.size > 0) {
        for (const idx of this.molEditor.selectedAtoms) {
          const a = this.molEditor.atoms[idx];
          if (a) {
            a.symbol = '*'; a.label = sa; a.is_human = true;
            if (window.ChemUtils) window.ChemUtils.normalizeAtom(a);
          }
        }
        this.molEditor.commitChange(true);
        this.updateMolSelectionInspector(mol);
      }
    },

    async reocrAtomPatch(bbox, center) {
      if (this.molEditor?.locked) return;
      try {
        const t = (k, f) => (window.MRI18n ? window.MRI18n.t(k, f) : (f || k));
        this.showToast(t('toast.reocrStarting', '正在局部重新识别原子文本...'), 'info', 1500);

        let image_base64 = null;
        const bCanvas = document.getElementById('canvas-mol-bottom');
        if (bCanvas && bbox && bbox.length === 4) {
          try {
            const [bx1, by1, bx2, by2] = bbox;
            const pw = Math.max(1, bx2 - bx1), ph = Math.max(1, by2 - by1);
            const patchCanvas = document.createElement('canvas');
            patchCanvas.width = pw; patchCanvas.height = ph;
            patchCanvas.getContext('2d').drawImage(bCanvas, bx1, by1, pw, ph, 0, 0, pw, ph);
            image_base64 = patchCanvas.toDataURL('image/png');
          } catch (_) {}
        }

        const curMol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
        const payload = {
          crop_box: bbox,
          task_id: this.taskId || this.getCurrentTask()?.id,
          image_path: curMol?.crop_path || this.currentStageData?.image_path || this.getCurrentTask()?.image_path,
          image_base64: image_base64,
        };

        const res = await window.API.reocrAtomPatch(payload);
        if (!res || !res.success || !res.atom) {
          this.showToast(res?.error || t('toast.reocrNoChar', '局部重识未检测到有效字符'), 'warning', 2500);
          return;
        }

        const recognizedAtom = res.atom;
        const curData = this.molEditor.getData();
        let targetAtomIdx = null, minDis = 25;
        (curData.atoms || []).forEach((atm, idx) => {
          const d = Math.hypot(atm.x - center.x, atm.y - center.y);
          if (d < minDis) { minDis = d; targetAtomIdx = idx; }
        });

        if (targetAtomIdx !== null) {
          curData.atoms[targetAtomIdx].symbol = recognizedAtom.symbol;
          curData.atoms[targetAtomIdx].label = recognizedAtom.label || null;
          curData.atoms[targetAtomIdx].charge = recognizedAtom.charge || 0;
          curData.atoms[targetAtomIdx].is_human = true;
          if (window.ChemUtils) window.ChemUtils.normalizeAtom(curData.atoms[targetAtomIdx]);
          this.molEditor.selectedAtoms.clear();
          this.molEditor.selectedAtoms.add(targetAtomIdx);
        } else {
          const newAtom = {
            id: curData.atoms.length,
            x: Math.round(center.x * 10) / 10,
            y: Math.round(center.y * 10) / 10,
            symbol: recognizedAtom.symbol,
            label: recognizedAtom.label || null,
            charge: recognizedAtom.charge || 0,
            is_human: true,
          };
          if (window.ChemUtils) window.ChemUtils.normalizeAtom(newAtom);
          curData.atoms.push(newAtom);
          this.molEditor.selectedAtoms.clear();
          this.molEditor.selectedAtoms.add(curData.atoms.length - 1);
        }

        this.molEditor.pushHistory();
        if (this.molEditor.onDataChange) this.molEditor.onDataChange();
        this.molEditor.notifySelection();
        if (this.canvasEngine) this.canvasEngine.renderTop();

        const labelPart = recognizedAtom.label ? ` (${recognizedAtom.label})` : '';
        this.showToast(`${t('toast.reocrSuccess', '重识成功:')} ${recognizedAtom.symbol}${labelPart}`, 'success', 2500);
      } catch (err) {
        console.error('reocrAtomPatch error:', err);
        const t = (k, f) => (window.MRI18n ? window.MRI18n.t(k, f) : (f || k));
        this.showToast(`${t('toast.reocrFailed', '重识失败:')} ${err.message || err}`, 'error', 3000);
      }
    }
  };

  window.StageMolToolbar = StageMolToolbar;
})(window);
