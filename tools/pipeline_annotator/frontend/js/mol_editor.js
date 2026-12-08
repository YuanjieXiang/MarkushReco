/**
 * MarkushReco Pipeline Annotator - Interactive Molecular Graph Editor Core
 * Coordinates canvas rendering, valence watchdog, history stack, and editing APIs.
 */

class MolEditor {
  constructor(canvasEngine, onSelectionChange, onDataChange, onBondTypeChanged) {
    this.engine = canvasEngine;
    this.onSelectionChange = onSelectionChange;
    this.onDataChange = onDataChange;
    // 键型变化回调：工具栏按钮高亮跟随（快捷键/按钮共用同一入口后必须同步）
    this.onBondTypeChanged = onBondTypeChanged || null;

    // 分子结构与模块化括号数据
    this.atoms = [];
    this.bonds = [];
    this.sgroups = [];
    this.brackets = []; // [{id, group_id, type: 'left'|'right'|'subscript', polygon: [[x,y]...], text}]
    this.position_variations = []; // [{ring_id, anchor_idx, branch_nodes, ring_atoms, candidate_atoms}]
    this.selectedPositionVariation = null;
    this.hoveredPvIdx = null;
    this.varPosEditing = null; // { pvIndex, anchorIdx, candidateAtoms, ringAtoms }
    this.showRefBrackets = true;

    // 当前激活工具
    this.activeTool = 'select'; // 'select' | 'atom' | 'bond' | 'bracket-left' | 'bracket-right' | 'bracket-sub' | 'var-pos' | 'delete'
    this.activeSymbol = 'C';
    this.activeBondType = 1;

    // 选中与悬停交互状态
    this.selectedAtoms = new Set(); this.selectedBonds = new Set();
    this.selectedBracket = null; this.selectedBracketVertex = null;
    this.hoverAtomIdx = null; this.hoverBondIdx = null; this.hoverBracketIdx = null;
    this.hoverHandle = null; this.hoverBracketHandle = null;

    // RDKit 实时化学价键自检与红圈告警状态
    this.invalidAtomIndices = new Set();
    this.valenceWarnings = [];
    this.valenceDebounceTimer = null;
    this.diffHighlightEnabled = false;

    // 交互拖拽状态
    this.dragMode = null;
    this.dragStartScreen = { x: 0, y: 0 };
    this.dragStartWorld = { x: 0, y: 0 };
    this.currentWorld = { x: 0, y: 0 };
    this.hasDragged = false;
    this.pendingSingleSelectAtom = null;
    this.bondStartAtom = null;
    this.singleDragAtom = null;
    this.singleDragBracket = null;
    this.transformInitialAtoms = [];
    this.transformBBox = null;
    this.activeHandle = null;

    // 撤销 / 重做历史栈
    this.history = []; this.historyIndex = -1; this.maxHistory = 40;
    this.spacePressed = false;

    this.initEventListeners();
  }

  get hoveredAtomIndex() { return this.hoverAtomIdx; }
  set hoveredAtomIndex(val) { this.hoverAtomIdx = val; }
  get hoveredBondIndex() { return this.hoverBondIdx; }
  set hoveredBondIndex(val) { this.hoverBondIdx = val; }

  onAtomModified(idx, message) {
    this.pushHistory();
    this.notifySelection();
    if (this.engine) this.engine.render();
    if (this.onDataChange) this.onDataChange();
    this.triggerValenceCheck();
    if (message) {
      if (window.app?.showToast) window.app.showToast(message, 'info', 1000);
      else if (window.Toast?.show) window.Toast.show(message, 'info', 1000);
    }
  }

  onBondModified(idx, message) {
    this.pushHistory();
    this.notifySelection();
    if (this.engine) this.engine.render();
    if (this.onDataChange) this.onDataChange();
    this.triggerValenceCheck();
    if (message) {
      if (window.app?.showToast) window.app.showToast(message, 'info', 1000);
      else if (window.Toast?.show) window.Toast.show(message, 'info', 1000);
    }
  }

