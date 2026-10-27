/**
 * Box & Polygon Geometric Calculations and Hit Testing Utilities
 * Supports bounding box transforms, polygon sync, projection distance, and hit testing.
 */

const BoxGeometry = {
  screenToImgCoords(sx, sy, panX, panY, scale) {
    return {
      x: (sx - panX) / scale,
      y: (sy - panY) / scale,
    };
  },

  imgToScreenCoords(ix, iy, panX, panY, scale) {
    return {
      x: ix * scale + panX,
      y: iy * scale + panY,
    };
  },

  distToSegment(p, v, w) {
    const l2 = (v[0] - w[0]) ** 2 + (v[1] - w[1]) ** 2;
    if (l2 === 0) return Math.hypot(p.x - v[0], p.y - v[1]);
    let t = ((p.x - v[0]) * (w[0] - v[0]) + (p.y - v[1]) * (w[1] - v[1])) / l2;
    t = Math.max(0, Math.min(1, t));
    const projX = v[0] + t * (w[0] - v[0]);
    const projY = v[1] + t * (w[1] - v[1]);
    return Math.hypot(p.x - projX, p.y - projY);
  },

  syncBBoxFromPolygon(box) {
    if (!box || !box.polygon || box.polygon.length === 0) return;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const [x, y] of box.polygon) {
      if (x < minX) minX = x;
      if (y < minY) minY = y;
      if (x > maxX) maxX = x;
      if (y > maxY) maxY = y;
    }
    box.bbox = [Math.round(minX), Math.round(minY), Math.round(maxX), Math.round(maxY)];
  },

  isPointInPolygon(pt, polygon) {
    if (!polygon || polygon.length < 3) return false;
    let inside = false;
    for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
      const xi = polygon[i][0], yi = polygon[i][1];
      const xj = polygon[j][0], yj = polygon[j][1];
      const intersect = ((yi > pt.y) !== (yj > pt.y)) &&
        (pt.x < (xj - xi) * (pt.y - yi) / (yj - yi) + xi);
      if (intersect) inside = !inside;
    }
    return inside;
  },

  hitVertex(box, imgPos, handleSize = 8, scale = 1.0) {
    if (!box || !box.polygon) return -1;
    const tol = Math.max(handleSize / scale, 8 / scale);
    const tolSq = tol * tol;
    for (let i = 0; i < box.polygon.length; i++) {
      const [vx, vy] = box.polygon[i];
      const distSq = (imgPos.x - vx) ** 2 + (imgPos.y - vy) ** 2;
      if (distSq <= tolSq) return i;
    }
    return -1;
  },

  hitEdge(box, imgPos, scale = 1.0) {
    if (!box || !box.polygon || box.polygon.length < 2) return -1;
    const tol = Math.max(7 / scale, 5);
    for (let i = 0; i < box.polygon.length; i++) {
      const j = (i + 1) % box.polygon.length;
      const d = this.distToSegment(imgPos, box.polygon[i], box.polygon[j]);
      if (d <= tol) return i;
    }
    return -1;
  },

  isRectangular(box) {
    if (!box || !box.bbox || box.bbox.length !== 4) return false;
    if (!box.polygon || box.polygon.length === 0 || box.polygon.length === 4) return true;
    return false;
  },

  normalizeRectPolygon(bbox) {
    const [x1, y1, x2, y2] = bbox;
    const minX = Math.min(x1, x2), minY = Math.min(y1, y2);
    const maxX = Math.max(x1, x2), maxY = Math.max(y1, y2);
    return [
      [minX, minY],
      [maxX, minY],
      [maxX, maxY],
      [minX, maxY],
    ];
  },

  hitRectCorner(box, imgPos, handleSize = 8, scale = 1.0) {
    if (!box || !box.bbox || box.bbox.length !== 4) return -1;
    const [x1, y1, x2, y2] = box.bbox;
    const corners = [
      [x1, y1], // 0: Top-Left
      [x2, y1], // 1: Top-Right
      [x2, y2], // 2: Bottom-Right
      [x1, y2], // 3: Bottom-Left
    ];
    const tol = Math.max(handleSize / scale, 8 / scale);
    const tolSq = tol * tol;
    for (let i = 0; i < 4; i++) {
      const [cx, cy] = corners[i];
      const distSq = (imgPos.x - cx) ** 2 + (imgPos.y - cy) ** 2;
      if (distSq <= tolSq) return i;
    }
    return -1;
  },

  hitRectEdge(box, imgPos, handleSize = 8, scale = 1.0) {
    if (!box || !box.bbox || box.bbox.length !== 4) return null;
    const [x1, y1, x2, y2] = box.bbox;
    const minX = Math.min(x1, x2), maxX = Math.max(x1, x2);
    const minY = Math.min(y1, y2), maxY = Math.max(y1, y2);
    const tol = Math.max(7 / scale, 6);

    // If within corner radius, prefer corner
    if (this.hitRectCorner(box, imgPos, handleSize, scale) >= 0) {
      return null;
    }

    // Top edge
    if (Math.abs(imgPos.y - minY) <= tol && imgPos.x >= minX - tol && imgPos.x <= maxX + tol) {
      return 'top';
    }
    // Bottom edge
    if (Math.abs(imgPos.y - maxY) <= tol && imgPos.x >= minX - tol && imgPos.x <= maxX + tol) {
      return 'bottom';
    }
    // Left edge
    if (Math.abs(imgPos.x - minX) <= tol && imgPos.y >= minY - tol && imgPos.y <= maxY + tol) {
      return 'left';
    }
    // Right edge
    if (Math.abs(imgPos.x - maxX) <= tol && imgPos.y >= minY - tol && imgPos.y <= maxY + tol) {
      return 'right';
    }
    return null;
  },

  boxArea(b) {
    if (!b || !b.bbox || b.bbox.length !== 4) return Infinity;
    return Math.max(1, Math.abs(b.bbox[2] - b.bbox[0]) * Math.abs(b.bbox[3] - b.bbox[1]));
  },

  hitBoxesAll(boxes, imgPos) {
    if (!boxes || !Array.isArray(boxes) || !imgPos) return [];
    const hits = [];
    for (let i = boxes.length - 1; i >= 0; i--) {
      const b = boxes[i];
      if (!b) continue;
      let matched = Boolean(b.polygon && b.polygon.length >= 3 && this.isPointInPolygon(imgPos, b.polygon));
      if (!matched && b.bbox && b.bbox.length === 4) {
        const [x1, y1, x2, y2] = b.bbox;
        const minX = Math.min(x1, x2), maxX = Math.max(x1, x2);
        const minY = Math.min(y1, y2), maxY = Math.max(y1, y2);
        matched = (imgPos.x >= minX && imgPos.x <= maxX && imgPos.y >= minY && imgPos.y <= maxY);
      }
      if (matched) hits.push(b);
    }
    hits.sort((a, b) => this.boxArea(a) - this.boxArea(b));
    return hits;
  },

  hitBox(boxes, imgPos, preferredId = null) {
    const hits = this.hitBoxesAll(boxes, imgPos);
    if (hits.length === 0) return null;
    if (preferredId !== null && preferredId !== undefined) {
      const pref = hits.find(b => b.id === preferredId);
      if (pref) return pref;
    }
    return hits[0];
  },

  calcFitTransform(containerW, containerH, imageW, imageH, padding = 28) {
    if (imageW <= 0 || imageH <= 0 || containerW <= 0 || containerH <= 0) {
      return { scale: 1.0, panX: 0, panY: 0 };
    }
    const scaleW = (containerW - padding * 2) / imageW;
    const scaleH = (containerH - padding * 2) / imageH;
    let scale = Math.min(scaleW, scaleH, 2.5);
    scale = Math.max(scale, 0.05);

    const panX = Math.round((containerW - imageW * scale) / 2);
    const panY = Math.round((containerH - imageH * scale) / 2);
    return { scale, panX, panY };
  }
};

if (typeof window !== 'undefined') {
  window.BoxGeometry = BoxGeometry;
}
