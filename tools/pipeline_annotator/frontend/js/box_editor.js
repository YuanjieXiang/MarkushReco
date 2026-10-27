/**
 * Interactive 2D Polygon & Bounding Box Canvas Editor
 * Core canvas orchestrator: viewport zoom/pan, geometry dispatch, handle interaction, and batch rendering.
 */

class BoxEditor {
  constructor(canvasElement, options = {}) {
    this.canvas = canvasElement;
    this.ctx = canvasElement.getContext('2d');
    this.options = Object.assign({
      mode: 'select', boxColor: '#2563eb', selectedColor: '#f59e0b',
      tableColor: '#10b981', molColor: '#8b5cf6', textColor: '#2563eb',
      onSelect: null, onChange: null, onZoomChange: null,
      onLockChange: null, onDblClickBox: null, onContextMenu: null,
    }, options);

    this.mode = this.options.mode || 'select';
    this.image = null; this.imageSize = [800, 600];
    this.boxes = []; this.selectedBoxId = null;
    this.selectedBoxIds = new Set();
    this.history = []; this.redoStack = [];
    this.lockAllBoxes = false; this.marqueeRect = null;
    this.scale = 1.0; this.panX = 0; this.panY = 0;
    const self = this;
    this.pan = {
      get x() { return self.panX; }, set x(v) { self.panX = v; },
      get y() { return self.panY; }, set y(v) { self.panY = v; },
    };
    this.dpr = window.devicePixelRatio || 1;
    this.isDragging = false; this.isPanning = false; this.spacePressed = false;
    this.dragMode = null; this.dragVertexIdx = -1; this.dragStart = { x: 0, y: 0 };
    this.dragBoxOrig = null; this.dragPolygonOrig = null; this.drawNewStart = null;
    this.currentMouseImgPos = null; this.handleSize = 8;
    this._resizeHandler = null; this._resizeTimeout = null;
    this._initResizeObserver();
    this._bindEvents();
  }

  destroy() {
    if (this.resizeObserver) { this.resizeObserver.disconnect(); this.resizeObserver = null; }
    if (this._resizeHandler) { window.removeEventListener('resize', this._resizeHandler); this._resizeHandler = null; }
    if (this._resizeTimeout) { clearTimeout(this._resizeTimeout); this._resizeTimeout = null; }
    if (typeof BoxInteractions !== 'undefined') BoxInteractions.unbindEvents(this);
    this.image = null; this.boxes = []; this.options = {};
  }

  _initResizeObserver() {
    this._resizeHandler = () => {
      const parent = this.canvas?.parentElement;
      if (!parent) return;
      const rect = parent.getBoundingClientRect();
      const w = Math.floor(rect.width), h = Math.floor(rect.height);
      if (w <= 0 || h <= 0 || !this.canvas) return;
      this.dpr = window.devicePixelRatio || 1;
      this.canvas.width = Math.floor(w * this.dpr);
      this.canvas.height = Math.floor(h * this.dpr);
      this.canvas.style.width = `${w}px`;
      this.canvas.style.height = `${h}px`;
      this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      this.render();
    };
    if (window.ResizeObserver && this.canvas?.parentElement) {
      this.resizeObserver = new ResizeObserver(() => { if (this._resizeHandler) this._resizeHandler(); });
      this.resizeObserver.observe(this.canvas.parentElement);
    }
    window.addEventListener('resize', this._resizeHandler);
    this._resizeTimeout = setTimeout(() => { if (this._resizeHandler) this._resizeHandler(); }, 40);
  }

  _bindEvents() {
    if (typeof BoxInteractions !== 'undefined') BoxInteractions.bindEvents(this);
  }

