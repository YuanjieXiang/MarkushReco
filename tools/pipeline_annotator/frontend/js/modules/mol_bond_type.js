/**
 * MarkushReco Pipeline Annotator - Bond Type Editing Mixin
 *
 * 化学键键型的唯一修改入口：工具栏按钮、数字快捷键(1~6)、属性面板下拉框都走这里。
 * 之前三处各写一遍，工具栏只改了“后续绘制用的默认键型”，选中键改不动（用户报的 bug）。
 */

(function (window) {
  'use strict';

  const MolBondType = {
    /** 改键型要作用的目标：已选中的键优先（支持多选），否则取鼠标悬停的键 */
    getBondTypeTargets() {
      if (this.selectedBonds && this.selectedBonds.size > 0) {
        return Array.from(this.selectedBonds).filter((i) => this.bonds[i]);
      }
      if (this.hoverBondIdx !== null && this.bonds[this.hoverBondIdx]) return [this.hoverBondIdx];
      return [];
    },

    /**
     * 修改化学键类型。
     * 有目标时直接改键；没有目标时只更新后续绘制的默认键型（activeBondType）。
     * @param {number} type 键型 1~6
     * @param {string} [message] 变更提示（toast）
     * @returns {boolean} 是否真的改动了键
     */
    applyBondType(type, message) {
      const nextType = parseInt(type, 10) || 1;
      this.activeBondType = nextType;
      if (typeof this.onBondTypeChanged === 'function') this.onBondTypeChanged(nextType);

      let firstChanged = null;
      for (const idx of this.getBondTypeTargets()) {
        const b = this.bonds[idx];
        if (!b || (parseInt(b[2], 10) || 1) === nextType) continue;
        b[2] = nextType;
        b[3] = true;
        if (firstChanged === null) firstChanged = idx;
      }
      if (firstChanged === null) return false;
      this.onBondModified(firstChanged, message);
      return true;
    }
  };

  window.MolBondType = MolBondType;
})(window);