  handleHoverHotkey(e) {
    if (e.repeat || this.locked) return false;
    const targetAtomIdx = this.hoverAtomIdx !== null ? this.hoverAtomIdx : (this.selectedAtoms && this.selectedAtoms.size === 1 ? Array.from(this.selectedAtoms)[0] : null);
    const targetBondIdx = this.hoverBondIdx !== null ? this.hoverBondIdx : (this.selectedBonds && this.selectedBonds.size === 1 ? Array.from(this.selectedBonds)[0] : null);

    const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
    if (targetAtomIdx !== null && this.atoms[targetAtomIdx]) {
      const atom = this.atoms[targetAtomIdx];
      const key = e.key.toUpperCase(), rawKey = e.key;
      if (rawKey === 'l' || rawKey === 'L') {
        atom.symbol = 'Cl'; atom.label = null; atom.is_human = true;
        window.ChemUtils?.normalizeAtom(atom);
        this.onAtomModified(targetAtomIdx, isEn ? 'Atom modified to Cl' : '原子修改为 Cl');
        return true;
      }
      if (rawKey === 'r' || rawKey === 'R') {
        atom.symbol = '*'; atom.label = 'R1'; atom.is_human = true;
        window.ChemUtils?.normalizeAtom(atom);
        this.onAtomModified(targetAtomIdx, isEn ? 'Atom modified to R1' : '原子修改为 R1');
        return true;
      }
      if (['C', 'N', 'O', 'S', 'P', 'F', 'H', 'B', 'I'].includes(key)) {
        atom.symbol = key; atom.label = null; atom.is_human = true;
        window.ChemUtils?.normalizeAtom(atom);
        this.onAtomModified(targetAtomIdx, isEn ? `Atom modified to ${atom.symbol}` : `原子修改为 ${atom.symbol}`);
        return true;
      }
      if (rawKey === '+' || rawKey === '=') {
        atom.charge = (atom.charge || 0) + 1; atom.is_human = true;
        window.ChemUtils?.normalizeAtom(atom);
        this.onAtomModified(targetAtomIdx, isEn ? `Formal charge set to +${atom.charge}` : `形式电荷设为 +${atom.charge}`);
        return true;
      }
      if (rawKey === '-' || rawKey === '_') {
        atom.charge = (atom.charge || 0) - 1; atom.is_human = true;
        window.ChemUtils?.normalizeAtom(atom);
        this.onAtomModified(targetAtomIdx, isEn ? `Formal charge set to ${atom.charge}` : `形式电荷设为 ${atom.charge}`);
        return true;
      }
    }

    if (targetBondIdx !== null && this.bonds[targetBondIdx]) {
      const b = this.bonds[targetBondIdx], num = parseInt(e.key, 10);
      if (num >= 1 && num <= 6) {
        this.applyBondType(num, isEn ? `Bond changed to type ${num}` : `化学键变更为 ${num} 型`);
        return true;
      }
      if (e.key === ' ' || e.code === 'Space') {
        const orig0 = b[0]; b[0] = b[1]; b[1] = orig0; b[3] = true;
        this.onBondModified(targetBondIdx, isEn ? 'Flipped bond direction' : '翻转化学键朝向');
        return true;
      }
    }
    return false;
  }

  setData(data) {
    if (!data) data = {};
    this.locked = Boolean(data.locked);
    this.atoms = JSON.parse(JSON.stringify(data.atoms || []));
    this.sgroups = JSON.parse(JSON.stringify(data.sgroups || []));
    this.brackets = JSON.parse(JSON.stringify(data.brackets || []));
    this.position_variations = JSON.parse(JSON.stringify(data.position_variations || []));
    this.repeat_units = JSON.parse(JSON.stringify(data.repeat_units || []));
    this.selectedPositionVariation = null;
    this.hoveredPvIdx = null;
    this.varPosEditing = null;

    for (const a of this.atoms) {
      if (window.ChemUtils) window.ChemUtils.normalizeAtom(a);
      if (a.is_human === undefined) a.is_human = false;
    }

    const rawBonds = data.bonds || [];
    this.bonds = [];
    for (let i = 0; i < rawBonds.length; i++) {
      const b = rawBonds[i];
      if (Array.isArray(b)) {
        this.bonds.push([parseInt(b[0]) || 0, parseInt(b[1]) || 0, parseInt(b[2]) || 1, !!b[3]]);
      } else if (typeof b === 'object' && b !== null) {
        const u = b.u !== undefined ? parseInt(b.u) : (b.atom1 !== undefined ? parseInt(b.atom1) : 0);
        const v = b.v !== undefined ? parseInt(b.v) : (b.atom2 !== undefined ? parseInt(b.atom2) : 1);
        const bType = b.type !== undefined ? parseInt(b.type) : (b.bond_type !== undefined ? parseInt(b.bond_type) : (b.order !== undefined ? parseInt(b.order) : 1));
        this.bonds.push([u, v, bType || 1, !!b.is_human]);
      }
    }

    if (this.position_variations.length > 0) {
      for (const pv of this.position_variations) {
        if (!pv.candidate_atoms || pv.candidate_atoms.length === 0) {
          if (window.ChemUtils && typeof window.ChemUtils.calculateRingVacancies === 'function') {
            pv.candidate_atoms = window.ChemUtils.calculateRingVacancies(
              this.atoms, this.bonds, pv.ring_atoms, pv.branch_nodes || (pv.anchor_idx !== undefined ? [pv.anchor_idx] : [])
            );
          } else {
            pv.candidate_atoms = pv.ring_atoms || [];
          }
        }
      }
    }

    this.selectedAtoms.clear();
    this.selectedBonds.clear();
    this.selectedBracket = null;
    this.hoverAtomIdx = null;
    this.hoverBondIdx = null;
    this.hoverBracketIdx = null;
    this.invalidAtomIndices = new Set();
    this.valenceWarnings = [];
    this.hideValenceTooltip();

    this.history = [];
    this.historyIndex = -1;
    this.pushHistory();

    this.notifySelection();
    this.updateCursor();
    if (this.engine) this.engine.render();
    this.triggerValenceCheck();
  }

