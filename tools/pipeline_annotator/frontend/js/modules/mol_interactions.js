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
        if (this.handleHoverHotkey && this.handleHoverHotkey(e)) { e.preventDefault(); return; }
        if (e.key === 'Delete' || e.key === 'Backspace') { this.deleteSelected(); e.preventDefault(); }
      };
      this._boundKeyUp = (e) => { if (e.code === 'Space') this.spacePressed = false; };

      canvas.addEventListener('mousedown', this._boundMouseDown);
      window.addEventListener('mousemove', this._boundMouseMove);
      window.addEventListener('mouseup', this._boundMouseUp);
      window.addEventListener('keydown', this._boundKeyDown);
      window.addEventListener('keyup', this._boundKeyUp);
    },

    destroyEventListeners() {
      if (this.engine?.topCanvas && this._boundMouseDown) this.engine.topCanvas.removeEventListener('mousedown', this._boundMouseDown);
      if (this._boundMouseMove) window.removeEventListener('mousemove', this._boundMouseMove);
      if (this._boundMouseUp) window.removeEventListener('mouseup', this._boundMouseUp);
      if (this._boundKeyDown) window.removeEventListener('keydown', this._boundKeyDown);
      if (this._boundKeyUp) window.removeEventListener('keyup', this._boundKeyUp);
      this._boundMouseDown = this._boundMouseMove = this._boundMouseUp = this._boundKeyDown = this._boundKeyUp = null;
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

      // 0. 优先检测多选框旋转把手 (rot 位于外侧，不会与原子重叠)
      if (!this.locked && this.transformBBox && this.selectedAtoms.size > 1) {
        const transformHandle = this.hitTestTransformHandles(worldPos.x, worldPos.y);
        if (transformHandle === 'rot') {
          this.dragMode = 'transform_rotate';
          this.activeHandle = 'rot';
          this.transformInitialAtoms = Array.from(this.selectedAtoms).map(idx => ({ idx, x: this.atoms[idx].x, y: this.atoms[idx].y }));
          this.updateCursor();
          return;
        }
      }

      // 1. 检查单选括号把手 (旋转/缩放/顶点微调/整体移动)
      if (!this.locked && this.selectedBracket !== null && this.brackets[this.selectedBracket] && window.MolBrackets) {
        const bHandle = window.MolBrackets.hitTestBracketHandles(this.brackets[this.selectedBracket], worldPos.x, worldPos.y, this.engine.scale, { forceVertex: !!e.altKey });
        // 括号“内部”命中(body)优先让位给原子/键：否则选中括号后，括号范围内既点不到原子、
        // 也无法在其中拉框，整块区域变成点击死区。
        const bodyPassThrough = bHandle === 'body'
          && (this.findAtomAt(worldPos.x, worldPos.y, 14) !== null || this.findBondAt(worldPos.x, worldPos.y, 10) !== null);
        if (bHandle && !bodyPassThrough) {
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
          } else if (bHandle === 'body') {
            this.dragMode = 'bracket_drag';
          } else if (window.MolBracketShape && (bHandle.startsWith('corner_') || bHandle.startsWith('edge_'))) {
            // 矩形模式：拖角/拖边整体缩放，形状始终保持矩形
            this.activeHandle = bHandle;
            this.bracketRectInitial = window.MolBracketShape.rectOfPolygon(b.polygon);
            this.dragMode = 'bracket_rect_drag';
          } else {
            this.activeHandle = bHandle;
            this.dragMode = 'bracket_scale';
          }
          this.updateCursor();
          return;
        }
      }

      if (this.locked && this.activeTool !== 'select') return;

      // 2. 工具分发
      if (this.activeTool === 'select') {
        let hitAtomNode = this.findAtomNodeAt(worldPos.x, worldPos.y, 8);
        if (hitAtomNode === null) {
          // 已选中的原子：命中半径放宽到标签半径，保证「选中后按住即可拖动」，
          // 未选中的原子仍用 8px 圆心半径，避免抢走拉框多选的起点。
          const nearAtom = this.findAtomAt(worldPos.x, worldPos.y, 14);
          if (nearAtom !== null && this.selectedAtoms.has(nearAtom)) hitAtomNode = nearAtom;
        }
        if (hitAtomNode !== null) {
          this.dragMode = 'atom_node_target';
          this.pendingAtomNode = hitAtomNode;
          this.pendingShiftKey = e.shiftKey;
          if (!this.locked) {
            if (this.selectedAtoms.has(hitAtomNode)) {
              this.transformInitialAtoms = Array.from(this.selectedAtoms).map(idx => ({ idx, x: this.atoms[idx].x, y: this.atoms[idx].y }));
            } else {
              this.transformInitialAtoms = [{ idx: hitAtomNode, x: this.atoms[hitAtomNode].x, y: this.atoms[hitAtomNode].y }];
            }
          }
        } else {
          // 未直接命中原子物理圆心：先记录单击候选，再决定「整体平移」还是「拉框多选」
          this.captureClickCandidates(worldPos, e);
          const handle = (!this.locked && this.selectedAtoms.size > 1)
            ? this.hitTestTransformHandles(worldPos.x, worldPos.y) : null;
          // 在多选包围盒内部按下并拖动 = 整体平移；按住 Alt 可强制改为拉框多选。
          // 括号 / 可变位置基团是独立可拖对象，命中它们时不抢走交互。
          const canTranslate = handle === 'body' && !e.altKey
            && this.pendingClickBracket === null
            && this.pendingClickPv === null;
          if (canTranslate) {
            this.dragMode = 'transform_translate';
            this.activeHandle = 'body';
            this.transformInitialAtoms = Array.from(this.selectedAtoms).map(idx => ({ idx, x: this.atoms[idx].x, y: this.atoms[idx].y }));
          } else {
            this.dragMode = 'box_select';
          }
          this.engine.renderTop();
        }
      } else if (this.activeTool === 'atom') {
        const hitAtom = this.findAtomAt(worldPos.x, worldPos.y, 14);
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
        const hitAtom = this.findAtomAt(worldPos.x, worldPos.y, 16);
        if (hitAtom !== null) { this.dragMode = 'bond_draw'; this.bondStartAtom = hitAtom; }
      } else if (['bracket-left', 'bracket-right', 'bracket-sub'].includes(this.activeTool)) {
        this.dragMode = 'bracket_draw';
      } else if (this.activeTool === 'var-pos') {
        const hitAtom = this.findAtomAt(worldPos.x, worldPos.y, 14);
        const hitBond = hitAtom === null ? this.findBondAt(worldPos.x, worldPos.y, 10) : null;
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
          this.hoverAtomIdx = this.hoverBondIdx = this.hoverBracketIdx = this.hoverHandle = this.hoverBracketHandle = null;
          this.hideValenceTooltip(); this.updateCursor(); this.engine.renderTop();
        }
        return;
      }

      const screenPos = this.getCanvasRelativePos(e);
      const worldPos = this.engine.screenToWorld(screenPos.x, screenPos.y);
      this.currentWorld = { ...worldPos };

      if (!this.dragMode) {
        const prevAtom = this.hoverAtomIdx, prevBracket = this.hoverBracketIdx, prevHandle = this.hoverBracketHandle || this.hoverHandle;
        this.hoverHandle = (this.transformBBox && this.selectedAtoms.size > 1) ? this.hitTestTransformHandles(worldPos.x, worldPos.y) : null;
        this.hoverBracketHandle = (this.selectedBracket !== null && this.brackets[this.selectedBracket] && window.MolBrackets)
          ? window.MolBrackets.hitTestBracketHandles(this.brackets[this.selectedBracket], worldPos.x, worldPos.y, this.engine.scale) : null;

        const handleBlocksAtom = (this.hoverHandle && this.hoverHandle !== 'body') || (this.hoverBracketHandle && this.hoverBracketHandle !== 'body');
        this.hoverAtomIdx = handleBlocksAtom ? null : this.findAtomAt(worldPos.x, worldPos.y, 14);
        this.hoverBondIdx = (handleBlocksAtom || this.hoverAtomIdx !== null) ? null : this.findBondAt(worldPos.x, worldPos.y, 10);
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
          this.updateCursor(); this.engine.renderTop();
        }
        return;
      }

      // 拖拽逻辑
      if (this.dragMode === 'pan') {
        this.engine.pan(e.clientX - this.dragStartScreen.x, e.clientY - this.dragStartScreen.y);
        this.dragStartScreen = { x: e.clientX, y: e.clientY };
        return;
      }

      if (this.dragMode === 'atom_node_target' || this.dragMode === 'atom_drag') {
        const dist = Math.hypot(e.clientX - this.dragStartScreen.x, e.clientY - this.dragStartScreen.y);
        if (dist > 4) {
          this.hasDragged = true;
          this.dragMode = 'atom_drag';
          if (this.pendingAtomNode !== null && !this.selectedAtoms.has(this.pendingAtomNode) && !this.pendingShiftKey) {
            this.selectedAtoms.clear(); this.selectedAtoms.add(this.pendingAtomNode);
            this.notifySelection();
          }
        }
        if (this.dragMode === 'atom_drag' && this.transformInitialAtoms) {
          const dx = worldPos.x - this.dragStartWorld.x, dy = worldPos.y - this.dragStartWorld.y;
          for (const item of this.transformInitialAtoms) {
            if (this.atoms[item.idx]) {
              this.atoms[item.idx].x = Math.round((item.x + dx) * 10) / 10;
              this.atoms[item.idx].y = Math.round((item.y + dy) * 10) / 10;
            }
          }
          this.refreshTransformBBoxDuringDrag();
          this.engine.renderTop();
        }
        return;
      }

      // 多选整体平移：起点取按下瞬间的快照坐标，避免逐帧累加误差
      if (this.dragMode === 'transform_translate' && this.transformInitialAtoms) {
        const dist = Math.hypot(e.clientX - this.dragStartScreen.x, e.clientY - this.dragStartScreen.y);
        if (dist > 4) {
          this.hasDragged = true;
          const dx = worldPos.x - this.dragStartWorld.x, dy = worldPos.y - this.dragStartWorld.y;
          const r10 = v => { const res = Math.round(v * 10) / 10; return Object.is(res, -0) ? 0 : res; };
          for (const item of this.transformInitialAtoms) {
            if (this.atoms[item.idx]) {
              this.atoms[item.idx].x = r10(item.x + dx);
              this.atoms[item.idx].y = r10(item.y + dy);
            }
          }
          this.refreshTransformBBoxDuringDrag();
          this.engine.renderTop();
        }
        return;
      }

      if (this.dragMode === 'box_select') {
        const dist = Math.hypot(e.clientX - this.dragStartScreen.x, e.clientY - this.dragStartScreen.y);
        if (dist > 4) {
          this.hasDragged = true;
          const minX = Math.min(this.dragStartWorld.x, worldPos.x), maxX = Math.max(this.dragStartWorld.x, worldPos.x);
          const minY = Math.min(this.dragStartWorld.y, worldPos.y), maxY = Math.max(this.dragStartWorld.y, worldPos.y);

          this.selectedAtoms = new Set(this._boxSelectInitial || []);
          for (let i = 0; i < this.atoms.length; i++) {
            const a = this.atoms[i];
            if (a && a.x >= minX && a.x <= maxX && a.y >= minY && a.y <= maxY) {
              this.selectedAtoms.add(i);
            }
          }
          this.selectedBonds.clear(); this.selectedBracket = null; this.selectedPositionVariation = null;
        }
        this.engine.renderTop();
        return;
      }

      if (this.dragMode === 'transform_rotate' && this.transformInitialAtoms && this.transformBBox) {
        this.hasDragged = true;
        const { cx, cy } = this.transformBBox;
        const startAngle = Math.atan2(this.dragStartWorld.y - cy, this.dragStartWorld.x - cx);
        const curAngle = Math.atan2(worldPos.y - cy, worldPos.x - cx);
        const dTheta = curAngle - startAngle;
        const cos = Math.cos(dTheta), sin = Math.sin(dTheta);
        const r10 = v => { const res = Math.round(v * 10) / 10; return Object.is(res, -0) ? 0 : res; };
        for (const item of this.transformInitialAtoms) {
          if (this.atoms[item.idx]) {
            this.atoms[item.idx].x = r10(cx + (item.x - cx) * cos - (item.y - cy) * sin);
            this.atoms[item.idx].y = r10(cy + (item.x - cx) * sin + (item.y - cy) * cos);
          }
        }
        this.refreshTransformBBoxDuringDrag();
        this.engine.renderTop();
        return;
      }

      if (this.dragMode === 'bracket_rect_drag' && this.singleDragBracket && this.bracketRectInitial) {
        // 矩形缩放：位移相对 mousedown 快照计算，避免逐帧累加漂移
        const dx = worldPos.x - this.dragStartWorld.x, dy = worldPos.y - this.dragStartWorld.y;
        if (Math.hypot(dx, dy) > 4) this.hasDragged = true;
        const b = this.brackets[this.singleDragBracket.idx];
        if (b && this.hasDragged && window.MolBracketShape
          && window.MolBracketShape.applyHandleDrag(b, this.bracketRectInitial, this.activeHandle, dx, dy)) {
          this.engine.renderTop();
        }
        return;
      }

      if (this.dragMode === 'bracket_drag' && this.singleDragBracket) {
        this.hasDragged = true;
        const dx = worldPos.x - this.dragStartWorld.x, dy = worldPos.y - this.dragStartWorld.y;
        const b = this.brackets[this.singleDragBracket.idx];
        if (b && this.singleDragBracket.initialPolygon) {
          b.polygon = this.singleDragBracket.initialPolygon.map(pt => [Math.round((pt[0] + dx) * 10) / 10, Math.round((pt[1] + dy) * 10) / 10]);
        }
        this.engine.renderTop();
        return;
      }

      if (this.dragMode === 'bracket_rotate' && this.singleDragBracket) {
        this.hasDragged = true;
        const b = this.brackets[this.singleDragBracket.idx];
        if (b && this.singleDragBracket.initialPolygon) {
          const { cx, cy, initialAngle, initialPolygon } = this.singleDragBracket;
          const curAngle = Math.atan2(worldPos.y - cy, worldPos.x - cx);
          const startAngle = initialAngle !== undefined ? initialAngle : Math.atan2(this.dragStartWorld.y - cy, this.dragStartWorld.x - cx);
          const dTheta = curAngle - startAngle, cos = Math.cos(dTheta), sin = Math.sin(dTheta);
          const r10 = v => { const res = Math.round(v * 10) / 10; return Object.is(res, -0) ? 0 : res; };
          b.polygon = initialPolygon.map(([px, py]) => [r10(cx + (px - cx) * cos - (py - cy) * sin), r10(cy + (px - cx) * sin + (py - cy) * cos)]);
        }
        this.engine.renderTop();
        return;
      }

      if (this.dragMode === 'bracket_vertex_drag' && this.singleDragBracket) {
        this.hasDragged = true;
        const b = this.brackets[this.singleDragBracket.idx];
        const vIdx = this.selectedBracketVertex;
        if (b && b.polygon && vIdx !== undefined && vIdx >= 0 && vIdx < b.polygon.length) {
          b.polygon[vIdx] = [Math.round(worldPos.x * 10) / 10, Math.round(worldPos.y * 10) / 10];
        }
        this.engine.renderTop();
        return;
      }

      if (['bond_draw', 'bracket_draw', 'reocr_atom_draw', 'roi_reidentify_draw'].includes(this.dragMode)) {
        this.engine.renderTop();
      }
    },

    handleMouseUp(e) {
      if (!this.dragMode) return;
      const screenPos = this.getCanvasRelativePos(e);
      const worldPos = this.engine.screenToWorld(screenPos.x, screenPos.y);

      if (this.dragMode === 'atom_node_target' || this.dragMode === 'atom_drag') {
        if (!this.hasDragged && this.pendingAtomNode !== null) {
          const target = this.pendingAtomNode;
          if (e.shiftKey) {
            if (this.selectedAtoms.has(target)) this.selectedAtoms.delete(target);
            else this.selectedAtoms.add(target);
          } else {
            this.selectedAtoms.clear(); this.selectedAtoms.add(target);
          }
          this.selectedBonds.clear(); this.selectedBracket = null; this.selectedPositionVariation = null;
          this.notifySelection();
        } else if (this.hasDragged) {
          this.pushHistory(); this.notifySelection();
          if (this.onDataChange) this.onDataChange();
        }
      } else if (this.dragMode === 'box_select') {
        if (this.hasDragged) {
          this.notifySelection();
        } else {
          // 单击选择判定
          this.applyClickSelection(e);
        }
      } else if (this.dragMode === 'transform_translate') {
        if (this.hasDragged) {
          this.pushHistory(); this.notifySelection();
          if (this.onDataChange) this.onDataChange();
        } else {
          // 在多选包围盒内单击（未拖动）：回退为普通单击选择
          this.applyClickSelection(e);
        }
      } else if (['transform_rotate', 'bracket_drag', 'bracket_rotate', 'bracket_vertex_drag', 'bracket_rect_drag'].includes(this.dragMode)) {
        if (this.hasDragged) {
          this.pushHistory(); this.notifySelection();
          if (this.onDataChange) this.onDataChange();
        } else if (this.dragMode === 'bracket_drag') {
          // 选中括号后单击其内部空白（未拖动）= 取消选中：括号内部大多是画布背景，
          // 单击必须能取消选中，不能什么都不做。
          this.clearSelectionAll();
        }
      } else if (this.dragMode === 'bond_draw') {
        const endAtom = this.findAtomAt(worldPos.x, worldPos.y, 16);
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
          if (window.MolBrackets && window.MolBrackets.nextGroupId) {
            nextGid = window.MolBrackets.nextGroupId(this.brackets, bType, this.selectedBracket);
          } else if (this.brackets.length > 0) {
            nextGid = Math.max(...this.brackets.map(b => b.group_id || 1)) + (bType === 'left' ? 1 : 0);
          }

          const r10 = v => Math.round(v * 10) / 10;
          this.brackets.push({
            id: this.brackets.length, group_id: nextGid, type: bType,
            polygon: [[r10(minX), r10(minY)], [r10(maxX), r10(minY)], [r10(maxX), r10(maxY)], [r10(minX), r10(maxY)]],
            text: bType === 'subscript' ? 'n' : null,
          });
          this.selectedBracket = this.brackets.length - 1;
          this.pushHistory(); this.notifySelection();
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
      }

      this.dragMode = this.activeHandle = this.singleDragBracket = this.selectedBracketVertex = this.bracketRectInitial = null;
      this.pendingAtomNode = this.pendingClickAtom = this.pendingClickBond = this.pendingClickBracket = this.pendingClickPv = null;
      this._boxSelectInitial = null;
      this.transformInitialAtoms = [];
      this.hasDragged = false;
      this.updateCursor();
      this.engine.renderTop();
    }
  };

  window.MolInteractions = MolInteractions;
})(window);
