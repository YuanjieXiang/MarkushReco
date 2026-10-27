/**
 * MarkushReco Pipeline Annotator - Stage 2: Molecule Selection Inspector
 * Handles right-panel inspector UI for atoms, bonds, and brackets.
 * Ensures live data syncing, SMILES recalculation, and valence check linkage.
 */
(function (window) {
  'use strict';

  const StageMolInspector = {
    updateInspectorForAtom(idx, mol) {
      if (this.molEditor) {
        this.molEditor.selectedAtoms.clear();
        this.molEditor.selectedAtoms.add(idx);
        this.updateMolSelectionInspector(mol);
      }
    },

    getPosVarInfo(pv, mol) {
      const atoms = this.molEditor?.atoms || mol?.atoms || [];
      const bonds = this.molEditor?.bonds || mol?.bonds || [];
      const ring = pv.ring_atoms || [];
      let candidates = pv.candidate_atoms;
      if (!candidates?.length) {
        candidates = window.ChemUtils?.calculateRingVacancies?.(atoms, bonds, ring, pv.branch_nodes) || ring;
        pv.candidate_atoms = candidates;
      }
      const anchorAtom = atoms[pv.anchor_idx];
      const rings = window.ChemUtils?.findRings?.(atoms, bonds) || [];
      let isFused = false;
      if (rings.length > 1 && ring.length > 0) {
        const ringSet = new Set(ring);
        const subRings = rings.filter(r => r.length > 0 && r.every(a => ringSet.has(a)));
        if (subRings.length > 1) {
          isFused = true;
        }
      }
      return {
        ringSize: ring.length, candCount: candidates.length, candidates, isFused,
        anchorSym: anchorAtom ? (anchorAtom.label || anchorAtom.symbol || 'C') : 'C'
      };
    },

    updateMolSelectionInspector(mol) {
      const badge = document.getElementById('mol-sel-badge');
      const body = document.getElementById('mol-sel-body');
      if (!badge || !body || !this.molEditor) return;

      const isLocked = Boolean(this.molEditor.locked || mol?.locked);
      const disAttr = isLocked ? 'disabled' : '';
      const selAtoms = Array.from(this.molEditor.selectedAtoms);
      const selBonds = Array.from(this.molEditor.selectedBonds);
      const selBracket = this.molEditor.selectedBracket;
      const t = (k, f) => (window.MRI18n ? window.MRI18n.t(k, f) : (f || k));

      const setBadge = (text, active) => {
        badge.textContent = text;
        badge.style.background = active ? 'var(--accent-blue)' : 'var(--bg-input)';
        badge.style.color = active ? '#fff' : 'var(--text-muted)';
        badge.style.border = active ? 'none' : '1px solid var(--border-color)';
      };

      if (selAtoms.length === 1) {
        const idx = selAtoms[0];
        const a = this.molEditor.atoms[idx];
        if (!a) return;
        window.ChemUtils?.normalizeAtom(a);
        setBadge(`${t('inspector.atomBadge', '原子')} #${idx}`, true);

        const curCharge = parseInt(a.charge) || 0;
        const chargeBadgeColor = curCharge !== 0 ? 'var(--accent-blue)' : 'var(--text-muted)';
        const chargeBadgeText = curCharge > 0 ? `+${curCharge}` : `${curCharge}`;
        const displaySym = a.symbol || 'C';
        const displayLabel = a.label || '';

        const pvs = this.molEditor.position_variations || mol?.position_variations || [];
        let matchedPvHtml = '', matchedPvIdx = -1;
        for (let pi = 0; pi < pvs.length; pi++) {
          const pv = pvs[pi];
          const info = this.getPosVarInfo(pv, mol);
          const isAnchor = (pv.anchor_idx === idx);
          const isBranch = (pv.branch_nodes || []).includes(idx);
          const isCandidate = info.candidates.includes(idx);
          if (isAnchor || isBranch || isCandidate) {
            matchedPvIdx = pi;
            const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
            const roleText = isAnchor ? t('inspector.pvAnchorBadge', '变位原子 (Anchor)', 'Variable Atom (Anchor)') : (isBranch ? (isEn ? 'Substituent Branch' : '取代基片段 (Branch)') : (isEn ? 'Candidate Site' : '候选连接位点 (Candidate)'));
            const isHighlighted = (this.molEditor.selectedPositionVariation === pi);
            const ringUnit = isEn ? '-membered ring' : ' 元环';
            const ringDesc = info.isFused ? (isEn ? `${info.ringSize}-atom fused ring` : `${info.ringSize} 原子稠环`) : `${info.ringSize}${ringUnit}`;
            matchedPvHtml = `
              <div class="inspector-sub-accordion" data-accordion-id="pv-${pi}">
                <div class="accordion-header">
                  <span><span class="accordion-arrow">▼</span> <strong style="color:var(--text-main); font-size:12px;">${t('inspector.pvCardTitle', '可变连接', 'Variable Attachment')} #${pi + 1}</strong></span>
                  <span style="font-size:11px; padding:1px 6px; border-radius:3px; background:var(--bg-panel); color:var(--text-muted); border:1px solid var(--border-color); font-weight:600;">${roleText}</span>
                </div>
                <div class="accordion-body">
                  <div class="info-row" style="margin:2px 0;"><span class="info-label" data-i18n="inspector.pvRingSize">${t('inspector.pvRingSize', '母环规格:', 'Parent Ring:')}</span><span class="info-val font-mono">${ringDesc}</span></div>
                  <div class="info-row" style="margin:2px 0;"><span class="info-label" data-i18n="inspector.pvCandidates">${t('inspector.pvCandidates', '候选连接位点:', 'Candidate Sites:')}</span><span class="info-val font-mono" style="font-weight:700;">${info.candCount} / ${info.ringSize}</span></div>
                  <div style="flex; gap:4px; margin-top:6px;">
                    <button type="button" id="btn-toggle-pv-highlight" class="btn btn-secondary btn-xs" style="flex:1; font-weight:600;">${isHighlighted ? t('inspector.pvToggleOn', '取消聚焦', 'Unfocus') : t('inspector.pvToggleOff', '高亮聚焦', 'Focus')}</button>
                    ${isAnchor ? `
                      <button type="button" id="btn-edit-pv-sites" class="btn btn-secondary btn-xs" ${disAttr} title="${t('inspector.editSitesTip', '编辑连接位点', 'Edit Attachment Sites')}">${t('common.edit', '编辑', 'Edit')}</button>
                      <button type="button" id="btn-delete-pv-anchor" class="btn btn-secondary btn-xs" ${disAttr} style="color:var(--accent-red);" title="${t('inspector.deleteAnchorTip', '解除可变连接', 'Remove Variable Attachment')}">${t('common.remove', '解除', 'Remove')}</button>
                    ` : ''}
                  </div>
                </div>
              </div>`;
            break;
          }
        }

        body.innerHTML = `
          <div class="form-group">
            <label class="form-label" style="font-size:12px; font-weight:700; color:var(--text-main); margin-bottom:4px;" data-i18n="inspector.symLabel">${t('inspector.symLabel', '元素符号 (Symbol):', 'Element Symbol:')}</label>
            <input type="text" id="mol-edit-sym" class="form-input font-mono" value="${displaySym}" maxlength="6" style="font-weight:700;" ${disAttr}>
          </div>
          <div class="form-group">
            <label class="form-label" style="font-size:12px; font-weight:700; color:var(--text-main); margin-bottom:4px; display:flex; justify-content:space-between; align-items:center;">
              <span data-i18n="inspector.chargeLabel">${t('inspector.chargeLabel', '形式电荷 (Formal Charge):', 'Formal Charge:')}</span>
              <span id="mol-edit-charge-badge" style="font-family:monospace; font-weight:700; color:${chargeBadgeColor};">${chargeBadgeText}</span>
            </label>
            <div style="display:flex; gap:4px; align-items:center;">
              <button type="button" id="mol-btn-charge-minus" class="btn btn-secondary btn-xs" style="width:28px; font-weight:700;" ${disAttr} title="${t('inspector.chargeMinusTip', '形式电荷减少 (-1)', 'Decrease formal charge (-1)')}">−</button>
              <input type="number" id="mol-edit-charge" class="form-input font-mono" value="${curCharge}" min="-4" max="8" step="1" style="text-align:center; font-weight:700; flex:1; padding:3px 4px; font-size:12px;" ${disAttr}>
              <button type="button" id="mol-btn-charge-plus" class="btn btn-secondary btn-xs" style="width:28px; font-weight:700;" ${disAttr} title="${t('inspector.chargePlusTip', '形式电荷增加 (+1)', 'Increase formal charge (+1)')}">+</button>
              <button type="button" id="mol-btn-charge-zero" class="btn btn-secondary btn-xs" style="padding:2px 6px; font-size:11px;" ${disAttr} title="${t('inspector.chargeZeroTip', '归零 (中性)', 'Reset to neutral (0)')}">0</button>
            </div>
          </div>
          <div class="form-group">
            <label class="form-label" style="font-size:12px; font-weight:700; color:var(--text-main); margin-bottom:4px;" data-i18n="inspector.superatomLabel">${t('inspector.superatomLabel', '超原子/取代基标签 (Label):', 'Superatom / Substituent Label:')}</label>
            <input type="text" id="mol-edit-label" class="form-input font-mono" value="${displayLabel}" placeholder="${t('inspector.labelPlaceholder', '例如: _AP, R1, Me, W, SO2', 'e.g.: _AP, R1, Me, W, SO2')}" ${disAttr}>
          </div>
          <div class="info-row">
            <span class="info-label" data-i18n="inspector.coordsLabel">${t('inspector.coordsLabel', '像素坐标:')}</span>
            <span class="info-val font-mono">(${a.x}, ${a.y})</span>
          </div>
          <div style="display:flex; gap:6px; margin-top:8px;">
            <button id="mol-btn-set-ap" class="btn btn-secondary btn-xs btn-block" ${disAttr} data-i18n="inspector.setAp">${t('inspector.setAp', '设为连接点 (*)')}</button>
            <button id="mol-btn-del-atom" class="btn btn-secondary btn-xs btn-block" ${disAttr} style="color:var(--accent-red);" data-i18n="inspector.delAtom">${t('inspector.delAtom', '删除原子')}</button>
          </div>
          ${matchedPvIdx === -1 ? `
            <button type="button" id="btn-add-var-pos-for-atom" class="btn btn-secondary btn-xs btn-block" ${disAttr} style="margin-top:6px;">
              ${t('inspector.pvConnectRing', '连接母环 (可变虚线)')}
            </button>
          ` : ''}
          ${matchedPvHtml}
        `;

        if (matchedPvIdx !== -1) {
          document.getElementById('btn-toggle-pv-highlight')?.addEventListener('click', () => {
            this.molEditor.selectedPositionVariation = (this.molEditor.selectedPositionVariation === matchedPvIdx) ? null : matchedPvIdx;
            this.canvasEngine?.renderTop();
            this.updateMolSelectionInspector(mol);
          });
          document.getElementById('btn-edit-pv-sites')?.addEventListener('click', () => { if (!isLocked) this.molEditor.startVarPosEdit(matchedPvIdx); });
          document.getElementById('btn-delete-pv-anchor')?.addEventListener('click', () => {
            if (!isLocked) { this.molEditor.deletePositionVariation(matchedPvIdx); this.updateMolSelectionInspector(mol); }
          });
        } else {
          document.getElementById('btn-add-var-pos-for-atom')?.addEventListener('click', () => { if (!isLocked) this.molEditor.startVarPosCreate(idx); });
        }

        const inputSym = document.getElementById('mol-edit-sym');
        const inputLabel = document.getElementById('mol-edit-label');
        const inputCharge = document.getElementById('mol-edit-charge');
        const chargeBadge = document.getElementById('mol-edit-charge-badge');

        const notifyAtomChanged = () => {
          if (isLocked) return;
          window.ChemUtils?.normalizeAtom(a);
          this.molEditor.pushHistory();
          this.canvasEngine?.renderTop();
          this.molEditor.onDataChange?.();
          this.molEditor.triggerValenceCheck();
        };

        const updateChargeUI = (newCharge) => {
          if (isLocked) return;
          a.charge = parseInt(newCharge) || 0;
          if (inputCharge) inputCharge.value = a.charge;
          if (chargeBadge) {
            chargeBadge.textContent = a.charge > 0 ? `+${a.charge}` : `${a.charge}`;
            chargeBadge.style.color = a.charge !== 0 ? 'var(--accent-blue)' : 'var(--text-muted)';
          }
          notifyAtomChanged();
        };

        inputCharge?.addEventListener('change', (e) => updateChargeUI(e.target.value));
        document.getElementById('mol-btn-charge-minus')?.addEventListener('click', () => updateChargeUI((a.charge || 0) - 1));
        document.getElementById('mol-btn-charge-plus')?.addEventListener('click', () => updateChargeUI((a.charge || 0) + 1));
        document.getElementById('mol-btn-charge-zero')?.addEventListener('click', () => updateChargeUI(0));

        inputSym?.addEventListener('input', (e) => {
          if (isLocked) return;
          let val = e.target.value.trim();
          if (!val) return;
          if (val.startsWith('[') && val.endsWith(']')) val = val.slice(1, -1).trim();
          const parsedCharged = window.ChemUtils ? window.ChemUtils.parseChargedElement(val, a.charge || 0) : { isValid: false };
          if (parsedCharged.isValid) {
            a.symbol = parsedCharged.elem; a.charge = parsedCharged.charge; a.label = null;
            if (inputLabel) inputLabel.value = '';
            if (inputCharge) inputCharge.value = a.charge;
            if (chargeBadge) {
              chargeBadge.textContent = a.charge > 0 ? `+${a.charge}` : `${a.charge}`;
              chargeBadge.style.color = a.charge !== 0 ? 'var(--accent-blue)' : 'var(--text-muted)';
            }
          } else if (window.ChemUtils && (window.ChemUtils.isSuperatom(val) || val === '*' || val === 'W')) {
            a.symbol = '*'; a.label = (val === '*' ? '_AP' : val);
            inputSym.value = '*';
            if (inputLabel) inputLabel.value = a.label;
          } else {
            a.symbol = val.length <= 2 ? (val.charAt(0).toUpperCase() + val.slice(1).toLowerCase()) : val;
            a.label = null;
            if (inputLabel) inputLabel.value = '';
          }
          notifyAtomChanged();
        });

        inputLabel?.addEventListener('input', (e) => {
          if (isLocked) return;
          let val = e.target.value.trim();
          if (val.startsWith('[') && val.endsWith(']')) val = val.slice(1, -1).trim();
          if (val) {
            a.symbol = '*'; a.label = (val === '*' ? '_AP' : val);
            if (inputSym) inputSym.value = '*';
          } else {
            a.label = null;
            if (a.symbol === '*') a.symbol = 'C';
            if (inputSym) inputSym.value = a.symbol;
          }
          notifyAtomChanged();
        });

        document.getElementById('mol-btn-set-ap')?.addEventListener('click', () => {
          if (isLocked) return;
          a.symbol = '*'; a.label = '_AP';
          if (inputSym) inputSym.value = '*';
          if (inputLabel) inputLabel.value = '_AP';
          notifyAtomChanged();
        });

        document.getElementById('mol-btn-del-atom')?.addEventListener('click', () => {
          if (isLocked) return;
          this.molEditor.deleteAtom(idx);
          this.molEditor.pushHistory();
          this.canvasEngine?.render();
          this.molEditor.onDataChange?.();
          this.molEditor.triggerValenceCheck();
          this.updateMolSelectionInspector(mol);
        });

      } else if (selAtoms.length > 1) {
        setBadge(`${t('inspector.multiBadge', '多选')} (${selAtoms.length})`, true);
        body.innerHTML = `
          <div style="font-size:12px; color:var(--text-muted); margin-bottom:8px;">
            ${t('common.selected', '已选')} <strong>${selAtoms.length}</strong> ${t('common.items', '项')}
          </div>
          <button id="mol-btn-del-multi" class="btn btn-secondary btn-xs btn-block" ${disAttr} style="color:var(--accent-red);" data-i18n="inspector.delMulti">
            ${t('inspector.delMulti', '批量删除原子')}
          </button>
        `;
        document.getElementById('mol-btn-del-multi')?.addEventListener('click', () => { if (!isLocked) this.molEditor.deleteSelected(); });

      } else if (selBonds.length === 1) {
        const bIdx = selBonds[0];
        const b = this.molEditor.bonds[bIdx];
        if (!b) return;
        setBadge(`${t('inspector.bondBadge', '化学键')} #${bIdx}`, true);

        const bType = parseInt(b[2]) || 1;
        body.innerHTML = `
          <div class="form-group">
            <label class="form-label" style="font-size:12px; font-weight:700; color:var(--text-main); margin-bottom:4px;" data-i18n="inspector.bondOrderLabel">${t('inspector.bondOrderLabel', '键类型 (Bond Order):')}</label>
            <select id="mol-edit-bond-type" class="form-select font-mono" style="padding:4px 8px;" ${disAttr}>
              <option value="1" ${bType === 1 ? 'selected' : ''}>1: ${t('stage.mol.bondSingle', '单键 (Single)')}</option>
              <option value="2" ${bType === 2 ? 'selected' : ''}>2: ${t('stage.mol.bondDouble', '双键 (Double)')}</option>
              <option value="3" ${bType === 3 ? 'selected' : ''}>3: ${t('stage.mol.bondTriple', '三键 (Triple)')}</option>
              <option value="4" ${bType === 4 ? 'selected' : ''}>4: ${t('stage.mol.bondAromatic', '芳香键 (Aromatic)')}</option>
              <option value="5" ${bType === 5 ? 'selected' : ''}>5: ${t('stage.mol.bondWedge', '实心楔形键 (Solid Wedge)')}</option>
              <option value="6" ${bType === 6 ? 'selected' : ''}>6: ${t('stage.mol.bondHash', '虚线楔形键 (Hash Wedge)')}</option>
            </select>
          </div>
          <div class="info-row">
            <span class="info-label" data-i18n="inspector.connectedAtoms">${t('inspector.connectedAtoms', '连接原子:')}</span>
            <span class="info-val font-mono">#${b[0]} ↔ #${b[1]}</span>
          </div>
          <div style="margin-top:8px;">
            <button id="mol-btn-del-bond" class="btn btn-secondary btn-xs btn-block" ${disAttr} style="color:var(--accent-red);" data-i18n="inspector.delBond">${t('inspector.delBond', '删除化学键')}</button>
          </div>
        `;

        document.getElementById('mol-edit-bond-type')?.addEventListener('change', (e) => {
          if (isLocked) return;
          b[2] = parseInt(e.target.value) || 1;
          b[3] = true;
          this.molEditor.pushHistory();
          this.canvasEngine?.renderTop();
          this.molEditor.onDataChange?.();
          this.molEditor.triggerValenceCheck();
        });
        document.getElementById('mol-btn-del-bond')?.addEventListener('click', () => { if (!isLocked) this.molEditor.deleteSelected(); });

      } else if (selBracket !== null) {
        const b = this.molEditor.brackets[selBracket];
        if (!b) return;
        setBadge(`${t('inspector.bracketBadge', '括号')} #${selBracket}`, true);

        body.innerHTML = `
          <div class="form-group">
            <label class="form-label" style="font-size:12px; font-weight:700; color:var(--text-main); margin-bottom:4px;" data-i18n="inspector.bracketGid">${t('inspector.bracketGid', '所属组别 (Group ID):')}</label>
            <input type="number" id="mol-edit-bracket-gid" class="form-input font-mono" value="${b.group_id || 1}" min="1" max="20" style="padding:4px 8px;" ${disAttr}>
          </div>
          <div class="form-group">
            <label class="form-label" style="font-size:12px; font-weight:700; color:var(--text-main); margin-bottom:4px;" data-i18n="inspector.bracketType">${t('inspector.bracketType', '括号类型 (Type):')}</label>
            <select id="mol-edit-bracket-type" class="form-select font-mono" style="padding:4px 8px;" ${disAttr}>
              <option value="left" ${b.type === 'left' ? 'selected' : ''}>${t('stage.mol.toolBracketLeft', '左括号 (Left)')}</option>
              <option value="right" ${b.type === 'right' ? 'selected' : ''}>${t('stage.mol.toolBracketRight', '右括号 (Right)')}</option>
              <option value="subscript" ${b.type === 'subscript' ? 'selected' : ''}>${t('stage.mol.toolBracketSub', '重复下标 (Subscript)')}</option>
            </select>
          </div>
          <div class="form-group" id="mol-group-bracket-sub" style="${b.type === 'subscript' ? '' : 'display:none;'}">
            <label class="form-label" style="font-size:12px; font-weight:700; color:var(--text-main); margin-bottom:4px;" data-i18n="inspector.bracketSubText">${t('inspector.bracketSubText', '下标文本 (Text/Range):', 'Subscript Text (Text/Range):')}</label>
            <input type="text" id="mol-edit-bracket-text" class="form-input font-mono" value="${b.text || 'n'}" placeholder="${t('inspector.bracketTextPlaceholder', '例如: n, m, 1-4, x', 'e.g.: n, m, 1-4, x')}" ${disAttr}>
          </div>
          <div style="margin-top:8px;">
            <button id="mol-btn-del-bracket" class="btn btn-secondary btn-xs btn-block" ${disAttr} style="color:var(--accent-red);" data-i18n="inspector.delBracket">${t('inspector.delBracket', '删除此括号', 'Delete Bracket')}</button>
          </div>
        `;

        const updateBracket = () => {
          if (isLocked) return;
          this.molEditor.pushHistory();
          this.canvasEngine?.renderTop();
          this.molEditor.onDataChange?.();
        };
        document.getElementById('mol-edit-bracket-gid')?.addEventListener('change', (e) => { b.group_id = parseInt(e.target.value) || 1; updateBracket(); });
        document.getElementById('mol-edit-bracket-type')?.addEventListener('change', (e) => {
          b.type = e.target.value;
          const subGroup = document.getElementById('mol-group-bracket-sub');
          if (subGroup) subGroup.style.display = b.type === 'subscript' ? '' : 'none';
          if (b.type === 'subscript' && !b.text) b.text = 'n';
          updateBracket();
        });
        document.getElementById('mol-edit-bracket-text')?.addEventListener('input', (e) => { b.text = e.target.value.trim() || 'n'; updateBracket(); });
        document.getElementById('mol-btn-del-bracket')?.addEventListener('click', () => { if (!isLocked) this.molEditor.deleteSelected(); });

      } else {
        const pvs = this.molEditor.position_variations || mol?.position_variations || [];
        if (pvs.length > 0) {
          const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
          setBadge(`${t('inspector.pvBadge', '可变连接', 'Variable Attachment')} (${pvs.length} ${isEn ? 'groups' : '组'})`, true);
          let pvCardsHtml = pvs.map((pv, pi) => {
            const info = this.getPosVarInfo(pv, mol);
            const isHighlighted = (this.molEditor.selectedPositionVariation === pi);
            const ringUnit = isEn ? '-membered ring' : ' 元环';
            const ringDesc = info.isFused ? (isEn ? `${info.ringSize}-atom fused ring` : `${info.ringSize} 原子稠环`) : `${info.ringSize}${ringUnit}`;
            const candUnit = isEn ? ' sites' : ' 空位';
            return `
              <div class="pv-card" data-pv-idx="${pi}" style="margin-bottom:8px; padding:8px 10px; background:var(--bg-input); border:1px solid ${isHighlighted ? 'var(--accent-blue)' : 'var(--border-color)'}; border-radius:6px; font-size:12px; cursor:pointer;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
                  <strong style="color:var(--text-main); font-size:12px;">${t('inspector.pvCardTitle', '可变连接', 'Variable Attachment')} #${pi + 1}</strong>
                  <span style="font-size:11px; padding:1px 6px; border-radius:3px; background:${isHighlighted ? 'var(--accent-blue)' : 'var(--bg-panel)'}; color:${isHighlighted ? '#fff' : 'var(--text-muted)'}; border:1px solid var(--border-color); font-weight:600;">
                    ${isHighlighted ? t('inspector.pvActive', '聚焦高亮', 'Focused') : t('inspector.pvWaiting', '常态显现', 'Normal')}
                  </span>
                </div>
                <div class="info-row" style="margin:2px 0;"><span class="info-label" data-i18n="inspector.pvRingSize">${t('inspector.pvRingSize', '母环规格:', 'Parent Ring:')}</span><span class="info-val font-mono">${ringDesc}</span></div>
                <div class="info-row" style="margin:2px 0;"><span class="info-label" data-i18n="inspector.pvAnchor">${t('inspector.pvAnchor', '变位原子:', 'Anchor Atom:')}</span><span class="info-val font-mono">#${pv.anchor_idx} (${info.anchorSym})</span></div>
                <div class="info-row" style="margin:2px 0;"><span class="info-label" data-i18n="inspector.pvCandidates">${t('inspector.pvCandidates', '候选连接位点:', 'Candidate Sites:')}</span><span class="info-val font-mono" style="font-weight:700;">${info.candCount} / ${info.ringSize}${candUnit}</span></div>
                <div style="display:flex; gap:4px; margin-top:6px;">
                  <button type="button" class="btn btn-secondary btn-xs btn-pv-toggle" data-pv-idx="${pi}" style="flex:1; font-weight:600;">${isHighlighted ? t('inspector.pvToggleOn', '取消聚焦', 'Unfocus') : t('inspector.pvToggleOff', '高亮聚焦', 'Focus')}</button>
                  <button type="button" class="btn btn-secondary btn-xs btn-pv-edit" data-pv-idx="${pi}" ${disAttr} style="padding:2px 8px;" title="${t('inspector.pvEdit', '编辑连接位点', 'Edit Attachment Sites')}">${t('common.edit', '编辑', 'Edit')}</button>
                  <button type="button" class="btn btn-secondary btn-xs btn-pv-delete" data-pv-idx="${pi}" ${disAttr} style="padding:2px 8px; color:var(--accent-red);" title="${t('inspector.pvDelete', '删除可变连接', 'Delete Variable Group')}">${t('common.delete', '删除', 'Delete')}</button>
                </div>
              </div>`;
          }).join('');

          body.innerHTML = `
            <div style="font-size:12px; font-weight:700; color:var(--text-main); margin-bottom:6px; display:flex; justify-content:space-between; align-items:center;">
              <span data-i18n="inspector.pvTitle">${t('inspector.pvTitle', '可变连接 / 变位虚线 (Position Variation)')}</span>
              <button type="button" class="btn btn-primary btn-xs" id="btn-add-new-pv" ${disAttr} style="padding:2px 8px; font-size:11px;">${t('inspector.pvAdd', '+ 新增变位虚线 (P)')}</button>
            </div>
            ${pvCardsHtml}
            <div style="font-size:12px; color:var(--text-muted); text-align:center; margin-top:8px;" data-i18n="inspector.pvFooterTip">
              ${t('inspector.pvFooterTip', '默认常显紫色虚线与位点光环；点击卡片或聚焦按钮可高亮发光。同组虚线共占 1 条化学价。')}
            </div>`;

          body.querySelectorAll('.pv-card').forEach(card => {
            const pi = parseInt(card.dataset.pvIdx);
            card.addEventListener('mouseenter', () => { this.molEditor.hoveredPvIdx = pi; this.canvasEngine?.renderTop(); });
            card.addEventListener('mouseleave', () => { this.molEditor.hoveredPvIdx = null; this.canvasEngine?.renderTop(); });
          });
          body.querySelectorAll('.btn-pv-toggle').forEach(btn => {
            btn.addEventListener('click', (e) => {
              e.stopPropagation();
              const pi = parseInt(e.currentTarget.dataset.pvIdx);
              this.molEditor.selectedPositionVariation = (this.molEditor.selectedPositionVariation === pi) ? null : pi;
              this.canvasEngine?.renderTop();
              this.updateMolSelectionInspector(mol);
            });
          });
          body.querySelectorAll('.btn-pv-edit').forEach(btn => {
            btn.addEventListener('click', (e) => { e.stopPropagation(); if (!isLocked) this.molEditor.startVarPosEdit(parseInt(e.currentTarget.dataset.pvIdx)); });
          });
          body.querySelectorAll('.btn-pv-delete').forEach(btn => {
            btn.addEventListener('click', (e) => {
              e.stopPropagation();
              if (!isLocked) { this.molEditor.deletePositionVariation(parseInt(e.currentTarget.dataset.pvIdx)); this.updateMolSelectionInspector(mol); }
            });
          });
          document.getElementById('btn-add-new-pv')?.addEventListener('click', () => { if (!isLocked) this.molEditor.startVarPosCreate(); });
        } else {
          setBadge(t('inspector.unselectedBadge', '未选'), false);
          body.innerHTML = `
            <div style="font-size:12px; color:var(--text-muted); text-align:center; padding:16px 0;" data-i18n="inspector.clickTip">
              ${t('inspector.clickTip', '在画布上点击原子、化学键或括号进行编辑修改。')}
            </div>
            <div style="border-top:1px dashed var(--border-color); padding-top:10px; text-align:center;">
              <button type="button" class="btn btn-secondary btn-xs" id="btn-add-new-pv-empty" ${disAttr}>
                ${t('inspector.pvAdd', '+ 新增变位虚线 (P)')}
              </button>
            </div>`;
          document.getElementById('btn-add-new-pv-empty')?.addEventListener('click', () => { if (!isLocked) this.molEditor.startVarPosCreate(); });
        }
      }
      if (window.InspectorDockManager) window.InspectorDockManager.bindSubAccordions(body);
      if (window.MRI18n) window.MRI18n.applyTranslations();
    }
  };

  window.StageMolInspector = StageMolInspector;
})(window);