  getData() {
    return {
      locked: Boolean(this.locked),
      atoms: JSON.parse(JSON.stringify(this.atoms)),
      bonds: JSON.parse(JSON.stringify(this.bonds)),
      sgroups: JSON.parse(JSON.stringify(this.sgroups)),
      brackets: JSON.parse(JSON.stringify(this.brackets)),
      position_variations: JSON.parse(JSON.stringify(this.position_variations || [])),
      repeat_units: JSON.parse(JSON.stringify(this.repeat_units || [])),
    };
  }

  pushHistory() {
    const snapshot = {
      atoms: JSON.parse(JSON.stringify(this.atoms)),
      bonds: JSON.parse(JSON.stringify(this.bonds)),
      brackets: JSON.parse(JSON.stringify(this.brackets)),
      position_variations: JSON.parse(JSON.stringify(this.position_variations || [])),
      repeat_units: JSON.parse(JSON.stringify(this.repeat_units || [])),
    };
    if (this.historyIndex < this.history.length - 1) {
      this.history = this.history.slice(0, this.historyIndex + 1);
    }
    this.history.push(snapshot);
    if (this.history.length > this.maxHistory) {
      this.history.shift();
    }
    this.historyIndex = this.history.length - 1;
  }

  undo() {
    if (this.locked) return;
    if (this.historyIndex > 0) {
      this.historyIndex--;
      const snapshot = this.history[this.historyIndex];
      this.atoms = JSON.parse(JSON.stringify(snapshot.atoms));
      this.bonds = JSON.parse(JSON.stringify(snapshot.bonds));
      this.brackets = JSON.parse(JSON.stringify(snapshot.brackets || []));
      this.position_variations = JSON.parse(JSON.stringify(snapshot.position_variations || []));
      this.repeat_units = JSON.parse(JSON.stringify(snapshot.repeat_units || []));
      this.selectedAtoms.clear();
      this.selectedBonds.clear();
      this.selectedBracket = null;
      this.notifySelection();
      if (this.engine) this.engine.render();
      if (this.onDataChange) this.onDataChange();
      this.triggerValenceCheck();
    }
  }

  redo() {
    if (this.locked) return;
    if (this.historyIndex < this.history.length - 1) {
      this.historyIndex++;
      const snapshot = this.history[this.historyIndex];
      this.atoms = JSON.parse(JSON.stringify(snapshot.atoms));
      this.bonds = JSON.parse(JSON.stringify(snapshot.bonds));
      this.brackets = JSON.parse(JSON.stringify(snapshot.brackets || []));
      this.position_variations = JSON.parse(JSON.stringify(snapshot.position_variations || []));
      this.repeat_units = JSON.parse(JSON.stringify(snapshot.repeat_units || []));
      this.selectedAtoms.clear();
      this.selectedBonds.clear();
      this.selectedBracket = null;
      this.notifySelection();
      if (this.engine) this.engine.render();
      if (this.onDataChange) this.onDataChange();
      this.triggerValenceCheck();
    }
  }

  notifySelection() {
    this.transformBBox = this.computeSelectionBBox();
    if (this.onSelectionChange) {
      this.onSelectionChange({
        selectedAtoms: Array.from(this.selectedAtoms),
        selectedBonds: Array.from(this.selectedBonds),
        selectedBracket: this.selectedBracket,
      });
    }
  }

  addBond(u, v, type = 1) {
    if (this.locked || u === v || !this.atoms[u] || !this.atoms[v]) return;
    if (typeof this.checkAnchorBondConstraint === 'function') {
      if (!this.checkAnchorBondConstraint(u, v)) return;
    }
    const existing = this.bonds.findIndex(b => (b[0] === u && b[1] === v) || (b[0] === v && b[1] === u));
    if (existing !== -1) {
      this.bonds[existing][2] = type;
      this.bonds[existing][3] = true;
    } else {
      this.bonds.push([u, v, type, true]);
    }
    this.commitChange(true);
  }

