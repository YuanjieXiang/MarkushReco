/**
 * MarkushReco Pipeline Annotator - Stage 3 Structured Markush Info Inspector Sub-Module
 * Renders and manages the structured Markush substituent/repeating-unit table at the bottom
 * of Table and Text region property panels, with silent rule recalculation, manual editing,
 * and on-demand LLM extraction.
 */
(function (window) {
  'use strict';

  const t = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, (window.MRI18n.getLang?.() === 'en-US' ? (en || zh) : zh)) : (en || zh));
  const escAttr = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  const StageDocMarkush = {
    getLinkedMolIds(box) {
      if (!box) return [];
      const isLabel = box.category === 'text' && (box.text_type || box.role || (box.is_caption ? 'label_text' : 'other_text')) === 'label_text';
      const raw = Array.isArray(box.linked_mol_ids) && box.linked_mol_ids.length ? box.linked_mol_ids : (box.linked_mol_id ? [box.linked_mol_id] : []);
      const uniq = [];
      raw.forEach(id => { const s = String(id || '').trim(); if (s && !uniq.includes(s)) uniq.push(s); });
      return isLabel ? uniq.slice(0, 1) : uniq;
    },

    setLinkedMolIds(box, ids) {
      if (!box) return [];
      const isLabel = box.category === 'text' && (box.text_type || box.role || (box.is_caption ? 'label_text' : 'other_text')) === 'label_text';
      const uniq = [];
      (ids || []).forEach(id => { const s = String(id || '').trim(); if (s && !uniq.includes(s)) uniq.push(s); });
      const finalIds = isLabel ? uniq.slice(0, 1) : uniq;
      box.linked_mol_ids = finalIds; box.linked_mol_id = finalIds[0] || null;
      return finalIds;
    },

    _getLinkedScaffoldInfo(app, box) {
      const linkedIds = this.getLinkedMolIds(box);
      if (!app || !box) return { cxsmiles: '', rSymbols: null, linkedIds: [] };
      const mols = app.taskMolecules?.[app.getCurrentTask?.()?.id] || app.stageData?.mol?.molecules || [], smiList = [];
      linkedIds.forEach(lid => {
        const mol = mols.find(m => m && (m.mol_id === lid || m.label === lid)) || app.docBoxEditor?.boxes?.find(b => b && (b.mol_id === lid || b.label === lid));
        const cxs = mol?.cxsmiles || mol?.smiles || '';
        if (cxs && !smiList.includes(cxs)) smiList.push(cxs);
      });
      if (!smiList.length) {
        const scaf = mols.find(m => m && (m.role === 'scaffold' || m.is_scaffold)) || app.docBoxEditor?.boxes?.find(b => b && (b.role === 'scaffold' || b.is_scaffold));
        const scafCxs = scaf?.cxsmiles || scaf?.smiles || '';
        if (scafCxs) smiList.push(scafCxs);
      }
      return { cxsmiles: smiList[0] || '', rSymbols: null, linkedIds };
    },

    _collectColumns(box) {
      const rCols = [], propCols = [];
      const addR = (k) => { const s = String(k || '').trim(); if (s && !rCols.includes(s) && !propCols.includes(s)) rCols.push(s); };
      const addP = (k) => { const s = String(k || '').trim(); if (s && !propCols.includes(s) && !rCols.includes(s)) propCols.push(s); };
      (box.markush_r_groups || []).forEach(addR);
      (box.markush_properties || []).forEach(addP);
      (box.markush_entries || []).forEach((ent) => {
        Object.keys(ent?.r_groups || {}).forEach(addR);
        Object.keys(ent?.properties || {}).forEach(addP);
      });
      if (rCols.length === 0 && propCols.length === 0) rCols.push('R');
      box.markush_r_groups = rCols;
      box.markush_properties = propCols;
      return { rCols, propCols };
    },

    _persistIfEnabled(app) {
      const taskId = app?.getCurrentTask?.()?.id;
      if (!taskId || !app?.docBoxEditor?.getBoxes) return;
      if (typeof app.autoSaveStageIfEnabled === 'function') {
        app.autoSaveStageIfEnabled(taskId, 'doc', { regions: app.docBoxEditor.getBoxes() });
      } else if (app.autoSaveProps !== false && window.API?.saveStageData) {
        window.API.saveStageData(taskId, 'doc', { regions: app.docBoxEditor.getBoxes() }).catch(() => {});
      }
    },

    async recalcStructuredMarkush(app, box, options = {}) {
      if (!box || !window.API?.extractStructuredMarkush) return;
      const p = this._doRecalcStructuredMarkush(app, box, options);
      this._pendingRecalcPromise = p;
      try {
        return await p;
      } finally {
        if (this._pendingRecalcPromise === p) this._pendingRecalcPromise = null;
      }
    },

    async _doRecalcStructuredMarkush(app, box, options = {}) {
      const { useLlm = false, forceRule = false, container = null } = options;
      if (!useLlm && !forceRule && box.markush_manual_override && Array.isArray(box.markush_entries)) {
        if (container) this.renderMarkushSection(container, app, box);
        return;
      }
      const { cxsmiles, rSymbols } = this._getLinkedScaffoldInfo(app, box);
      const isTable = box.category === 'table';
      const hasContent = isTable
        ? Boolean(box.table_md?.trim() || box.table_html?.trim() || (Array.isArray(box.rows) && box.rows.length))
        : Boolean(box.text?.trim());
      if (!hasContent) {
        if (!box.markush_manual_override) { box.markush_entries = []; box.markush_r_groups = []; box.markush_properties = []; }
        if (container) this.renderMarkushSection(container, app, box);
        return;
      }
      try {
        const res = await window.API.extractStructuredMarkush({
          category: isTable ? 'table' : 'text', text: box.text || '',
          table_md: box.table_md || '', table_html: box.table_html || '',
          rows: box.rows || null, scaffold_cxsmiles: cxsmiles, r_symbols: rSymbols, use_llm: Boolean(useLlm),
        });
        if (!res || res.success === false) {
          if (useLlm) {
            const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
            app?.showErrorDialog?.({
              title: t('stage.doc.markushLlmFailed', '大模型提取取代基失败', 'LLM Substituent Extraction Failed'),
              code: res?.error_code || 'LLM_ERROR',
              message: res?.error || (isEn ? 'Model call failed, no valid data returned' : '模型调用失败，未返回有效数据'),
              suggestion: res?.suggestion || (isEn ? 'Please check network connectivity or configure a valid API key.' : '请检查服务器外网网络连通性或配置有效的 API 密钥。'),
              details: res?.details,
              showSettingsBtn: res?.error_code === 'MISSING_API_KEY',
            });
          }
          return;
        }
        if (res && Array.isArray(res.entries)) {
          box.markush_entries = res.entries.map((e) => ({
            compound_id: String(e.compound_id || ''), scaffold_id: String(e.scaffold_id || ''),
            r_groups: { ...(e.r_groups || {}) }, properties: { ...(e.properties || {}) },
          }));
          box.markush_r_groups = Array.isArray(res.r_groups) && res.r_groups.length ? [...res.r_groups] : [];
          box.markush_properties = Array.isArray(res.properties) && res.properties.length ? [...res.properties] : [];
          this._collectColumns(box);
          box.markush_manual_override = Boolean(useLlm);
          const hasRCols = (box.markush_r_groups && box.markush_r_groups.length > 0) ||
            (box.markush_entries && box.markush_entries.some(e => e.r_groups && Object.keys(e.r_groups).length > 0));
          if (!isTable && box.markush_entries.length > 0 && !box.user_text_type_override && (!box.text_type || box.text_type === 'other_text')) {
            box.text_type = box.role = hasRCols ? 'substituent_text' : 'label_text';
            box.is_label = true; box.is_caption = false;
            if (hasRCols && !this.getLinkedMolIds(box).length && app?.docBoxEditor?.boxes) {
              const scaf = app.docBoxEditor.boxes.find(b => b && (b.category === 'molecule' || b.category === 'mol') && (b.role === 'scaffold' || b.is_scaffold));
              if (scaf) this.setLinkedMolIds(box, [scaf.mol_id || scaf.label].filter(Boolean));
            }
          }
          this._persistIfEnabled(app);
        }
        if (useLlm) {
          const cnt = box.markush_entries?.length || 0;
          const msg = cnt > 0 ? t('stage.doc.markushLlmSuccess', `大模型已提取 ${cnt} 条结构化 Markush 记录`, `LLM extracted ${cnt} structured Markush entries`) : t('stage.doc.markushLlmEmpty', '大模型未提取到有效取代基记录', 'LLM found no structured substituent entries');
          app?.showToast?.(msg, cnt > 0 ? 'success' : 'info', 2000);
        }
      } catch (err) {
        if (useLlm) {
          const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
          app?.showErrorDialog?.({
            title: t('stage.doc.markushLlmFailed', '大模型提取取代基失败', 'LLM Substituent Extraction Failed'),
            code: 'REQUEST_FAILED',
            message: err.message,
            suggestion: isEn ? 'Please check network connection and verify backend service is running.' : '请检查网络连接及后台服务是否正常运行。',
            details: err.stack,
          });
        }
      }
      const targetEl = container || document.getElementById('region-markush-structured-section');
      if (targetEl) this.renderMarkushSection(targetEl, app, box);
    },

    renderMarkushSection(sectionEl, app, box) {
      if (!sectionEl || !box) return;
      const isLocked = Boolean(box.locked || app?.docBoxEditor?.isBoxLocked?.(box)), disAttr = isLocked ? 'disabled' : '';
      const entries = Array.isArray(box.markush_entries) ? box.markush_entries : [];
      const { rCols, propCols } = this._collectColumns(box);
      const cols = [...rCols, ...propCols], linkedIds = this.getLinkedMolIds(box), multiScaf = linkedIds.length > 1;
      const defaultUnpaired = rCols.length === 0 ? t('stage.doc.unpairedMolShort', '未关联分子', 'Unpaired') : t('stage.doc.unpairedShort', '未关联骨架', 'Unpaired');
      const linkedLabel = linkedIds.length ? linkedIds.join(', ') : defaultUnpaired;
      const titleText = (rCols.length === 0 && propCols.length > 0) ? t('stage.doc.compoundTitle', '结构化化合物信息', 'Structured Compound Info') : ((rCols.length > 0 && propCols.length > 0) ? t('stage.doc.markushCompoundTitle', '结构化 Markush / 化合物信息', 'Structured Markush / Compound Info') : t('stage.doc.markushTitle', '结构化 Markush 信息', 'Structured Markush Info'));

      const headerCells = cols.map((col, cIdx) => {
        const isProp = propCols.includes(col), colColor = isProp ? '#10b981' : 'var(--accent-blue)', tag = isProp ? 'P' : 'R';
        return `<th style="min-width:68px; padding:3px 4px;"><div style="display:flex; align-items:center; gap:2px;">
          <span style="font-size:10px; font-weight:800; color:${colColor};" title="${isProp ? 'Property / Assay' : 'R-group Variable'}">${tag}</span>
          <input type="text" class="quick-atom-input font-mono mk-col-input" data-col-idx="${cIdx}" data-col-type="${isProp ? 'prop' : 'r'}" value="${escAttr(col)}" style="font-weight:700; padding:2px 4px; font-size:12px; color:${colColor};" ${disAttr}>
          ${!isLocked && cols.length > 1 ? `<button type="button" class="btn-icon-xs mk-del-col-btn" data-col-idx="${cIdx}" data-col-type="${isProp ? 'prop' : 'r'}" title="${t('common.delete', '删除', 'Delete')}" style="font-size:11px; color:var(--text-muted); padding:0 3px;">×</button>` : ''}
        </div></th>`;
      }).join('');

      const scafHeader = multiScaf ? `<th style="width:92px; padding:3px 5px; font-size:12px;">${t('stage.doc.markushScafCol', '适用骨架', 'Scaffold')}</th>` : '';
      const bodyRows = entries.length > 0 ? entries.map((ent, rIdx) => `<tr data-row-idx="${rIdx}">
        ${multiScaf ? `<td style="width:92px; padding:3px 4px;"><select class="quick-atom-input font-mono mk-scaf-select" data-row-idx="${rIdx}" style="padding:2px 3px; font-size:11px;" ${disAttr}>
          <option value="" ${!ent.scaffold_id ? 'selected' : ''}>${t('stage.doc.allScaffolds', '全部骨架', 'All')}</option>
          ${linkedIds.map((id) => `<option value="${escAttr(id)}" ${ent.scaffold_id === id ? 'selected' : ''}>${escAttr(id)}</option>`).join('')}
        </select></td>` : ''}
        <td style="width:84px; padding:3px 4px;"><input type="text" class="quick-atom-input font-mono mk-id-input" data-row-idx="${rIdx}" value="${escAttr(ent.compound_id || '')}" placeholder="1a" style="padding:2px 5px; font-size:12px; font-weight:600;" ${disAttr}></td>
        ${cols.map((col) => {
          const isProp = propCols.includes(col), val = isProp ? (ent.properties?.[col] ?? '') : (ent.r_groups?.[col] ?? ''), ph = isProp ? '3.5 nM, 78%...' : 'H, Me, n=1...';
          return `<td style="padding:3px 4px;"><input type="text" class="quick-atom-input font-mono mk-cell-input" data-row-idx="${rIdx}" data-col-key="${escAttr(col)}" data-col-type="${isProp ? 'prop' : 'r'}" value="${escAttr(val)}" placeholder="${ph}" style="padding:2px 5px; font-size:12px; color:${isProp ? '#10b981' : 'inherit'};" ${disAttr}></td>`;
        }).join('')}
        <td style="width:26px; text-align:center; padding:2px;"><button type="button" class="btn-icon-xs mk-del-row-btn" data-row-idx="${rIdx}" style="color:var(--accent-red); font-size:12px;" ${disAttr}>×</button></td>
      </tr>`).join('') : `<tr><td colspan="${cols.length + (multiScaf ? 3 : 2)}" style="text-align:center; padding:10px; color:var(--text-dim); font-size:12px;">
        ${t('stage.doc.markushEmptyHint', '暂无结构化取代基记录，可点击「+ 行」手动添加或点击「大模型提取」', 'No structured Markush entries yet; click "+ Row" or "LLM Extract"')}
      </td></tr>`;

      sectionEl.innerHTML = `<div class="inspector-card markush-structured-card inspector-sub-accordion" data-accordion-id="doc-markush-structured" style="margin-top:8px; background:var(--bg-card); border:1px solid var(--border-color); border-radius:6px; overflow:hidden;">
        <div class="accordion-header" style="display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap; padding:8px 10px; cursor:pointer;">
          <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
            <span class="accordion-arrow">▼</span>
            <span style="font-size:12px; font-weight:700; color:var(--text-main);">${titleText} (${entries.length})</span>
            <span class="font-mono" style="font-size:11px; color:var(--accent-blue); background:var(--bg-input); padding:1px 6px; border-radius:4px;">${escAttr(linkedLabel)}</span>
          </div>
          <div style="display:flex; gap:4px; align-items:center; flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary btn-xs" id="btn-mk-add-row" ${disAttr}>${t('stage.doc.markushAddRow', '+ 行', '+ Row')}</button>
            <button type="button" class="btn btn-secondary btn-xs" id="btn-mk-add-col" ${disAttr}>${t('stage.doc.markushAddCol', '+ 变量', '+ Var')}</button>
            <button type="button" class="btn btn-secondary btn-xs" id="btn-mk-add-prop" ${disAttr}>${t('stage.doc.markushAddProp', '+ 属性', '+ Prop')}</button>
            <button type="button" class="btn btn-secondary btn-xs" id="btn-mk-rule-recalc" title="${t('stage.doc.markushRuleTip', '基于规则静默重算结构化取代基', 'Recalculate using rule extractor')}" ${disAttr}>${t('stage.doc.markushRuleBtn', '规则重算', 'Rule Calc')}</button>
            <button type="button" class="btn btn-primary btn-xs" id="btn-mk-llm-extract" title="${t('stage.doc.markushLlmTip', '调用大模型从当前表格或文本提取结构化取代基信息', 'Extract structured Markush info with LLM')}" ${disAttr}>${t('stage.doc.markushLlmBtn', '大模型提取', 'LLM Extract')}</button>
          </div>
        </div>
        <div class="accordion-body" style="padding:10px;">
          <div class="quick-atom-table-wrap" style="max-height:190px; overflow:auto;">
            <table class="quick-atom-table" style="width:100%; border-collapse:collapse;">
              <thead><tr>${scafHeader}<th style="width:84px; padding:3px 5px; font-size:12px;">${t('stage.doc.markushIdCol', '标签 / ID', 'Label / ID')}</th>${headerCells}<th style="width:26px;"></th></tr></thead>
              <tbody>${bodyRows}</tbody>
            </table>
          </div>
        </div>
      </div>`;
      this._bindMarkushEvents(sectionEl, app, box, isLocked);
      if (window.InspectorDockManager) window.InspectorDockManager.bindSubAccordions(sectionEl);
    },

    _bindMarkushEvents(sectionEl, app, box, isLocked) {
      if (isLocked) return;
      sectionEl.querySelector('#btn-mk-add-row')?.addEventListener('click', () => {
        if (!Array.isArray(box.markush_entries)) box.markush_entries = [];
        const { rCols, propCols } = this._collectColumns(box);
        box.markush_entries.push({ compound_id: `${box.markush_entries.length + 1}`, scaffold_id: '', r_groups: Object.fromEntries(rCols.map(c => [c, ''])), properties: Object.fromEntries(propCols.map(p => [p, ''])) });
        box.markush_manual_override = true; this.renderMarkushSection(sectionEl, app, box); this._persistIfEnabled(app);
      });
      sectionEl.querySelector('#btn-mk-add-col')?.addEventListener('click', () => {
        const { rCols } = this._collectColumns(box);
        let idx = rCols.length + 1;
        while (rCols.includes(`R${idx}`)) idx++;
        const newCol = `R${idx}`;
        rCols.push(newCol); box.markush_r_groups = rCols;
        (box.markush_entries || []).forEach(ent => { ent.r_groups = ent.r_groups || {}; if (!(newCol in ent.r_groups)) ent.r_groups[newCol] = ''; });
        box.markush_manual_override = true; this.renderMarkushSection(sectionEl, app, box); this._persistIfEnabled(app);
      });
      sectionEl.querySelector('#btn-mk-add-prop')?.addEventListener('click', () => {
        const { propCols } = this._collectColumns(box);
        const defaults = ['IC50 (nM)', 'Yield (%)', 'EC50 (μM)', 'Ki (nM)', 'mp (°C)'];
        const cand = defaults.find(p => !propCols.includes(p)) || `Prop_${propCols.length + 1}`;
        const val = prompt(t('stage.doc.markushAddPropPrompt', '请输入属性列名 (如 IC50, Yield (%)):', 'Enter property/assay column name (e.g. IC50, Yield (%)):'), cand);
        if (!val || !val.trim()) return;
        const clean = val.trim();
        if (!propCols.includes(clean)) propCols.push(clean);
        box.markush_properties = propCols;
        (box.markush_entries || []).forEach(ent => { ent.properties = ent.properties || {}; if (!(clean in ent.properties)) ent.properties[clean] = ''; });
        box.markush_manual_override = true; this.renderMarkushSection(sectionEl, app, box); this._persistIfEnabled(app);
      });
      sectionEl.querySelector('#btn-mk-rule-recalc')?.addEventListener('click', () => {
        box.markush_manual_override = false;
        this.recalcStructuredMarkush(app, box, { useLlm: false, forceRule: true, container: sectionEl });
      });
      sectionEl.querySelector('#btn-mk-llm-extract')?.addEventListener('click', async (e) => {
        const btn = e.currentTarget;
        if (!btn || btn.disabled) return;
        btn.disabled = true; btn.textContent = t('stage.doc.markushLlmLoading', '提取中...', 'Extracting...');
        await this.recalcStructuredMarkush(app, box, { useLlm: true, forceRule: true, container: sectionEl });
      });
      sectionEl.querySelectorAll('.mk-scaf-select').forEach((sel) => sel.addEventListener('change', (e) => {
        const rIdx = parseInt(sel.getAttribute('data-row-idx'), 10);
        if (box.markush_entries?.[rIdx]) { box.markush_entries[rIdx].scaffold_id = e.target.value || ''; box.markush_manual_override = true; this._persistIfEnabled(app); }
      }));
      sectionEl.querySelectorAll('.mk-id-input').forEach((inp) => inp.addEventListener('change', (e) => {
        const rIdx = parseInt(inp.getAttribute('data-row-idx'), 10);
        if (box.markush_entries?.[rIdx]) { box.markush_entries[rIdx].compound_id = e.target.value.trim(); box.markush_manual_override = true; this._persistIfEnabled(app); }
      }));
      sectionEl.querySelectorAll('.mk-cell-input').forEach((inp) => inp.addEventListener('change', (e) => {
        const rIdx = parseInt(inp.getAttribute('data-row-idx'), 10), colKey = inp.getAttribute('data-col-key'), cType = inp.getAttribute('data-col-type');
        if (box.markush_entries?.[rIdx] && colKey) {
          const ent = box.markush_entries[rIdx], target = (cType === 'prop') ? (ent.properties = ent.properties || {}) : (ent.r_groups = ent.r_groups || {});
          target[colKey] = e.target.value.trim(); box.markush_manual_override = true; this._persistIfEnabled(app);
        }
      }));
      sectionEl.querySelectorAll('.mk-col-input').forEach((inp) => inp.addEventListener('change', (e) => {
        const cIdx = parseInt(inp.getAttribute('data-col-idx'), 10), newKey = e.target.value.trim(), isProp = inp.getAttribute('data-col-type') === 'prop';
        const { rCols, propCols } = this._collectColumns(box), cols = isProp ? propCols : rCols, oldKey = isProp ? propCols[cIdx - rCols.length] : rCols[cIdx];
        if (!newKey || !oldKey || newKey === oldKey) return;
        const subIdx = cols.indexOf(oldKey); if (subIdx >= 0) cols[subIdx] = newKey;
        if (isProp) box.markush_properties = cols; else box.markush_r_groups = cols;
        (box.markush_entries || []).forEach(ent => { const m = isProp ? ent?.properties : ent?.r_groups; if (m && oldKey in m) { m[newKey] = m[oldKey]; delete m[oldKey]; } });
        box.markush_manual_override = true; this.renderMarkushSection(sectionEl, app, box); this._persistIfEnabled(app);
      }));
      sectionEl.querySelectorAll('.mk-del-col-btn').forEach((btn) => btn.addEventListener('click', () => {
        const isProp = btn.getAttribute('data-col-type') === 'prop', cIdx = parseInt(btn.getAttribute('data-col-idx'), 10), { rCols, propCols } = this._collectColumns(box);
        if (rCols.length + propCols.length <= 1) return;
        const cols = isProp ? propCols : rCols, subIdx = isProp ? (cIdx - rCols.length) : cIdx, delKey = cols[subIdx];
        if (delKey) {
          cols.splice(subIdx, 1);
          if (isProp) box.markush_properties = cols; else box.markush_r_groups = cols;
          (box.markush_entries || []).forEach(ent => { const m = isProp ? ent?.properties : ent?.r_groups; if (m) delete m[delKey]; });
        }
        box.markush_manual_override = true; this.renderMarkushSection(sectionEl, app, box); this._persistIfEnabled(app);
      }));
      sectionEl.querySelectorAll('.mk-del-row-btn').forEach((btn) => btn.addEventListener('click', () => {
        const rIdx = parseInt(btn.getAttribute('data-row-idx'), 10);
        if (Array.isArray(box.markush_entries) && rIdx >= 0 && rIdx < box.markush_entries.length) {
          box.markush_entries.splice(rIdx, 1); box.markush_manual_override = true; this.renderMarkushSection(sectionEl, app, box); this._persistIfEnabled(app);
        }
      }));
    },
  };
  window.StageDocMarkush = StageDocMarkush;
})(window);
