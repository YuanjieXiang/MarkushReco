/**
 * MarkushReco Pipeline Annotator - Molecule Stage Data Write-back
 *
 * 分子编辑器每次改动的“回写 + 面板刷新 + 重新计算 SMILES/CXSMILES”集中在这里，
 * 与 stage_mol.js 的画布/布局逻辑解耦（该文件已接近 500 行硬上限）。
 */

(function (window) {
  'use strict';

  /**
   * 把编辑器当前数据回写到 stage 数据模型，并刷新计数面板与 SMILES 预览。
   * 由 MolEditor 的 onDataChange 回调触发。
   */
  function pushMolDataChange() {
    const mol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
    if (!mol || !this.molEditor) return;

    const curData = this.molEditor.getData();
    mol.atoms = curData.atoms; mol.bonds = curData.bonds; mol.brackets = curData.brackets;
    mol.position_variations = curData.position_variations || mol.position_variations || [];

    const taskId = (typeof this.getCurrentTask === 'function') ? this.getCurrentTask()?.id : this.currentTask?.id;
    if (taskId) {
      if (!this._compoundDirtyTasks) this._compoundDirtyTasks = new Set();
      this._compoundDirtyTasks.add(taskId);
    }

    const infoAtoms = document.getElementById('mol-info-atoms');
    const infoBonds = document.getElementById('mol-info-bonds');
    const infoPvs = document.getElementById('mol-info-pvs');
    const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
    if (infoAtoms) infoAtoms.textContent = (mol.atoms || []).length;
    if (infoBonds) infoBonds.textContent = (mol.bonds || []).length;
    if (infoPvs) infoPvs.textContent = (mol.position_variations || []).length + (isEn ? ' groups' : ' 组');

    if (!window.API?.calcSmiles) return;
    window.API.calcSmiles(curData.atoms, curData.bonds, curData.brackets, curData.position_variations).then((res) => {
      mol.cxsmiles = res.cxsmiles; mol.smiles = res.smiles;
      // 后端按当前括号几何重新解析的重复单元：与画布高亮保持一致，随分子一起落盘
      if (Array.isArray(res.repeat_units)) mol.repeat_units = res.repeat_units;
      const preview = document.getElementById('mol-smiles-preview');
      if (preview) {
        preview.textContent = res.cxsmiles || res.smiles || (isEn ? 'None' : '无');
        preview.classList.remove('highlight-flash');
        void preview.offsetWidth;
        preview.classList.add('highlight-flash');
      }
    }).catch(() => {});
  }

  async function persistPendingMol(app) {
    if (!app) return;
    const task = (typeof app.getCurrentTask === 'function') ? app.getCurrentTask() : app.currentTask;
    if (app.molEditor && app.currentStageData?.molecules?.[app.selectedMolIndex]) {
      const curMol = app.currentStageData.molecules[app.selectedMolIndex];
      const savedLocked = curMol.locked;
      const savedRole = curMol.role;
      const savedScaf = curMol.is_scaffold;
      Object.assign(curMol, app.molEditor.getData());
      if (savedLocked !== undefined) curMol.locked = savedLocked;
      if (savedRole) curMol.role = savedRole;
      if (savedScaf !== undefined) curMol.is_scaffold = savedScaf;
      if (!app.stageData) app.stageData = {};
      app.stageData.mol = app.currentStageData;
    }
    if (task?.id && app._compoundDirtyTasks?.has(task.id) && window.API?.saveStageData && app.currentStageData?.molecules) {
      try {
        await window.API.saveStageData(task.id, 'mol', { molecules: app.currentStageData.molecules }, false);
      } catch (_) {}
    }
  }

  window.StageMolWriteback = { pushMolDataChange, persistPendingMol };
})(window);