  deleteAtom(idx) {
    if (this.locked) return;
    if (typeof this.remapPositionVariationsOnAtomDeleted === 'function') {
      this.remapPositionVariationsOnAtomDeleted(idx);
    }
    this.bonds = this.bonds.filter(b => b[0] !== idx && b[1] !== idx);
    this.bonds = this.bonds.map(b => [b[0] > idx ? b[0] - 1 : b[0], b[1] > idx ? b[1] - 1 : b[1], b[2], b[3]]);
    this.atoms.splice(idx, 1);
    this.selectedAtoms.clear();
    this.selectedBonds.clear();
  }

  commitChange(checkValence = true) {
    this.pushHistory();
    this.notifySelection();
    if (this.engine) this.engine.render();
    if (this.onDataChange) this.onDataChange();
    if (checkValence) this.triggerValenceCheck();
  }

  deleteSelected() {
    if (this.locked) return;
    if (this.selectedAtoms.size > 0) {
      const sorted = Array.from(this.selectedAtoms).sort((a, b) => b - a);
      for (const idx of sorted) this.deleteAtom(idx);
      this.selectedAtoms.clear();
      this.commitChange(true);
    } else if (this.selectedBonds.size > 0) {
      const sorted = Array.from(this.selectedBonds).sort((a, b) => b - a);
      for (const idx of sorted) this.bonds.splice(idx, 1);
      this.selectedBonds.clear();
      this.commitChange(true);
    } else if (this.selectedBracket !== null) {
      this.brackets.splice(this.selectedBracket, 1);
      this.selectedBracket = null;
      this.commitChange(false);
    }
  }

  updateCursor() {
    if (!this.engine || !this.engine.topCanvas) return;
    const canvas = this.engine.topCanvas;
    const rectCursor = (window.MolBracketShape && (this.dragMode === 'bracket_rect_drag' || this.hoverBracketHandle))
      ? window.MolBracketShape.cursorForHandle(this.dragMode === 'bracket_rect_drag' ? this.activeHandle : this.hoverBracketHandle) : null;
    if (this.spacePressed || this.dragMode === 'pan') canvas.style.cursor = 'grab';
    else if (this.activeTool === 're-roi') canvas.style.cursor = 'crosshair';
    else if (this.activeTool === 'var-pos') canvas.style.cursor = 'pointer';
    else if (this.hoverHandle === 'rot' || this.hoverBracketHandle === 'rot' || this.dragMode === 'bracket_rotate' || this.dragMode === 'transform_rotate') canvas.style.cursor = 'crosshair';
    else if (this.hoverHandle === 'body' || this.dragMode === 'transform_translate') canvas.style.cursor = 'move';
    else if (rectCursor) canvas.style.cursor = rectCursor;
    else if (this.hoverBracketHandle?.startsWith('vertex_') || this.dragMode === 'bracket_vertex_drag') canvas.style.cursor = 'move';
    else if (this.hoverAtomIdx !== null || this.hoverBondIdx !== null) canvas.style.cursor = 'pointer';
    else if (this.hoverBracketIdx !== null) canvas.style.cursor = 'move';
    else canvas.style.cursor = 'default';
  }

  destroy() {
    if (typeof this.destroyEventListeners === 'function') {
      this.destroyEventListeners();
    }
    if (this.valenceDebounceTimer) {
      clearTimeout(this.valenceDebounceTimer);
      this.valenceDebounceTimer = null;
    }
  }

