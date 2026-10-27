/**
 * MarkushReco Pipeline Annotator - App: Stage Data Loader & Background Poll
 * Stage data asynchronous fetching, fallback rendering, floating canvas status overlay, and polling.
 */
(function (window) {
  'use strict';

  const AppStageData = {

    _showCanvasFloatingStatus(containerEl, message, isSuccess = false, progressPct = null, elapsedSec = null, isError = false) {
      let target = (containerEl && containerEl.querySelector) ? containerEl.querySelector('.canvas-container') : null;
      if (!target) target = document.querySelector('.stage-view:not([style*="display: none"]) .canvas-container');
      if (!target) return;

      let overlay = document.getElementById('canvas-floating-status');
      if (!overlay) {
        overlay = document.createElement('div');
        overlay.id = 'canvas-floating-status';
        overlay.innerHTML = `<div class="floating-status-header"><span class="floating-status-icon"></span><span class="floating-status-msg"></span><span class="loading-dots"><span>.</span><span>.</span><span>.</span></span></div>`;
        target.appendChild(overlay);
      }
      overlay.className = `canvas-floating-status ${isSuccess ? 'status-success' : (isError ? 'status-error' : '')}`.trim();

      const iconEl = overlay.querySelector('.floating-status-icon');
      const msgEl = overlay.querySelector('.floating-status-msg');
      const dotsEl = overlay.querySelector('.loading-dots');

      if (isSuccess) {
        if (iconEl && iconEl.dataset.state !== 'success') {
          iconEl.dataset.state = 'success';
          iconEl.innerHTML = window.MRIcons ? window.MRIcons.get('checkCircle', { class: 'mr-icon-sm' }) : '<span>✓</span>';
        }
        if (dotsEl) dotsEl.style.display = 'none';
      } else if (isError) {
        if (iconEl && iconEl.dataset.state !== 'error') {
          iconEl.dataset.state = 'error';
          iconEl.innerHTML = window.MRIcons ? window.MRIcons.get('xCircle', { class: 'mr-icon-sm' }) : '<span>✕</span>';
        }
        if (dotsEl) dotsEl.style.display = 'none';
      } else {
        if (iconEl && iconEl.dataset.state !== 'running') {
          iconEl.dataset.state = 'running';
          iconEl.innerHTML = '<span class="spinner-small" style="width:12px;height:12px;border-width:2px;"></span>';
        }
        if (dotsEl) dotsEl.style.display = 'inline-flex';
      }

      if (msgEl) msgEl.textContent = (message || '').replace(/\.{2,}$/, '');

      if (isSuccess || isError) {
        if (this._stopwatchTimer) { clearInterval(this._stopwatchTimer); this._stopwatchTimer = null; }
        const delay = isSuccess ? 1800 : 3000;
        setTimeout(() => {
          overlay.classList.add('fade-out');
          setTimeout(() => { if (overlay.parentNode) overlay.remove(); }, 350);
        }, delay);
      }
    },

    _startProgressTracker(stageName, containerEl) {
      if (this._stopwatchTimer) { clearInterval(this._stopwatchTimer); this._stopwatchTimer = null; }
      this._stageStartTime = Date.now();
      this._currentProgressPct = 8;
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      this._currentProgressMsg = isEn ? `Connected to compute scheduler, preparing stage [${stageName}]` : `已接入算力调度，准备执行阶段 [${stageName}]`;
      this._currentContainerEl = containerEl;
      this._showCanvasFloatingStatus(this._currentContainerEl, this._currentProgressMsg, false, this._currentProgressPct, null, false);
    },

    handleRealStageProgress(data) {
      if (!data) return;
      if (typeof data.progress === 'number') this._currentProgressPct = Math.max(this._currentProgressPct || 0, data.progress);
      if (data.message) this._currentProgressMsg = data.message;
      this._showCanvasFloatingStatus(this._currentContainerEl, this._currentProgressMsg, false, this._currentProgressPct, null, false);
    },

    _stopProgressTracker(successMessage = null, isSuccess = true) {
      if (this._stopwatchTimer) { clearInterval(this._stopwatchTimer); this._stopwatchTimer = null; }
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const defaultMsg = isSuccess ? (isEn ? '✅ Inference complete, ready' : '✅ 模型识别完成，已就绪') : (isEn ? '❌ Inference failed' : '❌ 模型推理失败');
      this._showCanvasFloatingStatus(null, successMessage || defaultMsg, isSuccess, isSuccess ? 100 : null, null, !isSuccess);
    },

    _startProgressEstimator(stageName, containerEl) { return this._startProgressTracker(stageName, containerEl); },
    _stopProgressEstimator(successMessage = null) { return this._stopProgressTracker(successMessage, true); },

    _hideCanvasFloatingStatus(immediate = true) {
      if (this._stopwatchTimer) { clearInterval(this._stopwatchTimer); this._stopwatchTimer = null; }
      const existing = document.getElementById('canvas-floating-status');
      if (existing) {
        if (immediate) existing.remove();
        else { existing.classList.add('fade-out'); setTimeout(() => { if (existing.parentNode) existing.remove(); }, 350); }
      }
    },

    _getStageContainer(stageName) {
      if (stageName === 'separator') return this.el?.stageSeparator;
      if (stageName === 'mol') return this.el?.stageMol;
      if (stageName === 'doc' || stageName === 'doc_layout' || stageName === 'doc_ocr') return this._getDocContainer?.(stageName) || null;
      if (stageName === 'compound') return this.el?.stageCompound;
      return null;
    },

    _showQueueFloatingStatus(containerEl, taskId, stageName, qStatus = {}) {
      if (this._stopwatchTimer) { clearInterval(this._stopwatchTimer); this._stopwatchTimer = null; }
      let target = (containerEl && containerEl.querySelector) ? containerEl.querySelector('.canvas-container') : null;
      if (!target) target = document.querySelector('.stage-view:not([style*="display: none"]) .canvas-container');
      if (!target) return;

      let overlay = document.getElementById('canvas-floating-status');
      if (!overlay) {
        overlay = document.createElement('div');
        overlay.id = 'canvas-floating-status';
        target.appendChild(overlay);
      }
      overlay.className = 'canvas-floating-status has-action';

      const isQueued = (qStatus.status === 'queued') || Boolean(qStatus.is_queued) || (Number(qStatus.queue_position) > 0);
      const isPreempt = qStatus.priority === 0;
      const queuePos = Number(qStatus.queue_position) || 0;
      const ahead = (typeof qStatus.ahead === 'number') ? qStatus.ahead : Math.max(0, queuePos - 1);

      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      let statusMsg = '';
      const isRunning = (qStatus.status === 'calculating') || (qStatus.status === 'processing') || Boolean(qStatus.is_running);
      if (isRunning) {
        statusMsg = isEn ? 'Deep inference in progress' : '正在深度推理中';
      } else if (!isQueued && queuePos <= 0) {
        statusMsg = (qStatus.total_queued > 0)
          ? (isEn ? `Waiting for inference (${qStatus.total_queued} tasks in queue)` : `等待推理 (当前队列共 ${qStatus.total_queued} 个任务)`)
          : (isEn ? 'Task registered, waiting for inference' : '任务已登记，等待推理');
      } else if (isPreempt) {
        statusMsg = isEn ? `Preempted to queue head (#${queuePos || 1}, waiting)` : `优先抢占队首 (第 ${queuePos || 1} 位，等待推理)`;
      } else if (ahead === 0) {
        statusMsg = isEn ? 'Queued (at queue head, starting soon)' : '排队中 (当前队首，即将开始执行)';
      } else {
        statusMsg = isEn ? `Queued (${ahead} task(s) ahead in queue)` : `排队中 (前面还有 ${ahead} 个任务待处理)`;
      }

      const actionHtml = isRunning
        ? `<span class="badge-preempt-active">⚙️ ${isEn ? 'Inferring...' : '正在推理中...'}</span>`
        : (!isPreempt
            ? `<button class="btn btn-xs btn-preempt-action" id="btn-preempt-queue" title="${isEn ? 'Recognize Now: Prioritize recognition for current page' : '立即识别：优先触发当前页面识别'}">${isEn ? 'Recognize Now' : '立即识别'}</button>`
            : `<span class="badge-preempt-active">✓ ${isEn ? 'Prioritized' : '已优先'}</span>`);

      overlay.innerHTML = `
        <div class="floating-status-header" style="justify-content:space-between; gap:10px;">
          <div style="display:flex; align-items:center; gap:8px; overflow:hidden;">
            <span class="floating-status-msg" style="font-weight:600;">${statusMsg}</span>
            <span class="loading-dots"><span>.</span><span>.</span><span>.</span></span>
          </div>
          ${actionHtml}
        </div>
      `;

      const btn = overlay.querySelector('#btn-preempt-queue');
      if (btn) {
        btn.addEventListener('click', async (e) => {
          e.stopPropagation();
          btn.disabled = true;
          btn.style.display = 'none';
          const spin = document.createElement('span');
          spin.className = 'badge-preempt-active';
          spin.textContent = isEn ? '⚙️ Scheduling inference...' : '⚙️ 正在调度推理...';
          btn.parentNode.appendChild(spin);
          try {
            const updated = await API.prioritizeTask(taskId, stageName);
            this.showToast(isEn ? 'Prioritized current task recognition, scheduling execution!' : '已优先触发当前任务识别，正在调度执行！', 'success', 2500);
            this._showQueueFloatingStatus(containerEl, taskId, stageName, updated);
          } catch (err) {
            this.showToast(isEn ? `Failed to trigger recognition: ${err.message}` : `触发识别失败: ${err.message}`, 'error', 3000);
            spin.remove();
            btn.style.display = '';
            btn.disabled = false;
          }
        });
      }
    },

    async showQueueStatus(taskId, stageName, container) {
      if (this._stopwatchTimer) { clearInterval(this._stopwatchTimer); this._stopwatchTimer = null; }
      try {
        const qStatus = await API.getTaskQueueStatus(taskId, stageName);
        if (qStatus && (qStatus.is_running || qStatus.status === 'running')) this._startProgressTracker(stageName, container);
        else this._showQueueFloatingStatus(container, taskId, stageName, qStatus);
      } catch (err) {
        this._showQueueFloatingStatus(container, taskId, stageName, { status: 'idle', queue_position: 0, ahead: 0, total_queued: 0 });
      }
    },

    handleQueueStatusUpdate(data) {
      if (!data) return;
      const curTask = this.getCurrentTask();
      if (!curTask || curTask.id !== data.task_id || data.stage !== this.currentStage) return;
      const container = this._getStageContainer(this.currentStage);
      if (data.status === 'running' || data.is_running) this._startProgressTracker(this.currentStage, container);
      else this._showQueueFloatingStatus(container, data.task_id, data.stage, data);
    },

    async loadStageData(taskId, stageName) {
      if (this._waitingPollTimer) { clearInterval(this._waitingPollTimer); this._waitingPollTimer = null; }
      this._isLoadingStageData = true;
      const task = this.getCurrentTask();
      this.updateFooterStatus(task, stageName);

      const active = this.currentSession ? this.currentSession.active_stages : ['separator', 'mol', 'doc', 'compound'];
      const annotStages = ['separator', 'mol', 'doc'].filter(s => active.includes(s));
      const checkStages = stageName === 'doc' ? annotStages : [stageName];
      if (checkStages.some(s => ['pending', 'running', 'invalidated'].includes(task?.stage_statuses?.[s]))) {
        try {
          const freshTask = await API.getTask(taskId);
          if (freshTask?.stage_statuses && task?.stage_statuses) Object.assign(task.stage_statuses, freshTask.stage_statuses);
        } catch (_) {}
      }

      if (stageName === 'doc' && typeof this.buildUnifiedWorkbenchData === 'function') {
        const unified = await this.buildUnifiedWorkbenchData(taskId);
        if (this.taskMolecules[taskId]?.length) this.renderTaskTree();
        const isArchived = Boolean(task?.is_archived);
        const unfinished = isArchived ? null : annotStages.find(s => ['pending', 'running', 'invalidated'].includes(task?.stage_statuses?.[s]));
        this._isLoadingStageData = false;
        if (unified.has_any_data || isArchived) {
          this.currentStageData = unified;
          if (!this.stageData) this.stageData = {};
          this.stageData.doc = unified;
          this._renderStageView('doc', unified);
          this.updateFooterStatus(task, 'doc');
          if (unfinished) {
            const container = this._getStageContainer('doc');
            if (annotStages.some(s => task?.stage_statuses?.[s] === 'running')) this._startProgressEstimator(unfinished, container);
            else this.showQueueStatus(taskId, unfinished, container);
            this._startBackgroundPoll(taskId, 'doc');
          } else {
            const readyMsg = window.MRI18n ? window.MRI18n.t('status.readyMsg', '✅ 模型识别完成，已就绪', '✅ Model inference complete, ready') : '✅ Model inference complete, ready';
            this._stopProgressEstimator(readyMsg);
          }
        } else {
          this._renderStageWithImageFallback(taskId, 'doc');
        }
        return;
      }

      const curStatus = task?.stage_statuses?.[stageName] || null;
      const upstreamReady = stageName === 'compound' && annotStages.some(s => ['awaiting_review', 'confirmed'].includes(task?.stage_statuses?.[s]));
      if ((curStatus === 'pending' || curStatus === 'running' || curStatus === 'invalidated') && !upstreamReady) {
        this._isLoadingStageData = false;
        this._renderStageWithImageFallback(taskId, stageName);
        return;
      }

      if (stageName !== 'compound') this._startProgressEstimator(stageName, null);
      try {
        const prevData = this.currentStageData;
        const needCompoundRefresh = stageName === 'compound' && Boolean(
          this._forceCompoundRefresh ||
          this._compoundDirtyTasks?.has(taskId) ||
          ['pending', 'invalidated'].includes(task?.stage_statuses?.compound)
        );
        this._forceCompoundRefresh = false;
        if (needCompoundRefresh) this._compoundDirtyTasks?.delete(taskId);
        let data = await API.getStageData(taskId, stageName, needCompoundRefresh);
        if (stageName === 'compound' && !needCompoundRefresh && !(data?.compounds?.length || data?.markush_systems?.length || data?.discrete_compounds?.length) && upstreamReady) {
          data = await API.getStageData(taskId, stageName, true).catch(() => data);
        }
        const keepPrev = stageName === 'compound' && prevData?.compounds?.length && !(data?.compounds?.length || data?.markush_systems?.length || data?.discrete_compounds?.length);
        this.currentStageData = keepPrev ? prevData : data;
        if (!this.stageData) this.stageData = {};
        this.stageData[stageName] = this.currentStageData;

        if (stageName === 'separator' || stageName === 'doc_ocr' || stageName === 'doc_layout') {
          this.stageData.mol = null;
          const molSt = task?.stage_statuses?.mol;
          if (!molSt || ['awaiting_review', 'confirmed'].includes(molSt)) {
            const molData = await API.getStageData(taskId, 'mol').catch(() => null);
            if (molData && Array.isArray(molData.molecules)) {
              this.stageData.mol = molData;
              this.taskMolecules[taskId] = molData.molecules;
            }
          }
        }
        if (stageName === 'separator' && data.boxes) {
          if (!this.stageData.mol) {
            this.taskMolecules[taskId] = (data.boxes || []).map((b, idx) => ({
              mol_id: b.label || `MOL_${String(idx).padStart(2, '0')}`,
              crop_path: b.crop_path || '', bbox: b.bbox || b.box, smiles: '', cxsmiles: '', atoms: [],
            }));
          }
          this.renderTaskTree();
        } else if (stageName === 'mol' && data.molecules) {
          this.taskMolecules[taskId] = data.molecules || [];
          this.renderTaskTree();
        }

        this._renderStageView(stageName, this.currentStageData);
        this._isLoadingStageData = false;
        if (task?.stage_statuses) {
          const s = task.stage_statuses[stageName];
          if (s !== 'confirmed' && s !== 'running') task.stage_statuses[stageName] = 'awaiting_review';
        }
        this.updateFooterStatus(task, stageName);
        if (stageName !== 'compound') {
          const readyMsg = window.MRI18n ? window.MRI18n.t('status.readyMsg', '✅ 模型识别完成，已就绪', '✅ Model inference complete, ready') : '✅ Model inference complete, ready';
          this._stopProgressEstimator(readyMsg);
        } else {
          this._hideCanvasFloatingStatus(true);
        }
      } catch (err) {
        console.warn(`Stage ${stageName} data not ready:`, err.message);
        this._isLoadingStageData = false;
        this._renderStageWithImageFallback(taskId, stageName);
      }
    },

    renderWaitingStage(stageName) {
      const task = this.getCurrentTask();
      if (task) this._renderStageWithImageFallback(task.id, stageName || this.currentStage);
    },

    _renderStageWithImageFallback(taskId, stageName) {
      const task = this.getCurrentTask();
      if (!task) return;
      this.updateFooterStatus(task, stageName);

      let container = null;
      if (stageName === 'separator') {
        container = this.el?.stageSeparator;
        this.renderSeparatorStage({ boxes: [], image_path: task.image_path, is_fallback: true });
      } else if (stageName === 'mol') {
        container = this.el?.stageMol;
        const cachedMols = this.taskMolecules[taskId] || [];
        const isMolOnly = this.pipelineMode === 'mol_only' || this.currentSession?.mode === 'mol_only';
        const defaultCrop = isMolOnly ? (task?.image_path || '') : '';
        const molecules = cachedMols.length > 0
          ? cachedMols.map((m, idx) => ({ ...m, mol_id: m.mol_id || `MOL_${String(idx).padStart(2, '0')}`, crop_path: m.crop_path || defaultCrop }))
          : [{ mol_id: 'MOL_00', crop_path: defaultCrop, atoms: [], bonds: [], brackets: [] }];
        this.currentStageData = { molecules, is_fallback: true };
        this.renderMolStage(this.currentStageData);
      } else if (stageName === 'doc_layout' || stageName === 'doc_ocr' || stageName === 'doc') {
        container = this._getDocContainer(stageName);
        this.renderDocStage({ regions: [], image_path: task.image_path, is_fallback: true });
      } else if (stageName === 'compound') {
        container = this.el?.stageCompound;
        this.renderCompoundStage({ compounds: [] });
      }

      const active = this.currentSession ? (this.currentSession.active_stages || []) : ['separator', 'mol', 'doc', 'compound'];
      const annotStages = ['separator', 'mol', 'doc'].filter(s => active.includes(s));
      const isArchived = Boolean(task?.is_archived);
      const hasUnfinished = !isArchived && annotStages.some(s => ['running', 'pending', 'invalidated'].includes(task?.stage_statuses?.[s]));
      if (isArchived || !hasUnfinished) {
        this._hideCanvasFloatingStatus(true);
        return;
      }
      const targetStage = stageName === 'doc'
        ? (annotStages.find(s => ['running', 'pending', 'invalidated'].includes(task?.stage_statuses?.[s])) || annotStages[0] || 'separator')
        : stageName;
      const curStatus = task?.stage_statuses?.[targetStage] || null;
      if (curStatus === 'running') this._startProgressEstimator(targetStage, container);
      else this.showQueueStatus(taskId, targetStage, container);
      this._startBackgroundPoll(taskId, stageName);
    },

    _startBackgroundPoll(taskId, stageName) {
      if (this._waitingPollTimer) { clearInterval(this._waitingPollTimer); this._waitingPollTimer = null; }
      let pollCount = 0;
      let prevKey = JSON.stringify(this.getCurrentTask()?.stage_statuses || {});

      this._waitingPollTimer = setInterval(async () => {
        pollCount++;
        const curTask = this.getCurrentTask();
        if (pollCount > 600 || !curTask || curTask.id !== taskId) {
          clearInterval(this._waitingPollTimer);
          this._waitingPollTimer = null;
          return;
        }

        try {
          const taskInfo = await API.getTask(taskId);
          if (!taskInfo?.stage_statuses) return;
          if (curTask.stage_statuses) Object.assign(curTask.stage_statuses, taskInfo.stage_statuses);
          this.updateFooterStatus(curTask, stageName);

          if (stageName === 'doc' && typeof this.buildUnifiedWorkbenchData === 'function') {
            const active = this.currentSession ? (this.currentSession.active_stages || []) : ['separator', 'mol', 'doc', 'compound'];
            const annotStages = ['separator', 'mol', 'doc'].filter(s => active.includes(s));
            const isArchived = Boolean(curTask?.is_archived || taskInfo?.is_archived);
            const unfinished = isArchived ? null : annotStages.find(s => ['pending', 'running', 'invalidated'].includes(taskInfo.stage_statuses[s]));
            const anyReady = annotStages.some(s => ['awaiting_review', 'confirmed'].includes(taskInfo.stage_statuses[s]));
            const curKey = JSON.stringify(taskInfo.stage_statuses);
            const changed = curKey !== prevKey;
            prevKey = curKey;

            if ((changed && anyReady) || !unfinished) {
              const unified = await this.buildUnifiedWorkbenchData(taskId);
              if (unified.has_any_data || isArchived) {
                this.currentStageData = unified;
                this._applyRealStageData('doc', unified);
              }
            }
            if (!unfinished) {
              clearInterval(this._waitingPollTimer);
              this._waitingPollTimer = null;
              this._hideCanvasFloatingStatus(true);
              this.renderTaskTree();
              this.updateStepTabs();
              const readyMsg = window.MRI18n ? window.MRI18n.t('status.readyMsg', '✅ 模型识别完成，已就绪', '✅ Model inference complete, ready') : '✅ Model inference complete, ready';
              this._showCanvasFloatingStatus(null, readyMsg, true);
              this.updateFooterStatus(curTask, 'doc');
            } else if (annotStages.some(s => taskInfo.stage_statuses[s] === 'running') && !this._stopwatchTimer) {
              this._startProgressTracker(unfinished, this._getStageContainer('doc'));
            }
            return;
          }

          const st = taskInfo.stage_statuses[stageName];
          if (st === 'awaiting_review' || st === 'confirmed') {
            clearInterval(this._waitingPollTimer);
            this._waitingPollTimer = null;
            this._hideCanvasFloatingStatus(true);
            this.updateTaskPill(taskId, stageName, st);
            try {
              const realData = await API.getStageData(taskId, stageName);
              this.currentStageData = realData;
              this._applyRealStageData(stageName, realData);
              this._showCanvasFloatingStatus(null, null, true);
            } catch (renderErr) {
              const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
              this.showToast(isEn ? `Failed to load data: ${renderErr.message}` : `加载数据失败: ${renderErr.message}`, 'error');
            }
            this.updateFooterStatus(curTask, stageName);
          } else if (st === 'running' && !this._stopwatchTimer) {
            this._startProgressTracker(stageName, this._getStageContainer(stageName));
          } else if ((st === 'pending' || st === 'invalidated') && pollCount % 2 === 0 && !this._stopwatchTimer) {
            API.getTaskQueueStatus(taskId, stageName).then((qStatus) => {
              const checkTask = this.getCurrentTask();
              if (checkTask && checkTask.id === taskId && this.currentStage === stageName) {
                const container = this._getStageContainer(stageName);
                if (qStatus && (qStatus.is_running || qStatus.status === 'running')) this._startProgressTracker(stageName, container);
                else this._showQueueFloatingStatus(container, taskId, stageName, qStatus);
              }
            }).catch(() => {});
          }
        } catch (_) {}
      }, 1500);
    },

    _applyRealStageData(stageName, realData) {
      const curTask = this.getCurrentTask();
      if (!curTask) return;

      if (stageName === 'separator' && this.boxEditor) {
        const boxes = this.renumberSeparatorBoxes(realData.boxes || []);
        realData.boxes = boxes;
        this.boxEditor.setBoxes(boxes);
        const countEl = document.getElementById('sep-box-count');
        if (countEl) countEl.textContent = boxes.length;
        if (boxes.length > 0) {
          this.taskMolecules[curTask.id] = boxes.map((b, idx) => ({
            mol_id: b.label || `MOL_${String(idx).padStart(2, '0')}`,
            crop_path: b.crop_path || '', bbox: b.bbox || b.box, smiles: '',
          }));
          this.renderTaskTree();
        }
      } else if (stageName === 'mol') {
        this.taskMolecules[curTask.id] = realData.molecules || [];
        this.renderTaskTree();
        this.renderMolStage(realData);
      } else if (stageName === 'doc_layout' || stageName === 'doc_ocr' || stageName === 'doc') {
        if (this.taskMolecules[curTask.id]?.length) this.renderTaskTree();
        if (this.docBoxEditor) {
          const dirty = this.docBoxEditor.getDirtyBoxes ? this.docBoxEditor.getDirtyBoxes() : [];
          if (dirty.length === 0) {
            this.docBoxEditor.setBoxes(realData.regions || []);
            const sel = this.docBoxEditor.selectedBox || realData.regions?.[0] || null;
            if (sel && !this.docBoxEditor.selectedBox) this.docBoxEditor.setSelectedBoxIds([sel.id], false);
            this.selectDocRegion(sel, realData.regions || [], sel ? [sel] : []);
          }
        } else {
          this.renderDocStage(realData);
        }
      } else if (stageName === 'compound') {
        const hasReal = (realData?.compounds?.length || realData?.markush_systems?.length || realData?.discrete_compounds?.length);
        if (hasReal || !this.currentStageData?.compounds?.length) this.renderCompoundStage(realData);
      }
    }
  };

  window.AppStageData = AppStageData;
})(window);
