/**
 * Box & Polygon Canvas Mouse & Keyboard Interaction Handlers
 * Manages selection creation, drag, marquee, multi-select, 4px deadzone pan/zoom, and context menu.
 */

const DRAG_DEADZONE_PX = 4;

const BoxInteractions = {
  DRAG_DEADZONE_PX,
  downScreenPos: null,
  rightDownScreenPos: null,
  rightDragPanning: false,
  isPanning: false,
  panStart: null,
  isMoving: false,
  hasExceededDeadzone: false,
  initialBoxBbox: null,
  isMarqueeSelecting: false,
  marqueeStart: null,

  bindEvents(editor) {
    const canvas = editor.canvas;

    editor._onWheel = (e) => {
      e.preventDefault();
      if (window.BoxContextMenu && typeof window.BoxContextMenu.close === 'function') {
        window.BoxContextMenu.close();
      }
      const rect = canvas.getBoundingClientRect();
      const factor = e.deltaY < 0 ? 1.15 : (1 / 1.15);
      editor._zoomAt(e.clientX - rect.left, e.clientY - rect.top, factor);
    };
    canvas.addEventListener('wheel', editor._onWheel, { passive: false });

    editor._onContextMenu = (e) => {
      e.preventDefault();
      if (this.rightDragPanning) {
        this.rightDragPanning = false;
        return;
      }
      const rect = canvas.getBoundingClientRect();
      const imgPos = editor.screenToImgCoords(e.clientX - rect.left, e.clientY - rect.top);
      const hitBox = editor._hitBox(imgPos);
      if (hitBox && !editor.isSelected(hitBox.id)) {
        editor.setSelectedBoxIds([hitBox.id], true);
      }
      const selectedBoxes = editor.getSelectedBoxes();
      if (typeof editor.options.onContextMenu === 'function') {
        editor.options.onContextMenu(e, hitBox, selectedBoxes);
      } else if (window.BoxContextMenu && typeof window.BoxContextMenu.open === 'function') {
        window.BoxContextMenu.open(e, editor, hitBox, selectedBoxes, editor.options);
      }
    };
    canvas.addEventListener('contextmenu', editor._onContextMenu);

    editor._onDblClick = (e) => {
      const rect = canvas.getBoundingClientRect();
      const imgPos = editor.screenToImgCoords(e.clientX - rect.left, e.clientY - rect.top);
      const hitBox = editor._hitBox(imgPos);
      if (hitBox && typeof editor.options.onDblClickBox === 'function') {
        editor.options.onDblClickBox(hitBox, e);
        return;
      }
      if (editor.selectedBoxId === null) return;
      const selBox = editor.boxes.find((b) => b.id === editor.selectedBoxId);
      if (!selBox || !selBox.polygon || editor.isBoxLocked(selBox)) return;
      const edgeIdx = editor._hitEdge(selBox, imgPos);
      if (edgeIdx >= 0) {
        editor.pushHistory?.();
        selBox.polygon.splice(edgeIdx + 1, 0, [Math.round(imgPos.x), Math.round(imgPos.y)]);
        selBox.is_dirty = true;
        editor._syncBBoxFromPolygon(selBox);
        editor._notifyChange();
        editor.render();
      }
    };
    canvas.addEventListener('dblclick', editor._onDblClick);

    editor._onKeyDown = (e) => {
      const isInput = ['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !isInput && !e.defaultPrevented) {
        const k = e.key.toLowerCase();
        if (k === 'z') { e.preventDefault(); (e.shiftKey ? editor.redo?.() : editor.undo?.()); return; }
        if (k === 'y') { e.preventDefault(); editor.redo?.(); return; }
      }
      if (e.code === 'Space' && !editor.spacePressed && !isInput) {
        e.preventDefault(); editor.spacePressed = true; canvas.style.cursor = 'grab';
        if (typeof editor.options?.onModeChange === 'function') editor.options.onModeChange(editor.mode || 'select');
      } else if (e.key === 'Escape') {
        if (window.BoxContextMenu && typeof window.BoxContextMenu.close === 'function') {
          window.BoxContextMenu.close();
        }
        if (this.isMarqueeSelecting) {
          this.isMarqueeSelecting = false; editor.marqueeRect = null; editor.render();
        } else if (editor.dragMode === 'draw') {
          editor.dragMode = null; editor.drawNewStart = null; editor.isDragging = false;
          editor.setMode('select'); editor.render();
        } else if (editor.getSelectedBoxes().length > 0) {
          editor.setSelectedBoxIds([], true);
        }
      } else if ((e.key === 'Delete' || e.key === 'Backspace') && editor.getSelectedBoxes().length > 0 && !isInput && !e.defaultPrevented) {
        e.preventDefault(); editor.deleteSelectedBoxes();
      }
    };

    editor._onKeyUp = (e) => {
      if (e.code === 'Space') {
        editor.spacePressed = false;
        if (!editor.isPanning) this.updateCursor(editor, editor.currentMouseImgPos || { x: 0, y: 0 });
        if (typeof editor.options?.onModeChange === 'function') editor.options.onModeChange(editor.mode || 'select');
      }
    };
    window.addEventListener('keydown', editor._onKeyDown);
    window.addEventListener('keyup', editor._onKeyUp);

    editor._onMouseDown = (e) => {
      if (window.BoxContextMenu && typeof window.BoxContextMenu.close === 'function' && (!e.target || !e.target.closest?.('#box-context-menu'))) {
        window.BoxContextMenu.close();
      }
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left, my = e.clientY - rect.top;
      const pos = editor.screenToImgCoords(mx, my);
      this.downScreenPos = { x: e.clientX, y: e.clientY };
      this.hasExceededDeadzone = false;
      this.pendingCycleHits = null;

      if (e.button === 2) {
        this.rightDownScreenPos = { x: e.clientX, y: e.clientY };
        this.rightDragPanning = false;
        this.panStart = { x: e.clientX - editor.pan.x, y: e.clientY - editor.pan.y };
        return;
      }

      const mode = editor.mode || editor.options.mode || 'select';
      if (e.button === 1 || editor.spacePressed || mode === 'pan') {
        e.preventDefault();
        this.isPanning = true;
        editor.isPanning = true;
        this.panStart = { x: e.clientX - editor.pan.x, y: e.clientY - editor.pan.y };
        canvas.style.cursor = 'grabbing';
        return;
      }
      if (e.button !== 0) return;
      this.dragStartSnapshot = editor._cloneBoxes ? editor._cloneBoxes() : JSON.parse(JSON.stringify(editor.boxes));

      if (mode === 'draw') {
        if (editor.lockAllBoxes) {
          const isEn = Boolean(window.MRI18n && MRI18n.getLang && MRI18n.getLang() === 'en-US');
          const msg = isEn ? 'All boxes are locked. Unlock before drawing.' : '当前已锁定所有检测框，请先解锁再新建';
          if (window.UI && typeof window.UI.showToast === 'function') window.UI.showToast(msg, 'warning');
          else if (typeof window.showToast === 'function') window.showToast(msg, 'warning', 1800);
          return;
        }
        editor.isDragging = true;
        editor.dragMode = 'draw';
        editor.drawNewStart = pos;
        return;
      }

      if (mode === 'marquee') {
        this.isMarqueeSelecting = true;
        this.marqueeStart = pos;
        editor.marqueeRect = { x1: pos.x, y1: pos.y, x2: pos.x, y2: pos.y };
        editor.render();
        return;
      }

      const selectedBoxes = editor.getSelectedBoxes();
      if (selectedBoxes.length === 1) {
        const selBox = selectedBoxes[0];
        if (selBox && !editor.isBoxLocked(selBox)) {
          if (BoxGeometry.isRectangular(selBox)) {
            const cornerIdx = BoxGeometry.hitRectCorner(selBox, pos, editor.handleSize, editor.scale);
            if (cornerIdx >= 0) {
              editor.isDragging = true;
              editor.dragMode = 'rect-corner';
              editor.dragCornerIdx = cornerIdx;
              editor.dragStart = pos;
              editor.dragBoxOrig = [...selBox.bbox];
              this.initialBoxBbox = [...selBox.bbox];
              return;
            }
            const edgeName = BoxGeometry.hitRectEdge(selBox, pos, editor.handleSize, editor.scale);
            if (edgeName) {
              editor.isDragging = true;
              editor.dragMode = 'rect-edge';
              editor.dragEdgeName = edgeName;
              editor.dragStart = pos;
              editor.dragBoxOrig = [...selBox.bbox];
              this.initialBoxBbox = [...selBox.bbox];
              return;
            }
          } else {
            const vIdx = editor._hitVertex(selBox, pos);
            if (vIdx >= 0) {
              editor.isDragging = true;
              editor.dragMode = 'vertex';
              editor.dragVertexIdx = vIdx;
              editor.dragStart = pos;
              editor.dragBoxOrig = [...selBox.bbox];
              this.initialBoxBbox = [...selBox.bbox];
              editor.dragPolygonOrig = JSON.parse(JSON.stringify(selBox.polygon));
              return;
            }
          }
        }
      }

      const allHits = BoxGeometry.hitBoxesAll ? BoxGeometry.hitBoxesAll(editor.boxes, pos) : [];
      const alreadySelHit = (selectedBoxes.length === 1) ? allHits.find(b => b.id === editor.selectedBoxId) : null;
      const hitBox = (!e.ctrlKey && !e.metaKey && !e.shiftKey && alreadySelHit) ? alreadySelHit : (allHits[0] || editor._hitBox(pos));
      if (hitBox) {
        if (e.ctrlKey || e.metaKey || e.shiftKey) {
          editor.toggleSelectBox(hitBox.id, true);
          return;
        }
        this.pendingCycleHits = (alreadySelHit && allHits.length > 1) ? allHits : null;
        if (!alreadySelHit) editor.setSelectedBoxIds([hitBox.id], true);
        if (!editor.isBoxLocked(hitBox)) {
          this.isMoving = true;
          this.initialBoxBbox = [...hitBox.bbox];
          this.hasExceededDeadzone = false;
          editor.isDragging = true;
          editor.dragMode = 'move';
          editor.dragStart = pos;
          editor.dragBoxOrig = [...hitBox.bbox];
          editor.dragPolygonOrig = JSON.parse(JSON.stringify(hitBox.polygon || []));
        }
      } else {
        this.isMarqueeSelecting = true;
        this.marqueeStart = pos;
        editor.marqueeRect = { x1: pos.x, y1: pos.y, x2: pos.x, y2: pos.y };
        editor.render();
      }
    };
    canvas.addEventListener('mousedown', editor._onMouseDown);

    editor._onMouseMove = (e) => {
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left, my = e.clientY - rect.top;
      const imgPos = editor.screenToImgCoords(mx, my);
      editor.currentMouseImgPos = imgPos;

      if (this.rightDownScreenPos) {
        const rDist = Math.hypot(e.clientX - this.rightDownScreenPos.x, e.clientY - this.rightDownScreenPos.y);
        if (rDist >= DRAG_DEADZONE_PX) {
          this.rightDragPanning = true;
          this.isPanning = true;
          editor.isPanning = true;
          canvas.style.cursor = 'grabbing';
        }
      }

      if (this.isPanning || editor.isPanning) {
        if (this.panStart) {
          editor.pan.x = e.clientX - this.panStart.x;
          editor.pan.y = e.clientY - this.panStart.y;
        }
        editor.render();
        return;
      }

      if (this.isMarqueeSelecting && this.marqueeStart) {
        editor.marqueeRect = { x1: this.marqueeStart.x, y1: this.marqueeStart.y, x2: imgPos.x, y2: imgPos.y };
        editor.render();
        return;
      }

      if (!editor.isDragging) {
        this.updateCursor(editor, imgPos);
        return;
      }

      if (editor.dragMode === 'draw') {
        editor.render();
        this._renderDrawPreview(editor, imgPos);
        return;
      }

      const selBox = editor.boxes.find((b) => b.id === editor.selectedBoxId);
      if (!selBox || editor.isBoxLocked(selBox)) return;

      if (!this.hasExceededDeadzone && this.downScreenPos) {
        const dist = Math.hypot(e.clientX - this.downScreenPos.x, e.clientY - this.downScreenPos.y);
        if (dist < DRAG_DEADZONE_PX) return;
        this.hasExceededDeadzone = true;
        if (this.dragStartSnapshot) {
          editor.pushHistory?.(this.dragStartSnapshot);
          this.dragStartSnapshot = null;
        }
      }

      const dx = imgPos.x - editor.dragStart.x, dy = imgPos.y - editor.dragStart.y;
      if (editor.dragMode === 'rect-edge' && editor.dragBoxOrig) {
        const [origX1, origY1, origX2, origY2] = editor.dragBoxOrig;
        let nx1 = origX1, ny1 = origY1, nx2 = origX2, ny2 = origY2;
        if (editor.dragEdgeName === 'top') ny1 = Math.min(origY2 - 8, Math.round(origY1 + dy));
        else if (editor.dragEdgeName === 'bottom') ny2 = Math.max(origY1 + 8, Math.round(origY2 + dy));
        else if (editor.dragEdgeName === 'left') nx1 = Math.min(origX2 - 8, Math.round(origX1 + dx));
        else if (editor.dragEdgeName === 'right') nx2 = Math.max(origX1 + 8, Math.round(origX2 + dx));
        selBox.bbox = [Math.min(nx1, nx2), Math.min(ny1, ny2), Math.max(nx1, nx2), Math.max(ny1, ny2)];
        selBox.polygon = BoxGeometry.normalizeRectPolygon(selBox.bbox);
      } else if (editor.dragMode === 'rect-corner' && editor.dragBoxOrig) {
        const [origX1, origY1, origX2, origY2] = editor.dragBoxOrig;
        let nx1 = origX1, ny1 = origY1, nx2 = origX2, ny2 = origY2;
        if (editor.dragCornerIdx === 0) {
          nx1 = Math.min(origX2 - 8, Math.round(origX1 + dx)); ny1 = Math.min(origY2 - 8, Math.round(origY1 + dy));
        } else if (editor.dragCornerIdx === 1) {
          nx2 = Math.max(origX1 + 8, Math.round(origX2 + dx)); ny1 = Math.min(origY2 - 8, Math.round(origY1 + dy));
        } else if (editor.dragCornerIdx === 2) {
          nx2 = Math.max(origX1 + 8, Math.round(origX2 + dx)); ny2 = Math.max(origY1 + 8, Math.round(origY2 + dy));
        } else if (editor.dragCornerIdx === 3) {
          nx1 = Math.min(origX2 - 8, Math.round(origX1 + dx)); ny2 = Math.max(origY1 + 8, Math.round(origY2 + dy));
        }
        selBox.bbox = [Math.min(nx1, nx2), Math.min(ny1, ny2), Math.max(nx1, nx2), Math.max(ny1, ny2)];
        selBox.polygon = BoxGeometry.normalizeRectPolygon(selBox.bbox);
      } else if (editor.dragMode === 'vertex' && editor.dragVertexIdx >= 0 && editor.dragPolygonOrig) {
        const origPt = editor.dragPolygonOrig[editor.dragVertexIdx];
        selBox.polygon[editor.dragVertexIdx] = [Math.round(origPt[0] + dx), Math.round(origPt[1] + dy)];
        editor._syncBBoxFromPolygon(selBox);
      } else if (editor.dragMode === 'move' && editor.dragBoxOrig) {
        const [origX1, origY1, origX2, origY2] = editor.dragBoxOrig;
        selBox.bbox = [Math.round(origX1 + dx), Math.round(origY1 + dy), Math.round(origX2 + dx), Math.round(origY2 + dy)];
        if (editor.dragPolygonOrig && editor.dragPolygonOrig.length > 0) {
          for (let i = 0; i < selBox.polygon.length; i++) {
            selBox.polygon[i] = [Math.round(editor.dragPolygonOrig[i][0] + dx), Math.round(editor.dragPolygonOrig[i][1] + dy)];
          }
        } else {
          selBox.polygon = BoxGeometry.normalizeRectPolygon(selBox.bbox);
        }
      }
      if (editor.syncBoxDirty) editor.syncBoxDirty(selBox); else selBox.is_dirty = true;
      editor.render();
    };
    canvas.addEventListener('mousemove', editor._onMouseMove);

    editor._onMouseUp = (e) => {
      if (e.button === 2) {
        this.rightDownScreenPos = null;
        this.isPanning = false;
        editor.isPanning = false;
        canvas.style.cursor = editor.spacePressed ? 'grab' : 'default';
        return;
      }
      if (this.isPanning || editor.isPanning) {
        this.isPanning = false;
        editor.isPanning = false;
        this.panStart = null;
        canvas.style.cursor = editor.spacePressed ? 'grab' : 'default';
      }
      if (this.isMarqueeSelecting) {
        const dist = this.downScreenPos ? Math.hypot(e.clientX - this.downScreenPos.x, e.clientY - this.downScreenPos.y) : 0;
        const mRect = editor.marqueeRect;
        this.isMarqueeSelecting = false;
        this.marqueeStart = null;
        editor.marqueeRect = null;
        const isAppend = Boolean(e.ctrlKey || e.metaKey || e.shiftKey);
        if (dist < DRAG_DEADZONE_PX) {
          if (!isAppend) editor.setSelectedBoxIds([], true);
          else editor.render();
        } else if (mRect) {
          editor.selectBoxesInRect(mRect.x1, mRect.y1, mRect.x2, mRect.y2, isAppend);
        } else {
          editor.render();
        }
        this.dragStartSnapshot = null;
        return;
      }
      if (!this.hasExceededDeadzone && this.pendingCycleHits && this.pendingCycleHits.length > 1) {
        const curIdx = this.pendingCycleHits.findIndex(b => b.id === editor.selectedBoxId);
        const nextBox = this.pendingCycleHits[(curIdx + 1) % this.pendingCycleHits.length];
        if (nextBox) editor.setSelectedBoxIds([nextBox.id], true);
      }
      this.pendingCycleHits = null;
      if (editor.isDragging) {
        if (editor.dragMode === 'draw' && editor.drawNewStart) {
          const rect = canvas.getBoundingClientRect();
          const imgPos = editor.screenToImgCoords(e.clientX - rect.left, e.clientY - rect.top);
          const x1 = Math.round(Math.min(editor.drawNewStart.x, imgPos.x)), y1 = Math.round(Math.min(editor.drawNewStart.y, imgPos.y));
          const x2 = Math.round(Math.max(editor.drawNewStart.x, imgPos.x)), y2 = Math.round(Math.max(editor.drawNewStart.y, imgPos.y));
          if (x2 - x1 > 5 && y2 - y1 > 5) {
            if (this.dragStartSnapshot) {
              editor.pushHistory?.(this.dragStartSnapshot);
              this.dragStartSnapshot = null;
            }
            const newId = editor.boxes.length > 0 ? Math.max(...editor.boxes.map((b) => Number(b.id) || 0)) + 1 : 0;
            const cat = editor.options.defaultCategory || 'molecule';
            const isMolCat = (cat === 'molecule' || cat === 'mol');
            const newBox = {
              id: newId, bbox: [x1, y1, x2, y2], polygon: [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
              label: isMolCat ? `MOL_${String(newId).padStart(2, '0')}` : '',
              ...(isMolCat ? { mol_id: `MOL_${String(newId).padStart(2, '0')}` } : {}),
              category: cat, score: 1.0, is_dirty: true,
            };
            editor.boxes.push(newBox);
            editor.setSelectedBoxIds([newBox.id], true);
            editor._notifyChange();
          }
          editor.setMode('select');
        } else if (this.hasExceededDeadzone) {
          editor._notifyChange();
        }
        editor.isDragging = false;
        this.isMoving = false;
        this.hasExceededDeadzone = false;
        this.initialBoxBbox = null;
        this.dragStartSnapshot = null;
        editor.dragMode = null;
        editor.dragVertexIdx = -1;
        editor.dragCornerIdx = -1;
        editor.dragEdgeName = null;
        editor.dragBoxOrig = null;
        editor.dragPolygonOrig = null;
        editor.drawNewStart = null;
        editor.render();
      }
      this.dragStartSnapshot = null;
    };
    window.addEventListener('mouseup', editor._onMouseUp);
  },

  _renderDrawPreview(editor, imgPos) {
    const ctx = editor.ctx;
    const x1 = Math.min(editor.drawNewStart.x, imgPos.x), y1 = Math.min(editor.drawNewStart.y, imgPos.y);
    const x2 = Math.max(editor.drawNewStart.x, imgPos.x), y2 = Math.max(editor.drawNewStart.y, imgPos.y);
    const p1 = editor.imgToScreenCoords(x1, y1), p2 = editor.imgToScreenCoords(x2, y2);

    ctx.save();
    ctx.strokeStyle = '#f59e0b'; ctx.lineWidth = 2; ctx.setLineDash([5, 4]);
    ctx.fillStyle = 'rgba(245, 158, 11, 0.18)';
    ctx.fillRect(p1.x, p1.y, p2.x - p1.x, p2.y - p1.y);
    ctx.strokeRect(p1.x, p1.y, p2.x - p1.x, p2.y - p1.y);
    ctx.setLineDash([]);

    const tipText = `${Math.round(x2 - x1)} × ${Math.round(y2 - y1)} px`;
    ctx.font = '12px sans-serif';
    const tw = ctx.measureText(tipText).width;
    ctx.fillStyle = 'rgba(15, 23, 42, 0.85)';
    ctx.fillRect(p1.x, p1.y - 20, tw + 10, 18);
    ctx.fillStyle = '#fbbf24';
    ctx.fillText(tipText, p1.x + 5, p1.y - 6);
    ctx.restore();
  },

  updateCursor(editor, imgPos) {
    const mode = editor.mode || editor.options.mode || 'select';
    if (editor.spacePressed || mode === 'pan') { editor.canvas.style.cursor = 'grab'; return; }
    if (mode === 'draw' || mode === 'marquee') { editor.canvas.style.cursor = 'crosshair'; return; }
    const selectedBoxes = editor.getSelectedBoxes();
    if (selectedBoxes.length === 1) {
      const selBox = selectedBoxes[0];
      if (selBox && !editor.isBoxLocked(selBox)) {
        if (BoxGeometry.isRectangular(selBox)) {
          const cIdx = BoxGeometry.hitRectCorner(selBox, imgPos, editor.handleSize, editor.scale);
          if (cIdx === 0 || cIdx === 2) { editor.canvas.style.cursor = 'nwse-resize'; return; }
          if (cIdx === 1 || cIdx === 3) { editor.canvas.style.cursor = 'nesw-resize'; return; }

          const edge = BoxGeometry.hitRectEdge(selBox, imgPos, editor.handleSize, editor.scale);
          if (edge === 'top' || edge === 'bottom') { editor.canvas.style.cursor = 'ns-resize'; return; }
          if (edge === 'left' || edge === 'right') { editor.canvas.style.cursor = 'ew-resize'; return; }
        } else {
          if (editor._hitVertex(selBox, imgPos) >= 0) { editor.canvas.style.cursor = 'pointer'; return; }
          if (editor._hitEdge(selBox, imgPos) >= 0) { editor.canvas.style.cursor = 'crosshair'; return; }
        }
      }
    }
    const hit = editor._hitBox(imgPos);
    if (hit) {
      editor.canvas.style.cursor = editor.isBoxLocked(hit) ? 'pointer' : 'move';
    } else {
      editor.canvas.style.cursor = 'default';
    }
  },

  unbindEvents(editor) {
    const c = editor.canvas;
    if (editor._onWheel) c.removeEventListener('wheel', editor._onWheel);
    if (editor._onContextMenu) c.removeEventListener('contextmenu', editor._onContextMenu);
    if (editor._onDblClick) c.removeEventListener('dblclick', editor._onDblClick);
    if (editor._onMouseDown) c.removeEventListener('mousedown', editor._onMouseDown);
    if (editor._onMouseMove) c.removeEventListener('mousemove', editor._onMouseMove);
    if (editor._onKeyDown) window.removeEventListener('keydown', editor._onKeyDown);
    if (editor._onKeyUp) window.removeEventListener('keyup', editor._onKeyUp);
    if (editor._onMouseUp) window.removeEventListener('mouseup', editor._onMouseUp);
  }
};

if (typeof window !== 'undefined') {
  window.BoxInteractions = BoxInteractions;
}
