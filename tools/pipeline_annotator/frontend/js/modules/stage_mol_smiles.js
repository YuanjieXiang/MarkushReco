/**
 * Stage 2 Molecule SMILES Bar Handlers
 * SMILES bar rendering, clipboard copy/paste, real-time recalculation, and superatom expansion.
 */
(function (window) {
  'use strict';

  const StageMolSmiles = {
    getSmilesBarHtml(smilesText, t, isExpanded = false, isLocked = false) {
      const disAttr = isLocked ? 'disabled' : '';
      const toggleLabel = isExpanded
        ? t('stage.mol.collapseSuperatoms', '恢复超原子')
        : t('stage.mol.expandSuperatoms', '展开超原子');
      const toggleTip = isExpanded
        ? t('stage.mol.recalcSmilesTip', '恢复展开前的超原子缩写并重算 SMILES')
        : t('stage.mol.expandSuperatomsTip', '展开超原子 (将缩写基团展开为显式原子结构)');
      return `
        <div class="mol-smiles-bar" id="mol-smiles-bar">
          <div class="smiles-bar-prefix">
            <span class="smiles-label" data-i18n="stage.mol.smilesLabel">${t('stage.mol.smilesLabel', 'SMILES / CXSMILES:')}</span>
          </div>
          <div class="smiles-scroll-wrapper">
            <code id="mol-smiles-preview" class="smiles-code-inline" title="${t('stage.mol.smilesPreviewTip', '当前分子结构识别权威文本')}" data-i18n-title="stage.mol.smilesPreviewTip">${smilesText}</code>
          </div>
          <div class="smiles-bar-actions">
            <button type="button" class="btn btn-xs btn-secondary" id="btn-copy-smiles" title="${t('stage.mol.copySmilesTip', '复制 SMILES')}" data-i18n-title="stage.mol.copySmilesTip" data-i18n="stage.mol.copySmiles">${t('stage.mol.copySmiles', '复制')}</button>
            <button type="button" class="btn btn-xs ${isExpanded ? 'btn-primary active' : 'btn-secondary'}" id="btn-toggle-superatoms" data-expanded="${isExpanded ? '1' : '0'}" ${disAttr} title="${toggleTip}">${toggleLabel}</button>
          </div>
        </div>
      `;
    },

    bindSmilesEvents(container, app) {
      container.querySelector('#btn-copy-smiles')?.addEventListener('click', () => app.copyCurrentMoleculeSmiles());
      container.querySelector('#btn-toggle-superatoms')?.addEventListener('click', () => app.toggleSuperatoms());
    },

    syncSuperatomToggleBtn(mol) {
      const btn = document.getElementById('btn-toggle-superatoms');
      if (!btn) return;
      const t = (k, f) => (window.MRI18n ? window.MRI18n.t(k, f) : (f || k));
      const isExpanded = Boolean(mol?._superatomsExpanded);
      const isLocked = Boolean(mol?.locked || this.molEditor?.locked);
      btn.dataset.expanded = isExpanded ? '1' : '0';
      btn.disabled = isLocked;
      btn.className = `btn btn-xs ${isExpanded ? 'btn-primary active' : 'btn-secondary'}`;
      btn.textContent = isExpanded
        ? t('stage.mol.collapseSuperatoms', '恢复超原子')
        : t('stage.mol.expandSuperatoms', '展开超原子');
      btn.title = isExpanded
        ? t('stage.mol.recalcSmilesTip', '恢复展开前的超原子缩写并重算 SMILES')
        : t('stage.mol.expandSuperatomsTip', '展开超原子 (将缩写基团展开为显式原子结构)');
    },

    async toggleSuperatoms() {
      if (!this.molEditor || this.molEditor.locked) return;
      const mol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
      if (mol?._superatomsExpanded) {
        if (mol._preExpandSnapshot) {
          const snap = mol._preExpandSnapshot;
          mol.atoms = JSON.parse(JSON.stringify(snap.atoms || []));
          mol.bonds = JSON.parse(JSON.stringify(snap.bonds || []));
          mol.brackets = JSON.parse(JSON.stringify(snap.brackets || []));
          mol.position_variations = JSON.parse(JSON.stringify(snap.position_variations || []));
          this.molEditor.setData({
            atoms: mol.atoms,
            bonds: mol.bonds,
            brackets: mol.brackets,
            position_variations: mol.position_variations,
          });
          this.molEditor.pushHistory();
          this.canvasEngine?.render();
          this.updateMolSelectionInspector?.(mol);
        }
        mol._superatomsExpanded = false;
        delete mol._preExpandSnapshot;
        this.syncSuperatomToggleBtn(mol);
        this.recalculateCurrentSmiles();
      } else {
        await this.expandSuperatoms();
      }
    },

    copyCurrentMoleculeSmiles() {
      const mol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
      const smiles = mol?.cxsmiles || mol?.smiles || '';
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (smiles && !['无分子结构', 'No molecule structure', '计算中...', 'Calculating...', '无', 'None'].includes(smiles.trim())) {
        if (navigator.clipboard?.writeText) {
          navigator.clipboard.writeText(smiles).then(() => this.showToast(isEn ? 'Copied SMILES to clipboard' : '已复制 SMILES 到剪贴板', 'success', 1500));
        }
      }
    },

    async pasteSmilesFromClipboard(directSmiles) {
      if (!this.molEditor || this.molEditor.locked) return;
      let text = (typeof directSmiles === 'string' && directSmiles.trim()) ? directSmiles.trim() : null;
      if (!text && navigator.clipboard?.readText) {
        try { text = (await navigator.clipboard.readText())?.trim(); } catch (e) { console.warn(e); }
      }
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (!text) { this.showToast(isEn ? 'No valid SMILES text detected in clipboard' : '剪贴板中未检测到有效的 SMILES 文本', 'warning', 2000); return; }
      try {
        const res = await (window.API?.smilesToCoords ? window.API.smilesToCoords(text) : null);
        if (res && res.success && res.atoms && res.atoms.length > 0) {
          const mol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
          if (mol) { mol.atoms = res.atoms; mol.bonds = res.bonds; mol.cxsmiles = text; mol.smiles = text; }
          this.molEditor.setData(res); this.molEditor.pushHistory();
          if (this.canvasEngine) this.canvasEngine.render();
          const preview = document.getElementById('mol-smiles-preview');
          if (preview) preview.textContent = text;
          this.showToast(isEn ? `Pasted molecule from clipboard (${res.atoms.length} atoms)` : `已从剪贴板粘贴分子 (${res.atoms.length} 原子)`, 'success', 1500);
        } else {
          this.showToast(isEn ? `SMILES coordinate generation failed: ${res?.error || 'Invalid structure'}` : `SMILES 转换坐标失败: ${res?.error || '无效结构'}`, 'error', 2500);
        }
      } catch (err) {
        console.error('Error pasting SMILES:', err);
        this.showToast(isEn ? `Paste parse failed: ${err.message}` : `粘贴解析失败: ${err.message}`, 'error', 2500);
      }
    },

    recalculateCurrentSmiles() {
      if (!this.molEditor) return;
      const curData = this.molEditor.getData();
      const mol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
      const pvs = curData.position_variations || mol?.position_variations || [];
      const repeats = curData.repeat_units || mol?.repeat_units || [];
      if (window.API?.calcSmiles) {
        window.API.calcSmiles(curData.atoms, curData.bonds, curData.brackets, pvs, repeats).then((res) => {
          if (mol) {
            mol.cxsmiles = res.cxsmiles;
            mol.smiles = res.smiles;
          }
          const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
          const preview = document.getElementById('mol-smiles-preview');
          if (preview) {
            preview.textContent = res.cxsmiles || res.smiles || (isEn ? 'None' : '无');
            preview.classList.remove('highlight-flash');
            void preview.offsetWidth;
            preview.classList.add('highlight-flash');
          }
          const t = (k, f, ef) => (window.MRI18n ? window.MRI18n.t(k, f, ef) : (isEn ? (ef || f) : (f || k)));
          this.showToast(t('toast.recalcSmilesSuccess', 'SMILES 已恢复并重新计算', 'SMILES restored and recalculated'), 'info', 1200);
        });
      }
    },

    async expandSuperatoms() {
      if (!this.molEditor || this.molEditor.locked) return;
      const t = (k, f) => (window.MRI18n ? window.MRI18n.t(k, f) : (f || k));
      const curData = this.molEditor.getData();
      if (!curData.atoms || curData.atoms.length === 0) {
        this.showToast(t('toast.expandSaNoMol', '当前无分子原子结构可供展开'), 'warning', 1500);
        return;
      }
      try {
        const mol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
        if (mol && !mol._superatomsExpanded) {
          mol._preExpandSnapshot = JSON.parse(JSON.stringify({
            atoms: curData.atoms || [],
            bonds: curData.bonds || [],
            brackets: curData.brackets || [],
            position_variations: curData.position_variations || [],
          }));
        }
        this.showToast(t('toast.expandSaStarting', '正在展开超原子取代基...'), 'info', 1500);
        const res = await window.API.expandSuperatoms({
          atoms: curData.atoms,
          bonds: curData.bonds,
          brackets: curData.brackets,
          position_variations: curData.position_variations,
        });
        if (!res || !res.success) {
          this.showToast(res?.error || t('toast.expandSaFailed', '展开超原子失败'), 'error', 2500);
          return;
        }

        if (mol) {
          mol.atoms = res.atoms;
          mol.bonds = res.bonds;
          mol.cxsmiles = res.cxsmiles;
          mol.smiles = res.smiles;
          mol._superatomsExpanded = true;
        }

        this.molEditor.setData({
          atoms: res.atoms,
          bonds: res.bonds,
          brackets: curData.brackets,
          position_variations: curData.position_variations,
        });
        this.molEditor.pushHistory();
        if (this.canvasEngine) this.canvasEngine.render();
        if (this.molEditor.onDataChange) this.molEditor.onDataChange();
        this.updateMolSelectionInspector(mol);
        this.syncSuperatomToggleBtn(mol);

        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        const preview = document.getElementById('mol-smiles-preview');
        if (preview) {
          preview.textContent = res.cxsmiles || res.smiles || (isEn ? 'None' : '无');
          preview.classList.remove('highlight-flash');
          void preview.offsetWidth;
          preview.classList.add('highlight-flash');
        }

        this.showToast(isEn ? `Superatoms expanded successfully (${res.atoms.length} atoms)` : `${t('toast.expandSaSuccess', '超原子已成功展开')} (${res.atoms.length} 原子)`, 'success', 2000);
      } catch (err) {
        console.error('expandSuperatoms error:', err);
        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        const t = (k, f, ef) => (window.MRI18n ? window.MRI18n.t(k, f, ef) : (isEn ? (ef || f) : (f || k)));
        this.showToast(isEn ? `Failed to expand superatoms: ${err.message || err}` : `${t('toast.expandSaFailed', '展开超原子失败:')} ${err.message || err}`, 'error', 2500);
      }
    }
  };

  window.StageMolSmiles = StageMolSmiles;
})(window);
