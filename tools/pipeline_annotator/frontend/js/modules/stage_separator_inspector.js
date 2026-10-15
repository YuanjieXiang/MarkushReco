/**
 * MarkushReco Pipeline Annotator - Stage 1: Separator Inspector Module
 * Displays image base metadata by default and delegates selected bounding box
 * or multi-selection properties to UnifiedInspector for live CXSMILES & quick atom editing.
 */
(function (window) {
  'use strict';

  function t(key, zhFb, enFb) {
    const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
    const fb = isEn ? (enFb || zhFb) : zhFb;
    return window.MRI18n ? window.MRI18n.t(key, fb) : fb;
  }

  const StageSeparatorInspector = {
    renderDefault(container, task, data, boxEditor, onReRecognize) {
      if (!container) return;
      const dirtyBanner = window.UnifiedInspector ? window.UnifiedInspector.getDirtyBannerHtml(boxEditor, []) : '';
      container.innerHTML = `${dirtyBanner}<div class="sep-inspector-view" style="display:flex; flex-direction:column; gap:12px; padding:2px;"><div id="sep-default-base-card"></div></div>`;
      this.renderImageBaseCard(container.querySelector('#sep-default-base-card'), window.app, task, boxEditor);
      if (window.UnifiedInspector && typeof onReRecognize === 'function') window.UnifiedInspector.bindDirtyBanner(container, boxEditor, [], onReRecognize);
      if (window.InspectorDockManager) window.InspectorDockManager.bindSubAccordions(container);
    },

    renderImageBaseCard(container, app, task, boxEditor) {
      if (!container) return;
      const curTask = task || app?.getCurrentTask?.();
      const boxes = boxEditor?.getBoxes ? boxEditor.getBoxes() : (boxEditor?.boxes || []);
      const imgW = boxEditor?.image?.naturalWidth || boxEditor?.image?.width || '—';
      const imgH = boxEditor?.image?.naturalHeight || boxEditor?.image?.height || '—';
      const imageName = curTask?.image_name || '—';
      const pageLabel = curTask?.page_index ? `Page ${curTask.page_index}` : t('inspector.singlePage', '单页图像', 'Single Image');

      let molCnt = 0, txtCnt = 0, tblCnt = 0;
      boxes.forEach(b => {
        if (!b) return;
        const c = b.category || 'molecule';
        if (c === 'molecule' || c === 'mol') molCnt++;
        else if (c === 'table') tblCnt++;
        else txtCnt++;
      });

      const revStatus = window.TreeHierarchy?.getTaskReviewStatus ? window.TreeHierarchy.getTaskReviewStatus(curTask) : (curTask?.review_status || 'pending_review');
      const isInsideCard = container.closest('.inspector-card') && container.id !== 'sep-default-base-card';

      const innerContentHtml = `
        <div style="display:flex; flex-direction:column; gap:5px; font-size:12px; margin-bottom:8px;">
          <div style="display:flex; justify-content:space-between; gap:8px;">
            <span style="color:var(--text-muted);">${t('inspector.fileName', '文件名:', 'File Name:')}</span>
            <span class="font-mono" style="color:var(--text-main); font-weight:600; max-width:190px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${imageName}">${imageName}</span>
          </div>
          <div style="display:flex; justify-content:space-between; gap:8px;">
            <span style="color:var(--text-muted);">${t('inspector.imgSize', '图像尺寸:', 'Dimensions:')}</span>
            <span class="font-mono" style="color:var(--text-main); font-weight:600;">${imgW} × ${imgH} px</span>
          </div>
          <div style="display:flex; justify-content:space-between; gap:8px;">
            <span style="color:var(--text-muted);">${t('inspector.entitySummary', '实体统计:', 'Entities:')}</span>
            <span class="font-mono" style="color:var(--text-main);">
              ${(window.app?.pipelineMode === 'mol_extract' || window.app?.currentSession?.mode === 'mol_extract') ? `<b>${t('inspector.catMolShort', '分子', 'Mol')}</b> ${molCnt}` : `<b>${t('inspector.catMolShort', '分子', 'Mol')}</b> ${molCnt} · <b>${t('inspector.catTextShort', '文本', 'Txt')}</b> ${txtCnt} · <b>${t('inspector.catTableShort', '表格', 'Tbl')}</b> ${tblCnt}`}
            </span>
          </div>
        </div>
        <div style="border-top:1px solid var(--border-color); padding-top:8px;">
          <div style="font-size:12px; color:var(--text-muted); font-weight:600; margin-bottom:4px;">${t('inspector.reviewStatusLabel', '页面审核状态:', 'Page Review Status:')}</div>
          <div class="review-status-segment">
            <button type="button" class="review-status-btn ${revStatus === 'pending_review' ? 'active' : ''}" data-review="pending_review">${t('inspector.revPending', '待审核', 'Pending')}</button>
            <button type="button" class="review-status-btn ${revStatus === 'approved' ? 'active' : ''}" data-review="approved">${t('inspector.revApproved', '审核通过', 'Approved')}</button>
            <button type="button" class="review-status-btn ${revStatus === 'rejected' ? 'active' : ''}" data-review="rejected">${t('inspector.revRejected', '不通过', 'Rejected')}</button>
          </div>
        </div>
      `;

      if (isInsideCard) {
        container.innerHTML = innerContentHtml;
      } else {
        container.innerHTML = `
          <div class="inspector-card image-base-props-card inspector-sub-accordion" data-accordion-id="img-base-props" style="background:var(--bg-card); border:1px solid var(--border-color); border-radius:6px; overflow:hidden;">
            <div class="accordion-header" style="font-size:13px; font-weight:700; color:var(--text-main); padding:8px 10px; display:flex; align-items:center; justify-content:space-between; cursor:pointer;">
              <div style="display:flex; align-items:center; gap:6px;">
                <span class="accordion-arrow">▼</span>
                <span>${t('inspector.imgBaseTitle', '图像基础属性', 'Image Basic Properties')}</span>
              </div>
              <span class="font-mono" style="font-size:12px; font-weight:600; color:var(--accent-blue);">${pageLabel}</span>
            </div>
            <div class="accordion-body" style="padding:10px;">
              ${innerContentHtml}
            </div>
          </div>
        `;
      }

      container.querySelectorAll('.review-status-btn').forEach(btn => {
        btn.addEventListener('click', () => {
          const val = btn.getAttribute('data-review');
          if (!curTask || !val) return;
          const activeApp = app || window.app;
          window.TreeHierarchy?.setTaskReviewStatus?.(activeApp, curTask, val);
          container.querySelectorAll('.review-status-btn').forEach(b => b.classList.toggle('active', b === btn));
          if (val === 'approved' && activeApp?.docBoxEditor && window.API?.saveStageData) {
            window.API.saveStageData(curTask.id, 'doc', { regions: activeApp.docBoxEditor.getBoxes() }).catch(() => {});
          }
          const msgMap = { pending_review: t('toast.revSetPending', '已设为「待审核」', 'Marked as Pending Review'), approved: t('toast.revSetApproved', '已设为「审核通过」', 'Marked as Approved'), rejected: t('toast.revSetRejected', '已设为「不通过 / 废弃」', 'Marked as Rejected') };
          activeApp?.showToast?.(msgMap[val] || val, val === 'approved' ? 'success' : (val === 'rejected' ? 'warning' : 'info'), 1500);
        });
      });
      if (window.InspectorDockManager) window.InspectorDockManager.bindSubAccordions(container);
    },

    getEntityBasicPropsHtml(box, boxEditor) {
      if (!box) return '';
      const isLocked = Boolean(box.locked || (boxEditor?.isBoxLocked ? boxEditor.isBoxLocked(box) : boxEditor?.lockAllBoxes));
      const disAttr = isLocked ? 'disabled' : '';
      const rawCat = box.category || 'molecule';
      const cat = (rawCat === 'mol' || rawCat === 'molecule') ? 'molecule' : (rawCat === 'table' ? 'table' : 'text');
      const isTable = cat === 'table';
      const isMol = cat === 'molecule';

      let subOptionsHtml = '';
      if (isMol) {
        const curRole = box.role || (box.is_scaffold ? 'scaffold' : 'general');
        subOptionsHtml = `<option value="general" ${curRole === 'general' ? 'selected' : ''}>${t('inspector.attrMolGeneral', '普通结构 (General)', 'General Structure')}</option>
          <option value="scaffold" ${curRole === 'scaffold' ? 'selected' : ''}>${t('inspector.attrMolScaffold', '骨架结构 (Scaffold)', 'Scaffold Structure')}</option>
          <option value="substituent" ${(curRole === 'substituent' || curRole === 'substituent_fragment') ? 'selected' : ''}>${t('inspector.attrMolSub', '取代基结构 (Substituent)', 'Substituent Structure')}</option>`;
      } else if (!isTable) {
        const curTxtType = box.text_type || box.role || (box.is_caption ? 'label_text' : 'other_text');
        subOptionsHtml = `<option value="label_text" ${curTxtType === 'label_text' ? 'selected' : ''}>${t('inspector.attrTxtLabel', '标签文本 (Label)', 'Label Text')}</option>
          <option value="substituent_text" ${curTxtType === 'substituent_text' ? 'selected' : ''}>${t('inspector.attrTxtSub', '取代基文本 (Substituent)', 'Substituent Text')}</option>
          <option value="supplementary_text" ${curTxtType === 'supplementary_text' ? 'selected' : ''}>${t('inspector.attrTxtSupp', '补充信息文本 (Supplementary)', 'Supplementary Text')}</option>
          <option value="other_text" ${curTxtType === 'other_text' ? 'selected' : ''}>${t('inspector.attrTxtOther', '其它文本 (Text)', 'Other Text (Text)')}</option>`;
      }

      const bbox = (box.bbox || [0, 0, 0, 0]).map(v => Math.round(v));
      const actionHeaderHtml = !isMol ? `
        <div style="grid-column: 1 / -1; display:flex; justify-content:space-between; align-items:center; margin-bottom:2px; gap:6px; flex-wrap:wrap;">
          <span class="font-mono" style="font-size:11.5px; font-weight:600; color:var(--text-muted);">ID #${box.id ?? 0} [${bbox.join(', ')}]</span>
          <div style="display:flex; gap:4px; flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary btn-xs ${isLocked ? 'active' : ''}" id="btn-entity-box-lock">${isLocked ? t('inspector.unlockBox', '解锁', 'Unlock') : t('inspector.lockBox', '锁定', 'Lock')}</button>
            <button type="button" class="btn btn-secondary btn-xs" id="btn-entity-box-rerecognize" title="${t('inspector.reRecognizeBasicTip', '使用基础快速模式重新识别', 'Re-recognize with basic fast mode')}" ${disAttr}>${t('inspector.reRecognizeShort', '重识', 'Re-run')}</button>
            <button type="button" class="btn btn-secondary btn-xs" id="btn-entity-box-rerecognize-vlm" style="color:var(--accent-blue);" title="${t('inspector.reRecognizeVlmTip', '使用 MinerU VLM 视觉大模型重新识别', 'Re-recognize with MinerU VLM')}" ${disAttr}>${t('inspector.reRecognizeVlmShort', 'VLM重识', 'VLM')}</button>
            <button type="button" class="btn btn-secondary btn-xs" id="btn-entity-box-delete" style="color:var(--accent-red);" ${disAttr}>${t('common.delete', '删除', 'Delete')}</button>
          </div>
        </div>
      ` : '';

      const isMolExtract = window.app?.pipelineMode === 'mol_extract' || window.app?.currentSession?.mode === 'mol_extract';

      return `
        <div class="inspector-card inspector-sub-accordion" data-accordion-id="entity-base-props" style="background:var(--bg-card); border:1px solid var(--border-color); border-radius:6px; overflow:hidden; margin-bottom:8px;">
          <div class="accordion-header" style="display:flex; justify-content:space-between; align-items:center; padding:6px 10px; cursor:pointer;">
            <div style="display:flex; align-items:center; gap:6px;">
              <span class="accordion-arrow">▼</span>
              <span style="font-size:12px; font-weight:700; color:var(--text-main);">${t('inspector.basicPropsTitle', '基础属性', 'Basic Properties')}</span>
            </div>
            <span class="font-mono" style="font-size:11px; color:var(--text-dim);">${isMol ? 'Molecule' : (isTable ? 'Table' : 'Text')} #${box.id ?? 0}</span>
          </div>
          <div class="accordion-body" style="padding:8px 10px;">
            <div class="entity-basic-attrs-bar" style="display:grid; grid-template-columns:${(isTable || isMolExtract) ? '1fr' : '1fr 1fr'}; gap:6px;">
              ${actionHeaderHtml}
              <div>
                <label style="font-size:11.5px; font-weight:600; color:var(--text-muted); display:block; margin-bottom:3px;">${t('inspector.boxCategoryLabel', '检测框类型:', 'Box Category:')}</label>
                ${isMolExtract ? `
                <div style="font-size:12px; font-weight:600; color:var(--accent-blue); padding:3px 0;">${t('inspector.catMolFull', '分子结构 (Molecule)', 'Molecule Structure')}</div>
                ` : `
                <select id="entity-cat-select" class="form-select" style="width:100%; padding:3px 6px; font-size:12px;" ${disAttr}>
                  <option value="molecule" ${cat === 'molecule' ? 'selected' : ''}>${t('inspector.catMolFull', '分子结构 (Molecule)', 'Molecule Structure')}</option>
                  <option value="text" ${cat === 'text' ? 'selected' : ''}>${t('inspector.catTextFull', '文本 (Text)', 'Text')}</option>
                  <option value="table" ${cat === 'table' ? 'selected' : ''}>${t('inspector.catTableFull', '表格 (Table)', 'Table')}</option>
                </select>
                `}
              </div>
              <div id="entity-subattr-wrap" style="${(isTable || isMolExtract) ? 'display:none;' : ''}">
                <label style="font-size:11.5px; font-weight:600; color:var(--text-muted); display:block; margin-bottom:3px;">${t('inspector.boxSubAttrLabel', '具体属性标签:', 'Attribute Label:')}</label>
                <select id="entity-subattr-select" class="form-select" style="width:100%; padding:3px 6px; font-size:12px;" ${disAttr}>
                  ${subOptionsHtml}
                </select>
              </div>
            </div>
          </div>
        </div>
      `;
    },

    bindEntityBasicPropsEvents(container, box, boxEditor, app, onChanged, onReRecognize) {
      if (!container || !box) return;
      const catSel = container.querySelector('#entity-cat-select');
      const subSel = container.querySelector('#entity-subattr-select');
      const isLocked = () => Boolean(box.locked || (boxEditor?.isBoxLocked ? boxEditor.isBoxLocked(box) : boxEditor?.lockAllBoxes));
      const persistDoc = () => {
        const taskId = app?.getCurrentTask?.()?.id;
        if (taskId && app?.currentStage !== 'separator' && boxEditor?.getBoxes) {
          app.autoSaveStageIfEnabled?.(taskId, 'doc', { regions: boxEditor.getBoxes() });
        }
      };

      container.querySelector('#btn-entity-box-lock')?.addEventListener('click', () => {
        window.UnifiedWorkbench?.setEntityLock?.(app, box);
        onChanged?.(box, false);
      });
      container.querySelector('#btn-entity-box-rerecognize')?.addEventListener('click', () => {
        if (isLocked()) return;
        onReRecognize?.([box], { useVlm: false });
      });
      container.querySelector('#btn-entity-box-rerecognize-vlm')?.addEventListener('click', () => {
        if (isLocked()) return;
        onReRecognize?.([box], { useVlm: true });
      });
      container.querySelector('#btn-entity-box-delete')?.addEventListener('click', () => {
        if (isLocked()) return;
        const deleted = boxEditor?.deleteSelectedBoxes ? boxEditor.deleteSelectedBoxes() : (boxEditor?.deleteSelectedBox ? boxEditor.deleteSelectedBox() : 0);
        if (deleted > 0) { persistDoc(); onChanged?.(null, false); }
      });

      catSel?.addEventListener('change', (e) => {
        if (isLocked()) return;
        const nextCat = e.target.value;
        boxEditor?.pushHistory?.();
        box.category = nextCat;
        window.UnifiedWorkbench?.normalizeBoxCategoryLabel?.(box, nextCat);
        if (nextCat === 'molecule') {
          if (!['general', 'scaffold', 'substituent'].includes(box.role)) box.role = 'general';
          box.is_scaffold = (box.role === 'scaffold');
        } else if (nextCat === 'text') {
          if (!['label_text', 'substituent_text', 'supplementary_text', 'other_text'].includes(box.text_type)) box.text_type = 'other_text';
          box.role = box.text_type;
        } else if (nextCat === 'table') {
          delete box.text_type;
        }
        if (boxEditor?.syncBoxDirty) boxEditor.syncBoxDirty(box);
        else box.is_dirty = true;
        boxEditor?.render?.();
        persistDoc();
        onChanged?.(box, true);
      });

      subSel?.addEventListener('change', async (e) => {
        if (isLocked()) return;
        const val = e.target.value;
        const isMol = box.category === 'molecule' || box.category === 'mol';
        const taskId = app?.getCurrentTask?.()?.id;
        if (isMol) {
          box.role = val;
          box.is_scaffold = (val === 'scaffold');
          box.user_role_override = true;
          if (window.UnifiedInspector && app) {
            const { mol } = window.UnifiedInspector.findLinkedMolecule(box, app);
            if (mol) {
              mol.role = val;
              mol.is_scaffold = (val === 'scaffold');
              mol.user_role_override = true;
              const molList = app?.stageData?.mol?.molecules || app?.taskMolecules?.[taskId];
              if (taskId && Array.isArray(molList)) {
                app.autoSaveStageIfEnabled?.(taskId, 'mol', { molecules: molList });
              }
            }
          }
        } else {
          box.text_type = val;
          box.role = val;
          box.is_caption = (val === 'label_text');
          box.user_text_type_override = (val !== 'other_text');
          if (val === 'label_text') {
            const firstId = (Array.isArray(box.linked_mol_ids) && box.linked_mol_ids[0]) || box.linked_mol_id || null;
            box.linked_mol_id = firstId;
            box.linked_mol_ids = firstId ? [firstId] : [];
            if (firstId && Array.isArray(boxEditor?.boxes)) {
              boxEditor.boxes.forEach(other => {
                if (!other || other === box || other.id === box.id) return;
                const oType = other.text_type || other.role || (other.is_caption ? 'label_text' : 'other_text');
                if (other.category === 'text' && oType === 'label_text' && (other.linked_mol_id === firstId || (other.linked_mol_ids || []).includes(firstId))) {
                  other.linked_mol_id = null;
                  other.linked_mol_ids = [];
                }
              });
            }
          } else if (val === 'substituent_text') {
            await window.StageDocMarkush?.recalcStructuredMarkush?.(app, box, { useLlm: false, forceRule: true });
          }
        }
        if (boxEditor?.syncBoxDirty) boxEditor.syncBoxDirty(box);
        boxEditor?.render?.();
        persistDoc();
        onChanged?.(box, false);
      });
    },

    renderBoxSelected(container, box, task, boxEditor, onBoxUpdate, app, onReRecognize) {
      if (!container || !box || !window.UnifiedInspector) return;
      window.UnifiedInspector.renderMoleculeInspector(container, box, app, boxEditor, {
        onReRecognize: (boxes) => onReRecognize?.(boxes), onUpdate: (updatedBox) => onBoxUpdate?.(updatedBox),
        onDelete: () => onBoxUpdate?.(null), onDeselect: () => onBoxUpdate?.(null)
      });
    }
  };

  window.StageSeparatorInspector = StageSeparatorInspector;
})(window);