  render(ctx, scale) {
    // 1. 绘制模块化括号 (委托给 MolBrackets 模块)
    if (window.MolBrackets) {
      window.MolBrackets.drawBrackets(ctx, scale, this);
    }

    // 2. 绘制化学键 (委托给 MolRenderer 模块)
    if (window.MolRenderer) {
      window.MolRenderer.drawBonds(ctx, scale, this);
    }

    // 3. 绘制可变位置基团专用虚线与候选光环图层 (Position Variations)
    if (window.MolRenderer && typeof window.MolRenderer.drawPositionVariations === 'function') {
      window.MolRenderer.drawPositionVariations(ctx, scale, this);
    }

    // 4. 绘制原子与变换包围盒 (委托给 MolRenderer 模块)
    if (window.MolRenderer) {
      window.MolRenderer.drawAtoms(ctx, scale, this);
      if (this.transformBBox && this.selectedAtoms.size > 1) {
        window.MolRenderer.drawTransformBBox(ctx, scale, this.transformBBox);
      }
    }

    // 3. 绘制动态交互临时图层 (框选、画键、画括号、选区重识)
    if (this.dragMode === 'bond_draw' && this.bondStartAtom !== null && this.atoms[this.bondStartAtom]) {
      const a = this.atoms[this.bondStartAtom];
      ctx.save();
      ctx.strokeStyle = '#3b82f6';
      ctx.lineWidth = 2.0 / scale;
      ctx.setLineDash([4 / scale, 4 / scale]);
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(this.currentWorld.x, this.currentWorld.y);
      ctx.stroke();
      ctx.restore();
    } else if (this.dragMode === 'box_select') {
      const minX = Math.min(this.dragStartWorld.x, this.currentWorld.x);
      const maxX = Math.max(this.dragStartWorld.x, this.currentWorld.x);
      const minY = Math.min(this.dragStartWorld.y, this.currentWorld.y);
      const maxY = Math.max(this.dragStartWorld.y, this.currentWorld.y);
      ctx.save();
      ctx.fillStyle = 'rgba(59, 130, 246, 0.15)';
      ctx.strokeStyle = '#3b82f6';
      ctx.lineWidth = 1.0 / scale;
      ctx.fillRect(minX, minY, maxX - minX, maxY - minY);
      ctx.strokeRect(minX, minY, maxX - minX, maxY - minY);
      ctx.restore();
    } else if (this.dragMode === 'bracket_draw') {
      const minX = Math.min(this.dragStartWorld.x, this.currentWorld.x);
      const maxX = Math.max(this.dragStartWorld.x, this.currentWorld.x);
      const minY = Math.min(this.dragStartWorld.y, this.currentWorld.y);
      const maxY = Math.max(this.dragStartWorld.y, this.currentWorld.y);
      ctx.save();
      ctx.fillStyle = 'rgba(139, 92, 246, 0.15)';
      ctx.strokeStyle = '#8b5cf6';
      ctx.lineWidth = 1.5 / scale;
      ctx.setLineDash([3 / scale, 3 / scale]);
      ctx.fillRect(minX, minY, maxX - minX, maxY - minY);
      ctx.strokeRect(minX, minY, maxX - minX, maxY - minY);
      ctx.restore();
    } else if (this.dragMode === 'roi_reidentify_draw' || this.dragMode === 'reocr_atom_draw') {
      const minX = Math.min(this.dragStartWorld.x, this.currentWorld.x);
      const maxX = Math.max(this.dragStartWorld.x, this.currentWorld.x);
      const minY = Math.min(this.dragStartWorld.y, this.currentWorld.y);
      const maxY = Math.max(this.dragStartWorld.y, this.currentWorld.y);
      ctx.save();
      ctx.fillStyle = 'rgba(14, 165, 233, 0.18)';
      ctx.strokeStyle = '#0284c7';
      ctx.lineWidth = 1.8 / scale;
      ctx.setLineDash([4 / scale, 3 / scale]);
      ctx.fillRect(minX, minY, maxX - minX, maxY - minY);
      ctx.strokeRect(minX, minY, maxX - minX, maxY - minY);
      // Target crosshair in center
      const cx = (minX + maxX) / 2;
      const cy = (minY + maxY) / 2;
      const chLen = 7 / scale;
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.moveTo(cx - chLen, cy); ctx.lineTo(cx + chLen, cy);
      ctx.moveTo(cx, cy - chLen); ctx.lineTo(cx, cy + chLen);
      ctx.stroke();
      ctx.restore();
    }
  }
}

// 混合空间计算与命中测试模块
if (window.MolGeometry) {
  Object.assign(MolEditor.prototype, window.MolGeometry);
}

// 混合鼠标与手柄交互模块
if (window.MolSelection) {
  Object.assign(MolEditor.prototype, window.MolSelection);
}

if (window.MolInteractions) {
  Object.assign(MolEditor.prototype, window.MolInteractions);
}

// 混合化合价自检与告警气泡模块
if (window.MolValenceWatchdog) {
  Object.assign(MolEditor.prototype, window.MolValenceWatchdog);
}

// 混合化学键键型修改入口（工具栏/快捷键/属性面板共用）
if (window.MolBondType) {
  Object.assign(MolEditor.prototype, window.MolBondType);
}

// 混合可变位置基团交互编辑与环探测模块
if (window.MolPositionVariation) {
  Object.assign(MolEditor.prototype, window.MolPositionVariation);
}

window.MolEditor = MolEditor;
