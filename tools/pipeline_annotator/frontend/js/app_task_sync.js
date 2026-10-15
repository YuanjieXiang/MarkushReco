/**
 * MarkushReco Pipeline Annotator - App: Task Tree & Progress Synchronization
 * 管理左侧任务目录树、扁平单分子模式、删除任务、任务选定、切换与进度汇总统计
 */
(function (window) {
  'use strict';

  const AppTaskSync = {
    async refreshTaskList() {
      if (!this.currentSession) return;
      try {
        const [tasks, tree] = await Promise.all([
          API.getTasks(this.currentSession.id),
          API.getSessionTree(this.currentSession.id).catch(() => null),
        ]);
        this.tasks = tasks || [];
        if (tree) this.sessionTree = tree;
      } catch (err) {
        console.warn('refreshTaskList failed:', err);
      }
      this.renderTaskTree();
      this.updateProgressSummary();
    },

    renderTaskTree() {
      const container = document.getElementById('task-tree-container');
      if (!container) return;

      if (this.el?.taskCountBadge) this.el.taskCountBadge.textContent = this.tasks.length;
      const filterVal = (document.getElementById('task-filter-input')?.value || '').trim().toLowerCase();

      if (window.TreeHierarchy && typeof window.TreeHierarchy.render === 'function') {
        window.TreeHierarchy.render(this, container, filterVal);
      }
    },

    async archiveTask(taskId, isArchived) {
      try {
        await API.archiveTask(taskId, isArchived);
        const task = this.tasks.find(t => t.id === taskId);
        if (task) {
          task.is_archived = isArchived;
        }
        this.renderTaskTree();
        const curTask = this.getCurrentTask();
        if (curTask && curTask.id === taskId && this.currentStage === 'separator') {
          const sepData = await API.getStageData(taskId, 'separator').catch(() => null);
          if (sepData) this.renderSeparatorStage(sepData);
        }
        const msg = isArchived
          ? (window.MRI18n ? window.MRI18n.t('storageBox.toastArchived', '已移入收纳箱') : '已移入收纳箱')
          : (window.MRI18n ? window.MRI18n.t('storageBox.toastUnarchived', '已移出收纳箱并设为有用页面') : '已移出收纳箱并设为有用页面');
        this.showToast(msg, 'success', 2000);
      } catch (err) {
        this.showToast(`更新收纳箱状态失败: ${err.message}`, 'error', 3000);
      }
    },

    async deleteTask(taskId) {
      const task = this.tasks.find(t => t.id === taskId);
      const taskName = task ? task.image_name : taskId;
      if (!confirm(`确定彻底移除并丢弃任务 [${taskName}]？`)) return;
      try {
        await API.deleteTask(taskId);
        this.showToast(`已移除任务 [${taskName}]`, 'success', 2000);
        if (this.taskMolecules) delete this.taskMolecules[taskId];
        await this.refreshTaskList();
        if (this.tasks.length === 0) this.showWelcomeView();
        else if (this.currentTaskIndex >= this.tasks.length) this.selectTask(this.tasks.length - 1);
      } catch (err) {
        this.showToast(`移除任务失败: ${err.message}`, 'error', 3000);
      }
    },

    updateTaskPill(taskId, stageName, status) {
      const task = this.tasks.find((t) => t.id === taskId);
      if (task) {
        if (!task.stage_statuses) task.stage_statuses = {};
        task.stage_statuses[stageName] = status;
        this.renderTaskTree();
        this.updateStepTabs();
        this.updateProgressSummary();
      }
    },

    updateProgressSummary() {
      const allTasks = this.tasks || [];
      const activeTasks = allTasks.filter(t => !t?.is_archived);
      const archivedTasks = allTasks.filter(t => t?.is_archived);
      const total = activeTasks.length;

      const fillApproved = document.getElementById('prog-seg-approved');
      const fillPredicted = document.getElementById('prog-seg-predicted');
      const fillRunning = document.getElementById('prog-seg-running');
      const fillAwaiting = document.getElementById('prog-seg-awaiting');
      const fillRejected = document.getElementById('prog-seg-rejected');
      const fillPending = document.getElementById('prog-seg-pending');
      const textEl = document.getElementById('progress-stats-text');
      const archivedEl = document.getElementById('progress-archived-text');
      const pctBadge = document.getElementById('progress-pct-badge');

      if (total === 0) {
        [fillApproved, fillPredicted, fillRunning, fillAwaiting, fillRejected, fillPending].forEach(el => {
          if (el) el.style.width = '0%';
        });
        if (textEl) textEl.textContent = '0 / 0';
        if (pctBadge) pctBadge.textContent = '0%';
        if (archivedEl) archivedEl.style.display = 'none';
        return;
      }

      const counts = { confirmed: 0, predicted: 0, running: 0, awaiting: 0, rejected: 0, pending: 0 };
      activeTasks.forEach(task => {
        const dotCls = window.TreeHierarchy?.getStatusDotClass
          ? window.TreeHierarchy.getStatusDotClass(task, this)
          : 'dot-pending';
        if (dotCls === 'dot-confirmed') counts.confirmed++;
        else if (dotCls === 'dot-predicted') counts.predicted++;
        else if (dotCls === 'dot-running') counts.running++;
        else if (dotCls === 'dot-awaiting') counts.awaiting++;
        else if (dotCls === 'dot-rejected' || dotCls === 'dot-failed') counts.rejected++;
        else counts.pending++;
      });

      const calcPct = (cnt) => ((cnt / total) * 100).toFixed(1);
      const isEn = Boolean(window.MRI18n && window.MRI18n.getLang && window.MRI18n.getLang() === 'en-US');
      const tr = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, isEn ? en : zh) : (isEn ? en : zh));

      if (fillApproved) {
        fillApproved.style.width = `${calcPct(counts.confirmed)}%`;
        fillApproved.title = `${tr('status.dotApproved', '审核通过', 'Approved')}: ${counts.confirmed}`;
      }
      if (fillPredicted) {
        fillPredicted.style.width = `${calcPct(counts.predicted)}%`;
        fillPredicted.title = `${tr('status.dotPredicted', '所有预测完成 (待审核)', 'Awaiting Review')}: ${counts.predicted}`;
      }
      if (fillRunning) {
        fillRunning.style.width = `${calcPct(counts.running)}%`;
        fillRunning.title = `${tr('status.dotRunning', '正在预测', 'Predicting')}: ${counts.running}`;
      }
      if (fillAwaiting) {
        fillAwaiting.style.width = `${calcPct(counts.awaiting)}%`;
        fillAwaiting.title = `${tr('status.dotAwaiting', '分子检测已预测 (待后续/待审核)', 'Molecule Detected (Awaiting)')}: ${counts.awaiting}`;
      }
      if (fillRejected) {
        fillRejected.style.width = `${calcPct(counts.rejected)}%`;
        fillRejected.title = `${tr('status.dotRejected', '废弃 / 不通过', 'Rejected / Discarded')}: ${counts.rejected}`;
      }
      if (fillPending) {
        fillPending.style.width = `${calcPct(counts.pending)}%`;
        fillPending.title = `${tr('status.dotPending', '未预测', 'Pending')}: ${counts.pending}`;
      }

      const overallPct = Math.round((counts.confirmed / total) * 100);
      if (pctBadge) pctBadge.textContent = `${overallPct}%`;

      const completedText = tr('common.completed', '已完成', 'Completed');
      if (textEl) textEl.textContent = `${counts.confirmed} / ${total} ${completedText}`;

      if (archivedEl) {
        if (archivedTasks.length > 0) {
          archivedEl.style.display = 'inline-block';
          archivedEl.textContent = `📦 ${archivedTasks.length} ${tr('status.archivedSummary', '已收纳', 'Archived')}`;
        } else {
          archivedEl.style.display = 'none';
        }
      }
    },

    getCurrentTask() {
      return (this.currentTaskIndex >= 0 && this.currentTaskIndex < this.tasks.length) ? this.tasks[this.currentTaskIndex] : null;
    },

    selectTask(index, options = {}) {
      const prevTask = this.getCurrentTask();
      const nextTask = (index >= 0 && index < this.tasks.length) ? this.tasks[index] : null;
      if (prevTask && nextTask && prevTask.id !== nextTask.id) {
        if (this._compoundDirtyTasks?.has(prevTask.id)) {
          this._compoundDirtyTasks.delete(prevTask.id);
          window.API?.precalcCompound?.(prevTask.id).catch(() => {});
        }
      }
      if (this.currentTaskIndex !== index) {
        this.destroyMolEditor();
        this.destroyBoxEditor();
        this.destroyDocBoxEditor();
        this.stageData = {};
        this.currentStageData = null;
        this.selectedMolIndex = 0;
      }
      this.currentTaskIndex = index;
      const task = this.getCurrentTask();
      if (!task) return;

      this.expandedTasks.add(task.id);
      this.renderTaskTree();
      this.updateBreadcrumbs();
      if (this.currentSession?.name && typeof this.updateSessionNameUI === 'function') {
        this.updateSessionNameUI(this.currentSession.name);
      }
      if (this.pipelineMode && typeof this.updateModeBadge === 'function') {
        this.updateModeBadge(this.pipelineMode);
      }

      this._isLoadingStageData = true;
      const metaEl = document.getElementById('footer-meta-text');
      if (metaEl) {
        const imgLabel = window.MRI18n ? window.MRI18n.t('common.image', '图像') : '图像';
        metaEl.textContent = `${imgLabel}: ${task.image_name} (${index + 1}/${this.tasks.length})`;
      }
      this.updateFooterStatus(task, this.currentStage);

      if (this.pipelineMode === 'mol_only') {
        this.switchStage('mol');
        return;
      }

      const molStatus = task.stage_statuses?.['mol'];
      const sepStatus = task.stage_statuses?.['separator'];
      if (molStatus === 'confirmed' || molStatus === 'awaiting_review') {
        if (!this.taskMolecules[task.id]) {
          API.getStageData(task.id, 'mol').then((res) => {
            if (res && res.molecules) {
              this.taskMolecules[task.id] = res.molecules;
              this.renderTaskTree();
              this.updateBreadcrumbs();
            }
          }).catch(() => {});
        }
      } else if (sepStatus === 'confirmed' || sepStatus === 'awaiting_review') {
        API.getStageData(task.id, 'separator').then((sepRes) => {
          if (sepRes && sepRes.boxes) {
            this.taskMolecules[task.id] = (sepRes.boxes || []).map((b, i) => ({
              mol_id: b.label || `MOL_${String(i).padStart(2, '0')}`,
              crop_path: b.crop_path || '',
              bbox: b.bbox || b.box,
              smiles: '',
              cxsmiles: '',
              atoms: [],
            }));
            this.renderTaskTree();
          }
        }).catch(() => {});
      } else {
        delete this.taskMolecules[task.id];
      }

      const revStatus = window.TreeHierarchy?.getTaskReviewStatus
        ? window.TreeHierarchy.getTaskReviewStatus(task)
        : (task.review_status || 'pending_review');
      const activeStages = this.currentSession?.active_stages || ['separator', 'mol', 'doc', 'compound'];
      if (options?.fromTreeClick && revStatus === 'approved' && activeStages.includes('compound')) {
        this.switchStage('compound');
        return;
      }

      this.switchStage('doc');
    },

    prevTask() {
      if (this.currentTaskIndex > 0) {
        this.selectTask(this.currentTaskIndex - 1);
        this.showToast(`切换至上一任务: ${this.getCurrentTask()?.image_name}`, 'info', 1800);
      } else {
        this.showToast('已是第一张待审图片', 'warning', 1800);
      }
    },

    nextTask() {
      if (this.currentTaskIndex < this.tasks.length - 1) {
        this.selectTask(this.currentTaskIndex + 1);
        this.showToast(`切换至下一任务: ${this.getCurrentTask()?.image_name}`, 'info', 1800);
      } else {
        this.showToast('已是最后一张待审图片', 'warning', 1800);
      }
    },

    scrollToTaskInTree(taskId) {
      if (!taskId) return;
      const el = document.querySelector(`.tree-folder[data-task-id="${taskId}"]`) || document.querySelector(`.task-flat-item[data-task-id="${taskId}"]`);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        el.classList.add('pulse-highlight');
        setTimeout(() => el.classList.remove('pulse-highlight'), 1000);
      }
    }
  };

  window.AppTaskSync = AppTaskSync;
})(window);
