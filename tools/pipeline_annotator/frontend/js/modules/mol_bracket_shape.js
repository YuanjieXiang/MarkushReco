/**
 * MolBracketShape —— 括号的"矩形模式"几何工具（纯计算，不碰 DOM / 画布）。
 *
 * 括号底层始终是 4 点多边形。当这 4 个点恰好构成轴对齐矩形时，编辑器按矩形操作：
 *   - 拖角：同时改两条边（对角固定），形状始终保持矩形；
 *   - 拖边中点：只改一条边；
 *   - 按住 Alt：退回单顶点自由变形（会变成梯形）。
 * 非矩形（旋转过的四点、三角形等）仍走顶点模式，行为不变。
 *
 * 之所以单独成模块：命中测试（mol_brackets）、拖拽（mol_interactions）、
 * 光标（mol_editor）三处都要用同一套判定，集中一处避免重复实现。
 */
(function (window) {
  'use strict';

  const EPS = 1.0;        // 轴对齐判定容差（世界坐标 px，>1px 视为非矩形）
  const MIN_SIZE = 6;     // 矩形最小边长，防止缩放成零面积
  const HANDLE_HIT = 8;   // 手柄命中半径（屏幕 px，运行时按 scale 折算）
  // 边中点手柄只在矩形足够大时出现：窄括号（常见 10~20px 宽）若四边中点也参与命中，
  // 手柄会把整个内部盖满，用户再也没法"点住中间整体拖动"。
  const EDGE_MIN_SCREEN = 40;

  // 角点顺序固定为 左上 / 右上 / 右下 / 左下，与 polygonFromRect 输出一致
  const CORNERS = [
    { id: 'corner_0', x: 'minX', y: 'minY', cursor: 'nwse-resize' },
    { id: 'corner_1', x: 'maxX', y: 'minY', cursor: 'nesw-resize' },
    { id: 'corner_2', x: 'maxX', y: 'maxY', cursor: 'nwse-resize' },
    { id: 'corner_3', x: 'minX', y: 'maxY', cursor: 'nesw-resize' },
  ];

  const EDGES = [
    { id: 'edge_top', side: 'minY', cursor: 'ns-resize' },
    { id: 'edge_right', side: 'maxX', cursor: 'ew-resize' },
    { id: 'edge_bottom', side: 'maxY', cursor: 'ns-resize' },
    { id: 'edge_left', side: 'minX', cursor: 'ew-resize' },
  ];

  function rectOfPolygon(polygon) {
    if (!Array.isArray(polygon) || polygon.length === 0) return null;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const pt of polygon) {
      if (!pt || pt.length < 2) return null;
      if (!isFinite(pt[0]) || !isFinite(pt[1])) return null;
      if (pt[0] < minX) minX = pt[0];
      if (pt[0] > maxX) maxX = pt[0];
      if (pt[1] < minY) minY = pt[1];
      if (pt[1] > maxY) maxY = pt[1];
    }
    return {
      minX, minY, maxX, maxY,
      width: maxX - minX, height: maxY - minY,
      cx: (minX + maxX) / 2, cy: (minY + maxY) / 2,
    };
  }

  /** 4 个顶点是否恰好落在自身包围盒的 4 个角上（即轴对齐矩形）。 */
  function isAxisAlignedRect(polygon) {
    if (!Array.isArray(polygon) || polygon.length !== 4) return false;
    const rect = rectOfPolygon(polygon);
    if (!rect || rect.width < MIN_SIZE || rect.height < MIN_SIZE) return false;
    const used = new Set();
    for (const pt of polygon) {
      let hit = -1;
      for (let i = 0; i < CORNERS.length; i += 1) {
        const dx = Math.abs(pt[0] - rect[CORNERS[i].x]);
        const dy = Math.abs(pt[1] - rect[CORNERS[i].y]);
        if (dx <= EPS && dy <= EPS) { hit = i; break; }
      }
      if (hit < 0 || used.has(hit)) return false;
      used.add(hit);
    }
    return used.size === 4;
  }

  function cornerPoints(rect) {
    return CORNERS.map(c => ({ id: c.id, x: rect[c.x], y: rect[c.y], cursor: c.cursor }));
  }

  function edgePoints(rect) {
    const centers = {
      edge_top: { x: rect.cx, y: rect.minY },
      edge_right: { x: rect.maxX, y: rect.cy },
      edge_bottom: { x: rect.cx, y: rect.maxY },
      edge_left: { x: rect.minX, y: rect.cy },
    };
    return EDGES.map(e => ({ id: e.id, x: centers[e.id].x, y: centers[e.id].y, cursor: e.cursor }));
  }

  /** 矩形括号的手柄集合；非矩形返回 null（调用方回退到顶点模式）。 */
  function handlePoints(polygon, scale) {
    if (!isAxisAlignedRect(polygon)) return null;
    const rect = rectOfPolygon(polygon);
    const s = scale > 0 ? scale : 1;
    const showEdges = Math.min(rect.width, rect.height) * s >= EDGE_MIN_SCREEN;
    return { rect, corners: cornerPoints(rect), edges: showEdges ? edgePoints(rect) : [] };
  }

  /** 命中矩形手柄，返回 'corner_k' / 'edge_xxx'，未命中返回 null。 */
  function hitHandle(polygon, worldX, worldY, scale) {
    const pts = handlePoints(polygon, scale);
    if (!pts) return null;
    const r = HANDLE_HIT / (scale > 0 ? scale : 1);
    const rSq = r * r;
    for (const h of pts.corners) {
      if ((h.x - worldX) ** 2 + (h.y - worldY) ** 2 <= rSq) return h.id;
    }
    for (const h of pts.edges) {
      if ((h.x - worldX) ** 2 + (h.y - worldY) ** 2 <= rSq) return h.id;
    }
    return null;
  }

  function cursorForHandle(handle) {
    if (!handle) return null;
    const corner = CORNERS.find(c => c.id === handle);
    if (corner) return corner.cursor;
    const edge = EDGES.find(e => e.id === handle);
    return edge ? edge.cursor : null;
  }

  function polygonFromRect(rect) {
    const r10 = v => {
      const res = Math.round(v * 10) / 10;
      return Object.is(res, -0) ? 0 : res;
    };
    return [
      [r10(rect.minX), r10(rect.minY)],
      [r10(rect.maxX), r10(rect.minY)],
      [r10(rect.maxX), r10(rect.maxY)],
      [r10(rect.minX), r10(rect.maxY)],
    ];
  }

  /** 拖角：对角固定，同时改两条边；被拖动的一侧夹紧到 MIN_SIZE。 */
  function resizeByCorner(rect, cornerIdx, dx, dy) {
    const corner = CORNERS[cornerIdx];
    const out = { minX: rect.minX, minY: rect.minY, maxX: rect.maxX, maxY: rect.maxY };
    if (!corner) return out;
    if (corner.x === 'minX') out.minX = Math.min(rect.minX + dx, rect.maxX - MIN_SIZE);
    else out.maxX = Math.max(rect.maxX + dx, rect.minX + MIN_SIZE);
    if (corner.y === 'minY') out.minY = Math.min(rect.minY + dy, rect.maxY - MIN_SIZE);
    else out.maxY = Math.max(rect.maxY + dy, rect.minY + MIN_SIZE);
    return out;
  }

  /** 拖边中点：只改这一条边，另一侧固定。 */
  function resizeByEdge(rect, side, dx, dy) {
    const out = { minX: rect.minX, minY: rect.minY, maxX: rect.maxX, maxY: rect.maxY };
    if (side === 'minX') out.minX = Math.min(rect.minX + dx, rect.maxX - MIN_SIZE);
    else if (side === 'maxX') out.maxX = Math.max(rect.maxX + dx, rect.minX + MIN_SIZE);
    else if (side === 'minY') out.minY = Math.min(rect.minY + dy, rect.maxY - MIN_SIZE);
    else if (side === 'maxY') out.maxY = Math.max(rect.maxY + dy, rect.minY + MIN_SIZE);
    return out;
  }

  /**
   * 把一次手柄拖拽应用到括号上（位移量相对 mousedown 时的快照，避免逐帧累加漂移）。
   * 返回 true 表示已改写 polygon。
   */
  function applyHandleDrag(bracket, initialRect, handle, dx, dy) {
    if (!bracket || !initialRect || !handle) return false;
    let next = null;
    if (handle.indexOf('corner_') === 0) {
      next = resizeByCorner(initialRect, parseInt(handle.slice('corner_'.length), 10), dx, dy);
    } else {
      const edge = EDGES.find(e => e.id === handle);
      if (edge) next = resizeByEdge(initialRect, edge.side, dx, dy);
    }
    if (!next) return false;
    bracket.polygon = polygonFromRect(next);
    return true;
  }

  window.MolBracketShape = {
    EPS, MIN_SIZE, HANDLE_HIT, EDGE_MIN_SCREEN,
    rectOfPolygon, isAxisAlignedRect, handlePoints, hitHandle, cursorForHandle,
    polygonFromRect, resizeByCorner, resizeByEdge, applyHandleDrag,
  };
})(window);
