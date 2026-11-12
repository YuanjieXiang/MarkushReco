/**
 * Pipeline Diagnostic & System Health Module
 * Handles error dialogs, asset inspection alerts, and one-click fix actions.
 */
const PipelineDiagnosticModule = {
  _lastErrorDialogPayload: null,

  showErrorDialog(payload = {}) {
    this._lastErrorDialogPayload = payload;
    const modal = document.getElementById('modal-error-diagnostic');
    if (!modal) return;
    const isEn = typeof window !== 'undefined' && window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
    const t = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, zh, en) : (isEn ? en : zh));

    const titleEl = document.getElementById('error-diag-title');
    const codeEl = document.getElementById('error-diag-code');
    const msgEl = document.getElementById('error-diag-message');
    const suggEl = document.getElementById('error-diag-suggestion');
    const detailsEl = document.getElementById('error-diag-details');
    const actBtn = document.getElementById('btn-error-diag-action');

    const code = payload.code || (payload.details && payload.details.code) || 'ERROR';
    if (codeEl) codeEl.textContent = code;

    let defTitle = t('errorDiag.title', '操作失败与系统诊断', 'Operation Failed & Diagnostic');
    let defSugg = payload.suggestion || '';

    if (code === 'CUSTOM_MODEL_MISSING') {
      defTitle = t('errorDiag.customModelMissing', '核心微调模型未就绪', 'Proprietary Fine-tuned Model Missing');
      const mName = (isEn ? (payload.name_en || payload.name) : (payload.name_zh || payload.name)) || (isEn ? 'Proprietary Model' : '微调模型');
      const tPath = payload.target_path || payload.details?.target_path || 'experiments/ckpts/...';
      defSugg = isEn
        ? `Model: ${mName}\nTarget Placement: ${tPath}\n\nNotice: This is a proprietary fine-tuned weight. Please place the checkpoint file into the target directory above. Click Re-check once placed.`
        : `模型名称: ${mName}\n期望存放路径: ${tPath}\n\n提示: 该模型为专有微调核心权重，请将权重文件放置于上述目录。放好后刷新或重新自检即可。`;
      if (actBtn) {
        actBtn.style.display = 'inline-flex';
        actBtn.textContent = t('errorDiag.copyTargetPath', '复制存放路径', 'Copy Placement Path');
      }
    } else if (code === 'CORE_DEPENDENCY_MISSING' || code === 'DEPENDENCY_MISSING') {
      defTitle = t('errorDiag.coreDepMissing', '核心运行环境依赖未就绪', 'Core Runtime Dependencies Missing');
      defSugg = payload.suggestion
        || (isEn ? payload.guide_en : payload.guide_zh)
        || t('errorDiag.fixDepsHint', '请先在终端修复缺失或不兼容的核心 Python 依赖包。', 'Please fix missing or incompatible core Python dependencies in your terminal.');
      if (actBtn) actBtn.style.display = 'none';
    } else if (code === 'DOC_DEPENDENCY_MISSING') {
      defTitle = t('errorDiag.docDepMissing', '未安装第二档整页文档扩展依赖', 'Optional Document Tier Dependency Missing');
      defSugg = isEn
        ? (payload.guide_en || 'Full-page document parsing requires the optional doc tier: pip install -r requirements-doc.txt && python -m markushreco.cli assets install --tier doc')
        : (payload.guide_zh || '整页文献解析需要安装第二档文档扩展依赖：pip install -r requirements-doc.txt && python -m markushreco.cli assets install --tier doc');
      if (actBtn) actBtn.style.display = 'none';
    } else if (code === 'OPEN_ASSET_MISSING' || payload.can_auto_download) {
      defTitle = t('errorDiag.openAssetMissing', '开源模型权重缺失', 'Open-source Model Missing');
      const mName = (isEn ? (payload.name_en || payload.name) : (payload.name_zh || payload.name)) || 'Open Model';
      defSugg = isEn
        ? `Model: ${mName}\nThis open-source checkpoint can be downloaded automatically.`
        : `模型名称: ${mName}\n该模型为开源组件，可点击下方按钮一键自动下载并安装。`;
      if (actBtn) {
        actBtn.style.display = 'inline-flex';
        actBtn.textContent = t('errorDiag.downloadAsset', '自动下载模型', 'Auto Download Model');
      }
    } else if (actBtn) {
      actBtn.style.display = 'none';
    }

    if (titleEl) titleEl.textContent = payload.title || defTitle;
    if (msgEl) msgEl.textContent = payload.message || payload.error || t('error.defaultMsg', '流水线执行过程中遇到异常。', 'An unexpected error occurred during execution.');
    if (suggEl) suggEl.textContent = defSugg || t('error.checkDetails', '请查看下方技术细节排查错误。', 'Please check technical stacktrace below.');
    if (detailsEl) detailsEl.textContent = typeof payload.details === 'object' ? JSON.stringify(payload.details, null, 2) : (payload.details || payload.stack || 'No details');
    modal.style.display = 'flex';
  },

  closeErrorDialog() {
    const modal = document.getElementById('modal-error-diagnostic');
    if (modal) modal.style.display = 'none';
  },

  async checkSystemHealth(showModal = false) {
    const isEn = typeof window !== 'undefined' && window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
    const t = (k, zh, en) => (window.MRI18n ? window.MRI18n.t(k, zh, en) : (isEn ? en : zh));
    try {
      const res = await API.getSystemDoctor();
      const sum = res.summary || {};
      const missingCore = (sum.missing_proprietary?.length || 0)
        + (sum.missing_core_public?.length ?? sum.missing_public?.length ?? 0)
        + (sum.missing_packages?.length || 0)
        + (sum.incompatible_packages?.length || 0)
        + (sum.missing_core_components?.length || 0);
      const missingDoc = (sum.missing_doc_public?.length || 0) + (sum.missing_doc_packages?.length || 0);

      if (showModal) {
        if (missingCore === 0 && missingDoc === 0) {
          window.app?.showToast?.(t('resource.doctorAllPass', '系统体检通过：核心模型与整页文档扩展全部就绪！', 'System inspection passed: all core and document models are ready!'), 'success');
        } else if (missingCore === 0) {
          window.app?.showToast?.(
            t('resource.doctorCorePass', '核心体检通过：第一档核心模型已全部就绪（支持 Mode 1/2）；整页文档模型可按需下载。', 'Core inspection passed: Tier 1 Core models are ready (Mode 1 & 2); optional Doc Tier models can be installed on demand.'),
            'success',
          );
        } else {
          const badDeps = [
            ...(sum.missing_packages || []),
            ...(sum.incompatible_packages || []),
            ...(sum.missing_core_components || []),
          ];
          if (badDeps.length > 0) {
            const depHints = badDeps
              .map((d) => `${d.package || d.name_en || d.id}: ${d.install_hint || d.version_issue || d.error || 'missing'}`)
              .join('\n');
            this.showErrorDialog({
              code: 'CORE_DEPENDENCY_MISSING',
              message: t('errorDiag.coreDepMsg', '检测到核心运行依赖缺失或版本不兼容。', 'Missing or incompatible core runtime dependencies detected.'),
              suggestion: depHints,
              details: res.summary,
            });
            return;
          }
          const first = (sum.missing_proprietary && sum.missing_proprietary[0])
            || (sum.missing_core_public && sum.missing_core_public[0])
            || (sum.missing_public && sum.missing_public[0]);
          this.showErrorDialog({
            code: first?.category === 'proprietary' ? 'CUSTOM_MODEL_MISSING' : 'OPEN_ASSET_MISSING',
            name: isEn ? (first?.name_en || first?.name) : (first?.name_zh || first?.name),
            name_zh: first?.name_zh,
            name_en: first?.name_en,
            asset_id: first?.id,
            target_path: first?.target_display,
            can_auto_download: first?.can_auto_download,
            suggestion: isEn ? (first?.guide_en || first?.guide) : (first?.guide_zh || first?.guide),
            details: res.summary,
          });
        }
      }
    } catch (_) {}
  },
};

window.PipelineDiagnosticModule = PipelineDiagnosticModule;
