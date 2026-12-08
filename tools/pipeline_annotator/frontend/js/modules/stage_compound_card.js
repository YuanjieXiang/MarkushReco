/**
 * MarkushReco Pipeline Annotator - Stage 4: Compound Card Component
 * Renders Discrete Compound Cards and Markush Core Cards with collapsible derivative sub-cards.
 * Fully adapts to light/dark themes and supports bilingual internationalization (i18n).
 * Strictly <= 500 lines rule compliant.
 */
(function (window) {
  'use strict';

  function escHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function normalizeCardSvg(rawSvg) {
    if (!rawSvg || typeof rawSvg !== 'string' || !rawSvg.includes('<svg')) return rawSvg || '';
    return rawSvg.replace(/<svg\b([^>]*)>/i, (match, attrs) => {
      let viewBoxAttr = '';
      if (!/\bviewBox\s*=/i.test(attrs)) {
        const wMatch = attrs.match(/\bwidth\s*=\s*['"]?([0-9.]+)(?:px)?['"]?/i);
        const hMatch = attrs.match(/\bheight\s*=\s*['"]?([0-9.]+)(?:px)?['"]?/i);
        if (wMatch && hMatch) {
          viewBoxAttr = ` viewBox="0 0 ${wMatch[1]} ${hMatch[1]}"`;
        }
      }
      const cleaned = attrs
        .replace(/\bwidth\s*=\s*['"][^'"]*['"]/gi, '')
        .replace(/\bheight\s*=\s*['"][^'"]*['"]/gi, '');
      return `<svg ${cleaned}${viewBoxAttr} width="100%" height="100%" style="max-width:100%;max-height:100%;width:100%;height:100%;display:block;">`;
    });
  }

  function renderPubchemLink(rawSmiles, t) {
    if (!rawSmiles || typeof rawSmiles !== 'string') return '';
    const clean = rawSmiles.split(/\s+\|/)[0].trim();
    if (!clean || clean === '-') return '';
    const url = `https://pubchem.ncbi.nlm.nih.gov/#query=${encodeURIComponent(clean)}`;
    return `<a href="${url}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation();" style="color:var(--accent-blue); text-decoration:none; font-weight:600; font-size:11px; display:inline-flex; align-items:center; gap:2px;" title="${t('stage.compound.pubchemTip', '在 PubChem 中检索此结构')}">${t('stage.compound.pubchemLink', 'PubChem ↗')}</a>`;
  }

  const StageCompoundCard = {
    renderDiscreteCard(c, idx, options = {}) {
      const t = (k, fb) => (window.MRI18n ? window.MRI18n.t(k, fb) : fb);
      const isMolExtract = Boolean(options?.isMolExtract || window.app?.pipelineMode === 'mol_extract' || window.app?.currentSession?.mode === 'mol_extract');
      const copyIcon = window.MRIcons ? window.MRIcons.get('copy', { className: 'mr-icon mr-icon-xs', size: 12 }) : '📋';
      const zoomIcon = window.MRIcons ? window.MRIcons.get('maximize', { className: 'mr-icon mr-icon-xs', size: 12 }) : '🔍';

      const dispId = c.name || c.label || c.id || `Compound ${idx + 1}`;
      const subLabel = (c.label && c.label !== dispId && c.label !== c.id) ? c.label : '';
      const smiles = c.smiles || '';
      const formula = c.formula || '-';
      const mwStr = c.mw ? (typeof c.mw === 'number' ? c.mw.toFixed(2) : c.mw) : '-';
      const assays = Array.isArray(c.assays) ? c.assays : [];
      const suppTexts = Array.isArray(c.supplementary_texts) ? c.supplementary_texts.filter(x => !assays.includes(x)) : [];

      const rawSvg = c.svg_2d || c.svg || '';
      const svgContent = rawSvg ? normalizeCardSvg(rawSvg) : `
        <div style="color:var(--text-dim); font-size:12px; display:flex; align-items:center; justify-content:center; height:100%;">
          ${t('stage.compound.no2d', '暂无结构图')}
        </div>
      `;

      const propBadges = [];
      if (c.properties && typeof c.properties === 'object') {
        for (const [k, v] of Object.entries(c.properties)) {
          if (v !== undefined && v !== null && String(v).trim() !== '') {
            propBadges.push(`<span style="font-size:11px; background:rgba(16,185,129,0.12); color:#10b981; border:1px solid rgba(16,185,129,0.3); border-radius:4px; padding:1px 6px;" title="${escHtml(k)}: ${escHtml(v)}"><b>${escHtml(k)}:</b> ${escHtml(v)}</span>`);
          }
        }
      }

      const notesItems = [
        ...suppTexts.map(s => `<span style="font-size:11px; background:var(--bg-input); color:var(--text-main); border:1px solid var(--border-color); border-radius:4px; padding:1px 6px;"><b>${t('stage.compound.suppInfo', '补充:')}</b> ${escHtml(s)}</span>`),
        ...propBadges,
        ...assays.map(a => `<span style="font-size:11px; background:rgba(16,185,129,0.12); color:#10b981; border:1px solid rgba(16,185,129,0.3); border-radius:4px; padding:1px 6px;"><b>${t('stage.compound.assays', '活性:')}</b> ${escHtml(a)}</span>`),
      ];
      const assaysHtml = notesItems.length > 0
        ? `<div class="card-prop-row" style="margin-top:6px; display:flex; flex-wrap:wrap; gap:4px;">${notesItems.join('')}</div>`
        : '';

      return `
        <div class="compound-card discrete-card" id="compound-card-${escHtml(c.id)}" data-mol-id="${escHtml(c.id)}" data-type="discrete" data-detail-key="disc-${idx}">
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
              <span class="badge" style="font-size:11px; font-weight:700; background:rgba(59,130,246,0.15); color:var(--accent-blue); border:1px solid rgba(59,130,246,0.35); border-radius:4px; padding:1px 6px;">
                ${isMolExtract ? t('inspector.catMol', '分子结构', 'Molecule') : t('stage.compound.discreteComp', '独立化合物', 'Discrete Compound')}
              </span>
              <span style="font-size:14px; font-weight:700; color:var(--text-main);">${escHtml(dispId)}</span>
              ${subLabel ? `<span class="badge" style="font-size:11px; background:var(--bg-input); color:var(--text-muted); border:1px solid var(--border-color); border-radius:4px; padding:1px 5px;">${escHtml(subLabel)}</span>` : ''}
            </div>
            <div style="display:flex; gap:4px;">
              <button type="button" class="btn btn-outline-secondary btn-xs btn-open-compare" data-detail-key="disc-${idx}" title="${t('stage.compound.compareDetailBtn', '详情与原图对比')}" style="font-size:11px; padding:2px 6px;">
                ${t('stage.compound.detailShort', '详情对比')}
              </button>
              <button type="button" class="btn btn-outline-secondary btn-xs" onclick="window.StageCompoundMap && window.StageCompoundMap.focusMol('${escHtml(c.id)}')" title="${t('stage.compound.locateTip', '在全图缩略图中高亮定位此分子')}" style="font-size:11px; padding:2px 6px;">
                ${t('stage.compound.locate', '定位')}
              </button>
            </div>
          </div>

          <div class="compound-svg-container btn-open-compare" data-detail-key="disc-${idx}" onclick="window.app && window.app.showCompoundLightbox ? window.app.showCompoundLightbox(${idx}) : null" title="${t('stage.compound.clickToZoom', '点击查看详情与原图对比')}">
            <div style="width:100%; height:100%; display:flex; align-items:center; justify-content:center; padding:6px;">
              ${svgContent}
            </div>
            <span style="position:absolute; bottom:6px; right:6px; background:rgba(15,23,42,0.6); color:#ffffff; padding:2px 4px; border-radius:4px; font-size:10px; pointer-events:none;">
              ${zoomIcon}
            </span>
          </div>

          <div style="display:flex; flex-direction:column; gap:4px; font-size:12px;">
            <div style="display:flex; justify-content:space-between; align-items:center; color:var(--text-dim); font-size:11.5px; gap:6px; flex-wrap:wrap;">
              <span>${t('stage.compound.formula', '分子式:')} <b style="color:var(--text-main);">${escHtml(formula)}</b></span>
              <span>${t('stage.compound.mw', '式量:')} <b style="color:var(--text-main);">${escHtml(mwStr)}</b></span>
              ${renderPubchemLink(smiles, t)}
            </div>

            <div class="compound-code-chip">
              <code style="flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:11px; color:var(--accent-blue);" title="${escHtml(smiles)}">
                ${escHtml(smiles) || '-'}
              </code>
              ${smiles ? `<button type="button" class="btn-icon-copy" data-copy-text="${escHtml(smiles)}" onclick="navigator.clipboard.writeText(this.getAttribute('data-copy-text') || ''); window.app && window.app.showToast('${t('toast.copiedSmiles', '已复制 SMILES')}', 'success', 1000);" title="${t('stage.compound.copySmiles', '复制 SMILES')}">${copyIcon}</button>` : ''}
            </div>

            ${assaysHtml}
          </div>
        </div>
      `;
    },

    renderMarkushCard(ms, idx) {
      const t = (k, fb) => (window.MRI18n ? window.MRI18n.t(k, fb) : fb);
      const copyIcon = window.MRIcons ? window.MRIcons.get('copy', { className: 'mr-icon mr-icon-xs', size: 12 }) : '📋';

      const scaffoldId = ms.scaffold_id || `CORE_${idx + 1}`;
      const title = ms.name || ms.label || `${t('stage.compound.scaffoldCore', '马库什骨架')} (${scaffoldId})`;
      const scafLabel = (ms.label && ms.label !== title && ms.label !== scaffoldId) ? ms.label : '';
      const suppTexts = Array.isArray(ms.supplementary_texts) ? ms.supplementary_texts : [];
      const smiles = ms.smiles || '';
      const variations = Array.isArray(ms.variations) && ms.variations.length > 0 ? ms.variations : ['R'];
      const derivatives = Array.isArray(ms.derivatives) ? ms.derivatives : [];
      const derivCount = derivatives.length;

      const rawCoreSvg = ms.svg_2d || ms.svg || '';
      const coreSvg = rawCoreSvg ? normalizeCardSvg(rawCoreSvg) : `
        <div style="color:var(--text-dim); font-size:12px; display:flex; align-items:center; justify-content:center; height:100%;">
          ${t('stage.compound.no2d', '暂无骨架结构图')}
        </div>
      `;

      const subCardsHtml = derivatives.map((d, dIdx) => {
        const dId = d.id || `Deriv_${dIdx + 1}`;
        const dSmiles = d.expanded_smiles || d.smiles || '';
        const dFormula = d.formula || '-';
        const dMw = d.mw ? (typeof d.mw === 'number' ? d.mw.toFixed(2) : d.mw) : '-';

        let rTagsHtml = '';
        if (d.r_groups && typeof d.r_groups === 'object') {
          for (const [rk, rv] of Object.entries(d.r_groups)) {
            rTagsHtml += `<span style="font-size:11px; background:rgba(6,182,212,0.15); color:#0891b2; border:1px solid rgba(6,182,212,0.35); border-radius:4px; padding:1px 6px;"><b>${escHtml(rk)}:</b> ${escHtml(rv)}</span>`;
          }
        }
        if (d.undetermined_position) {
          rTagsHtml += `<span style="font-size:10.5px; background:rgba(245,158,11,0.14); color:#d97706; border:1px solid rgba(245,158,11,0.35); border-radius:4px; padding:1px 5px;" title="${t('stage.compound.undeterminedPosTip', '母核连接位点可变或表格未指定具体环位点')}">${t('stage.compound.undeterminedPos', '位点未定')}</span>`;
        }
        if (!rTagsHtml) rTagsHtml = `<span style="color:var(--text-dim); font-size:11px;">${t('stage.compound.noSubstituent', '基础未替换')}</span>`;

        let propTagsHtml = '';
        if (d.properties && typeof d.properties === 'object') {
          for (const [pk, pv] of Object.entries(d.properties)) {
            if (pv !== undefined && pv !== null && String(pv).trim() !== '') {
              propTagsHtml += `<span style="font-size:10.5px; background:rgba(16,185,129,0.12); color:#10b981; border:1px solid rgba(16,185,129,0.3); border-radius:4px; padding:1px 5px;" title="${escHtml(pk)}: ${escHtml(pv)}"><b>${escHtml(pk)}:</b> ${escHtml(pv)}</span>`;
            }
          }
        }

        const rawDSvg = d.svg_2d || d.svg || '';
        const dSvg = rawDSvg ? normalizeCardSvg(rawDSvg) : `<div style="color:var(--text-dim); font-size:11px;">-</div>`;

        return `
          <div class="derivative-sub-card btn-open-compare" data-detail-key="deriv-${idx}-${dIdx}" style="cursor:pointer;" title="${t('stage.compound.clickToZoom', '点击查看详情与原图对比')}">
            <div style="display:flex; justify-content:space-between; align-items:center; gap:4px; flex-wrap:wrap;">
              <span style="font-size:13px; font-weight:700; color:var(--accent-blue);">${escHtml(dId)}</span>
              <div style="display:flex; gap:3px; flex-wrap:wrap;">${rTagsHtml}</div>
            </div>

            <div class="compound-svg-container" style="height:175px;">
              <div style="width:100%; height:100%; display:flex; align-items:center; justify-content:center; padding:4px;">
                ${dSvg}
              </div>
            </div>

            <div style="font-size:11px; display:flex; flex-direction:column; gap:3px;">
              ${propTagsHtml ? `<div style="display:flex; gap:3px; flex-wrap:wrap; margin-bottom:2px;">${propTagsHtml}</div>` : ''}
              <div style="display:flex; justify-content:space-between; align-items:center; color:var(--text-dim); gap:4px; flex-wrap:wrap;">
                <span>${t('stage.compound.formula', '式:')} <b style="color:var(--text-main);">${escHtml(dFormula)}</b></span>
                <span>${t('stage.compound.mw', 'MW:')} <b style="color:var(--text-main);">${escHtml(dMw)}</b></span>
                ${renderPubchemLink(dSmiles, t)}
              </div>
              <div class="compound-code-chip" style="padding:2px 4px;">
                <code style="flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:var(--accent-blue);" title="${escHtml(dSmiles)}">
                  ${escHtml(dSmiles) || '-'}
                </code>
                ${dSmiles ? `<button type="button" class="btn-icon-copy" data-copy-text="${escHtml(dSmiles)}" onclick="event.stopPropagation(); navigator.clipboard.writeText(this.getAttribute('data-copy-text') || ''); window.app && window.app.showToast('${t('stage.compound.copyDerivSmiles', '已复制衍生 SMILES')}', 'success', 1000);" title="${t('stage.compound.copySmiles', '复制')}">${copyIcon}</button>` : ''}
              </div>
            </div>
          </div>
        `;
      }).join('');

      return `
        <div class="compound-card markush-card" id="compound-card-${escHtml(scaffoldId)}" data-mol-id="${escHtml(scaffoldId)}" data-type="markush">
          <div style="display:flex; flex-wrap:wrap; gap:24px; align-items:stretch; max-width:1080px;">
            <div class="compound-svg-container btn-open-compare" data-detail-key="scaf-${idx}" style="width:320px; min-width:260px; height:220px; max-width:100%; cursor:pointer; flex-shrink:0;" title="${t('stage.compound.clickToZoom', '点击查看母核详情与原图对比')}">
              <div style="width:100%; height:100%; display:flex; align-items:center; justify-content:center; padding:8px;">
                ${coreSvg}
              </div>
              <span style="position:absolute; top:6px; left:6px; font-size:10px; font-weight:700; background:rgba(168,85,247,0.85); color:#ffffff; border-radius:4px; padding:1px 6px;">
                ${t('stage.compound.scaffoldCore', '母核骨架')}
              </span>
            </div>

            <div style="flex:1; min-width:280px; max-width:700px; display:flex; flex-direction:column; justify-content:space-between; gap:10px; padding:2px 0;">
              <div>
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; flex-wrap:wrap; gap:8px;">
                  <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                    <span style="font-size:16px; font-weight:700; color:var(--text-main);">${escHtml(title)}</span>
                    ${scafLabel ? `<span class="badge" style="font-size:11.5px; background:var(--bg-input); color:var(--text-main); border:1px solid var(--border-color); border-radius:4px; padding:1px 7px;">${escHtml(scafLabel)}</span>` : ''}
                  </div>
                  <div style="display:flex; gap:6px;">
                    <button type="button" class="btn btn-outline-secondary btn-xs btn-open-compare" data-detail-key="scaf-${idx}">
                      ${t('stage.compound.detailShort', '详情对比')}
                    </button>
                    <button type="button" class="btn btn-outline-secondary btn-xs" onclick="window.StageCompoundMap && window.StageCompoundMap.focusMol('${escHtml(scaffoldId)}')" title="${t('stage.compound.locateScaffoldTip', '在全图缩略图中高亮定位此母核')}">
                      ${t('stage.compound.locateScaffold', '定位母核')}
                    </button>
                  </div>
                </div>

                <div style="display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px;">
                  <span class="badge" style="font-size:11px; background:rgba(168,85,247,0.12); color:#9333ea; border:1px solid rgba(168,85,247,0.3); border-radius:4px; padding:2px 8px;">
                    <b>${t('stage.compound.identifiedVariations', '识别变异点:')}</b> ${variations.map(escHtml).join(', ')}
                  </span>
                  <span class="badge" style="font-size:11px; background:rgba(245,158,11,0.12); color:#d97706; border:1px solid rgba(245,158,11,0.3); border-radius:4px; padding:2px 8px;">
                    <b>${t('stage.compound.verifiedDerivatives', '包含实测衍生物:')}</b> ${derivCount} ${t('stage.compound.items', '个')}
                  </span>
                </div>

                ${suppTexts.length > 0 ? `
                  <div style="display:flex; flex-wrap:wrap; gap:5px; margin-bottom:10px;">
                    ${suppTexts.map(s => `<span style="font-size:11.5px; background:var(--bg-input); color:var(--text-main); border:1px solid var(--border-color); border-radius:4px; padding:2px 8px;"><b>${t('stage.compound.suppInfo', '补充信息:')}</b> ${escHtml(s)}</span>`).join('')}
                  </div>
                ` : ''}

                <div style="display:flex; flex-direction:column; gap:4px; margin-bottom:8px;">
                  <span style="font-size:11px; color:var(--text-dim); font-weight:600;">CXSMILES:</span>
                  <div class="compound-code-chip">
                    <code style="flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:11px; color:var(--accent-blue);" title="${escHtml(smiles)}">
                      ${escHtml(smiles) || '-'}
                    </code>
                    ${smiles ? `<button type="button" class="btn-icon-copy" data-copy-text="${escHtml(smiles)}" onclick="navigator.clipboard.writeText(this.getAttribute('data-copy-text') || ''); window.app && window.app.showToast('${t('toast.copiedCoreSmiles', '已复制母核 SMILES')}', 'success', 1000);" title="${t('stage.compound.copySmiles', '复制')}">${copyIcon}</button>` : ''}
                  </div>
                </div>
              </div>

              <div style="display:flex; gap:8px; align-items:center; border-top:1px solid var(--border-color); padding-top:10px;">
                ${derivCount > 0 ? `
                  <button type="button" class="btn btn-primary btn-sm btn-toggle-markush-drawer" data-target="derivatives-panel-${scaffoldId}" style="display:flex; align-items:center; gap:6px;">
                    <span class="drawer-arrow">▼</span>
                    <span>${t('stage.compound.expandDerivatives', '展开衍生化合物')} (${derivCount})</span>
                  </button>
                ` : `
                  <span style="font-size:12px; color:var(--text-dim);">${t('stage.compound.noDerivativesHint', '文献中未检出下属取代基表格或衍生行')}</span>
                `}
              </div>
            </div>
          </div>

          ${derivCount > 0 ? `
            <div id="derivatives-panel-${scaffoldId}" class="markush-derivatives-panel" style="border-top:1px dashed var(--border-color); padding-top:12px;">
              <div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(280px, 1fr)); gap:14px;">
                ${subCardsHtml}
              </div>
            </div>
          ` : ''}
        </div>
      `;
    }
  };

  window.StageCompoundCard = StageCompoundCard;
})(window);
