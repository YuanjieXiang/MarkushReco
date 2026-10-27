/**
 * MarkushReco Pipeline Annotator - Molecular Graph Interactions
 * Handles mouse events, hit testing prioritization, transform handles,
 * box-select, drawing bonds/brackets, and hotkeys.
 */
(function (window) {
  'use strict';

  const MolInteractions = {
    findBracketAt(worldX, worldY) {
      if (window.MolBrackets && typeof window.MolBrackets.findBracketAt === 'function') {
        return window.MolBrackets.findBracketAt(this.brackets, worldX, worldY, this.engine?.scale || 1);
      }
      return null;
    },

    initEventListeners() {
      if (!this.engine || !this.engine.topCanvas) return;
      this.destroyEventListeners();

      const canvas = this.engine.topCanvas;
      this._boundMouseDown = (e) => this.handleMouseDown(e);
      this._boundMouseMove = (e) => this.handleMouseMove(e);
      this._boundMouseUp = (e) => this.handleMouseUp(e);
      this._boundKeyDown = (e) => {
        const activeTag = document.activeElement ? document.activeElement.tagName : '';
        if (['INPUT', 'TEXTAREA'].includes(activeTag) || document.activeElement.isContentEditable) return;
        if (e.code === 'Space') this.spacePressed = true;
        if (this.handleHoverHotkey(e)) {
          e.preventDefault();
          return;
        }
        if (e.key === 'Delete' || e.key === 'Backspace') {
          this.deleteSelected();
          e.preventDefault();
        }
      };
      this._boundKeyUp = (e) => {
        if (e.code === 'Space') this.spacePressed = false;
      };

      canvas.addEventListener('mousedown', this._boundMouseDown);
      window.addEventListener('mousemove', this._boundMouseMove);
      window.addEventListener('mouseup', this._boundMouseUp);
      window.addEventListener('keydown', this._boundKeyDown);
      window.addEventListener('keyup', this._boundKeyUp);
    },

    destroyEventListeners() {
      if (this.engine?.topCanvas && this._boundMouseDown) {
        this.engine.topCanvas.removeEventListener('mousedown', this._boundMouseDown);
      }
      if (this._boundMouseMove) window.removeEventListener('mousemove', this._boundMouseMove);
      if (this._boundMouseUp) window.removeEventListener('mouseup', this._boundMouseUp);
      if (this._boundKeyDown) window.removeEventListener('keydown', this._boundKeyDown);
      if (this._boundKeyUp) window.removeEventListener('keyup', this._boundKeyUp);
      this._boundMouseDown = null;
      this._boundMouseMove = null;
      this._boundMouseUp = null;
      this._boundKeyDown = null;
      this._boundKeyUp = null;
    },

    handleMouseDown(e) {
      if (e.button === 1 || this.spacePressed) {
        this.dragMode = 'pan';
        this.dragStartScreen = { x: e.clientX, y: e.clientY };
        return;
      }
      if (e.button !== 0) return;

      const screenPos = this.getCanvasRelativePos(e);
      const worldPos = this.engine.screenToWorld(screenPos.x, screenPos.y);
      this.dragStartScreen = { x: e.clientX, y: e.clientY };
      this.dragStartWorld = { ...worldPos };
      this.currentWorld = { ...worldPos };
      this.hasDragged = false;
      this.pendingSingleSelectAtom = null;

      // 0. 优先检测多选框旋转把手 (rot 位于外侧，不会与原子重叠)
      let transformHandle = null;
      if (!this.locked && this.transformBBox && this.selectedAtoms.size > 1) {
        transformHandle = this.hitTestTransformHandles(worldPos.x, worldPos.y);
        if (transformHandle === 'rot') {
          this.dragMode = 'transform_rotate';
          this.activeHandle = 'rot';
          this.transformInitialAtoms = Array.from(this.selectedAtoms).map(idx => ({
            idx, x: this.atoms[idx].x, y: this.atoms[idx].y,
          }));
          this.updateCursor();
          return;
        }
      }

      // 1. 检查单选括号旋转/缩放/顶点微调把手 (排除 body)
      let bHandle = null;
      if (!this.locked && this.selectedBracket !== null && this.brackets[this.selectedBracket] && window.MolBrackets) {
        bHandle = window.MolBrackets.hitTestBracketHandles(this.brackets[this.selectedBracket], worldPos.x, worldPos.y, this.engine.scale);
        if (bHandle && bHandle !== 'body') {
          const b = this.brackets[this.selectedBracket];
          const bbox = window.MolBrackets.getPolygonBBox(b.polygon);
          this.singleDragBracket = {
            idx: this.selectedBracket, initialPolygon: JSON.parse(JSON.stringify(b.polygon)),
            cx: bbox.cx, cy: bbox.cy, initialBBox: bbox,
            initialAngle: Math.atan2(worldPos.y - bbox.cy, worldPos.x - bbox.cx),
          };
          if (bHandle === 'rot') this.dragMode = 'bracket_rotate';
          else if (bHandle.startsWith('vertex_')) {
            this.selectedBracketVertex = parseInt(bHandle.split('_')[1]);
            this.dragMode = 'bracket_vertex_drag';
          } else {
            this.activeHandle = bHandle;
            this.dragMode = 'bracket_scale';
          }
          this.updateCursor();
          return;
        }
      }

      // 2. BUG 1 修复：优先原子精准命中判定，杜绝被变换包围盒截获
      const hitAtom = this.findAtomAt(worldPos.x, worldPos.y);
      const hitBond = hitAtom === null ? this.findBondAt(worldPos.x, worldPos.y) : null;

      // 3. 仅当未命中任何原子或键时，才响应多选区域变换缩放把手或整体平移
      if (!this.locked && hitAtom === null && hitBond === null && transformHandle) {
        if (transformHandle === 'body') {
          this.dragMode = 'transform_translate';
          this.activeHandle = 'body';
        } else {
          this.dragMode = 'transform_scale';
          this.activeHandle = transformHandle;
        }
        this.transformInitialAtoms = Array.from(this.selectedAtoms).map(idx => ({
          idx, x: this.atoms[idx].x, y: this.atoms[idx].y,
        }));
        this.updateCursor();
        return;
      }

      // 4. 括号整体平移
      if (!this.locked && hitAtom === null && hitBond === null && bHandle === 'body') {
        const b = this.brackets[this.selectedBracket];
        const bbox = window.MolBrackets ? window.MolBrackets.getPolygonBBox(b.polygon) : { cx: 0, cy: 0 };
        this.singleDragBracket = { idx: this.selectedBracket, initialPolygon: JSON.parse(JSON.stringify(b.polygon)), cx: bbox.cx, cy: bbox.cy, initialBBox: bbox };
        this.dragMode = 'bracket_drag';
        this.updateCursor();
        return;
      }

      const hitBracket = (hitAtom === null && hitBond === null) ? this.findBracketAt(worldPos.x, worldPos.y) : null;
      if (this.locked && this.activeTool !== 'select') return;

      // 根据当前工具模式分发
      if (this.activeTool === 'select') {
        if (hitAtom !== null) {
          if (e.shiftKey) {
            if (this.selectedAtoms.has(hitAtom)) this.selectedAtoms.delete(hitAtom);
            else this.selectedAtoms.add(hitAtom);
            this.selectedBonds.clear(); this.selectedBracket = null; this.pendingSingleSelectAtom = null;
          } else {
            if (this.selectedAtoms.has(hitAtom) && this.selectedAtoms.size > 1) {
              this.pendingSingleSelectAtom = hitAtom;
            } else {
              this.selectedAtoms.clear(); this.selectedAtoms.add(hitAtom);
              this.selectedBonds.clear(); this.selectedBracket = null; this.pendingSingleSelectAtom = null;
            }
          }
          if (!this.locked) {
            this.singleDragAtom = hitAtom;
            this.dragMode = 'atom_drag';
            this.transformInitialAtoms = Array.from(this.selectedAtoms).map(idx => ({ idx, x: this.atoms[idx].x, y: this.atoms[idx].y }));
          }
          this.notifySelection();
          this.engine.render();
        } else if (hitBond !== null) {
          if (e.shiftKey) {
            if (this.selectedBonds.has(hitBond)) this.selectedBonds.delete(hitBond);
            else this.selectedBonds.add(hitBond);
          } else {
            this.selectedBonds.clear(); this.selectedBonds.add(hitBond);
            this.selectedAtoms.clear(); this.selectedBracket = null;
          }
          this.notifySelection();
          this.engine.render();
        } else if (hitBracket !== null) {
          this.selectedBracket = hitBracket;
          this.selectedAtoms.clear(); this.selectedBonds.clear();
          if (!this.locked) {
            const b = this.brackets[hitBracket];
            const bbox = window.MolBrackets ? window.MolBrackets.getPolygonBBox(b.polygon) : { cx: 0, cy: 0 };
            this.singleDragBracket = { idx: hitBracket, initialPolygon: JSON.parse(JSON.stringify(b.polygon)), cx: bbox.cx, cy: bbox.cy, initialBBox: bbox };
            this.dragMode = 'bracket_drag';
          }
          this.notifySelection();
          this.engine.render();
        } else {
          const hitPv = typeof this.findPositionVariationAt === 'function' ? this.findPositionVariationAt(worldPos.x, worldPos.y) : null;
          if (hitPv !== null) {
            this.selectedPositionVariation = hitPv;
            this.selectedAtoms.clear(); this.selectedBonds.clear(); this.selectedBracket = null;
            this.notifySelection(); this.engine.render(); return;
          }
          if (!e.shiftKey) {
            this.selectedAtoms.clear(); this.selectedBonds.clear(); this.selectedBracket = null;
            this.selectedPositionVariation = null;
            this.notifySelection();
          }
          this.dragMode = 'box_select';
          this.engine.render();
        }
      } else if (this.activeTool === 'atom') {
        if (hitAtom !== null) {
          const a = this.atoms[hitAtom];
          a.symbol = this.activeSymbol; a.label = null; a.is_human = true;
          if (window.ChemUtils) window.ChemUtils.normalizeAtom(a);
          const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
          this.onAtomModified(hitAtom, isEn ? `Atom symbol changed to ${a.symbol}` : `原子符号修改为 ${a.symbol}`);
        } else {
          const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
          const newAtom = { x: Math.round(worldPos.x * 10) / 10, y: Math.round(worldPos.y * 10) / 10, symbol: this.activeSymbol, label: null, is_human: true };
          if (window.ChemUtils) window.ChemUtils.normalizeAtom(newAtom);
          this.atoms.push(newAtom);
          this.selectedAtoms.clear(); this.selectedAtoms.add(this.atoms.length - 1);
          this.onAtomModified(this.atoms.length - 1, isEn ? `Added new atom ${newAtom.symbol}` : `添加新原子 ${newAtom.symbol}`);
        }
      } else if (this.activeTool === 'bond') {
        if (hitAtom !== null) { this.dragMode = 'bond_draw'; this.bondStartAtom = hitAtom; }
      } else if (['bracket-left', 'bracket-right', 'bracket-sub'].includes(this.activeTool)) {
        this.dragMode = 'bracket_draw';
      } else if (this.activeTool === 'var-pos') {
        if (hitAtom !== null) {
          if (typeof this.handleVarPosAtomClick === 'function') this.handleVarPosAtomClick(hitAtom);
        } else if (hitBond !== null) {
          if (typeof this.handleVarPosBondClick === 'function') this.handleVarPosBondClick(hitBond);
        } else if (typeof this.handleVarPosHudClick === 'function') {
          this.handleVarPosHudClick(screenPos.x, screenPos.y);
        }
      } else if (this.activeTool === 're-roi' || this.activeTool === 'reocr-atom') {
        this.dragMode = 'roi_reidentify_draw';
      }
      this.updateCursor();
    },

    handleMouseMove(e) {
      if (!this.engine || !this.engine.topCanvas) return;
      const rect = this.engine.topCanvas.getBoundingClientRect();
      const isInside = (e.clientX >= rect.left && e.clientX <= rect.right && e.clientY >= rect.top && e.clientY <= rect.bottom);

      if (!this.dragMode && !isInside) {
        if (this.hoverAtomIdx !== null || this.hoverBondIdx !== null || this.hoverBracketIdx !== null || this.hoverHandle || this.hoverBracketHandle) {
          this.hoverAtomIdx = null;
          this.hoverBondIdx = null;
          this.hoverBracketIdx = null;
          this.hoverHandle = null;
          this.hoverBracketHandle = null;
          this.hideValenceTooltip();
          this.updateCursor();
          this.engine.render();
        }
        return;
      }

      const screenPos = this.getCanvasRelativePos(e);
      const worldPos = this.engine.screenToWorld(screenPos.x, screenPos.y);
      this.currentWorld = { ...worldPos };

      if (!this.dragMode) {
        const prevAtom = this.hoverAtomIdx;
        const prevBracket = this.hoverBracketIdx;
        const prevHandle = this.hoverBracketHandle || this.hoverHandle;

        if (this.transformBBox && this.selectedAtoms.size > 1) {
          this.hoverHandle = this.hitTestTransformHandles(worldPos.x, worldPos.y);
        } else {
          this.hoverHandle = null;
        }

        if (this.selectedBracket !== null && this.brackets[this.selectedBracket] && window.MolBrackets) {
          this.hoverBracketHandle = window.MolBrackets.hitTestBracketHandles(this.brackets[this.selectedBracket], worldPos.x, worldPos.y, this.engine.scale);
        } else {
          this.hoverBracketHandle = null;
        }

        const handleBlocksAtom = (this.hoverHandle && this.hoverHandle !== 'body') || (this.hoverBracketHandle && this.hoverBracketHandle !== 'body');
        this.hoverAtomIdx = handleBlocksAtom ? null : this.findAtomAt(worldPos.x, worldPos.y, 22);
        this.hoverBondIdx = (handleBlocksAtom || this.hoverAtomIdx !== null) ? null : this.findBondAt(worldPos.x, worldPos.y, 12);
        this.hoverBracketIdx = (this.hoverHandle || this.hoverBracketHandle || this.hoverAtomIdx !== null || this.hoverBondIdx !== null) ? null : this.findBracketAt(worldPos.x, worldPos.y);

        const prevPv = this.hoveredPvIdx;
        this.hoveredPvIdx = (this.hoverAtomIdx === null && typeof this.findPositionVariationAt === 'function')
          ? this.findPositionVariationAt(worldPos.x, worldPos.y) : null;

        if (this.hoverAtomIdx !== null && this.invalidAtomIndices && this.invalidAtomIndices.has(this.hoverAtomIdx)) {
          const warn = (this.valenceWarnings || []).find(w => w.atom_index === this.hoverAtomIdx);
          const atom = this.atoms[this.hoverAtomIdx], sym = atom?.symbol || 'C';
          const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
          const msg = warn?.message || (isEn ? `${sym} valence anomaly (exceeds max allowed valence)` : `${sym} 原子价键异常告警 (超出允许最大价态)`);
          this.showValenceTooltip(msg, e.clientX, e.clientY);
        } else {
          this.hideValenceTooltip();
        }

        const curHandle = this.hoverBracketHandle || this.hoverHandle;
        if (prevAtom !== this.hoverAtomIdx || prevBracket !== this.hoverBracketIdx || prevHandle !== curHandle || prevPv !== this.hoveredPvIdx) {
          this.updateCursor();
          this.engine.render();
        }
        return;
      }

      // 拖拽逻辑
      if (this.dragMode === 'pan') {
        const dx = e.clientX - this.dragStartScreen.x;
        const dy = e.clientY - this.dragStartScreen.y;
        this.engine.pan(dx, dy);
        this.dragStartScreen = { x: e.clientX, y: e.clientY };
        return;
      }

      if (this.dragMode === 'atom_drag') {
        const dist = Math.hypot(e.clientX - this.dragStartScreen.x, e.clientY - this.dragStartScreen.y);
        if (dist > 3) {
          this.hasDragged = true;
        }
        const dx = worldPos.x - this.dragStartWorld.x;
        const dy = worldPos.y - this.dragStartWorld.y;
        for (const item of this.transformInitialAtoms) {
          this.atoms[item.idx].x = Math.round((item.x + dx) * 10) / 10;
          this.atoms[item.idx].y = Math.round((item.y + dy) * 10) / 10;
        }
        this.engine.render();
        return;
      }

      if (this.dragMode === 'bracket_drag' && this.singleDragBracket) {
        this.hasDragged = true;
        const dx = worldPos.x - this.dragStartWorld.x;
        const dy = worldPos.y - this.dragStartWorld.y;
        const b = this.brackets[this.singleDragBracket.idx];
        if (b && this.singleDragBracket.initialPolygon) {
          b.polygon = this.singleDragBracket.initialPolygon.map(pt => [
            Math.round((pt[0] + dx) * 10) / 10,
            Math.round((pt[1] + dy) * 10) / 10,
          ]);
        }
        this.engine.render();
        return;
      }


      if (this.dragMode === 'bracket_rotate' && this.singleDragBracket) {
        this.hasDragged = true;
        const b = this.brackets[this.singleDragBracket.idx];
        if (b && this.singleDragBracket.initialPolygon) {
          const { cx, cy, initialAngle, initialPolygon } = this.singleDragBracket;
          const curAngle = Math.atan2(worldPos.y - cy, worldPos.x - cx);
          const startAngle = initialAngle !== undefined ? initialAngle : Math.atan2(this.dragStartWorld.y - cy, this.dragStartWorld.x - cx);
          const dTheta = curAngle - startAngle;
          const cos = Math.cos(dTheta), sin = Math.sin(dTheta);
          const r10 = v => { const res = Math.round(v * 10) / 10; return Object.is(res, -0) ? 0 : res; };
          b.polygon = initialPolygon.map(([px, py]) => [
            r10(cx + (px - cx) * cos - (py - cy) * sin),
            r10(cy + (px - cx) * sin + (py - cy) * cos),
          ]);
        }
        this.engine.render();
        return;
      }

      if (this.dragMode === 'bracket_vertex_drag' && this.singleDragBracket) {
        this.hasDragged = true;
        const b = this.brackets[this.singleDragBracket.idx];
        const vIdx = this.selectedBracketVertex;
        if (b && b.polygon && vIdx !== undefined && vIdx >= 0 && vIdx < b.polygon.length) {
          b.polygon[vIdx] = [
            Math.round(worldPos.x * 10) / 10,
            Math.round(worldPos.y * 10) / 10,
          ];
        }
        this.engine.render();
        return;
      }

      if (['box_select', 'bond_draw', 'bracket_draw', 'reocr_atom_draw', 'roi_reidentify_draw'].includes(this.dragMode)) {
        this.engine.render();
      }
    },

    handleMouseUp(e) {
      if (!this.dragMode) return;
      const screenPos = this.getCanvasRelativePos(e);
      const worldPos = this.engine.screenToWorld(screenPos.x, screenPos.y);

      if (this.dragMode === 'atom_drag') {
        // BUG 1 修复：如果在多选集合中直接点选了单个原子且无拖拽，精准选定该单原子
        if (!this.hasDragged && this.pendingSingleSelectAtom !== null && !e.shiftKey) {
          this.selectedAtoms.clear();
          this.selectedAtoms.add(this.pendingSingleSelectAtom);
          this.selectedBonds.clear();
          this.selectedBracket = null;
          this.notifySelection();
        } else if (this.hasDragged) {
          this.pushHistory();
          if (this.onDataChange) this.onDataChange();
        }
      } else if (this.dragMode === 'box_select') {
        const minX = Math.min(this.dragStartWorld.x, worldPos.x);
        const maxX = Math.max(this.dragStartWorld.x, worldPos.x);
        const minY = Math.min(this.dragStartWorld.y, worldPos.y);
        const maxY = Math.max(this.dragStartWorld.y, worldPos.y);

        for (let i = 0; i < this.atoms.length; i++) {
          const a = this.atoms[i];
          if (a.x >= minX && a.x <= maxX && a.y >= minY && a.y <= maxY) {
            this.selectedAtoms.add(i);
          }
        }
        this.notifySelection();
      } else if (this.dragMode === 'bond_draw') {
        const endAtom = this.findAtomAt(worldPos.x, worldPos.y);
        if (endAtom !== null && endAtom !== this.bondStartAtom) {
          this.addBond(this.bondStartAtom, endAtom, this.activeBondType);
        } else if (endAtom === null) {
          const newIdx = this.atoms.length;
          const newAtom = { x: Math.round(worldPos.x * 10) / 10, y: Math.round(worldPos.y * 10) / 10, symbol: this.activeSymbol, label: null, is_human: true };
          if (window.ChemUtils) window.ChemUtils.normalizeAtom(newAtom);
          this.atoms.push(newAtom);
          this.addBond(this.bondStartAtom, newIdx, this.activeBondType);
        }
        this.bondStartAtom = null;
      } else if (this.dragMode === 'bracket_draw') {
        const minX = Math.min(this.dragStartWorld.x, worldPos.x), maxX = Math.max(this.dragStartWorld.x, worldPos.x);
        const minY = Math.min(this.dragStartWorld.y, worldPos.y), maxY = Math.max(this.dragStartWorld.y, worldPos.y);

        if (maxX - minX > 5 && maxY - minY > 5) {
          let bType = 'left';
          if (this.activeTool === 'bracket-right') bType = 'right';
          else if (this.activeTool === 'bracket-sub') bType = 'subscript';

          let nextGid = 1;
          if (this.brackets.length > 0) {
            const maxGid = Math.max(...this.brackets.map(b => b.group_id || 1));
            nextGid = maxGid + (bType === 'left' && this.selectedBracket === null ? 1 : 0);
          }

          const r10 = v => Math.round(v * 10) / 10;
          this.brackets.push({
            id: this.brackets.length, group_id: nextGid, type: bType,
            polygon: [[r10(minX), r10(minY)], [r10(maxX), r10(minY)], [r10(maxX), r10(maxY)], [r10(minX), r10(maxY)]],
            text: bType === 'subscript' ? 'n' : null,
          });
          this.selectedBracket = this.brackets.length - 1;
          this.pushHistory();
          this.notifySelection();
          if (this.onDataChange) this.onDataChange();
        }
      } else if (this.dragMode === 'roi_reidentify_draw' || this.dragMode === 'reocr_atom_draw') {
        const minX = Math.min(this.dragStartWorld.x, worldPos.x), maxX = Math.max(this.dragStartWorld.x, worldPos.x);
        const minY = Math.min(this.dragStartWorld.y, worldPos.y), maxY = Math.max(this.dragStartWorld.y, worldPos.y);

        if (maxX - minX >= 8 && maxY - minY >= 8) {
          const bbox = [Math.round(minX), Math.round(minY), Math.round(maxX), Math.round(maxY)];
          if (typeof this.onReIdentifyRoi === 'function') {
            this.onReIdentifyRoi(bbox);
          } else if (typeof this.onReocrAtomPatch === 'function') {
            const center = { x: Math.round(((minX + maxX) / 2) * 10) / 10, y: Math.round(((minY + maxY) / 2) * 10) / 10 };
            this.onReocrAtomPatch(bbox, center);
          }
        }
      } else if (this.hasDragged) {
        this.pushHistory();
        if (this.onDataChange) this.onDataChange();
      }

      this.dragMode = null;
      this.activeHandle = null;
      this.singleDragAtom = null;
      this.singleDragBracket = null;
      this.selectedBracketVertex = null;
      this.pendingSingleSelectAtom = null;
      this.hasDragged = false;
      this.updateCursor();
      this.engine.render();
    }
  };

  window.MolInteractions = MolInteractions;
})(window);