  loadImage(src) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        this.image = img;
        this.imageSize = [img.naturalWidth || img.width || 800, img.naturalHeight || img.height || 600];
        this.fitToScreen();
        this.render();
        resolve(img);
      };
      img.onerror = reject;
      img.src = src;
    });
  }

  fitToScreen() {
    const parent = this.canvas.parentElement;
    if (!parent) return;
    const rect = parent.getBoundingClientRect();
    const [iw, ih] = this.imageSize;
    const t = BoxGeometry.calcFitTransform(rect.width, rect.height, iw, ih, 28);
    this.scale = t.scale; this.panX = t.panX; this.panY = t.panY;
    this.render();
    if (typeof this.options.onZoomChange === 'function') this.options.onZoomChange(this.scale);
  }

  resetZoom() {
    const parent = this.canvas.parentElement;
    if (!parent) return;
    const rect = parent.getBoundingClientRect();
    const [iw, ih] = this.imageSize;
    this.scale = 1.0;
    this.panX = Math.round((rect.width - iw) / 2);
    this.panY = Math.round((rect.height - ih) / 2);
    this.render();
    if (typeof this.options.onZoomChange === 'function') this.options.onZoomChange(this.scale);
  }

  zoomIn() {
    const rect = this.canvas.parentElement?.getBoundingClientRect() || { width: 800, height: 600 };
    this._zoomAt(rect.width / 2, rect.height / 2, 1.25);
  }

  zoomOut() {
    const rect = this.canvas.parentElement?.getBoundingClientRect() || { width: 800, height: 600 };
    this._zoomAt(rect.width / 2, rect.height / 2, 1 / 1.25);
  }

  _zoomAt(screenX, screenY, factor) {
    const prevScale = this.scale;
    const newScale = Math.min(Math.max(prevScale * factor, 0.05), 15.0);
    if (newScale === prevScale) return;
    const wx = (screenX - this.panX) / prevScale, wy = (screenY - this.panY) / prevScale;
    this.scale = newScale;
    this.panX = screenX - wx * newScale;
    this.panY = screenY - wy * newScale;
    this.render();
    if (typeof this.options.onZoomChange === 'function') this.options.onZoomChange(this.scale);
  }

  _syncBBoxFromPolygon(box) { BoxGeometry.syncBBoxFromPolygon(box); }
  _hitVertex(box, imgPos) { return BoxGeometry.hitVertex(box, imgPos, this.handleSize, this.scale); }
  _hitEdge(box, imgPos) { return BoxGeometry.hitEdge(box, imgPos, this.scale); }
  _hitBox(imgPos, preferredId = null) { return BoxGeometry.hitBox(this.boxes, imgPos, preferredId); }
  screenToImgCoords(sx, sy) { return BoxGeometry.screenToImgCoords(sx, sy, this.panX, this.panY, this.scale); }
  imgToScreenCoords(ix, iy) { return BoxGeometry.imgToScreenCoords(ix, iy, this.panX, this.panY, this.scale); }

  _cloneBoxes(boxes = this.boxes) { return JSON.parse(JSON.stringify(boxes || [])); }
  pushHistory(snapshot = null) {
    this.history.push(snapshot ? JSON.parse(JSON.stringify(snapshot)) : this._cloneBoxes());
    if (this.history.length > 50) this.history.shift();
    this.redoStack = [];
  }
  commitCheckpoint() {
    this.history = []; this.redoStack = [];
    for (const b of (this.boxes || [])) {
      if (b) { b._orig_cat = (!b.category || b.category === 'mol') ? 'molecule' : b.category; b._orig_bbox = Array.isArray(b.bbox) ? [...b.bbox] : [0, 0, 0, 0]; b.is_dirty = false; }
    }
  }
  syncBoxDirty(box) {
    if (!box) return false;
    if (!Array.isArray(box._orig_bbox)) { box.is_dirty = true; return true; }
    const norm = (c) => (!c || c === 'mol') ? 'molecule' : c;
    const bb = box.bbox || [0, 0, 0, 0], ob = box._orig_bbox;
    const moved = Math.abs(bb[0] - ob[0]) > 1 || Math.abs(bb[1] - ob[1]) > 1 || Math.abs(bb[2] - ob[2]) > 1 || Math.abs(bb[3] - ob[3]) > 1;
    box.is_dirty = Boolean(norm(box.category) !== norm(box._orig_cat) || moved);
    return box.is_dirty;
  }
  undo() {
    if (!this.history || this.history.length === 0) return false;
    this.redoStack.push(this._cloneBoxes());
    this.boxes = this.history.pop();
    const validIds = Array.from(this.selectedBoxIds).filter(id => this.boxes.some(b => b.id === id));
    this.selectedBoxIds = new Set(validIds);
    this.selectedBoxId = validIds[0] ?? (this.boxes[0]?.id ?? null);
    if (this.selectedBoxId !== null && this.selectedBoxIds.size === 0) this.selectedBoxIds.add(this.selectedBoxId);
    this.render(); this._notifySelect(); this._notifyChange();
    return true;
  }
  redo() {
    if (!this.redoStack || this.redoStack.length === 0) return false;
    this.history.push(this._cloneBoxes());
    this.boxes = this.redoStack.pop();
    const validIds = Array.from(this.selectedBoxIds).filter(id => this.boxes.some(b => b.id === id));
    this.selectedBoxIds = new Set(validIds);
    this.selectedBoxId = validIds[0] ?? (this.boxes[0]?.id ?? null);
    if (this.selectedBoxId !== null && this.selectedBoxIds.size === 0) this.selectedBoxIds.add(this.selectedBoxId);
    this.render(); this._notifySelect(); this._notifyChange();
    return true;
  }

  isBoxLocked(box) { return this.lockAllBoxes || Boolean(box && box.locked); }

  setLockAllBoxes(locked) {
    this.lockAllBoxes = Boolean(locked);
    this.render();
    if (this.options.onLockChange) this.options.onLockChange(this.lockAllBoxes);
  }

  isSelected(boxId) {
    return this.selectedBoxIds.has(boxId) || (boxId !== null && boxId !== undefined && this.selectedBoxId === boxId);
  }

  get selectedBox() {
    if (this.selectedBoxId !== null && this.selectedBoxId !== undefined) {
      const found = this.boxes.find(b => b.id === this.selectedBoxId);
      if (found) return found;
    }
    const sel = this.getSelectedBoxes();
    return sel.length > 0 ? sel[0] : null;
  }

  set selectedBox(box) {
    if (!box) {
      this.selectedBoxId = null;
      this.selectedBoxIds.clear();
    } else {
      this.selectedBoxId = box.id;
      this.selectedBoxIds = new Set([box.id]);
    }
  }

  getSelectedBoxes() { return this.boxes.filter(b => this.isSelected(b.id)); }

  setSelectedBoxIds(idsArray, notify = true) {
    const arr = Array.from(idsArray || []);
    this.selectedBoxIds = new Set(arr);
    this.selectedBoxId = arr.length > 0 ? arr[0] : null;
    this.render();
    if (notify) this._notifySelect();
  }

  toggleSelectBox(boxId, notify = true) {
    if (this.selectedBoxId !== null && this.selectedBoxIds.size === 0) this.selectedBoxIds.add(this.selectedBoxId);
    if (this.selectedBoxIds.has(boxId)) this.selectedBoxIds.delete(boxId);
    else this.selectedBoxIds.add(boxId);
    const arr = Array.from(this.selectedBoxIds);
    this.selectedBoxId = arr.length > 0 ? arr[0] : null;
    this.render();
    if (notify) this._notifySelect();
  }

  selectBoxesInRect(x1, y1, x2, y2, append = false) {
    const minX = Math.min(x1, x2), minY = Math.min(y1, y2), maxX = Math.max(x1, x2), maxY = Math.max(y1, y2);
    const nextIds = append ? new Set(this.selectedBoxIds) : new Set();
    if (append && this.selectedBoxId !== null) nextIds.add(this.selectedBoxId);
    for (const b of this.boxes) {
      const [bx1, by1, bx2, by2] = b.bbox || [0, 0, 0, 0];
      if (bx2 >= minX && bx1 <= maxX && by2 >= minY && by1 <= maxY) nextIds.add(b.id);
    }
    this.selectedBoxIds = nextIds;
    const arr = Array.from(nextIds);
    this.selectedBoxId = arr.length > 0 ? arr[0] : null;
    this.render();
    this._notifySelect();
  }

  deleteSelectedBoxes() {
    if (this.lockAllBoxes) return 0;
    if (!this.boxes.some(b => this.isSelected(b.id) && !this.isBoxLocked(b))) return 0;
    this.pushHistory();
    const beforeCount = this.boxes.length;
    this.boxes = this.boxes.filter(b => !(this.isSelected(b.id) && !this.isBoxLocked(b)));
    const deletedCount = beforeCount - this.boxes.length;
    const remainingIds = new Set(this.boxes.map(b => b.id));
    this.selectedBoxIds = new Set(Array.from(this.selectedBoxIds).filter(id => remainingIds.has(id)));
    this.selectedBoxId = remainingIds.has(this.selectedBoxId) ? this.selectedBoxId : (Array.from(this.selectedBoxIds)[0] ?? null);
    this.render();
    this._notifySelect();
    this._notifyChange();
    return deletedCount;
  }

  deleteSelected() { return this.deleteSelectedBoxes(); }
  deleteSelectedBox() { return this.deleteSelectedBoxes(); }
  markBoxesDirty(boxIds, dirty = true) {
    const idSet = new Set(boxIds || []);
    for (const b of this.boxes) if (idSet.has(b.id)) {
      b.is_dirty = Boolean(dirty);
      if (!dirty) { b._orig_cat = (!b.category || b.category === 'mol') ? 'molecule' : b.category; b._orig_bbox = Array.isArray(b.bbox) ? [...b.bbox] : [0, 0, 0, 0]; }
    }
    this.render(); this._notifyChange();
  }
  getDirtyBoxes() { return this.boxes.filter(b => Boolean(b.is_dirty)); }
  _notifySelect() {
    if (this.selectedBoxId !== null && this.selectedBoxIds.size === 0) this.selectedBoxIds.add(this.selectedBoxId);
    const selectedBoxes = this.getSelectedBoxes();
    const primaryBox = this.boxes.find(b => b.id === this.selectedBoxId) || selectedBoxes[0] || null;
    if (typeof this.options.onSelect === 'function') this.options.onSelect(primaryBox, selectedBoxes);
  }
  _notifyChange() { if (typeof this.options.onChange === 'function') this.options.onChange(this.boxes); }

  setBoxes(boxes) {
    const cloned = JSON.parse(JSON.stringify(boxes || []));
    this.boxes = cloned.map(b => {
      const [x1, y1, x2, y2] = b.bbox || [0, 0, 100, 100];
      const polygon = (b.polygon && b.polygon.length >= 3) ? b.polygon : [[x1, y1], [x2, y1], [x2, y2], [x1, y2]];
      const box = Object.assign({}, b, {
        locked: Boolean(b.locked), is_dirty: false,
        mol_id: b.mol_id, role: b.role, smiles: b.smiles, cxsmiles: b.cxsmiles,
        ocr_text: b.ocr_text, html: b.html, cells: b.cells, polygon,
      });
      this._syncBBoxFromPolygon(box);
      return box;
    });
    this.commitCheckpoint();
    const validIds = new Set(this.boxes.map(b => b.id));
    this.selectedBoxIds = new Set(Array.from(this.selectedBoxIds).filter(id => validIds.has(id)));
    if (this.selectedBoxId !== null && !validIds.has(this.selectedBoxId)) {
      this.selectedBoxId = Array.from(this.selectedBoxIds)[0] ?? null;
    }
    this.render();
  }
  getBoxes() { return JSON.parse(JSON.stringify(this.boxes)); }
  setMode(mode) {
    this.mode = mode; this.options.mode = mode;
    this.canvas.style.cursor = (mode === 'draw' || mode === 'marquee') ? 'crosshair' : (mode === 'pan' ? 'grab' : 'default');
    if (typeof this.options.onModeChange === 'function') this.options.onModeChange(mode);
  }

  render() {
    const { ctx, canvas } = this;
    const w = canvas.width / this.dpr, h = canvas.height / this.dpr;
    ctx.clearRect(0, 0, w, h);
    ctx.save();
    ctx.translate(this.panX, this.panY);
    ctx.scale(this.scale, this.scale);

    if (this.image) {
      ctx.drawImage(this.image, 0, 0, this.imageSize[0], this.imageSize[1]);
      ctx.strokeStyle = 'rgba(71, 85, 105, 0.4)';
      ctx.lineWidth = 1 / this.scale;
      ctx.strokeRect(0, 0, this.imageSize[0], this.imageSize[1]);
    }

    const isEn = Boolean(window.MRI18n && MRI18n.getLang && MRI18n.getLang() === 'en-US');
    const getMolSemanticStyle = (boxOrKey) => {
      const b = typeof boxOrKey === 'string'
        ? this.boxes.find(x => (x.category === 'molecule' || x.category === 'mol') && (x.label === boxOrKey || `MOL_${x.id}` === boxOrKey))
        : boxOrKey;
      if (b?.is_scaffold || b?.role === 'scaffold') return { color: '#8b5cf6', fill: 'rgba(139, 92, 246, 0.16)', badge: isEn ? '[Scaffold]' : '[骨架]' };
      if (b?.role === 'substituent' || b?.role === 'substituent_fragment') return { color: '#0ea5e9', fill: 'rgba(14, 165, 233, 0.16)', badge: isEn ? '[Sub]' : '[取代基]' };
      return { color: '#3b82f6', fill: 'rgba(59, 130, 246, 0.15)', badge: isEn ? '[Mol]' : '[普通]' };
    };

    const getTextSubBadge = (b) => {
      const tType = b?.text_type || b?.role || (b?.is_caption ? 'label_text' : 'other_text');
      if (tType === 'label_text') return isEn ? '[Label]' : '[标签]';
      if (tType === 'substituent_text') return isEn ? '[Sub]' : '[取代基]';
      if (tType === 'supplementary_text') return isEn ? '[Supp]' : '[补充]';
      return isEn ? '[Text]' : '[文本]';
    };

    const selectedCount = this.getSelectedBoxes().length;
    const renderBoxes = [...this.boxes].sort((a, b) => (this.isSelected(a.id) ? 1 : 0) - (this.isSelected(b.id) ? 1 : 0) || (BoxGeometry.boxArea ? BoxGeometry.boxArea(b) - BoxGeometry.boxArea(a) : 0));

    for (const box of renderBoxes) {
      const isSel = this.isSelected(box.id);
      const poly = box.polygon && box.polygon.length >= 3 ? box.polygon : [
        [box.bbox[0], box.bbox[1]], [box.bbox[2], box.bbox[1]],
        [box.bbox[2], box.bbox[3]], [box.bbox[0], box.bbox[3]]
      ];

      const isMol = (box.category === 'molecule' || box.category === 'mol');
      const isTbl = box.category === 'table';
      let color = '#3b82f6', fill = 'rgba(59, 130, 246, 0.14)';

      if (isMol) {
        const style = getMolSemanticStyle(box);
        color = style.color; fill = style.fill;
      } else if (isTbl) {
        color = '#f59e0b'; fill = 'rgba(245, 158, 11, 0.15)';
      } else {
        color = '#10b981'; fill = 'rgba(16, 185, 129, 0.14)';
      }
      if (isSel) {
        color = '#f43f5e'; fill = 'rgba(244, 63, 94, 0.20)';
      }

      ctx.beginPath();
      ctx.moveTo(poly[0][0], poly[0][1]);
      for (let k = 1; k < poly.length; k++) ctx.lineTo(poly[k][0], poly[k][1]);
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();

      ctx.save();
      if (box.is_dirty) {
        ctx.strokeStyle = '#f59e0b';
        ctx.setLineDash([6, 4]);
        ctx.lineWidth = 2.5 / this.scale;
      } else {
        ctx.strokeStyle = color;
        ctx.lineWidth = isSel ? 2.5 / this.scale : 1.5 / this.scale;
      }
      ctx.stroke();
      ctx.restore();

      const minY = Math.min(...poly.map(p => p[1]));
      const minX = Math.min(...poly.map(p => p[0]));
      const linkedIds = !isMol
        ? (Array.isArray(box.linked_mol_ids) && box.linked_mol_ids.length ? box.linked_mol_ids.filter(Boolean) : (box.linked_mol_id ? [box.linked_mol_id] : []))
        : [];
      let labelText = box.label;
      if (isMol) {
        const style = getMolSemanticStyle(box);
        labelText = `${style.badge} ${box.label || ('MOL_' + String(box.id).padStart(2, '0'))}`;
      } else if (isTbl) {
        const cleanTblLabel = (box.label && !/^MOL_?\d+$/i.test(box.label)) ? box.label : '';
        labelText = cleanTblLabel || (linkedIds.length ? `Table #${box.id} -> ${linkedIds.join(',')}` : `Table #${box.id}`);
      } else {
        const rawTxt = box.text ? box.text.trim() : '';
        const shortTxt = rawTxt.length > 8 ? rawTxt.slice(0, 8) + '…' : (rawTxt || `Text #${box.id}`);
        labelText = `${getTextSubBadge(box)} ${shortTxt}`;
      }
      if (box.is_dirty) labelText += isEn ? ' [Dirty]' : ' [待重识]';
      if (this.isBoxLocked(box)) labelText += isEn ? ' [Locked]' : ' [已锁]';

      const fontSize = Math.max(10, Math.min(14, 12 / this.scale));
      ctx.font = `600 ${fontSize}px sans-serif`;
      const textMetrics = ctx.measureText(labelText);
      const tagH = 18 / this.scale, tagW = textMetrics.width + 10 / this.scale;
      const tagY = minY - tagH >= 0 ? minY - tagH : minY;

      ctx.fillStyle = box.is_dirty ? '#d97706' : color;
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(minX, tagY, tagW, tagH, [3 / this.scale, 3 / this.scale, 0, 0]);
      else ctx.rect(minX, tagY, tagW, tagH);
      ctx.fill();

      ctx.fillStyle = '#ffffff';
      ctx.fillText(labelText, minX + 5 / this.scale, tagY + tagH - 4 / this.scale);

      if (isSel && selectedCount === 1 && !this.isBoxLocked(box)) {
        const hs = Math.max(this.handleSize / this.scale, 6 / this.scale);
        let handlePts = poly;
        if (typeof BoxGeometry !== 'undefined' && BoxGeometry.isRectangular && BoxGeometry.isRectangular(box) && box.bbox) {
          const [bx1, by1, bx2, by2] = box.bbox;
          const mx = (bx1 + bx2) / 2, my = (by1 + by2) / 2;
          handlePts = [
            [bx1, by1], [mx, by1], [bx2, by1], [bx2, my],
            [bx2, by2], [mx, by2], [bx1, by2], [bx1, my],
          ];
        }
        for (let k = 0; k < handlePts.length; k++) {
          const [vx, vy] = handlePts[k];
          ctx.beginPath();
          ctx.arc(vx, vy, hs / 2, 0, Math.PI * 2);
          ctx.fillStyle = '#ffffff';
          ctx.fill();
          ctx.strokeStyle = color;
          ctx.lineWidth = 2.0 / this.scale;
          ctx.stroke();
        }
      }

      if (linkedIds.length > 0 && !isMol) {
        const boxCenter = [
          (Math.min(...poly.map(p => p[0])) + Math.max(...poly.map(p => p[0]))) / 2,
          (Math.min(...poly.map(p => p[1])) + Math.max(...poly.map(p => p[1]))) / 2
        ];
        for (const targetMolId of linkedIds) {
          const pairedMol = this.boxes.find(b => (b.category === 'molecule' || b.category === 'mol') && (b.label === targetMolId || b.mol_id === targetMolId || `MOL_${b.id}` === targetMolId || `MOL_${String(b.id).padStart(2, '0')}` === targetMolId));
          if (!pairedMol?.bbox) continue;
          const isHighlighted = isSel || this.isSelected(pairedMol.id);
          const mCenter = [(pairedMol.bbox[0] + pairedMol.bbox[2]) / 2, (pairedMol.bbox[1] + pairedMol.bbox[3]) / 2];
          ctx.save();
          ctx.beginPath();
          ctx.setLineDash([5 / this.scale, 4 / this.scale]);
          ctx.strokeStyle = getMolSemanticStyle(targetMolId).color || '#f59e0b';
          ctx.globalAlpha = isHighlighted ? 1.0 : 0.65;
          ctx.lineWidth = (isHighlighted ? 2.5 : 1.5) / this.scale;
          ctx.moveTo(boxCenter[0], boxCenter[1]);
          ctx.lineTo(mCenter[0], mCenter[1]);
          ctx.stroke();
          ctx.restore();
        }
      }
    }
    ctx.restore();

    if (this.marqueeRect) {
      const p1 = this.imgToScreenCoords(this.marqueeRect.x1, this.marqueeRect.y1);
      const p2 = this.imgToScreenCoords(this.marqueeRect.x2, this.marqueeRect.y2);
      const rx = Math.min(p1.x, p2.x), ry = Math.min(p1.y, p2.y);
      const rw = Math.abs(p2.x - p1.x), rh = Math.abs(p2.y - p1.y);
      ctx.save();
      ctx.fillStyle = 'rgba(59, 130, 246, 0.16)';
      ctx.strokeStyle = '#60a5fa';
      ctx.lineWidth = 1.5;
      ctx.setLineDash([5, 3]);
      ctx.fillRect(rx, ry, rw, rh);
      ctx.strokeRect(rx, ry, rw, rh);
      ctx.restore();
    }
  }
}

if (typeof window !== 'undefined') {
  window.BoxEditor = BoxEditor;
}
