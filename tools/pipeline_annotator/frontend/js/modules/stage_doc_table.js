/**
 * MarkushReco Pipeline Annotator - Stage 3 Document Table Editor Sub-Module
 * Handles interactive table editing, HTML/Markdown bidirectional conversion, and row/column ops.
 */
(function (window) {
  'use strict';

  function tr(k, zh, en) {
    const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
    return window.MRI18n ? window.MRI18n.t(k, isEn ? en : zh, en) : (isEn ? en : zh);
  }

  const StageDocTable = {
    renderTableRegionEditor(container, box) {
      const isLocked = Boolean(box?.locked || this.docBoxEditor?.isBoxLocked?.(box));
      const disAttr = isLocked ? 'disabled' : '';
      const persistDoc = () => {
        const taskId = this.getCurrentTask?.()?.id;
        if (taskId && this.docBoxEditor) {
          this.autoSaveStageIfEnabled?.(taskId, 'doc', { regions: this.docBoxEditor.getBoxes() });
        }
        window.StageDocMarkush?.recalcStructuredMarkush?.(this, box, {
          useLlm: false,
          container: document.getElementById('region-markush-structured-section'),
        });
      };

      container.innerHTML = `
        <div class="table-toolbar">
          <div style="display:flex; gap:6px; align-items:center;">
            <button class="btn btn-secondary btn-xs ${this.tableEditorMode === 'grid' ? 'active' : ''}" id="btn-subtab-grid">${tr('stage.doc.tabGrid', '表格网格 (Grid)', 'Table Grid')}</button>
            <button class="btn btn-secondary btn-xs ${this.tableEditorMode === 'md' ? 'active' : ''}" id="btn-subtab-md">${tr('stage.doc.tabMd', 'Markdown 源码', 'Markdown Source')}</button>
          </div>
          <div style="display:flex; gap:4px; align-items:center;">
            <button class="btn btn-secondary btn-xs" id="btn-tbl-add-row" title="${tr('stage.doc.addRowTip', '在选中行下方 (或末尾) 新增一行', 'Insert row below (or at end)')}" ${disAttr}>+ ${tr('stage.doc.row', '行', 'Row')}</button>
            <button class="btn btn-secondary btn-xs" id="btn-tbl-add-col" title="${tr('stage.doc.addColTip', '在选中列右侧 (或末尾) 新增一列', 'Insert column on right (or at end)')}" ${disAttr}>+ ${tr('stage.doc.col', '列', 'Col')}</button>
            <button class="btn btn-secondary btn-xs" id="btn-tbl-del-row" title="${tr('stage.doc.delRowTip', '删除当前选中行 (或最后一行)', 'Delete selected (or last) row')}" ${disAttr}>- ${tr('stage.doc.row', '行', 'Row')}</button>
            <button class="btn btn-secondary btn-xs" id="btn-tbl-del-col" title="${tr('stage.doc.delColTip', '删除当前选中列 (或最后一列)', 'Delete selected (or last) column')}" ${disAttr}>- ${tr('stage.doc.col', '列', 'Col')}</button>
          </div>
        </div>

        <div id="table-view-grid" style="flex:1; display:${this.tableEditorMode === 'grid' ? 'flex' : 'none'}; flex-direction:column; overflow:hidden;">
          <div class="ocr-table-container">
            <table class="ocr-table" id="interactive-ocr-table">
              ${this._buildHtmlTableFromData(box, !isLocked)}
            </table>
          </div>
          <div style="margin-top:6px; font-size:12px; color:var(--text-dim); display:flex; justify-content:space-between; align-items:center;">
            <span>${tr('stage.doc.gridHint', '单元格支持直接点击编辑，输入时光标处即时生效', 'Click any cell to edit directly. Changes take effect in real time.')}</span>
            <span id="grid-cell-status"></span>
          </div>
        </div>

        <div id="table-view-md" style="flex:1; display:${this.tableEditorMode === 'md' ? 'flex' : 'none'}; flex-direction:column;">
          <textarea id="table-md-textarea" class="form-input" style="flex:1; font-family:'JetBrains Mono', Consolas, monospace; font-size:12px; line-height:1.5; resize:none;" ${disAttr}>${box.table_md || ''}</textarea>
          <div style="margin-top:6px; display:flex; justify-content:space-between; align-items:center;">
            <span style="font-size:12px; color:var(--text-dim);">${tr('stage.doc.mdHint', '支持直接编辑标准 Markdown 表格语法', 'Supports editing standard Markdown table syntax directly.')}</span>
            <button class="btn btn-secondary btn-xs" id="btn-apply-md-to-grid" ${disAttr}>${tr('stage.doc.syncToGrid', '同步至网格视图', 'Sync to Grid View')}</button>
          </div>
        </div>

        <div id="region-markush-structured-section"></div>
      `;

      const markushEl = container.querySelector('#region-markush-structured-section');
      if (window.StageDocMarkush && markushEl) {
        window.StageDocMarkush.renderMarkushSection(markushEl, this, box);
        if (!Array.isArray(box.markush_entries)) {
          window.StageDocMarkush.recalcStructuredMarkush(this, box, { useLlm: false, container: markushEl });
        }
      }

      // Tab switching
      const gridView = document.getElementById('table-view-grid');
      const mdView = document.getElementById('table-view-md');
      const btnGrid = document.getElementById('btn-subtab-grid');
      const btnMd = document.getElementById('btn-subtab-md');

      btnGrid.addEventListener('click', () => {
        this.tableEditorMode = 'grid';
        btnGrid.classList.add('active'); btnMd.classList.remove('active');
        gridView.style.display = 'flex'; mdView.style.display = 'none';
      });
      btnMd.addEventListener('click', () => {
        this.tableEditorMode = 'md';
        btnMd.classList.add('active'); btnGrid.classList.remove('active');
        gridView.style.display = 'none'; mdView.style.display = 'flex';
      });

      // Wire editable table cells
      const tableEl = document.getElementById('interactive-ocr-table');
      this.activeTableCell = null;
      if (tableEl) {
        tableEl.addEventListener('focusin', (e) => {
          const cell = e.target.closest('td, th');
          if (!cell) return;
          const tr = cell.parentElement;
          const isThead = tr.parentElement?.tagName === 'THEAD';
          const colIndex = Array.from(tr.children).indexOf(cell);
          const tbody = tableEl.querySelector('tbody');
          const rowIndex = isThead ? 0 : (tbody ? Array.from(tbody.children).indexOf(tr) + 1 : 1);
          this.activeTableCell = { cell, tr, rowIndex, colIndex, isThead };
          const statusEl = document.getElementById('grid-cell-status');
          if (statusEl) statusEl.textContent = tr('stage.doc.selCell', `当前选中: 第 ${rowIndex + (isThead ? 1 : 0)} 行, 第 ${colIndex + 1} 列`, `Selected: Row ${rowIndex + (isThead ? 1 : 0)}, Col ${colIndex + 1}`).replace('{row}', rowIndex + (isThead ? 1 : 0)).replace('{col}', colIndex + 1);
        });

        tableEl.addEventListener('input', () => {
          if (isLocked) return;
          box.table_html = tableEl.outerHTML;
          box.table_md = this._extractMarkdownFromHtmlTable(tableEl);
          const mdTextarea = document.getElementById('table-md-textarea');
          if (mdTextarea) mdTextarea.value = box.table_md;
        });
        tableEl.addEventListener('focusout', () => { if (!isLocked) persistDoc(); });
      }

      // Markdown textarea sync
      const mdTextarea = document.getElementById('table-md-textarea');
      if (mdTextarea) {
        mdTextarea.addEventListener('input', (e) => { if (!isLocked) box.table_md = e.target.value; });
        mdTextarea.addEventListener('change', () => { if (!isLocked) persistDoc(); });
      }

      const btnApplyMd = document.getElementById('btn-apply-md-to-grid');
      if (btnApplyMd) {
        btnApplyMd.addEventListener('click', () => {
          if (isLocked) return;
          tableEl.innerHTML = this._buildHtmlTableFromMd(box.table_md, !isLocked);
          box.table_html = tableEl.outerHTML;
          persistDoc();
          this.showToast(tr('toast.refreshedFromMd', '已从 Markdown 刷新表格网格！', 'Refreshed grid from Markdown!'), 'success', 1500);
        });
      }

      // Table Row/Column Operations
      const wireTblBtn = (id, fn) => document.getElementById(id)?.addEventListener('click', () => { if (!isLocked) { fn(); persistDoc(); } });
      wireTblBtn('btn-tbl-add-row', () => this._addTableRow(tableEl, box));
      wireTblBtn('btn-tbl-add-col', () => this._addTableCol(tableEl, box));
      wireTblBtn('btn-tbl-del-row', () => this._delTableRow(tableEl, box));
      wireTblBtn('btn-tbl-del-col', () => this._delTableCol(tableEl, box));
    },

    _buildHtmlTableFromData(box, editable = true) {
      const ce = editable ? 'true' : 'false';
      if (box.table_html && box.table_html.includes('<tr')) {
        const tempDiv = document.createElement('div');
        tempDiv.innerHTML = box.table_html;
        tempDiv.querySelectorAll('td, th').forEach((cell) => cell.setAttribute('contenteditable', ce));
        return tempDiv.querySelector('table') ? tempDiv.querySelector('table').innerHTML : tempDiv.innerHTML;
      }
      if (box.table_md) return this._buildHtmlTableFromMd(box.table_md, editable);
      const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
      const cPrefix = isEn ? 'Col ' : '列 ';
      const dPrefix = isEn ? 'Data ' : '数据 ';
      return `<thead><tr><th contenteditable="${ce}">${cPrefix}1</th><th contenteditable="${ce}">${cPrefix}2</th><th contenteditable="${ce}">${cPrefix}3</th></tr></thead><tbody><tr><td contenteditable="${ce}">${dPrefix}1</td><td contenteditable="${ce}">${dPrefix}2</td><td contenteditable="${ce}">${dPrefix}3</td></tr></tbody>`;
    },

    _buildHtmlTableFromMd(md, editable = true) {
      const ce = editable ? 'true' : 'false';
      if (!md || !md.trim()) return '';
      const lines = md.trim().split('\n').filter((l) => l.trim().startsWith('|'));
      if (lines.length < 2) return '';

      const parseRow = (line) => line.split('|').slice(1, -1).map((c) => c.trim());
      const headers = parseRow(lines[0]);
      let html = '<thead><tr>' + headers.map((h) => `<th contenteditable="${ce}">${h || ''}</th>`).join('') + '</tr></thead><tbody>';
      for (let i = 2; i < lines.length; i++) {
        html += '<tr>' + parseRow(lines[i]).map((c) => `<td contenteditable="${ce}">${c || ''}</td>`).join('') + '</tr>';
      }
      return html + '</tbody>';
    },

    _extractMarkdownFromHtmlTable(table) {
      const rows = Array.from(table.querySelectorAll('tr'));
      if (rows.length === 0) return '';
      const mdLines = [];
      rows.forEach((row, rIdx) => {
        const cells = Array.from(row.querySelectorAll('th, td'));
        mdLines.push('| ' + cells.map((c) => (c.textContent || '').trim().replace(/\|/g, '\\|')).join(' | ') + ' |');
        if (rIdx === 0) mdLines.push('| ' + cells.map(() => '---').join(' | ') + ' |');
      });
      return mdLines.join('\n');
    },

    _addTableRow(table, box) {
      const tbody = table.querySelector('tbody') || table;
      const firstRow = table.querySelector('tr');
      const colCount = firstRow ? firstRow.querySelectorAll('th, td').length : 3;

      const tr = document.createElement('tr');
      for (let i = 0; i < colCount; i++) {
        const td = document.createElement('td');
        td.setAttribute('contenteditable', 'true');
        td.textContent = '';
        tr.appendChild(td);
      }

      if (this.activeTableCell?.tr && !this.activeTableCell.isThead && this.activeTableCell.tr.parentElement === tbody) {
        this.activeTableCell.tr.after(tr);
      } else {
        tbody.appendChild(tr);
      }

      box.table_html = table.outerHTML;
      box.table_md = this._extractMarkdownFromHtmlTable(table);
    },

    _addTableCol(table, box) {
      const rows = table.querySelectorAll('tr');
      const targetColIdx = (this.activeTableCell && this.activeTableCell.colIndex >= 0) ? this.activeTableCell.colIndex : -1;
      const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
      const cPrefix = isEn ? 'Col ' : '列 ';

      rows.forEach((row, idx) => {
        const isHeader = (idx === 0 && row.parentElement.tagName === 'THEAD');
        const cell = document.createElement(isHeader ? 'th' : 'td');
        cell.setAttribute('contenteditable', 'true');
        cell.textContent = isHeader ? `${cPrefix}${row.children.length + 1}` : '';

        if (targetColIdx >= 0 && row.children[targetColIdx]) {
          row.children[targetColIdx].after(cell);
        } else {
          row.appendChild(cell);
        }
      });

      box.table_html = table.outerHTML;
      box.table_md = this._extractMarkdownFromHtmlTable(table);
    },

    _delTableRow(table, box) {
      const rows = table.querySelectorAll('tbody tr');
      if (rows.length <= 1) {
        this.showToast(tr('toast.keepAtLeastOneRow', '表格至少保留一行数据！', 'Table must retain at least one row!'), 'warning', 1500);
        return;
      }

      let rowToRemove = null;
      if (this.activeTableCell?.tr && !this.activeTableCell.isThead) {
        rowToRemove = this.activeTableCell.tr;
      } else if (rows.length > 0) {
        rowToRemove = rows[rows.length - 1];
      }

      if (rowToRemove) {
        rowToRemove.remove();
        this.activeTableCell = null;
        const statusEl = document.getElementById('grid-cell-status');
        if (statusEl) statusEl.textContent = '';
        box.table_html = table.outerHTML;
        box.table_md = this._extractMarkdownFromHtmlTable(table);
        this.showToast(tr('toast.rowDeleted', '已删除指定行', 'Deleted specified row'), 'info', 1200);
      }
    },

    _delTableCol(table, box) {
      const rows = table.querySelectorAll('tr');
      const firstRow = rows[0];
      if (!firstRow || firstRow.children.length <= 1) {
        this.showToast(tr('toast.keepAtLeastOneCol', '表格至少保留一列数据！', 'Table must retain at least one column!'), 'warning', 1500);
        return;
      }

      const colIdxToRemove = (this.activeTableCell && this.activeTableCell.colIndex >= 0)
        ? this.activeTableCell.colIndex
        : firstRow.children.length - 1;

      rows.forEach((row) => {
        if (row.children[colIdxToRemove]) {
          row.children[colIdxToRemove].remove();
        } else if (row.lastElementChild) {
          row.lastElementChild.remove();
        }
      });

      this.activeTableCell = null;
      const statusEl = document.getElementById('grid-cell-status');
      if (statusEl) statusEl.textContent = '';
      box.table_html = table.outerHTML;
      box.table_md = this._extractMarkdownFromHtmlTable(table);
      this.showToast(tr('toast.colDeleted', '已删除指定列', 'Deleted specified column'), 'info', 1200);
    },
  };

  window.StageDocTable = StageDocTable;
})(window);
