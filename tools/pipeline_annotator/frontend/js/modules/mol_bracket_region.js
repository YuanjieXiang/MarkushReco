/**
 * MarkushReco Pipeline Annotator - Bracket Enclosed Region Resolver
 * Resolves which atoms a bracket pair encloses: pairs the left/right brackets that
 * share a group_id geometrically (a group may hold several pairs), then cuts the
 * molecular graph at the two bracket planes and takes the connected component that
 * is seeded by the atoms lying between them. Pendant side chains stay inside because
 * they never cross a bracket plane, while neighbouring repeat units are cut away.
 */
(function (window) {
  'use strict';

  const SEED_AXIAL_PAD = 2;   // 轴向少量容差：括号线正好压在原子上时仍算带区内
  const SEED_PERP_PAD = 8;    // 垂直方向容差：只用于找种子，侧链靠连通性纳入
  const CUT_PERP_PAD = 8;     // 切口判定：交点必须落在括号跨度内才切断该键
  const BFS_AXIAL_PAD = 25;   // 连通扩展的轴向安全边界，防止从远端绕回

  function polygonBBox(polygon) {
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const pt of polygon || []) {
      if (!pt || pt.length < 2) continue;
      if (pt[0] < minX) minX = pt[0];
      if (pt[0] > maxX) maxX = pt[0];
      if (pt[1] < minY) minY = pt[1];
      if (pt[1] > maxY) maxY = pt[1];
    }
    if (!isFinite(minX)) {
      return { minX: 0, minY: 0, maxX: 0, maxY: 0, cx: 0, cy: 0, width: 0, height: 0 };
    }
    return {
      minX, minY, maxX, maxY,
      cx: (minX + maxX) / 2,
      cy: (minY + maxY) / 2,
      width: maxX - minX,
      height: maxY - minY,
    };
  }

  function normalizeBonds(bonds) {
    const out = [];
    if (!Array.isArray(bonds)) return out;
    for (const b of bonds) {
      if (!b) continue;
      const u = Array.isArray(b) ? b[0] : (b.u !== undefined ? b.u : b.atom1);
      const v = Array.isArray(b) ? b[1] : (b.v !== undefined ? b.v : b.atom2);
      const a = parseInt(u, 10);
      const c = parseInt(v, 10);
      if (isNaN(a) || isNaN(c)) continue;
      out.push([a, c]);
    }
    return out;
  }

  /**
   * 同一 group_id 下的左右括号就近两两配对。
   * 多个括对共用 group_id 时（历史标注遗留），逐对解析才不会互相串扰。
   */
  function pairBracketsForGroup(brackets, groupId) {
    const pairs = [];
    if (!Array.isArray(brackets) || brackets.length === 0) return pairs;

    const lefts = [];
    const rights = [];
    for (let i = 0; i < brackets.length; i++) {
      const b = brackets[i];
      if (!b || !b.polygon || b.polygon.length === 0) continue;
      if ((b.group_id || 1) !== groupId) continue;
      const info = { idx: i, box: polygonBBox(b.polygon) };
      if (b.type === 'left') lefts.push(info);
      else if (b.type === 'right') rights.push(info);
    }
    if (lefts.length === 0 || rights.length === 0) return pairs;

    const usedRights = new Set();
    for (const L of lefts) {
      let best = -1;
      let bestDist = Infinity;
      for (let k = 0; k < rights.length; k++) {
        if (usedRights.has(k)) continue;
        const R = rights[k];
        const dx = Math.abs(R.box.cx - L.box.cx);
        const dy = Math.abs(R.box.cy - L.box.cy);
        const isHoriz = dx >= dy;
        // 轴向一致性：上下排列的括号只与同一行的配对，反之亦然
        const sameRow = dy <= Math.max(L.box.height, R.box.height, 40) * 0.75;
        const sameCol = dx <= Math.max(L.box.width, R.box.width, 40) * 0.75;
        if (isHoriz ? !sameRow : !sameCol) continue;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist < bestDist) {
          bestDist = dist;
          best = k;
        }
      }
      if (best < 0) continue;
      usedRights.add(best);
      pairs.push({
        leftIdx: L.idx,
        rightIdx: rights[best].idx,
        leftBox: L.box,
        rightBox: rights[best].box,
      });
    }
    return pairs;
  }

  /**
   * 单个括号对的内含原子：带区取种子 -> 切口断键 -> 连通扩展。
   */
  function regionForPair(atoms, bonds, leftBox, rightBox) {
    const contained = new Set();
    if (!Array.isArray(atoms) || atoms.length === 0) return contained;

    const isHoriz = Math.abs(rightBox.cx - leftBox.cx) >= Math.abs(rightBox.cy - leftBox.cy);
    const axMin = Math.min(leftBox.cx, rightBox.cx);
    const axMax = Math.max(leftBox.cx, rightBox.cx);
    const perpLo = isHoriz
      ? Math.min(leftBox.minY, rightBox.minY)
      : Math.min(leftBox.minX, rightBox.minX);
    const perpHi = isHoriz
      ? Math.max(leftBox.maxY, rightBox.maxY)
      : Math.max(leftBox.maxX, rightBox.maxX);

    const axialOf = (idx) => (isHoriz ? atoms[idx].x : atoms[idx].y);
    const perpOf = (idx) => (isHoriz ? atoms[idx].y : atoms[idx].x);

    const seeds = [];
    for (let i = 0; i < atoms.length; i++) {
      const a = atoms[i];
      if (!a) continue;
      const axial = isHoriz ? a.x : a.y;
      const perp = isHoriz ? a.y : a.x;
      if (axial >= axMin - SEED_AXIAL_PAD && axial <= axMax + SEED_AXIAL_PAD &&
          perp >= perpLo - SEED_PERP_PAD && perp <= perpHi + SEED_PERP_PAD) {
        seeds.push(i);
      }
    }
    if (seeds.length === 0) return contained;

    const cutPlanes = isHoriz ? [leftBox.cx, rightBox.cx] : [leftBox.cy, rightBox.cy];
    const isCutEdge = (u, v) => {
      const au = axialOf(u);
      const av = axialOf(v);
      for (const plane of cutPlanes) {
        if ((au - plane) * (av - plane) >= 0) continue; // 未跨越该括号平面
        const t = (plane - au) / (av - au);
        const crossPerp = perpOf(u) + t * (perpOf(v) - perpOf(u));
        if (crossPerp >= perpLo - CUT_PERP_PAD && crossPerp <= perpHi + CUT_PERP_PAD) return true;
      }
      return false;
    };

    const adj = new Map();
    const link = (u, v) => {
      if (!adj.has(u)) adj.set(u, []);
      adj.get(u).push(v);
    };
    for (const [u, v] of normalizeBonds(bonds)) {
      if (!atoms[u] || !atoms[v]) continue;
      if (isCutEdge(u, v)) continue;
      link(u, v);
      link(v, u);
    }

    const queue = [];
    for (const s of seeds) {
      if (contained.has(s)) continue;
      contained.add(s);
      queue.push(s);
    }
    while (queue.length > 0) {
      const cur = queue.pop();
      for (const nb of adj.get(cur) || []) {
        if (contained.has(nb) || !atoms[nb]) continue;
        const axial = axialOf(nb);
        if (axial < axMin - BFS_AXIAL_PAD || axial > axMax + BFS_AXIAL_PAD) continue;
        contained.add(nb);
        queue.push(nb);
      }
    }
    return contained;
  }

  /**
   * 某 group_id（或指定括号）涵盖的内含原子集合。
   * bracketIdx 不为空时只解析它所在的那一对，多个括对共用 group_id 也能各归各的。
   */
  function getContainedAtoms(brackets, atoms, groupId, bonds, bracketIdx = null) {
    let pairs = pairBracketsForGroup(brackets, groupId);
    if (pairs.length === 0) return new Set();
    if (bracketIdx !== null && bracketIdx !== undefined) {
      const target = pairs.find(p => p.leftIdx === bracketIdx || p.rightIdx === bracketIdx);
      if (target) pairs = [target];
    }
    const merged = new Set();
    for (const pair of pairs) {
      for (const idx of regionForPair(atoms, bonds, pair.leftBox, pair.rightBox)) {
        merged.add(idx);
      }
    }
    return merged;
  }

  /**
   * 编辑器当前激活的括号（选中优先、其次悬停）所覆盖的内含原子与组号。
   * 供渲染器与任何需要"括号选区"的调用方共用，避免各写一份取舍逻辑。
   */
  function resolveActiveRegion(editor) {
    const idx = (editor.selectedBracket !== null && editor.selectedBracket !== undefined)
      ? editor.selectedBracket
      : editor.hoverBracketIdx;
    const bracket = (idx !== null && idx !== undefined && Array.isArray(editor.brackets))
      ? editor.brackets[idx]
      : null;
    if (!bracket) return { indices: new Set(), groupId: 1 };

    const groupId = bracket.group_id || 1;
    const dispatcher = window.MolBrackets && window.MolBrackets.getContainedAtomsForBracketGroup;
    const indices = dispatcher
      ? dispatcher(editor.brackets, editor.atoms, groupId, editor.repeat_units, editor.bonds, idx)
      : getContainedAtoms(editor.brackets, editor.atoms, groupId, editor.bonds, idx);
    return { indices: indices || new Set(), groupId };
  }

  /** 括号内含原子的柔和光晕（屏幕固定 17px 半径，不随缩放变化）。 */
  function drawRegionGlow(ctx, scale, atom, color) {
    const rgba = (window.MolBrackets && window.MolBrackets.hexToRgba)
      ? window.MolBrackets.hexToRgba(color, 0.28)
      : 'rgba(6, 182, 212, 0.28)';
    ctx.save();
    ctx.beginPath();
    ctx.arc(atom.x, atom.y, 17 / scale, 0, Math.PI * 2);
    ctx.fillStyle = rgba;
    ctx.fill();
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.6 / scale;
    ctx.stroke();
    ctx.restore();
  }

  window.MolBracketRegion = {
    SEED_PERP_PAD,
    polygonBBox,
    normalizeBonds,
    pairBracketsForGroup,
    regionForPair,
    getContainedAtoms,
    resolveActiveRegion,
    drawRegionGlow,
  };
})(typeof window !== 'undefined' ? window : globalThis);
