/**
 * MarkushReco Pipeline Annotator - App: Task Tree & Progress Synchronization
 * Manages task tree, delete/select/switch task, debounced updates, and progress aggregation.
 */
(function (window) {
  'use strict';

  const AppTaskSync = {
    _treeRenderTimer: null,
    _taskListRefreshTimer: null,
    _progSummaryTimer: null,
    _lastUserTreeInteractTime: 0,
    _userHoveringTree: false,

    scheduleRenderTaskTree(delay = 350) {
      if (this._treeRenderTimer) clearTimeout(this._treeRenderTimer);
      const checkAndRun = () => {
        const now = Date.now();
        if (this._userHoveringTree || (now - (this._lastUserTreeInteractTime || 0) < 1200)) {
          this._treeRenderTimer = setTimeout(checkAndRun, 500);
          return;
        }
        this._treeRenderTimer = null;
        this.renderTaskTree();
        this.scheduleUpdateProgressSummary(200);
      };
      this._treeRenderTimer = setTimeout(checkAndRun, Math.max(delay, 250));
    },

    scheduleRefreshTaskList(delay = 500) {
      if (this._taskListRefreshTimer) clearTimeout(this._taskListRefreshTimer);
      this._taskListRefreshTimer = setTimeout(() => {
        this._taskListRefreshTimer = null;
        this.refreshTaskList();
      }, delay);
    },

    scheduleUpdateProgressSummary(delay = 300) {
      if (this._progSummaryTimer) clearTimeout(this._progSummaryTimer);
      this._progSummaryTimer = setTimeout(() => {
        this._progSummaryTimer = null;
        this.updateProgressSummary();
      }, delay);
    },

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
      if (this.tasks.length > 0 && (this.currentTaskIndex < 0 || !this.currentTask) && typeof this.selectTask === 'function') {
        const awaitingIdx = this.tasks.findIndex((t) => t.status === 'awaiting_review');
        this.selectTask(awaitingIdx >= 0 ? awaitingIdx : 0);
      }
    },

    renderTaskTree() {
      const container = document.getElementById('task-tree-container');
      if (!container) return;
      const prevScrollTop = container.scrollTop;

      if (!container._interactBound) {
        container._interactBound = true;
        const markInteract = () => { this._lastUserTreeInteractTime = Date.now(); };
        container.addEventListener('mouseenter', () => { this._userHoveringTree = true; }, { passive: true });
        container.addEventListener('mouseleave', () => {
          this._userHoveringTree = false;
          this._lastUserTreeInteractTime = Date.now();
        }, { passive: true });
        container.addEventListener('mousedown', markInteract, { passive: true });
        container.addEventListener('click', markInteract, { passive: true });
      }

      if (this.el?.taskCountBadge) this.el.taskCountBadge.textContent = this.tasks.length;
      const filterVal = (document.getElementById('task-filter-input')?.value || '').trim().toLowerCase();

      if (window.TreeHierarchy && typeof window.TreeHierarchy.render === 'function') {
        window.TreeHierarchy.render(this, container, filterVal);
      }
      container.scrollTop = prevScrollTop;
    },

    async archiveTask(taskId, isArchived) {
      try {
        await API.archiveTask(taskId, isArchived);
        const task = this.tasks.find(t => t.id === taskId);
        if (task) task.is_archived = isArchived;
        this.renderTaskTree();
        const curTask = this.getCurrentTask();
        if (curTask && curTask.id === taskId && this.currentStage === 'separator') {
          const sepData = await API.getStageData(taskId, 'separator').catch(() => null);
          if (sepData) this.renderSeparatorStage(sepData);
        }
        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        const msg = isArchived
          ? (window.MRI18n ? window.MRI18n.t('storageBox.toastArchived', '已移入收纳箱', 'Moved to storage box') : 'Moved to storage box')
          : (window.MRI18n ? window.MRI18n.t('storageBox.toastUnarchived', '已移出收纳箱并设为有用页面', 'Restored from storage box as active page') : 'Restored from storage box as active page');
        this.showToast(msg, 'success', 2000);
      } catch (err) {
        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        this.showToast(isEn ? `Failed to update storage box: ${err.message}` : `更新收纳箱状态失败: ${err.message}`, 'error', 3000);
      }
    },

    async deleteTask(taskId) {
      const task = this.tasks.find(t => t.id === taskId);
      const taskName = task ? task.image_name : taskId;
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (!confirm(isEn ? `Permanently remove and discard task [${taskName}]?` : `确定彻底移除并丢弃任务 [${taskName}]？`)) return;
      try {
        await API.deleteTask(taskId);
        this.showToast(isEn ? `Removed task [${taskName}]` : `已移除任务 [${taskName}]`, 'success', 2000);
        if (this.taskMolecules) delete this.taskMolecules[taskId];
        await this.refreshTaskList();
        if (this.tasks.length === 0) this.showWelcomeView();
        else if (this.currentTaskIndex >= this.tasks.length) this.selectTask(this.tasks.length - 1);
      } catch (err) {
        this.showToast(isEn ? `Failed to remove task: ${err.message}` : `移除任务失败: ${err.message}`, 'error', 3000);
      }
    },

    updateTaskPill(taskId, stageName, status) {
      const task = this.tasks.find((t) => t.id === taskId);
      if (!task) return;
      if (!task.stage_statuses) task.stage_statuses = {};
      task.stage_statuses[stageName] = status;
      const isDone = (s) => s === 'awaiting_review' || s === 'confirmed' || s === 'skipped';
      const mode = (this.pipelineMode || this.currentSession?.mode) || 'full';
      let coreStages;
      if (mode === 'mol_only') {
        coreStages = ['mol'];
      } else if (mode === 'mol_extract') {
        coreStages = ['separator', 'mol'];
      } else {
        const sessActive = this.currentSession?.active_stages || ['separator', 'mol', 'doc'];
        coreStages = sessActive.filter(s => s !== 'compound');
        if (coreStages.length === 0) coreStages = ['separator', 'mol', 'doc'];
      }
      if (coreStages.every(s => isDone(task.stage_statuses[s]))) {
        task.status = 'awaiting_review';
      } else if (status === 'running') {
        task.status = 'processing';
      }

      // 原位更新现有 DOM 节点状态小圆点，避免频繁销毁整个树结构
      try {
        const node = document.querySelector(`[data-task-id="${taskId}"]`);
        if (node && window.TreeHierarchy?.getStatusDotInfo) {
          const dot = node.querySelector('.tree-status-dot');
          if (dot) {
            const dotInfo = window.TreeHierarchy.getStatusDotInfo(task, this);
            dot.className = `tree-status-dot ${dotInfo.cls}`;
            dot.title = dotInfo.label;
          }
        }
      } catch (_) {}

      this.scheduleRenderTaskTree(500);
      this.updateStepTabs();
      this.scheduleUpdateProgressSummary(300);
    },

    updateProgressSummary() {
      const allTasks = this.tasks || [];
      const activeTasks = allTasks.filter(t => !t?.is_archived);
      const archivedTasks = allTasks.filter(t => t?.is_archived);
      const total = activeTasks.length;
      const counts = { confirmed: 0, predicted: 0, running: 0, awaiting: 0, rejected: 0, pending: 0 };
      activeTasks.forEach((t) => {
        const dot = window.TreeHierarchy?.getStatusDotInfo ? window.TreeHierarchy.getStatusDotInfo(t, this) : null;
        const cls = dot?.cls || '';
        if (cls.includes('confirmed') || cls.includes('approved')) counts.confirmed++;
        else if (cls.includes('predicted')) counts.predicted++;
        else if (cls.includes('running')) counts.running++;
        else if (cls.includes('awaiting')) counts.awaiting++;
        else if (cls.includes('rejected') || cls.includes('failed')) counts.rejected++;
        else counts.pending++;
      });
      const calcPct = (cnt) => (total === 0 ? 0 : Math.round((cnt / total) * 100));
      const tr = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, zh, en) : (en || zh));
      const textEl = document.getElementById('progress-stats-text') || document.getElementById('prog-text-ratio');
      const pctBadge = document.getElementById('progress-pct-badge') || document.getElementById('prog-badge-pct');
      const archivedEl = document.getElementById('progress-archived-text') || document.getElementById('prog-archived-count');

      const segKeys = [
        ['approved', counts.confirmed, 'prog.approved', '已复核', 'Approved'],
        ['predicted', counts.predicted, 'prog.predicted', '预测完毕', 'Predicted'],
        ['running', counts.running, 'prog.running', '正在推理', 'Running'],
        ['awaiting', counts.awaiting, 'prog.awaiting', '待审查', 'Awaiting Review'],
        ['rejected', counts.rejected, 'prog.rejected', '需修正/失败', 'Rejected/Failed'],
        ['pending', counts.pending, 'prog.pending', '待处理', 'Pending'],
      ];
      segKeys.forEach(([name, cnt, k, zh, en]) => {
        const el = document.getElementById(`prog-seg-${name}`);
        if (el) {
          el.style.width = total === 0 ? '0%' : `${calcPct(cnt)}%`;
          el.title = `${tr(k, zh, en)}: ${cnt}`;
        }
      });

      const confirmedCount = counts.confirmed;
      const predictedCount = counts.predicted;
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (textEl) {
        if (predictedCount > 0 && confirmedCount < total) {
          textEl.textContent = isEn
            ? `${confirmedCount} / ${total} Approved (${confirmedCount + predictedCount} Predicted)`
            : `${confirmedCount} / ${total} 已复核 (已预测 ${confirmedCount + predictedCount})`;
        } else {
          textEl.textContent = isEn
            ? `${confirmedCount} / ${total} Completed`
            : `${confirmedCount} / ${total} 已复核`;
        }
      }
      if (pctBadge) {
        const reviewPct = total === 0 ? 0 : Math.round((confirmedCount / total) * 100);
        if (reviewPct === 0 && predictedCount > 0) {
          const predPct = Math.round(((confirmedCount + predictedCount) / total) * 100);
          pctBadge.textContent = `${predPct}%`;
          pctBadge.title = isEn ? `Prediction: ${predPct}%` : `预测完成度: ${predPct}%`;
          pctBadge.classList.add('badge-predicted');
        } else {
          pctBadge.textContent = `${reviewPct}%`;
          pctBadge.title = isEn ? `Review: ${reviewPct}%` : `复核完成度: ${reviewPct}%`;
          pctBadge.classList.remove('badge-predicted');
        }
      }

      if (archivedEl) {
        if (archivedTasks.length > 0) {
          archivedEl.textContent = `(+${archivedTasks.length} ${tr('prog.archived', '收纳页', 'archived')})`;
          archivedEl.style.display = 'inline';
        } else {
          archivedEl.style.display = 'none';
        }
      }
    },

    getTaskReviewStatus(task) {
      const curTask = task || this.getCurrentTask();
      if (!curTask) return 'pending_review';
      if (window.TreeHierarchy && typeof window.TreeHierarchy.getTaskReviewStatus === 'function') {
        return window.TreeHierarchy.getTaskReviewStatus(curTask);
      }
      return curTask.review_status || 'pending_review';
    },

    async updateTaskReviewStatus(reviewStatus, taskId = null) {
      const task = taskId ? (this.tasks || []).find(t => t.id === taskId) : this.getCurrentTask();
      if (!task || !reviewStatus) return;

      const normStatus = (reviewStatus === 'pending' || reviewStatus === 'pending_review') ? 'pending_review' : reviewStatus;
      task.review_status = normStatus;

      if (window.TreeHierarchy && typeof window.TreeHierarchy.setTaskReviewStatus === 'function') {
        window.TreeHierarchy.setTaskReviewStatus(this, task, normStatus);
      } else if (task.id && window.API && window.API.setTaskReviewStatus) {
        window.API.setTaskReviewStatus(task.id, normStatus).catch(() => {});
      }

      if (typeof this.updateTaskTreeStatusDot === 'function') {
        this.updateTaskTreeStatusDot(task.id);
      }

      this.updateProgressSummary();

      if (normStatus === 'approved') {
        const curStage = this.currentStage;
        if (curStage === 'mol' && this.molEditor && window.API && window.API.saveStageData) {
          const mols = this.molEditor.getMolecules ? this.molEditor.getMolecules() : (this.taskMolecules[task.id] || []);
          window.API.saveStageData(task.id, 'mol', { molecules: mols }).catch(() => {});
        } else if (curStage === 'doc' && this.docBoxEditor && window.API && window.API.saveStageData) {
          window.API.saveStageData(task.id, 'doc', { regions: this.docBoxEditor.getBoxes() }).catch(() => {});
        }
      }

      const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
      const t = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, zh, en) : (isEn ? en : zh));
      const msgMap = {
        pending_review: t('toast.revSetPending', '已设为「待审核」', 'Marked as Pending Review'),
        approved: t('toast.revSetApproved', '已设为「审核通过」', 'Marked as Approved'),
        rejected: t('toast.revSetRejected', '已设为「不通过 / 废弃」', 'Marked as Rejected')
      };
      if (typeof this.showToast === 'function') {
        this.showToast(msgMap[normStatus] || normStatus, normStatus === 'approved' ? 'success' : (normStatus === 'rejected' ? 'warning' : 'info'), 1500);
      }
    },

    selectTask(taskIndex, options = {}) {
      if (taskIndex < 0 || taskIndex >= this.tasks.length) return;
      const prevTaskId = this.currentTaskId;
      if (prevTaskId && prevTaskId !== this.tasks[taskIndex]?.id && window.API?.saveStageData) {
        if (this.currentStage === 'doc' && this.docBoxEditor?.getBoxes) {
          const boxes = this.docBoxEditor.getBoxes();
          if (boxes && boxes.length > 0) window.API.saveStageData(prevTaskId, 'doc', { regions: boxes }, false).catch(() => {});
        } else if (this.currentStage === 'separator' && this.sepBoxEditor?.getBoxes) {
          const boxes = this.sepBoxEditor.getBoxes();
          if (boxes && boxes.length > 0) window.API.saveStageData(prevTaskId, 'separator', { boxes }, false).catch(() => {});
        }
      }
      this.currentTaskIndex = taskIndex;
      const task = this.tasks[taskIndex];
      this.currentTaskId = task.id;
      this.currentTask = task;

      if (this.canvasEngine && typeof this.canvasEngine.clear === 'function') {
        this.canvasEngine.clear();
      }

      this.renderTaskTree();
      if (typeof this.updateTaskCounter === 'function') this.updateTaskCounter();
      this.updateBreadcrumbs();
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
              smiles: '', cxsmiles: '', atoms: [],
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
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (this.currentTaskIndex > 0) {
        this.selectTask(this.currentTaskIndex - 1);
        this.showToast(isEn ? `Switched to previous task: ${this.getCurrentTask()?.image_name}` : `切换至上一任务: ${this.getCurrentTask()?.image_name}`, 'info', 1800);
      } else {
        this.showToast(isEn ? 'Already at the first task' : '已是第一张待审图片', 'warning', 1800);
      }
    },

    nextTask() {
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (this.currentTaskIndex < this.tasks.length - 1) {
        this.selectTask(this.currentTaskIndex + 1);
        this.showToast(isEn ? `Switched to next task: ${this.getCurrentTask()?.image_name}` : `切换至下一任务: ${this.getCurrentTask()?.image_name}`, 'info', 1800);
      } else {
        this.showToast(isEn ? 'Already at the last task' : '已是最后一张待审图片', 'warning', 1800);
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
