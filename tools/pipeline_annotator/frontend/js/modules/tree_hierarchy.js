/**
 * MarkushReco Pipeline Annotator - Tree Hierarchy Module
 * 统一管理三级文件树 (Document / PDF -> Page / Task -> Entity / Molecule & Table)
 * 以及收纳箱折叠、视口联动聚焦与自适应模式降级
 */
(function (window) {
  'use strict';

  function tr(k, zh, en) {
    const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
    return window.MRI18n ? window.MRI18n.t(k, isEn ? en : zh, en) : (isEn ? en : zh);
  }

  const TreeHierarchy = {
    expandedDocs: new Set(),
    userCollapsedDocs: new Set(),
    expandedPages: new Set(),

    ensureActiveVisible(app) {
      const curTask = app.getCurrentTask();
      if (!curTask) return;
      const docKey = curTask.source_doc || curTask.image_name || curTask.id;
      // Only auto-expand document if user hasn't explicitly collapsed it
      if (!this.userCollapsedDocs.has(docKey)) {
        this.expandedDocs.add(docKey);
      }
      // Note: Do NOT auto-expand Level 3 molecules when selecting a task/page.
      // Third-level entity trees should only expand when explicitly clicked via chevron.
    },

    groupTasks(tasks, app) {
      const docMap = new Map();
      (tasks || []).forEach((t, idx) => {
        const docKey = t.source_doc || t.image_name || t.id;
        if (!docMap.has(docKey)) {
          const isPdf = docKey.toLowerCase().endsWith('.pdf') || (t.image_name && t.image_name.toLowerCase().includes('_p'));
          docMap.set(docKey, {
            docId: docKey,
            docName: docKey,
            isPdf: isPdf,
            is_parsing: false,
            usefulTasks: [],
            archivedTasks: [],
            allTasks: [],
          });
        }
        const group = docMap.get(docKey);
        const item = { task: t, idx };
        group.allTasks.push(item);
        if (t.is_archived) group.archivedTasks.push(item);
        else group.usefulTasks.push(item);
      });

      if (app && app.sessionTree && Array.isArray(app.sessionTree.documents)) {
        app.sessionTree.documents.forEach((d) => {
          const docKey = d.doc_name || d.doc_id;
          if (!docMap.has(docKey)) {
            docMap.set(docKey, {
              docId: docKey,
              docName: docKey,
              isPdf: Boolean(d.is_pdf),
              is_parsing: Boolean(d.is_parsing),
              usefulTasks: [],
              archivedTasks: [],
              allTasks: [],
            });
          } else {
            const grp = docMap.get(docKey);
            grp.is_parsing = Boolean(d.is_parsing);
          }
        });
      }
      return Array.from(docMap.values());
    },

    render(app, container, filterVal = '') {
      if (!container) return;
      container.innerHTML = '';
      const filter = (filterVal || '').trim().toLowerCase();

      const hasTreeDocs = app.sessionTree && Array.isArray(app.sessionTree.documents) && app.sessionTree.documents.length > 0;
      if ((!app.tasks || app.tasks.length === 0) && !hasTreeDocs) {
        const emptyText = window.MRI18n ? window.MRI18n.t('taskTree.empty', '暂无图片任务') : '暂无图片任务';
        container.innerHTML = `<div style="padding:16px; text-align:center; color:var(--text-dim); font-size:12px;">${emptyText}</div>`;
        return;
      }

      this.ensureActiveVisible(app);

      // 模式一：纯单分子切图，扁平一级展示
      if (app.pipelineMode === 'mol_only') {
        this.renderFlatMolOnly(app, container, filter);
        return;
      }

      const docGroups = this.groupTasks(app.tasks, app);
      const isMultiDocOrPdf = docGroups.some(g => g.isPdf || g.allTasks.length > 1 || g.is_parsing);

      // 若所有任务都是独立单张图片且无多页 PDF，优雅降级为 2 级树 (Image -> Molecules)
      if (!isMultiDocOrPdf && docGroups.length === app.tasks.length) {
        this.renderTwoLevelImages(app, container, filter, docGroups);
        return;
      }

      // 标准 3 级树模式 (PDF Document -> Page Task -> Entities)
      this.renderThreeLevelTree(app, container, filter, docGroups);
    },

    renderFlatMolOnly(app, container, filter) {
      const molIcon = window.MRIcons ? window.MRIcons.get('molecule', { class: 'mr-icon-xs' }) : '';
      const trashIcon = window.MRIcons ? window.MRIcons.get('trash', { class: 'mr-icon-xs' }) : '×';
      const delTitle = window.MRI18n ? window.MRI18n.t('taskTree.remove', '移除此任务') : '移除此任务';

      app.tasks.forEach((t, idx) => {
        if (filter && !t.image_name.toLowerCase().includes(filter)) return;
        const isCurrent = idx === app.currentTaskIndex;
        const dotInfo = this.getStatusDotInfo(t, app);

        const itemDiv = document.createElement('div');
        itemDiv.className = `task-flat-item ${isCurrent ? 'active' : ''}`;
        itemDiv.dataset.taskId = t.id; itemDiv.dataset.taskIndex = idx;
        itemDiv.innerHTML = `
          <span class="tree-icon">${molIcon}</span>
          <span class="task-flat-title" title="${t.image_name}">${t.image_name}</span>
          <span class="tree-status-dot ${dotInfo.cls}" title="${dotInfo.label}"></span>
          <button type="button" class="btn-task-del" title="${delTitle}">${trashIcon}</button>
        `;
        itemDiv.addEventListener('click', (e) => {
          if (e.target.closest('.btn-task-del')) {
            e.stopPropagation();
            app.deleteTask(t.id);
            return;
          }
          app.selectTask(idx);
          app.switchStage('mol');
        });
        container.appendChild(itemDiv);
      });
    },

    renderTwoLevelImages(app, container, filter, docGroups) {
      const usefulItems = [];
      const archivedItems = [];
      docGroups.forEach(g => {
        g.allTasks.forEach(item => {
          if (item.task.is_archived) archivedItems.push(item);
          else usefulItems.push(item);
        });
      });

      if (usefulItems.length === 0 && archivedItems.length > 0) {
        container.innerHTML = `<div class="tree-empty-useful-hint" style="padding:14px; text-align:center; color:var(--text-dim); font-size:12px;">${tr('tree.emptyUsefulHint', '当前无活跃已检出页面，均在收纳箱中', 'No active pages in this document; all pages are archived in storage box')}</div>`;
      }

      usefulItems.forEach(({ task: t, idx }) => {
        if (filter && !t.image_name.toLowerCase().includes(filter)) return;
        container.appendChild(this.buildPageNodeEl(app, t, idx, false));
      });

      if (archivedItems.length > 0) {
        container.appendChild(this.buildGlobalStorageBoxEl(app, archivedItems));
      }
    },

    renderThreeLevelTree(app, container, filter, docGroups) {
      docGroups.forEach(group => {
        if (filter) {
          const docMatch = group.docName.toLowerCase().includes(filter);
          const anyPageMatch = group.allTasks.some(it => it.task.image_name.toLowerCase().includes(filter));
          if (!docMatch && !anyPageMatch) return;
        }

        const isDocExpanded = filter ? true : this.expandedDocs.has(group.docId);
        const docDiv = document.createElement('div');
        docDiv.className = `tree-doc-node ${isDocExpanded ? 'expanded' : ''}`;
        docDiv.dataset.docId = group.docId;

        const docHeader = document.createElement('div');
        docHeader.className = 'tree-doc-header';
        const docIcon = group.isPdf ? '📄' : '📁';
        const totalP = group.allTasks.length;
        const usefulP = group.usefulTasks.length;
        const isParsing = Boolean(group.is_parsing) && totalP === 0;
        const badgeHtml = isParsing
          ? `<span class="tree-doc-badge badge-parsing" style="display:inline-flex; align-items:center; gap:4px; color:var(--accent);"><span class="spinner-xs"></span> ⏳...</span>`
          : `<span class="tree-doc-badge">${usefulP}/${totalP} P</span>`;

        docHeader.innerHTML = `
          <span class="tree-expander">${isDocExpanded ? '▼' : '▶'}</span>
          <span class="tree-doc-icon">${docIcon}</span>
          <span class="tree-doc-title" title="${group.docName}">${group.docName}</span>
          ${badgeHtml}
        `;

        docHeader.addEventListener('click', () => {
          if (this.expandedDocs.has(group.docId)) {
            this.expandedDocs.delete(group.docId);
            this.userCollapsedDocs.add(group.docId);
          } else {
            this.expandedDocs.add(group.docId);
            this.userCollapsedDocs.delete(group.docId);
          }
          this.render(app, container, filter);
        });
        docDiv.appendChild(docHeader);

        if (isDocExpanded) {
          const childrenContainer = document.createElement('div');
          childrenContainer.className = 'tree-doc-children';

          if (isParsing && totalP === 0) {
            const hintDiv = document.createElement('div');
            hintDiv.style.cssText = 'padding:8px 16px; font-size:12px; color:var(--text-dim); display:flex; align-items:center; gap:6px;';
            hintDiv.innerHTML = '<span class="spinner-xs"></span> Extracting pages...';
            childrenContainer.appendChild(hintDiv);
          }

          group.usefulTasks.forEach(({ task: t, idx }) => {
            if (filter && !t.image_name.toLowerCase().includes(filter) && !group.docName.toLowerCase().includes(filter)) return;
            childrenContainer.appendChild(this.buildPageNodeEl(app, t, idx, true));
          });

          if (group.archivedTasks.length > 0) {
            childrenContainer.appendChild(this.buildInDocStorageBoxEl(app, group));
          }

          docDiv.appendChild(childrenContainer);
        }

        container.appendChild(docDiv);
      });
    },

    buildPageNodeEl(app, t, idx, isNestedInDoc = false) {
      const isCurrentTask = idx === app.currentTaskIndex;
      const dotInfo = this.getStatusDotInfo(t, app);

      const pageDiv = document.createElement('div');
      pageDiv.className = `tree-folder tree-page-node ${isCurrentTask ? 'active' : ''}`;
      pageDiv.dataset.taskId = t.id;
      pageDiv.dataset.taskIndex = idx;

      const pageTitle = (t.page_index && isNestedInDoc) ? `Page ${t.page_index}` : t.image_name;
      const trashIcon = window.MRIcons ? window.MRIcons.get('trash', { class: 'mr-icon-xs' }) : '×';
      const fileIcon = window.MRIcons ? window.MRIcons.get('fileImage', { class: 'mr-icon-xs' }) : '📄';

      pageDiv.innerHTML = `
        <div class="tree-folder-header tree-page-header">
          <span class="tree-icon">${fileIcon}</span>
          <span class="tree-label" title="${t.image_name}">${pageTitle}</span>
          <span class="tree-status-dot ${dotInfo.cls}" title="${dotInfo.label}"></span>
          <button type="button" class="btn-task-archive" title="${tr('storageBox.archiveTip', '移入收纳箱', 'Move to Storage Box')}">${tr('storageBox.archive', '收纳', 'Archive')}</button>
          <button type="button" class="btn-task-del" title="${tr('common.deleteTask', '删除任务', 'Delete Task')}">${trashIcon}</button>
        </div>
      `;

      pageDiv.querySelector('.tree-folder-header').addEventListener('click', (e) => {
        if (e.target.closest('.btn-task-del')) {
          e.stopPropagation();
          app.deleteTask(t.id);
          return;
        }
        if (e.target.closest('.btn-task-archive')) {
          e.stopPropagation();
          app.archiveTask(t.id, true);
          return;
        }
        app.selectTask(idx, { fromTreeClick: true });
      });

      return pageDiv;
    },

    buildInDocStorageBoxEl(app, group) {
      const boxDiv = document.createElement('div');
      const boxKey = `indoc_box_${group.docId}`;
      const isExpanded = this.expandedPages.has(boxKey);
      boxDiv.className = `storage-box-section indoc-storage-box ${isExpanded ? 'expanded' : ''}`;
      boxDiv.innerHTML = `
        <div class="storage-box-header">
          <span class="storage-box-expander">${isExpanded ? '▼' : '▶'}</span>
          <span class="storage-box-icon">📦</span>
          <span class="storage-box-title">${tr('storageBox.inDocTitle', '本文档收纳页', 'Archived Pages in Document')}</span>
          <span class="storage-box-badge">${group.archivedTasks.length} P</span>
        </div>
      `;

      if (isExpanded) {
        const body = document.createElement('div');
        body.className = 'storage-box-body';
        group.archivedTasks.forEach(({ task: t, idx }) => {
          const item = document.createElement('div');
          item.className = 'storage-box-item';
          const title = t.page_index ? `Page ${t.page_index} (${t.image_name})` : t.image_name;
          item.innerHTML = `
            <span class="storage-box-item-icon">📑</span>
            <span class="storage-box-item-name" title="${t.image_name}">${title}</span>
            <button type="button" class="btn-task-unarchive" title="${tr('storageBox.unarchiveTip', '移出收纳箱', 'Restore from Storage Box')}">📤 ${tr('storageBox.unarchive', '移出', 'Restore')}</button>
          `;
          item.querySelector('.btn-task-unarchive').addEventListener('click', (e) => {
            e.stopPropagation();
            app.archiveTask(t.id, false);
          });
          item.addEventListener('click', () => app.selectTask(idx, { fromTreeClick: true }));
          body.appendChild(item);
        });
        boxDiv.appendChild(body);
      }

      boxDiv.querySelector('.storage-box-header').addEventListener('click', () => {
        if (this.expandedPages.has(boxKey)) this.expandedPages.delete(boxKey);
        else this.expandedPages.add(boxKey);
        const c = document.getElementById('task-tree-container') || document.getElementById('task-tree-list');
        this.render(app, c);
      });
      return boxDiv;
    },

    buildGlobalStorageBoxEl(app, archivedItems) {
      const boxDiv = document.createElement('div');
      const isExpanded = app._storageBoxExpanded || false;
      boxDiv.className = `storage-box-section ${isExpanded ? 'expanded' : ''}`;
      boxDiv.innerHTML = `
        <div class="storage-box-header">
          <span class="storage-box-expander">${isExpanded ? '▼' : '▶'}</span>
          <span class="storage-box-icon">📦</span>
          <span class="storage-box-title">${tr('storageBox.globalTitle', '无用页面收纳箱', 'Storage Box (Archived Pages)')}</span>
          <span class="storage-box-badge">${archivedItems.length} P</span>
        </div>
      `;
      if (isExpanded) {
        const body = document.createElement('div');
        body.className = 'storage-box-body';
        archivedItems.forEach(({ task: t, idx }) => {
          const item = document.createElement('div');
          item.className = 'storage-box-item';
          item.innerHTML = `
            <span class="storage-box-item-icon">📑</span>
            <span class="storage-box-item-name" title="${t.image_name}">${t.image_name}</span>
            <button type="button" class="btn-task-unarchive" title="${tr('storageBox.unarchiveTip', '移出收纳箱', 'Restore from Storage Box')}">📤 ${tr('storageBox.unarchive', '移出', 'Restore')}</button>
          `;
          item.querySelector('.btn-task-unarchive').addEventListener('click', (e) => {
            e.stopPropagation();
            app.archiveTask(t.id, false);
          });
          item.addEventListener('click', () => app.selectTask(idx, { fromTreeClick: true }));
          body.appendChild(item);
        });
        boxDiv.appendChild(body);
      }
      boxDiv.querySelector('.storage-box-header').addEventListener('click', () => {
        app._storageBoxExpanded = !app._storageBoxExpanded;
        const c = document.getElementById('task-tree-container') || document.getElementById('task-tree-list');
        this.render(app, c);
      });
      return boxDiv;
    },

    selectEntity(app, taskIndex, entityType, entityIndex) {
      app.selectTask(taskIndex);
      if (entityType === 'mol') {
        app.selectedMolIndex = entityIndex;
        app.switchStage('mol');
        if (typeof app.focusMolInCanvas === 'function') {
          app.focusMolInCanvas(entityIndex);
        }
      } else if (entityType === 'table') {
        app.switchStage('doc_ocr');
      }
    },

    getTaskReviewStatus(t) {
      if (!t) return 'pending_review';
      if (t.review_status) return t.review_status;
      try {
        const raw = localStorage.getItem('mr_task_review_statuses');
        const map = raw ? JSON.parse(raw) : {};
        if (t.id && map[t.id]) {
          t.review_status = map[t.id];
          return map[t.id];
        }
      } catch (_) {}
      const statuses = Object.values(t.stage_statuses || {});
      if (statuses.length > 0 && statuses.every(s => s === 'confirmed' || s === 'skipped')) return 'approved';
      return 'pending_review';
    },

    setTaskReviewStatus(app, t, reviewStatus) {
      if (!t) return;
      t.review_status = reviewStatus;
      try {
        const raw = localStorage.getItem('mr_task_review_statuses');
        const map = raw ? JSON.parse(raw) : {};
        if (t.id) map[t.id] = reviewStatus;
        localStorage.setItem('mr_task_review_statuses', JSON.stringify(map));
      } catch (_) {}
      if (t.id && window.API?.setTaskReviewStatus) {
        window.API.setTaskReviewStatus(t.id, reviewStatus).catch(() => {});
      }
      if (app && typeof app.renderTaskTree === 'function') app.renderTaskTree();
      if (app && typeof app.updateProgressSummary === 'function') app.updateProgressSummary();
    },

    getStatusDotInfo(t, app) {
      const tr = (k, zh, en) => {
        const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
        return window.MRI18n ? window.MRI18n.t(k, isEn ? en : zh) : (isEn ? en : zh);
      };
      const rev = this.getTaskReviewStatus(t);
      const stMap = t?.stage_statuses || {};
      const statuses = Object.values(stMap);

      if (rev === 'rejected' || t?.is_archived || statuses.includes('failed')) {
        return { cls: 'dot-rejected', label: tr('status.dotRejected', '废弃 / 不通过', 'Rejected / Discarded') };
      }
      if (rev === 'approved' || (statuses.length > 0 && statuses.every(s => s === 'confirmed' || s === 'skipped'))) {
        return { cls: 'dot-confirmed', label: tr('status.dotApproved', '审核通过', 'Approved') };
      }
      if (statuses.includes('running') || t?.status === 'processing') {
        return { cls: 'dot-running', label: tr('status.dotRunning', '正在预测', 'Predicting') };
      }
      const isDone = (s) => s === 'awaiting_review' || s === 'confirmed' || s === 'skipped';
      const mode = app?.pipelineMode || app?.currentSession?.mode || 'full';
      const allPredicted = mode === 'mol_only'
        ? isDone(stMap.mol)
        : (mode === 'mol_extract' ? (isDone(stMap.separator) && isDone(stMap.mol)) : (isDone(stMap.separator) && isDone(stMap.mol) && isDone(stMap.doc)));
      if (allPredicted) {
        return { cls: 'dot-predicted', label: tr('status.dotPredicted', '所有预测完成 (待审核)', 'All Predictions Completed') };
      }
      if (isDone(stMap.separator) || statuses.includes('awaiting_review') || statuses.includes('confirmed')) {
        return { cls: 'dot-awaiting', label: tr('status.dotAwaiting', '分子检测已预测 (待后续/待审核)', 'Molecule Detected (Awaiting)') };
      }
      return { cls: 'dot-pending', label: tr('status.dotPending', '未预测', 'Pending') };
    },

    getStatusDotClass(t) {
      return this.getStatusDotInfo(t).cls;
    }
  };

  window.TreeHierarchy = TreeHierarchy;
})(window);
