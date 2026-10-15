/**
 * MarkushReco Pipeline Annotator - Dialog: Triage Wall (Batch Review)
 * 分流审查墙弹窗：按分子或任务粒度批量审查、高低置信度筛选、一键批量放行
 */
(function (window) {
  'use strict';
  const isEn = () => (window.MRI18n ? window.MRI18n.currentLang !== 'zh-CN' : true);
  const DialogTriageWall = {
    openTriageModal(stage) {
      if (!this.currentSession) { this.showToast(isEn() ? 'Please open or create an annotation session first' : '请先打开或创建一个标注会话', 'warning', 2000); return; }
      this.closeAllModals();
      const modal = document.getElementById('modal-triage-wall');
      if (!modal) return;
      modal.style.display = 'flex';
      const stageSelect = document.getElementById('triage-stage-select');
      if (stageSelect) {
        if (stage) stageSelect.value = stage;
        else if (this.currentStage && ['separator', 'mol', 'doc', 'compound'].includes(this.currentStage)) stageSelect.value = this.currentStage;
      }
      this.renderTriageGrid(stageSelect ? stageSelect.value : (stage || 'mol'));
    },
    closeTriageModal() {
      const modal = document.getElementById('modal-triage-wall');
      if (modal) modal.style.display = 'none';
    },
    async renderTriageGrid(stage = 'mol') {
      const grid = document.getElementById('triage-grid'), countBadge = document.getElementById('triage-task-count');
      if (!grid) return;
      const t = (k, fb) => (window.MRI18n ? window.MRI18n.t(k, fb) : fb);
      grid.innerHTML = `<div style="grid-column:1/-1; text-align:center; padding:30px; color:var(--text-dim);"><span class="spinner"></span> ${t('common.loading', '正在加载批量审查数据...')}</div>`;
      const tasks = this.tasks || [];
      if (tasks.length === 0) {
        if (countBadge) countBadge.textContent = `0 ${t('common.items', '项')}`;
        grid.innerHTML = `<div style="grid-column:1/-1; text-align:center; padding:30px; color:var(--text-dim);">${t('modal.triage.empty', '当前会话无待审查任务')}</div>`;
        this.updateTriageSelectionCounts();
        return;
      }
      const renderMoleculeOverlayOnCanvas = (canvas, cropImgUrl, mol) => {
        if (window.StageMolTriage) window.StageMolTriage.renderMoleculeOverlayOnCanvas(canvas, cropImgUrl, mol);
      };
      if (stage === 'mol') {
        const cardItems = [];
        let itemIndex = 0;
        for (let tIdx = 0; tIdx < tasks.length; tIdx++) {
          const task = tasks[tIdx];
          let mols = this.taskMolecules?.[task.id];
          if (!mols || mols.length === 0) {
            const mStatus = task.stage_statuses?.[stage];
            if (mStatus === 'awaiting_review' || mStatus === 'confirmed') {
              try {
                const sData = await API.getStageData(task.id, 'mol').catch(() => null);
                mols = sData?.molecules || [];
              } catch (_) {}
            }
          }
          if (!mols || mols.length === 0) {
            cardItems.push({
              cardId: `${task.id}_none`, taskId: task.id, taskIdx: tIdx, molIdx: 0,
              taskName: task.image_name, molId: isEn() ? 'No Molecule' : '未提取分子', mol: null, score: 0.85,
              smiles: '', cropImgUrl: API.getImageUrl(task.image_path), valenceOk: true, idx: itemIndex++
            });
          } else {
            for (let mIdx = 0; mIdx < mols.length; mIdx++) {
              const m = mols[mIdx];
              let valenceOk = true;
              if (m.atoms && m.atoms.length > 0) {
                const vRes = await API.validateValence(m).catch(() => ({ valid: true }));
                valenceOk = vRes.valid !== false && (!vRes.invalid_atoms || vRes.invalid_atoms.length === 0);
              }
              const cropUrl = m.crop_path ? API.getImageUrl(m.crop_path) : API.getImageUrl(task.image_path);
              cardItems.push({
                cardId: `${task.id}_mol_${mIdx}`, taskId: task.id, taskIdx: tIdx, molIdx: mIdx,
                taskName: task.image_name, molId: m.mol_id || (`MOL_${mIdx}`), mol: m,
                score: m.score !== undefined ? m.score : 0.96, smiles: m.cxsmiles || m.smiles || '',
                cropImgUrl: cropUrl, valenceOk, idx: itemIndex++
              });
            }
          }
        }
        if (countBadge) countBadge.textContent = isEn() ? `${cardItems.length} molecules` : `${cardItems.length} 个分子`;

        grid.innerHTML = cardItems.map((item) => {
          const en = isEn();
          const isHigh = item.score >= 0.95, isMid = item.score >= 0.80 && item.score < 0.95;
          const badgeClass = isHigh ? 'badge-confidence-high' : (isMid ? 'badge-confidence-mid' : 'badge-confidence-low');
          const badgeText = en ? `Conf ${(item.score * 100).toFixed(0)}%` : `置信度 ${(item.score * 100).toFixed(0)}%`;
          const valenceBadge = item.valenceOk ? `<span class="badge-valence-ok">${en ? 'Valence OK' : '价键正常'}</span>` : `<span class="badge-valence-err">${en ? 'Valence Error' : '价键异常'}</span>`;
          const r = item.mol?.role || (item.mol?.is_scaffold ? 'scaffold' : 'general');
          const roleBadgeText = r === 'scaffold' ? (en ? '🏛️ Scaffold' : '🏛️ 骨架') : ((r === 'substituent' || r === 'substituent_fragment') ? (en ? '🌿 Sub' : '🌿 取代基') : (en ? '⚗️ General' : '⚗️ 一般'));
          const roleBadgeClass = r === 'scaffold' ? 'badge-role-scaffold' : ((r === 'substituent' || r === 'substituent_fragment') ? 'badge-role-substituent' : 'badge-role-general');
          const roleBadge = `<span class="brand-badge ${roleBadgeClass}" style="font-size:10px; padding:1px 5px;">${roleBadgeText}</span>`;
          const passIcon = window.MRIcons ? window.MRIcons.get('check', { class: 'mr-icon-xs' }) : '';
          const editIcon = window.MRIcons ? window.MRIcons.get('edit', { class: 'mr-icon-xs' }) : '';

          return `
            <div class="triage-card" data-card-id="${item.cardId}" data-task-id="${item.taskId}" data-mol-idx="${item.molIdx}" id="triage-card-${item.cardId}">
              <div class="triage-card-header">
                <label class="triage-chk-label" onclick="event.stopPropagation();"><input type="checkbox" class="triage-card-chk" data-card-id="${item.cardId}" data-task-id="${item.taskId}" data-mol-idx="${item.molIdx}" data-score="${item.score}" onchange="window.app.toggleTriageCardSelection('${item.cardId}', this.checked)"><span title="${item.taskName} - ${item.molId}">#${item.idx + 1} ${item.molId} <span style="font-size:10px; color:var(--text-dim); font-weight:normal;">(${item.taskName})</span></span></label>
                <div style="display:flex; align-items:center; gap:4px;">${roleBadge}${valenceBadge}<span class="${badgeClass}">${badgeText}</span></div>
              </div>
              <div class="triage-card-preview triage-overlay-wrap" onclick="window.app.toggleTriageCardSelection('${item.cardId}')"><canvas class="triage-overlay-canvas" id="triage-canvas-${item.cardId}"></canvas></div>
              <div class="triage-card-footer">
                ${item.smiles ? `<div class="triage-card-smiles font-mono" title="${item.smiles}">${item.smiles}</div>` : `<div class="triage-card-smiles" style="color:var(--text-dim);">${en ? 'No Structure' : '无分子结构'}</div>`}
                <div class="triage-card-actions">
                  <button type="button" class="btn btn-primary btn-xs btn-triage-pass" data-card-id="${item.cardId}" data-task-id="${item.taskId}" data-mol-idx="${item.molIdx}" title="${en ? 'Quick pass this molecule' : '快速通过该分子'}">${passIcon} ${en ? 'Quick Pass' : '快速通过'}</button>
                  <button type="button" class="btn btn-secondary btn-xs btn-triage-edit" data-card-id="${item.cardId}" data-task-id="${item.taskId}" data-task-index="${item.taskIdx}" data-mol-idx="${item.molIdx}" title="${en ? 'Open in 2D editor to refine' : '定位进入画布精修'}">${editIcon} ${en ? 'Refine' : '纠错精修'}</button>
                </div>
              </div>
            </div>`;
        }).join('');

        cardItems.forEach((item) => {
          const canvas = document.getElementById(`triage-canvas-${item.cardId}`);
          if (canvas) renderMoleculeOverlayOnCanvas(canvas, item.cropImgUrl, item.mol);
        });

        grid.querySelectorAll('.btn-triage-pass').forEach((btn) => {
          btn.addEventListener('click', (e) => {
            e.stopPropagation();
            const card = document.getElementById(`triage-card-${btn.dataset.cardId}`);
            if (card) { card.classList.add('passed'); const chk = card.querySelector('.triage-card-chk'); if (chk) chk.checked = true; }
            this.updateTriageSelectionCounts();
            this.showToast(isEn() ? 'Molecule approved' : '分子已审核标记通过', 'success', 1000);
          });
        });

        grid.querySelectorAll('.btn-triage-edit').forEach((btn) => {
          btn.addEventListener('click', (e) => {
            e.stopPropagation();
            const taskIndex = parseInt(btn.dataset.taskIndex, 10), molIdx = parseInt(btn.dataset.molIdx, 10);
            this.closeTriageModal();
            this.selectTask(taskIndex);
            this.switchStage('mol');
            setTimeout(() => {
              const mols = (this.currentStageData?.molecules || this.taskMolecules?.[this.getCurrentTask()?.id]) || [];
              this.selectMolecule(molIdx, mols);
              this.showToast(isEn() ? 'Navigated to 2D editor; use shortcuts to refine' : '已定位至分子结构纠错视图，可直接使用快捷键精修', 'info', 2000);
            }, 100);
          });
        });

        this.updateTriageSelectionCounts();
        return;
      }

      if (countBadge) countBadge.textContent = isEn() ? `${tasks.length} items` : `${tasks.length} 项`;
      const cardPromises = tasks.map(async (task, idx) => {
        let score = 0.98, smiles = '', cropImgUrl = API.getImageUrl(task.image_path), valenceOk = true;
        try {
          const sStatus = task.stage_statuses?.[stage];
          if (sStatus === 'awaiting_review' || sStatus === 'confirmed') {
            const sData = await API.getStageData(task.id, stage).catch(() => null);
            if (sData) {
              if (stage === 'separator') {
                const boxes = sData.boxes || [];
                score = boxes.length > 0 && boxes[0].score !== undefined ? boxes[0].score : 0.98;
                smiles = isEn() ? `Detected ${boxes.length} ROIs` : `检测到 ${boxes.length} 个分子区域`;
              } else if (stage === 'compound') {
                const comps = sData.compounds || [];
                score = 0.99;
                smiles = comps.length > 0 ? (comps[0].expanded_smiles || comps[0].name || '') : (isEn() ? 'No expanded compounds' : '无展开化合物');
              } else {
                score = 0.95;
                smiles = sData.full_text ? sData.full_text.slice(0, 30) + '...' : (isEn() ? 'Text Content' : '文本内容');
              }
            }
          }
        } catch (_) {}
        return { task, idx, score, smiles, cropImgUrl, valenceOk };
      });

      const cardDataList = await Promise.all(cardPromises);
      grid.innerHTML = cardDataList.map((item) => {
        const isHigh = item.score >= 0.95, isMid = item.score >= 0.80 && item.score < 0.95;
        const badgeClass = isHigh ? 'badge-confidence-high' : (isMid ? 'badge-confidence-mid' : 'badge-confidence-low');
        const badgeText = isEn() ? `Conf ${(item.score * 100).toFixed(0)}%` : `置信度 ${(item.score * 100).toFixed(0)}%`;
        const passIcon = window.MRIcons ? window.MRIcons.get('check', { class: 'mr-icon-xs' }) : '';
        const editIcon = window.MRIcons ? window.MRIcons.get('edit', { class: 'mr-icon-xs' }) : '';

        return `
          <div class="triage-card" data-task-id="${item.task.id}" id="triage-card-${item.task.id}">
            <div class="triage-card-header">
              <label class="triage-chk-label" onclick="event.stopPropagation();"><input type="checkbox" class="triage-card-chk" data-task-id="${item.task.id}" data-score="${item.score}" onchange="window.app.toggleTriageCardSelection('${item.task.id}', this.checked)"><span>#${item.idx + 1} ${item.task.image_name}</span></label>
              <span class="${badgeClass}">${badgeText}</span>
            </div>
            <div class="triage-card-preview" onclick="window.app.toggleTriageCardSelection('${item.task.id}')"><img src="${item.cropImgUrl}" alt="Preview" onerror="this.style.display='none'"/></div>
            <div class="triage-card-footer">
              <div class="triage-badges-row"><span style="font-size:10px; color:var(--text-dim);">${item.task.status}</span></div>
              ${item.smiles ? `<div class="triage-card-smiles" title="${item.smiles}">${item.smiles}</div>` : ''}
              <div class="triage-card-actions">
                <button type="button" class="btn btn-primary btn-xs btn-triage-pass-task" data-task-id="${item.task.id}">${passIcon} ${isEn() ? 'Quick Pass' : '快速通过'}</button>
                <button type="button" class="btn btn-secondary btn-xs btn-triage-edit-task" data-task-index="${item.idx}">${editIcon} ${isEn() ? 'Refine' : '纠错精修'}</button>
              </div>
            </div>
          </div>`;
      }).join('');

      grid.querySelectorAll('.btn-triage-pass-task').forEach((btn) => {
        btn.addEventListener('click', (e) => {
          e.stopPropagation();
          const card = document.getElementById(`triage-card-${btn.dataset.taskId}`);
          if (card) { card.classList.add('passed'); const chk = card.querySelector('.triage-card-chk'); if (chk) chk.checked = true; }
          this.updateTriageSelectionCounts();
          this.showToast(isEn() ? 'Task approved' : '任务已标记通过', 'success', 1000);
        });
      });

      grid.querySelectorAll('.btn-triage-edit-task').forEach((btn) => {
        btn.addEventListener('click', (e) => {
          e.stopPropagation();
          this.closeTriageModal();
          this.selectTask(parseInt(btn.dataset.taskIndex, 10));
          this.switchStage(stage);
        });
      });

      this.updateTriageSelectionCounts();
    },

    toggleTriageCardSelection(cardOrTaskId, forceState) {
      const card = document.getElementById(`triage-card-${cardOrTaskId}`);
      const chk = card?.querySelector('.triage-card-chk');
      if (!chk) return;
      chk.checked = (forceState !== undefined) ? forceState : !chk.checked;
      card.classList.toggle('selected', chk.checked);
      this.updateTriageSelectionCounts();
    },

    selectHighConfidenceTriage() {
      document.querySelectorAll('#triage-grid .triage-card-chk').forEach((chk) => {
        const shouldSelect = parseFloat(chk.dataset.score || 0) >= 0.95;
        chk.checked = shouldSelect;
        chk.closest('.triage-card')?.classList.toggle('selected', shouldSelect);
      });
      this.updateTriageSelectionCounts();
      this.showToast(isEn() ? 'Selected all high confidence (≥0.95) items' : '已选中所有高置信度 (≥0.95) 项', 'info', 1500);
    },

    selectAllTriage(selected = true) {
      document.querySelectorAll('#triage-grid .triage-card-chk').forEach((chk) => {
        chk.checked = selected;
        chk.closest('.triage-card')?.classList.toggle('selected', selected);
      });
      this.updateTriageSelectionCounts();
    },

    updateTriageSelectionCounts() {
      const count = document.querySelectorAll('#triage-grid .triage-card-chk:checked').length;
      const selLabel = document.getElementById('triage-selection-count');
      const confirmBtnSpan = document.getElementById('triage-confirm-count');
      const t = (k, fb) => (window.MRI18n ? window.MRI18n.t(k, fb) : fb);
      if (selLabel) selLabel.textContent = `${t('common.selected', '已选')} ${count} ${t('common.items', '项')}`;
      if (confirmBtnSpan) confirmBtnSpan.textContent = String(count);
    },

    async batchConfirmTriage() {
      if (!this.currentSession) return;
      const checkedBoxes = Array.from(document.querySelectorAll('#triage-grid .triage-card-chk:checked'));
      const taskIds = Array.from(new Set(checkedBoxes.map(chk => chk.dataset.taskId).filter(Boolean)));
      if (taskIds.length === 0) { this.showToast(isEn() ? 'Please select triage cards to approve' : '请先勾选需要批准放行的审查卡片', 'warning', 2000); return; }

      const stageSelect = document.getElementById('triage-stage-select');
      const stage = stageSelect ? stageSelect.value : (this.currentStage || 'mol');
      try {
        this.showToast(isEn() ? `Approving ${taskIds.length} tasks...` : `正在批量批准 ${taskIds.length} 个任务...`, 'info', 1500);
        const res = await API.batchConfirm(this.currentSession.id, taskIds, stage);
        this.showToast(isEn() ? `Approved and released ${res.confirmed_tasks || taskIds.length} tasks!` : `已批量批准并释放 ${res.confirmed_tasks || taskIds.length} 个任务至下一阶段！`, 'success', 3000);
        await this.refreshTaskList();
        this.closeTriageModal();
      } catch (err) {
        this.showToast(isEn() ? `Batch approval failed: ${err.message}` : `批量批准失败: ${err.message}`, 'error', 3000);
      }
    },

    async batchPassAllTriage() {
      if (!this.currentSession) return;
      const stageSelect = document.getElementById('triage-stage-select');
      const stage = stageSelect ? stageSelect.value : (this.currentStage || 'mol');
      const allTasks = this.tasks || [];
      const taskIds = allTasks.map(t => t.id);
      if (taskIds.length === 0) { this.showToast(isEn() ? 'No tasks available' : '当前无可用任务', 'warning', 1500); return; }

      try {
        this.showToast(isEn() ? `Passing all ${taskIds.length} tasks...` : `正在一键通过所有 ${taskIds.length} 个任务...`, 'info', 1500);
        const res = await API.batchConfirm(this.currentSession.id, taskIds, stage);
        this.showToast(isEn() ? `Passed and released ${res.confirmed_tasks || taskIds.length} tasks!` : `已一键全部通过并释放 ${res.confirmed_tasks || taskIds.length} 个任务至下一阶段！`, 'success', 3000);
        await this.refreshTaskList();
        this.closeTriageModal();
      } catch (err) {
        this.showToast(isEn() ? `Pass all failed: ${err.message}` : `一键通过失败: ${err.message}`, 'error', 3000);
      }
    }
  };
  window.DialogTriageWall = DialogTriageWall;
})(window);
