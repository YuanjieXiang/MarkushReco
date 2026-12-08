/**
 * MarkushReco Pipeline Annotator - Stage 4: Compound Magnifier, Explorer Details & Comparison Modal
 * Provides interactive thumbnail preview, Explorer Details table, and side-by-side Original Crop vs 2D Structure comparison.
 */
(function (window) {
  'use strict';

  function tr(key, zhFb, enFb) {
    const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
    const fb = isEn ? (enFb || zhFb) : zhFb;
    return window.MRI18n ? window.MRI18n.t(key, fb) : fb;
  }

  function resolveOriginEvidence(item, parentScaffold, app) {
    const mols = app?.stageData?.mol?.molecules || app?.taskMolecules?.[app?.currentTaskId] || [];
    const sepBoxes = app?.stageData?.separator?.boxes || [];
    const targetId = item?.mol_id || item?.id || parentScaffold?.scaffold_id || parentScaffold?.id;
    const matchedMol = mols.find(m => m && (m.mol_id === targetId || m.id === targetId));
    const matchedSep = sepBoxes.find(b => b && (b.label === targetId || b.mol_id === targetId));
    const cropPath = item?.crop_path || parentScaffold?.crop_path || matchedMol?.crop_path || matchedSep?.crop_path || '';
    const hasBbox = (b) => Array.isArray(b) && b.length === 4 && b[2] > b[0];
    const bbox = hasBbox(item?.bbox) ? item.bbox : (hasBbox(parentScaffold?.bbox) ? parentScaffold.bbox : (matchedMol?.bbox || matchedSep?.bbox || null));
    const pageImgPath = app?.getCurrentTask?.()?.image_path || app?.stageData?.doc?.image_path || '';
    return { cropPath, bbox, pageImgPath, targetId };
  }

  function normalizeLargeSvg(rawSvg) {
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

  const StageCompoundMagnifier = {
    renderThumbnailHtml(cropPath, title, extraClass) {
      if (!cropPath) return '';
      const imgUrl = window.API ? window.API.getImageUrl(cropPath) : cropPath;
      const label = title || tr('stage.compound.origCrop', '原始切片', 'Original Crop');
      const cls = extraClass || '';
      return `
        <div class="crop-lens-thumb-wrap ${cls}" data-src="${imgUrl}" style="position:relative; display:inline-flex; flex-direction:column; align-items:center; background:var(--bg-input); border:1px solid var(--border-color); border-radius:6px; padding:4px; overflow:hidden; cursor:crosshair;">
          <div class="crop-lens-viewport" style="position:relative; width:130px; height:85px; background:#ffffff; border-radius:4px; display:flex; align-items:center; justify-content:center; overflow:hidden;">
            <img src="${imgUrl}" class="crop-thumb-img" alt="${label}" style="max-width:100%; max-height:100%; object-fit:contain; pointer-events:none;" />
            <div class="crop-lens-glass" style="display:none; position:absolute; width:64px; height:64px; border:2px solid var(--accent-blue); border-radius:50%; box-shadow:0 4px 12px rgba(0,0,0,0.25); pointer-events:none; z-index:10; background-repeat:no-repeat; background-color:#ffffff;"></div>
          </div>
          <div style="width:100%; display:flex; justify-content:space-between; align-items:center; margin-top:3px; padding:0 2px;">
            <span style="font-size:11px; color:var(--text-main); font-weight:600;">${label}</span>
            <span style="font-size:10px; color:var(--text-muted);">${tr('stage.compound.hoverZoom', '悬浮放大', 'Hover Zoom')}</span>
          </div>
        </div>
      `;
    },

    bindMagnifiers(container) {
      if (!container) return;
      container.querySelectorAll('.crop-lens-thumb-wrap').forEach((wrap) => {
        const viewport = wrap.querySelector('.crop-lens-viewport');
        const lens = wrap.querySelector('.crop-lens-glass');
        const src = wrap.getAttribute('data-src');
        if (!viewport || !lens || !src) return;
        lens.style.backgroundImage = `url("${src}")`;
        const z = 2.5;
        viewport.addEventListener('mouseenter', () => {
          lens.style.display = 'block';
          const r = viewport.getBoundingClientRect();
          lens.style.backgroundSize = `${r.width * z}px ${r.height * z}px`;
        });
        viewport.addEventListener('mousemove', (e) => {
          const r = viewport.getBoundingClientRect(), lw = lens.offsetWidth / 2, lh = lens.offsetHeight / 2;
          const x = Math.max(lw, Math.min(e.clientX - r.left, r.width - lw)), y = Math.max(lh, Math.min(e.clientY - r.top, r.height - lh));
          lens.style.left = `${x - lw}px`;
          lens.style.top = `${y - lh}px`;
          lens.style.backgroundPosition = `-${(x * z) - lw}px -${(y * z) - lh}px`;
        });
        viewport.addEventListener('mouseleave', () => { lens.style.display = 'none'; });
      });
    },

    renderDetailsTableView(markushList, discreteList) {
      const rows = [];
      (markushList || []).forEach((ms, mIdx) => {
        const scafId = ms.scaffold_id || `CORE_${mIdx + 1}`;
        rows.push({
          kind: 'scaffold', key: `scaf-${mIdx}`, id: ms.name || scafId,
          typeLabel: `${tr('stage.compound.scaffoldCore', '马库什母核', 'Markush Scaffold')}`,
          rGroups: (ms.variations || ['R']).join(', '), properties: '-', undeterminedPos: false,
          formula: ms.formula || '-', mw: ms.mw ? Number(ms.mw).toFixed(2) : '-',
          smiles: ms.smiles || '', svg: normalizeLargeSvg(ms.svg_2d || ms.svg || ''),
        });
        (ms.derivatives || []).forEach((d, dIdx) => {
          const rStr = d.r_groups ? Object.entries(d.r_groups).map(([k, v]) => `${k}=${v}`).join('; ') : '-';
          const pStr = d.properties && Object.keys(d.properties).length ? Object.entries(d.properties).map(([k, v]) => `${k}=${v}`).join('; ') : '-';
          rows.push({
            kind: 'derivative', key: `deriv-${mIdx}-${dIdx}`, id: d.name || d.id || `Deriv_${dIdx + 1}`,
            typeLabel: `↳ ${tr('stage.compound.derivativeOf', '衍生物', 'Derivative')} (${ms.name || scafId})`,
            rGroups: rStr, properties: pStr, undeterminedPos: !!d.undetermined_position,
            formula: d.formula || '-', mw: d.mw ? Number(d.mw).toFixed(2) : '-',
            smiles: d.expanded_smiles || d.smiles || '', svg: normalizeLargeSvg(d.svg_2d || d.svg || ''),
          });
        });
      });
      (discreteList || []).forEach((c, cIdx) => {
        const pStr = c.properties && Object.keys(c.properties).length ? Object.entries(c.properties).map(([k, v]) => `${k}=${v}`).join('; ') : (Array.isArray(c.assays) && c.assays.length ? c.assays.join('; ') : '-');
        rows.push({
          kind: 'discrete', key: `disc-${cIdx}`, id: c.name || c.label || c.id || `MOL_${cIdx + 1}`,
          typeLabel: `${tr('stage.compound.discreteComp', '独立化合物', 'Discrete')}`,
          rGroups: '-', properties: pStr, undeterminedPos: false,
          formula: c.formula || '-', mw: c.mw ? Number(c.mw).toFixed(2) : '-',
          smiles: c.smiles || '', svg: normalizeLargeSvg(c.svg_2d || c.svg || ''),
        });
      });
      if (rows.length === 0) return '';
      const trsHtml = rows.map(r => {
        const cleanSmiles = (r.smiles || '').split(/\s+\|/)[0].trim();
        const pubchemBtn = (cleanSmiles && cleanSmiles !== '-')
          ? `<a href="https://pubchem.ncbi.nlm.nih.gov/#query=${encodeURIComponent(cleanSmiles)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-xs" onclick="event.stopPropagation();" style="text-decoration:none; margin-right:4px;" title="${tr('stage.compound.pubchemTip', '在 PubChem 中检索此结构', 'Search in PubChem')}">PubChem ↗</a>`
          : '';
        const undetBadge = r.undeterminedPos
          ? ` <span style="font-size:10.5px; background:rgba(245,158,11,0.14); color:#d97706; border:1px solid rgba(245,158,11,0.35); border-radius:4px; padding:1px 5px;">${tr('stage.compound.undeterminedPos', '位点未定', 'Pos Undetermined')}</span>`
          : '';
        const propStyle = r.properties !== '-' ? 'color:#10b981; font-weight:600;' : 'color:var(--text-muted);';
        return `
        <tr class="compound-details-row" data-detail-key="${r.key}">
          <td style="width:96px;"><div style="width:84px; height:58px; background:#ffffff; border-radius:6px; border:1px solid var(--border-color); display:flex; align-items:center; justify-content:center; overflow:hidden; padding:2px;">${r.svg || '<span style="color:#94a3b8;font-size:10px;">-</span>'}</div></td>
          <td style="font-weight:700; color:var(--text-main);">${r.id}</td>
          <td><span class="badge" style="background:var(--bg-input); color:var(--text-main); border:1px solid var(--border-color); padding:2px 6px; border-radius:4px; font-size:11px;">${r.typeLabel}</span></td>
          <td class="font-mono" style="color:var(--accent-blue); font-size:12px;">${r.rGroups}${undetBadge}</td>
          <td class="font-mono" style="font-size:11.5px; max-width:180px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; ${propStyle}" title="${r.properties}">${r.properties}</td>
          <td style="white-space:nowrap;"><b>${r.formula}</b> <span style="color:var(--text-muted);">(${r.mw})</span></td>
          <td style="max-width:240px;"><code style="display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:var(--accent-blue); font-size:11.5px;" title="${r.smiles}">${r.smiles || '-'}</code></td>
          <td style="text-align:right; white-space:nowrap;">${pubchemBtn}<button type="button" class="btn btn-secondary btn-xs btn-open-compare" data-detail-key="${r.key}">${tr('stage.compound.compareDetailBtn', '详情与原图对比', 'Details & Original')}</button></td>
        </tr>`;
      }).join('');
      return `<div class="compound-details-table-wrap"><table class="compound-details-table"><thead><tr>
        <th>${tr('stage.compound.colPreview', '2D 结构', '2D Structure')}</th><th>${tr('stage.compound.colId', '代号 / 名称', 'ID / Label')}</th>
        <th>${tr('stage.compound.colType', '类别 / 归属母核', 'Type / Scaffold')}</th><th>${tr('stage.compound.colRGroups', 'R 基团取代', 'R-Groups')}</th>
        <th>${tr('stage.compound.colProperties', '属性 / 活性', 'Properties & Assays')}</th>
        <th>${tr('stage.compound.colFormulaMw', '分子式 (MW)', 'Formula (MW)')}</th><th>SMILES / CXSMILES</th>
        <th style="text-align:right;">${tr('stage.compound.colAction', '操作', 'Action')}</th>
      </tr></thead><tbody>${trsHtml}</tbody></table></div>`;
    },

    openCompoundCompareModal(item, parentScaffold, app) {
      if (!item) return;
      const activeApp = app || window.app;
      document.querySelectorAll('.compound-compare-backdrop').forEach(el => el.remove());

      const { cropPath, bbox, pageImgPath, targetId } = resolveOriginEvidence(item, parentScaffold, activeApp);
      const dispId = item.name || item.label || item.scaffold_id || item.id || 'Compound';
      const subLabel = (item.label && item.label !== dispId) ? item.label : '';
      const effSmiles = item.expanded_smiles || item.smiles || '';
      const cleanSmiles = effSmiles.split(/\s+\|/)[0].trim();
      const pubchemUrl = (cleanSmiles && cleanSmiles !== '-') ? `https://pubchem.ncbi.nlm.nih.gov/#query=${encodeURIComponent(cleanSmiles)}` : '';
      const formula = item.formula || '-';
      const mwStr = item.mw ? (typeof item.mw === 'number' ? item.mw.toFixed(2) : item.mw) : '-';
      const assaysList = Array.isArray(item.assays) ? item.assays : [];
      const suppList = Array.isArray(item.supplementary_texts)
        ? item.supplementary_texts
        : (Array.isArray(parentScaffold?.supplementary_texts) ? parentScaffold.supplementary_texts : []);
      const combinedNotes = [...new Set([...suppList, ...assaysList])].join(' · ') || '-';

      const rawSvg = item.svg_2d || item.svg || '';
      const svgContent = rawSvg
        ? normalizeLargeSvg(rawSvg)
        : `<div style="color:var(--text-muted); padding:24px; font-size:13px;">${tr('stage.compound.no2d', '暂无 2D 结构图', 'No 2D Structure')}</div>`;
      const rEntries = item.r_groups && typeof item.r_groups === 'object' ? Object.entries(item.r_groups) : [];
      let rBadges = rEntries.length > 0
        ? rEntries.map(([k, v]) => `<span class="font-mono" style="background:var(--bg-card); color:var(--accent-blue); border:1px solid var(--border-color); border-radius:4px; padding:2px 8px; font-size:12px;"><b>${k}</b> = ${v}</span>`).join(' ')
        : `<span style="color:var(--text-muted);">${tr('stage.compound.noSubstituent', '无 / 独立结构', 'None / Discrete')}</span>`;
      if (item.undetermined_position) {
        rBadges += ` <span style="font-size:11px; background:rgba(245,158,11,0.14); color:#d97706; border:1px solid rgba(245,158,11,0.35); border-radius:4px; padding:2px 6px;">${tr('stage.compound.undeterminedPos', '连接位点未定', 'Attachment Position Undetermined')}</span>`;
      }
      const propEntries = item.properties && typeof item.properties === 'object' ? Object.entries(item.properties) : [];
      const propBadges = propEntries.length > 0
        ? propEntries.map(([k, v]) => `<span class="font-mono" style="background:rgba(16,185,129,0.1); color:#10b981; border:1px solid rgba(16,185,129,0.3); border-radius:4px; padding:2px 8px; font-size:12px;"><b>${k}</b> = ${v}</span>`).join(' ')
        : '';

      const cropUrl = cropPath && window.API ? window.API.getImageUrl(cropPath) : '';
      const pageUrl = pageImgPath && window.API ? window.API.getImageUrl(pageImgPath) : '';

      const modal = document.createElement('div');
      modal.className = 'modal-backdrop compound-compare-backdrop';
      modal.style.cssText = 'position:fixed; inset:0; background:rgba(15, 23, 42, 0.52); display:flex; align-items:center; justify-content:center; z-index:9999; backdrop-filter:blur(4px);';
      modal.innerHTML = `
        <div class="compound-compare-modal" style="background:var(--bg-panel); color:var(--text-main); border:1px solid var(--border-color); border-radius:10px; width:1040px; max-width:95vw; max-height:90vh; display:flex; flex-direction:column; overflow:hidden; box-shadow:0 20px 48px rgba(0, 0, 0, 0.25);">
          <div style="padding:12px 18px; background:var(--bg-card); border-bottom:1px solid var(--border-color); display:flex; justify-content:space-between; align-items:center;">
            <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
              <span style="font-weight:700; font-size:15px; color:var(--text-main);">${dispId}</span>
              ${subLabel ? `<span class="badge" style="background:var(--bg-input); color:var(--text-main); border:1px solid var(--border-color); padding:2px 7px; border-radius:4px; font-size:12px;">${subLabel}</span>` : ''}
              <span class="badge" style="background:var(--bg-input); color:var(--accent-blue); border:1px solid var(--border-color); padding:2px 8px; border-radius:4px; font-size:12px; font-weight:600;">
                ${parentScaffold ? `${tr('stage.compound.derivativeOf', '马库什衍生物', 'Markush Derivative')} (${parentScaffold.name || parentScaffold.scaffold_id || 'Core'})` : tr('stage.compound.detailViewTitle', '结构详情与原图切片对比', 'Structure Details & Crop Comparison')}
              </span>
            </div>
            <button type="button" class="btn-close" style="background:none; border:none; color:var(--text-muted); font-size:22px; line-height:1; cursor:pointer;">×</button>
          </div>

          <div style="flex:1; overflow-y:auto; padding:16px 18px; display:flex; flex-direction:column; gap:14px;">
            <!-- Large Side-by-Side Comparison: Left = Original Crop Image, Right = 2D Rendered Structure SVG -->
            <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(380px, 1fr)); gap:16px;">
              <div style="display:flex; flex-direction:column; gap:8px; background:var(--bg-card); border:1px solid var(--border-color); border-radius:8px; padding:12px;">
                <div style="display:flex; justify-content:space-between; align-items:center;">
                  <span style="font-weight:700; font-size:13px; color:var(--text-main);">${tr('stage.compound.origCropLargeTitle', '原始图像切片 (Original Crop)', 'Original Crop Image')}</span>
                  ${bbox ? `<span class="font-mono" style="font-size:11.5px; color:var(--text-muted);">[${bbox.map(v => Math.round(v)).join(', ')}]</span>` : ''}
                </div>
                <div style="background:#ffffff; border:1px solid var(--border-color); border-radius:6px; height:360px; display:flex; align-items:center; justify-content:center; overflow:hidden; padding:12px;">
                  <canvas id="compare-page-context-canvas" width="460" height="336" style="max-width:100%; max-height:100%; object-fit:contain;"></canvas>
                </div>
              </div>

              <div style="display:flex; flex-direction:column; gap:8px; background:var(--bg-card); border:1px solid var(--border-color); border-radius:8px; padding:12px;">
                <div style="display:flex; justify-content:space-between; align-items:center;">
                  <span style="font-weight:700; font-size:13px; color:var(--text-main);">${tr('stage.compound.rendered2dLargeTitle', '2D 结构绘制图 (Rendered 2D SVG)', 'Rendered 2D Structure (SVG)')}</span>
                  <span class="font-mono" style="font-size:11.5px; color:var(--accent-blue); font-weight:600;">2D Vector</span>
                </div>
                <div class="compare-large-svg-wrap" style="background:#ffffff; border:1px solid var(--border-color); border-radius:6px; height:360px; display:flex; align-items:center; justify-content:center; overflow:hidden; padding:12px;">
                  ${svgContent}
                </div>
              </div>
            </div>

            <!-- Compact Chemical Metadata & SMILES Section -->
            <div style="background:var(--bg-card); border:1px solid var(--border-color); border-radius:8px; padding:12px 14px; display:flex; flex-direction:column; gap:10px; font-size:12.5px;">
              <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:10px; align-items:center;">
                <div><span style="color:var(--text-muted); font-weight:600;">${tr('stage.compound.formula', '分子式:', 'Formula:')}</span> <b style="color:var(--text-main);">${formula}</b></div>
                <div><span style="color:var(--text-muted); font-weight:600;">${tr('stage.compound.mw', '分子量:', 'MW:')}</span> <b style="color:var(--text-main);">${mwStr}</b></div>
                <div><span style="color:var(--text-muted); font-weight:600;">${tr('stage.compound.colRGroups', 'R 基团取代:', 'R-Groups:')}</span> <span style="display:inline-flex; flex-wrap:wrap; gap:4px; margin-left:4px;">${rBadges}</span></div>
                ${propBadges ? `<div><span style="color:var(--text-muted); font-weight:600;">${tr('stage.compound.colProperties', '属性/活性:', 'Properties & Assays:')}</span> <span style="display:inline-flex; flex-wrap:wrap; gap:4px; margin-left:4px;">${propBadges}</span></div>` : ''}
                ${pubchemUrl ? `<div><a href="${pubchemUrl}" target="_blank" rel="noopener noreferrer" style="color:var(--accent-blue); text-decoration:none; font-weight:600;">${tr('stage.compound.pubchemSearchBtn', '在 PubChem 中检索 ↗', 'Search in PubChem ↗')}</a></div>` : ''}
              </div>
              ${combinedNotes !== '-' ? `
                <div style="border-top:1px solid var(--border-color); padding-top:8px;">
                  <span style="color:var(--text-muted); font-weight:600;">${tr('stage.compound.suppAndAssays', '补充信息 / 生物活性:', 'Supplementary / Assays:')}</span>
                  <span style="color:var(--text-main); margin-left:6px;">${combinedNotes}</span>
                </div>
              ` : ''}
              <div style="border-top:1px solid var(--border-color); padding-top:8px;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
                  <span style="color:var(--text-muted); font-weight:600;">SMILES / CXSMILES:</span>
                  <div style="display:flex; gap:6px;">
                    ${pubchemUrl ? `<a href="${pubchemUrl}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-xs" style="text-decoration:none;">PubChem ↗</a>` : ''}
                    ${effSmiles ? `<button type="button" class="btn btn-secondary btn-xs" id="btn-compare-copy-smiles">${tr('stage.compound.copySmiles', '复制 SMILES', 'Copy SMILES')}</button>` : ''}
                  </div>
                </div>
                <code class="font-mono" style="display:block; background:var(--bg-input); border:1px solid var(--border-color); border-radius:6px; padding:7px 10px; color:var(--accent-blue); word-break:break-all; font-size:12px; max-height:60px; overflow-y:auto;">${effSmiles || '-'}</code>
              </div>
            </div>
          </div>

          <div style="padding:10px 18px; border-top:1px solid var(--border-color); background:var(--bg-card); display:flex; justify-content:space-between; align-items:center;">
            <span style="font-size:12px; color:var(--text-muted);">${tr('stage.compound.compareFooterHint', '提示: 点击右侧按钮可直接跳转回标注工作台选中对应区域框', 'Tip: Jump back to Annotation Workbench to inspect or edit this region')}</span>
            <div style="display:flex; gap:8px;">
              <button type="button" class="btn btn-secondary btn-sm" id="btn-compare-jump-workbench">${tr('stage.compound.jumpWorkbenchBtn', '在标注工作台中查看', 'View in Workbench')}</button>
              <button type="button" class="btn btn-primary btn-sm btn-close-compare">${tr('common.close', '关闭', 'Close')}</button>
            </div>
          </div>
        </div>
      `;

      const closeModal = () => modal.remove();
      modal.querySelectorAll('.btn-close, .btn-close-compare').forEach(b => b.addEventListener('click', closeModal));
      modal.addEventListener('click', (e) => { if (e.target === modal) closeModal(); });
      modal.querySelector('#btn-compare-copy-smiles')?.addEventListener('click', () => {
        navigator.clipboard.writeText(effSmiles).then(() => activeApp?.showToast?.(tr('toast.copiedSmiles', '已复制 SMILES', 'Copied SMILES'), 'success', 1200));
      });
      modal.querySelector('#btn-compare-jump-workbench')?.addEventListener('click', async () => {
        closeModal();
        if (activeApp && typeof activeApp.switchStage === 'function') {
          await activeApp.switchStage('doc');
          const ed = activeApp.docBoxEditor;
          if (ed && Array.isArray(ed.boxes)) {
            const match = ed.boxes.find(b => (targetId && (b.mol_id === targetId || b.label === targetId)) || (bbox && Array.isArray(b.bbox) && Math.abs(b.bbox[0] - bbox[0]) < 15 && Math.abs(b.bbox[1] - bbox[1]) < 15));
            if (match) ed.setSelectedBoxIds([match.id], true);
          }
        }
      });
      document.body.appendChild(modal);
      const renderCropToCanvas = (src, sx, sy, sw, sh) => {
        const cvs = modal.querySelector('#compare-page-context-canvas');
        if (!cvs) return;
        const im = new Image();
        im.onload = () => {
          const ctx = cvs.getContext('2d');
          ctx.fillStyle = '#ffffff';
          ctx.fillRect(0, 0, cvs.width, cvs.height);
          const bw = sw || im.width || 1, bh = sh || im.height || 1, sc = Math.min((cvs.width - 16) / bw, (cvs.height - 16) / bh);
          if (sw && sh) ctx.drawImage(im, sx, sy, sw, sh, (cvs.width - bw * sc) / 2, (cvs.height - bh * sc) / 2, bw * sc, bh * sc);
          else ctx.drawImage(im, (cvs.width - bw * sc) / 2, (cvs.height - bh * sc) / 2, bw * sc, bh * sc);
        };
        im.src = src;
      };
      if (cropUrl) renderCropToCanvas(cropUrl);
      else if (pageUrl && bbox?.length === 4) renderCropToCanvas(pageUrl, bbox[0], bbox[1], Math.max(10, bbox[2] - bbox[0]), Math.max(10, bbox[3] - bbox[1]));
    }
  };
  window.StageCompoundMagnifier = StageCompoundMagnifier;
})(window);
