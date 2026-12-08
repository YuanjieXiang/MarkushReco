/**
 * MarkushReco Pipeline Annotator - Molecule Selection Resolution
 * Resolves "what did the user press on" into click candidates, and applies the
 * click-selection semantics (single / shift-extend / clear) for the select tool.
 * Kept separate from mol_interactions.js so the drag state machine stays readable.
 */
(function (window) {
  'use strict';

  const MolSelection = {
    // 记录「按下点的所有可单击候选」，供未发生拖拽的单击回退判定使用
    captureClickCandidates(worldPos, e) {
      this.pendingClickAtom = this.findAtomAt(worldPos.x, worldPos.y, 14);
      this.pendingClickBond = this.pendingClickAtom === null ? this.findBondAt(worldPos.x, worldPos.y, 10) : null;
      this.pendingClickBracket = (this.pendingClickAtom === null && this.pendingClickBond === null) ? this.findBracketAt(worldPos.x, worldPos.y) : null;
      this.pendingClickPv = (this.pendingClickAtom === null && typeof this.findPositionVariationAt === 'function') ? this.findPositionVariationAt(worldPos.x, worldPos.y) : null;
      this.pendingShiftKey = e.shiftKey;
      this._boxSelectInitial = new Set(e.shiftKey ? this.selectedAtoms : []);
    },

    // 清空全部选中（原子 / 键 / 括号 / 可变位置基团）并刷新面板
    clearSelectionAll() {
      this.selectedAtoms.clear(); this.selectedBonds.clear();
      this.selectedBracket = null; this.selectedPositionVariation = null;
      this.notifySelection();
    },

    // 未发生拖拽的单击：按候选优先级完成单选 / 加选 / 取消选择
    applyClickSelection(e) {
      if (this.pendingClickAtom !== null) {
        const aIdx = this.pendingClickAtom;
        if (e.shiftKey) {
          if (this.selectedAtoms.has(aIdx)) this.selectedAtoms.delete(aIdx);
          else this.selectedAtoms.add(aIdx);
        } else {
          this.selectedAtoms.clear(); this.selectedAtoms.add(aIdx);
        }
        this.selectedBonds.clear(); this.selectedBracket = null; this.selectedPositionVariation = null;
      } else if (this.pendingClickBond !== null) {
        const bIdx = this.pendingClickBond;
        if (e.shiftKey) {
          if (this.selectedBonds.has(bIdx)) this.selectedBonds.delete(bIdx);
          else this.selectedBonds.add(bIdx);
        } else {
          this.selectedBonds.clear(); this.selectedBonds.add(bIdx);
        }
        this.selectedAtoms.clear(); this.selectedBracket = null; this.selectedPositionVariation = null;
      } else if (this.pendingClickBracket !== null) {
        this.selectedBracket = this.pendingClickBracket;
        this.selectedAtoms.clear(); this.selectedBonds.clear(); this.selectedPositionVariation = null;
      } else if (this.pendingClickPv !== null) {
        this.selectedPositionVariation = this.pendingClickPv;
        this.selectedAtoms.clear(); this.selectedBonds.clear(); this.selectedBracket = null;
      } else if (!e.shiftKey) {
        this.clearSelectionAll();
        return;
      }
      this.notifySelection();
    }
  };

  window.MolSelection = MolSelection;
})(window);
