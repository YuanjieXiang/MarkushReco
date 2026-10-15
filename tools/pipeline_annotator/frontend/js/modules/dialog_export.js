/**
 * MarkushReco Pipeline Annotator - Dialog: Export & Session Termination
 * 处理项目数据导出 (JSON/CSV/SDF打包)、当前会话关闭与关于对话框
 */
(function (window) {
  'use strict';

  const DialogExport = {
    openExportModal() {
      const isEn = window.MRI18n ? window.MRI18n.currentLang !== 'zh-CN' : true;
      if (!this.currentSession) {
        this.showToast(isEn ? 'Please open or create an annotation session first' : '请先打开或创建一个标注会话', 'warning', 2000);
        return;
      }
      this.closeAllModals();
      const chkJson = document.getElementById('export-chk-json');
      const chkCsv = document.getElementById('export-chk-csv');
      if (chkJson) chkJson.checked = true;
      if (chkCsv) chkCsv.checked = true;
      const modal = document.getElementById('modal-export');
      if (modal) modal.style.display = 'flex';
    },

    closeExportModal() {
      const modal = document.getElementById('modal-export');
      if (modal) modal.style.display = 'none';
    },

    submitExport() {
      if (!this.currentSession) return;
      const isEn = window.MRI18n ? window.MRI18n.currentLang !== 'zh-CN' : true;
      const includeJson = document.getElementById('export-chk-json')?.checked ?? true;
      const includeCsv = document.getElementById('export-chk-csv')?.checked ?? true;
      const includeSdf = true;

      try {
        this.showToast(isEn ? 'Generating export archive on server and starting download...' : '正在由服务端生成打包文件并启动浏览器下载...', 'info', 2500);
        API.downloadExport(this.currentSession.id, {
          includeJson,
          includeCsv,
          includeSdf,
        });
        this.closeExportModal();
        this.showToast(isEn ? 'Export started; please check your browser download tray' : '导出已触发，请查看浏览器下载托盘', 'success', 3000);
      } catch (err) {
        this.showToast(isEn ? `Export failed: ${err.message}` : `导出下载失败: ${err.message}`, 'error', 3000);
      }
    },

    closeCurrentSession() {
      if (!this.currentSession) return;
      const isEn = window.MRI18n ? window.MRI18n.currentLang !== 'zh-CN' : true;
      if (confirm(isEn ? `Close current session [${this.currentSession.name}] and return to welcome screen?` : `确定关闭当前会话 [${this.currentSession.name}] 并返回欢迎主屏？`)) {
        this.currentSession = null;
        this.tasks = [];
        this.currentTaskIndex = -1;
        this.showWelcomeView();
        this.showToast(isEn ? 'Current session closed' : '已关闭当前会话', 'info', 1800);
      }
    },

    showAbout() {
      const isEn = window.MRI18n ? window.MRI18n.currentLang !== 'zh-CN' : true;
      if (isEn) {
        alert(
          "MarkushReco Pipeline Annotator Workbench v2.0\n\n" +
          "An interactive human-in-the-loop workbench for chemical patent literature and Markush structures.\n\n" +
          "Features include: Molecule ROI extraction, high-accuracy OCSR recognition, layout analysis, table parsing, and full Markush compound enumeration & assembly.\n\n" +
          "Ergonomic design with unified breadcrumbs, three-column layout, DAG-based incremental re-recognition, and comprehensive cache management."
        );
      } else {
        alert(
          "MarkushReco 流水线标注工作台 v2.0\n\n" +
          "面向化学专利文献与马库什结构的交互式人机协同工作台。\n" +
          "功能涵盖：分子选区分割、高精度 OCSR 结构识别、文档版面分析与表格识别、以及全流程化合物展开。\n\n" +
          "界面严格遵循桌面经典人机工学：极简顶栏、三栏布局、有向无环图精准失效、支持从空白纯手工重标与彻底释放缓存。"
        );
      }
    }
  };

  window.DialogExport = DialogExport;
})(window);
