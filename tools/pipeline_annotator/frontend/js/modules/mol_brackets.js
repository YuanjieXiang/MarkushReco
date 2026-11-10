/**
 * MarkushReco Pipeline Annotator - Modular Bracket Controller
 * Specialized in rendering brackets, pair connection lines, contained atoms detection,
 * and minimalist superscript micro-badges.
 */
(function (window) {
  'use strict';

  const GROUP_COLORS = [
    '#8b5cf6', // 1: 紫罗兰
    '#06b6d4', // 2: 青空蓝 (高对比成对色)
    '#10b981', // 3: 翡翠绿
    '#f59e0b', // 4: 琥珀黄
    '#ec4899', // 5: 魅惑粉
    '#3b82f6', // 6: 科技蓝
    '#84cc16', // 7: 柠檬绿
    '#f97316', // 8: 活力橙
  ];

  function getGroupColor(gid) {
    const g = parseInt(gid) || 1;
    return GROUP_COLORS[(g - 1) % GROUP_COLORS.length] || '#8b5cf6';
  }

  function hexToRgba(hex, alpha) {
    let c = hex.replace('#', '');
    if (c.length === 3) c = c.split('').map(x => x + x).join('');
    const num = parseInt(c, 16);
    return `rgba(${(num >> 16) & 255}, ${(num >> 8) & 255}, ${num & 255}, ${alpha})`;
  }

  function getPolygonBBox(polygon) {
    if (!polygon || polygon.length === 0) {
      return { minX: 0, minY: 0, maxX: 0, maxY: 0, cx: 0, cy: 0, width: 0, height: 0 };
    }
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const pt of polygon) {
      if (pt[0] < minX) minX = pt[0];
      if (pt[0] > maxX) maxX = pt[0];
      if (pt[1] < minY) minY = pt[1];
      if (pt[1] > maxY) maxY = pt[1];
    }
    return {
      minX, minY, maxX, maxY,
      cx: (minX + maxX) / 2,
      cy: (minY + maxY) / 2,
      width: maxX - minX,
      height: maxY - minY,
    };
  }

  function isPointInPolygon(x, y, polygon) {
    let inside = false;
    for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
      const xi = polygon[i][0], yi = polygon[i][1];
      const xj = polygon[j][0], yj = polygon[j][1];
      const intersect = ((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / (yj - yi) + xi);
      if (intersect) inside = !inside;
    }
    return inside;
  }

  const MolBrackets = {
    GROUP_COLORS,
    getGroupColor,
    hexToRgba,
    getPolygonBBox,
    isPointInPolygon,

    /**
     * 计算某括号组所涵盖的内含原子集合 (Contained Atoms)
     * 优先复用后端/拓扑已识别的 repeat_units 连通图；若无则通过双门跨度与连通子图广度搜索确定完整片段
     */
    getContainedAtomsForBracketGroup(brackets, atoms, groupId, repeatUnits = null, bonds = null) {
      const contained = new Set();
      if (!atoms || atoms.length === 0) return contained;

      // 1. 优先使用语义层已判定的完整连通重复单元 (Ground Truth / Topological Inside Atoms)
      if (Array.isArray(repeatUnits) && repeatUnits.length > 0) {
        const ru = repeatUnits.find(u => (u.group_id || 1) === groupId) || repeatUnits[0];
        const insideList = ru ? (ru.inside_atoms || ru.atom_indices) : null;
        if (Array.isArray(insideList) && insideList.length > 0) {
          insideList.forEach(idx => {
            const num = parseInt(idx, 10);
            if (!isNaN(num) && num >= 0 && num < atoms.length) contained.add(num);
          });
          if (contained.size > 0) return contained;
        }
      }

      if (!brackets || brackets.length === 0) return contained;

      const left = brackets.find(b => (b.group_id || 1) === groupId && b.type === 'left');
      const right = brackets.find(b => (b.group_id || 1) === groupId && b.type === 'right');

      if (!left || !right || !left.polygon || !right.polygon) {
        return contained;
      }

      const bboxL = getPolygonBBox(left.polygon);
      const bboxR = getPolygonBBox(right.polygon);
      const isHoriz = Math.abs(bboxR.cx - bboxL.cx) >= Math.abs(bboxR.cy - bboxL.cy);

      // 2. 种子节点判定 (门跨度内切点)
      const seedAtoms = [];
      const leftBound = Math.min(bboxL.cx, bboxR.cx) - 15;
      const rightBound = Math.max(bboxL.cx, bboxR.cx) + 15;
      const topBound = Math.min(bboxL.cy, bboxR.cy) - 15;
      const bottomBound = Math.max(bboxL.cy, bboxR.cy) + 15;

      for (let i = 0; i < atoms.length; i++) {
        const a = atoms[i];
        if (!a) continue;
        const inGate = isHoriz
          ? (a.x >= leftBound && a.x <= rightBound)
          : (a.y >= topBound && a.y <= bottomBound);
        if (inGate) {
          seedAtoms.push(i);
          contained.add(i);
        }
      }

      // 3. 沿连通图扩展，保证完整连通子图段全部高亮
      if (Array.isArray(bonds) && seedAtoms.length > 0) {
        const adj = new Map();
        for (const b of bonds) {
          const u = Array.isArray(b) ? b[0] : (b.u !== undefined ? b.u : b.atom1);
          const v = Array.isArray(b) ? b[1] : (b.v !== undefined ? b.v : b.atom2);
          if (u === undefined || v === undefined) continue;
          if (!adj.has(u)) adj.set(u, []);
          if (!adj.has(v)) adj.set(v, []);
          adj.get(u).push(v);
          adj.get(v).push(u);
        }

        const queue = [...seedAtoms];
        const visited = new Set(seedAtoms);
        while (queue.length > 0) {
          const curr = queue.shift();
          const neighbors = adj.get(curr) || [];
          for (const nb of neighbors) {
            if (visited.has(nb)) continue;
            const nbAtom = atoms[nb];
            if (!nbAtom) continue;
            const beyondOuter = isHoriz
              ? (nbAtom.x < Math.min(bboxL.minX, bboxR.minX) - 25 || nbAtom.x > Math.max(bboxL.maxX, bboxR.maxX) + 25)
              : (nbAtom.y < Math.min(bboxL.minY, bboxR.minY) - 25 || nbAtom.y > Math.max(bboxL.maxY, bboxR.maxY) + 25);
            if (!beyondOuter) {
              visited.add(nb);
              contained.add(nb);
              queue.push(nb);
            }
          }
        }
      }

      return contained;
    },

    /**
     * 极简上标微型徽标 (Superscript Micro-Badge)
     * 字体 9.5px，紧贴括号外侧顶拐角，拒绝笨重大色块遮挡结构
     */
    drawSuperscriptBadge(ctx, scale, text, x, y, color, alignRight = false) {
      ctx.save();
      const fontSize = 9.5 / scale;
      ctx.font = `bold ${fontSize}px sans-serif`;
      const metrics = ctx.measureText(text);
      const padX = 2.5 / scale;
      const padY = 1.2 / scale;
      const w = metrics.width + padX * 2;
      const h = fontSize + padY * 2;

      const bx = alignRight ? x - w : x;
      const by = y - h;

      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.roundRect(bx, by, w, h, 2 / scale);
      ctx.fill();

      ctx.fillStyle = '#ffffff';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(text, bx + w / 2, by + h / 2);
      ctx.restore();
    },

    /**
     * 下标微型徽标 (仅选中或悬停时在框外侧显示)
     */
    drawSubscriptBadge(ctx, scale, text, groupId, x, y, isSelected = false) {
      ctx.save();
      const fontSize = 9.5 / scale;
      ctx.font = `bold ${fontSize}px sans-serif`;
      const displayTxt = `n`;
      const metrics = ctx.measureText(displayTxt);
      const padX = 2.5 / scale;
      const padY = 1.2 / scale;
      const w = metrics.width + padX * 2;
      const h = fontSize + padY * 2;

      ctx.fillStyle = isSelected ? '#2563eb' : '#d97706';
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, 2 / scale);
      ctx.fill();

      ctx.fillStyle = '#ffffff';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(text || displayTxt, x + w / 2, y + h / 2);
      ctx.restore();
    },

    /**
     * 绘制所有括号、辅助虚线、微型徽标及调节手柄
     */
    drawBrackets(ctx, scale, editor) {
      if (!editor.brackets || editor.brackets.length === 0) return;

      ctx.save();

      // 1. 同组左右括号辅助连接线 (Dashed connector line between pairs)
      const groupMap = {};
      for (const b of editor.brackets) {
        const gid = b.group_id || 1;
        if (!groupMap[gid]) groupMap[gid] = {};
        groupMap[gid][b.type] = b;
      }

      for (const [gid, pair] of Object.entries(groupMap)) {
        if (pair.left && pair.right && pair.left.polygon && pair.right.polygon) {
          const bboxL = getPolygonBBox(pair.left.polygon);
          const bboxR = getPolygonBBox(pair.right.polygon);
          const color = getGroupColor(gid);

          ctx.strokeStyle = color;
          ctx.lineWidth = 1.0 / scale;
          ctx.setLineDash([4 / scale, 4 / scale]);
          ctx.globalAlpha = 0.38;
          ctx.beginPath();
          ctx.moveTo(bboxL.cx, bboxL.cy);
          ctx.lineTo(bboxR.cx, bboxR.cy);
          ctx.stroke();
          ctx.globalAlpha = 1.0;
          ctx.setLineDash([]);
        }
      }

      // 2. 绘制每个括号的多边形及微型小上标
      for (let i = 0; i < editor.brackets.length; i++) {
        const b = editor.brackets[i];
        if (!b.polygon || b.polygon.length < 3) continue;

        const isSel = (editor.selectedBracket === i);
        const isHover = (editor.hoverBracketIdx === i);
        const color = getGroupColor(b.group_id);
        const isSub = (b.type === 'subscript');

        ctx.save();
        ctx.beginPath();
        ctx.moveTo(b.polygon[0][0], b.polygon[0][1]);
        for (let k = 1; k < b.polygon.length; k++) {
          ctx.lineTo(b.polygon[k][0], b.polygon[k][1]);
        }
        ctx.closePath();

        if (isSub) {
          if (isSel || isHover) {
            ctx.fillStyle = hexToRgba('#d97706', isSel ? 0.12 : 0.05);
            ctx.fill();
          }
          ctx.strokeStyle = isSel ? '#2563eb' : (isHover ? '#f59e0b' : '#d97706');
          ctx.lineWidth = (isSel ? 2.0 : 1.2) / scale;
          if (!isSel && !isHover) ctx.setLineDash([3 / scale, 2 / scale]);
          ctx.stroke();
          ctx.setLineDash([]);
        } else {
          const fillAlpha = isSel ? 0.22 : (isHover ? 0.16 : 0.08);
          ctx.fillStyle = hexToRgba(color, fillAlpha);
          ctx.fill();

          ctx.strokeStyle = isSel ? '#2563eb' : color;
          ctx.lineWidth = (isSel ? 2.4 : 1.6) / scale;
          ctx.stroke();
        }

        const bbox = getPolygonBBox(b.polygon);

        // 极简上标徽标 (Superscript Badge)
        if (b.type === 'left') {
          this.drawSuperscriptBadge(ctx, scale, `L${b.group_id || 1}`, bbox.minX - 1 / scale, bbox.minY - 2 / scale, color, true);
        } else if (b.type === 'right') {
          this.drawSuperscriptBadge(ctx, scale, `R${b.group_id || 1}`, bbox.maxX + 1 / scale, bbox.minY - 2 / scale, color, false);
        } else if (isSel || isHover) {
          this.drawSubscriptBadge(ctx, scale, b.text, b.group_id || 1, bbox.maxX + 3 / scale, bbox.maxY - 4 / scale, isSel);
        }

        // 选中时绘制顶点把手与变换边框
        if (isSel) {
          const vSize = 6 / scale;
          ctx.fillStyle = '#ffffff';
          ctx.strokeStyle = '#2563eb';
          ctx.lineWidth = 1.5 / scale;
          for (let k = 0; k < b.polygon.length; k++) {
            const pt = b.polygon[k];
            ctx.fillRect(pt[0] - vSize / 2, pt[1] - vSize / 2, vSize, vSize);
            ctx.strokeRect(pt[0] - vSize / 2, pt[1] - vSize / 2, vSize, vSize);
          }

          ctx.strokeStyle = '#2563eb';
          ctx.lineWidth = 1.0 / scale;
          ctx.setLineDash([3 / scale, 3 / scale]);
          ctx.strokeRect(bbox.minX, bbox.minY, bbox.width, bbox.height);
          ctx.setLineDash([]);

          const rotY = bbox.minY - 20 / scale;
          ctx.beginPath();
          ctx.moveTo(bbox.cx, bbox.minY);
          ctx.lineTo(bbox.cx, rotY);
          ctx.stroke();

          ctx.beginPath();
          ctx.arc(bbox.cx, rotY, 4 / scale, 0, Math.PI * 2);
          ctx.fillStyle = '#2563eb';
          ctx.fill();
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 1.5 / scale;
          ctx.stroke();
        }

        ctx.restore();
      }

      ctx.restore();
    },

    hitTestBracketHandles(bracket, worldX, worldY, scale) {
      if (!bracket || !bracket.polygon || bracket.polygon.length < 3) return null;
      const bbox = getPolygonBBox(bracket.polygon);
      const rSq = (8 / scale) ** 2;

      // 1. 旋转把手
      const rotY = bbox.minY - 20 / scale;
      if ((bbox.cx - worldX) ** 2 + (rotY - worldY) ** 2 <= rSq) return 'rot';

      // 2. 顶点把手
      for (let k = 0; k < bracket.polygon.length; k++) {
        const pt = bracket.polygon[k];
        if ((pt[0] - worldX) ** 2 + (pt[1] - worldY) ** 2 <= rSq) return `vertex_${k}`;
      }

      // 3. 内部主体 (body)
      if (isPointInPolygon(worldX, worldY, bracket.polygon)) return 'body';

      const pad = 4 / scale;
      if (worldX >= bbox.minX - pad && worldX <= bbox.maxX + pad && worldY >= bbox.minY - pad && worldY <= bbox.maxY + pad) {
        return 'body';
      }

      return null;
    },

    findBracketAt(brackets, worldX, worldY, scale) {
      if (!brackets) return null;
      for (let i = brackets.length - 1; i >= 0; i--) {
        const b = brackets[i];
        if (!b.polygon || b.polygon.length < 3) continue;
        if (isPointInPolygon(worldX, worldY, b.polygon)) return i;

        const bbox = getPolygonBBox(b.polygon);
        const pad = 6 / scale;
        if (worldX >= bbox.minX - pad && worldX <= bbox.maxX + pad && worldY >= bbox.minY - pad && worldY <= bbox.maxY + pad) {
          return i;
        }
      }
      return null;
    },

    translateBracket(bracket, initialPolygon, dx, dy) {
      if (!bracket || !initialPolygon) return;
      bracket.polygon = initialPolygon.map(pt => [
        Math.round((pt[0] + dx) * 10) / 10,
        Math.round((pt[1] + dy) * 10) / 10,
      ]);
    },

    rotateBracket(bracket, initialPolygon, cx, cy, startAngle, currentAngle) {
      if (!bracket || !initialPolygon) return;
      const deltaAngle = currentAngle - startAngle;
      const cos = Math.cos(deltaAngle);
      const sin = Math.sin(deltaAngle);
      bracket.polygon = initialPolygon.map(pt => [
        Math.round((cx + (pt[0] - cx) * cos - (pt[1] - cy) * sin) * 10) / 10,
        Math.round((cy + (pt[0] - cx) * sin + (pt[1] - cy) * cos) * 10) / 10,
      ]);
    }
  };

  window.MolBrackets = MolBrackets;
})(window);
