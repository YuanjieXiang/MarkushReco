/**
 * MarkushReco Pipeline Annotator - Molecular Geometry & Hit-Testing
 * Hit-testing for atoms, bonds, bounding boxes, and relative screen positions.
 */
(function (window) {
  'use strict';

  const MolGeometry = {
    getCanvasRelativePos(e) {
      if (!this.engine || !this.engine.topCanvas) return { x: 0, y: 0 };
      const rect = this.engine.topCanvas.getBoundingClientRect();
      return { x: e.clientX - rect.left, y: e.clientY - rect.top };
    },

    findAtomNodeAt(worldX, worldY, hitRadius = 8) {
      const scale = (this.engine && this.engine.scale) ? this.engine.scale : 1.0;
      const r = hitRadius / scale;
      const rSq = r * r;
      let closestIdx = null, minDistSq = Infinity;
      for (let i = 0; i < this.atoms.length; i++) {
        const a = this.atoms[i];
        if (!a) continue;
        const dSq = (a.x - worldX) ** 2 + (a.y - worldY) ** 2;
        if (dSq <= rSq && dSq < minDistSq) {
          minDistSq = dSq;
          closestIdx = i;
        }
      }
      return closestIdx;
    },

    findAtomAt(worldX, worldY, hitRadius = 14) {
      const scale = (this.engine && this.engine.scale) ? this.engine.scale : 1.0;
      const r = hitRadius / scale;
      const rSq = r * r;
      let closestIdx = null;
      let minDistSq = Infinity;

      for (let i = 0; i < this.atoms.length; i++) {
        const a = this.atoms[i];
        if (!a) continue;

        const dSq = (a.x - worldX) ** 2 + (a.y - worldY) ** 2;
        if (dSq <= rSq && dSq < minDistSq) {
          minDistSq = dSq;
          closestIdx = i;
        }

        const displayLabel = a.label || (a.symbol !== 'C' ? a.symbol : null);
        if (hitRadius >= 12 && displayLabel) {
          const lx = a.x + 7 / scale;
          const ly = a.y - 7 / scale;
          const fontSize = 12 / scale;
          const labelW = (Math.max(1, displayLabel.length) * 8 + 8) / scale;
          if (worldX >= lx - 2 / scale && worldX <= lx + labelW + 2 / scale && worldY >= ly - fontSize - 2 / scale && worldY <= ly + 3 / scale) {
            closestIdx = i;
            minDistSq = 0;
          }
        }
      }
      return closestIdx;
    },

    findBondAt(worldX, worldY, hitDist = 10) {
      const distLimit = hitDist / (this.engine?.scale || 1.0);
      let closestIdx = null;
      let minDist = Infinity;

      for (let i = 0; i < this.bonds.length; i++) {
        const b = this.bonds[i];
        const a1 = this.atoms[b[0]];
        const a2 = this.atoms[b[1]];
        if (!a1 || !a2) continue;

        const d = this.distPointToSegment(worldX, worldY, a1.x, a1.y, a2.x, a2.y);
        if (d <= distLimit && d < minDist) {
          minDist = d;
          closestIdx = i;
        }
      }
      return closestIdx;
    },

    distPointToSegment(px, py, x1, y1, x2, y2) {
      const dx = x2 - x1;
      const dy = y2 - y1;
      const lenSq = dx * dx + dy * dy;
      if (lenSq === 0) return Math.hypot(px - x1, py - y1);
      let t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lenSq));
      return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
    },

    hitTestTransformHandles(worldX, worldY) {
      if (!this.transformBBox || this.selectedAtoms.size <= 1) return null;
      const bbox = this.transformBBox;
      const handleRadius = 8 / (this.engine?.scale || 1.0);
      const rSq = handleRadius * handleRadius;

      const rotPt = { x: bbox.cx, y: bbox.minY - 24 / (this.engine?.scale || 1.0) };
      if ((rotPt.x - worldX) ** 2 + (rotPt.y - worldY) ** 2 <= rSq) return 'rot';
      // 'body'：包围盒内部的整体平移区域（dragMode = transform_translate）
      if (worldX >= bbox.minX && worldX <= bbox.maxX && worldY >= bbox.minY && worldY <= bbox.maxY) return 'body';
      return null;
    },

    // 拖拽过程中实时跟随选区刷新包围盒，避免变换框滞后于原子
    refreshTransformBBoxDuringDrag() {
      if (this.selectedAtoms && this.selectedAtoms.size > 1) {
        this.transformBBox = this.computeSelectionBBox();
      }
    },

    computeSelectionBBox() {
      if (this.selectedAtoms.size <= 1) return null;
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (const idx of this.selectedAtoms) {
        const a = this.atoms[idx];
        if (!a) continue;
        if (a.x < minX) minX = a.x;
        if (a.x > maxX) maxX = a.x;
        if (a.y < minY) minY = a.y;
        if (a.y > maxY) maxY = a.y;
      }
      const pad = 12 / (this.engine?.scale || 1.0);
      minX -= pad; minY -= pad; maxX += pad; maxY += pad;
      return { minX, minY, maxX, maxY, cx: (minX + maxX) / 2, cy: (minY + maxY) / 2, width: maxX - minX, height: maxY - minY };
    }
  };

  window.MolGeometry = MolGeometry;
})(window);
