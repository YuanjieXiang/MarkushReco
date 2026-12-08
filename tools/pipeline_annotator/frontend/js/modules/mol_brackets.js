/**
 * MarkushReco Pipeline Annotator - Modular Bracket Controller
 * Specialized in rendering brackets, pair connection lines, contained atoms detection,
 * and minimalist superscript micro-badges.
 */
(function (window) {
  'use strict';

  // Unified Purple palette for Repeat Unit brackets & enclosed atoms (distinct from Blue position variations)
  const GROUP_COLORS = [
    '#7d5ba6', // 1: Unified Purple
    '#6b4a94', // 2: Deep Purple
    '#8b5cf6', // 3: Soft Violet
    '#9333ea', // 4: Vivid Purple
    '#a855f7', // 5: Lavender Purple
    '#5b3e82', // 6: Muted Plum
    '#7c3aed', // 7: Royal Purple
    '#6d28d9', // 8: Dark Violet
  ];

  function getGroupColor(gid) {
    const g = parseInt(gid) || 1;
    return GROUP_COLORS[(g - 1) % GROUP_COLORS.length] || '#7d5ba6';
  }

  function hexToRgba(hex, alpha) {
    let c = hex.replace('#', '');
    if (c.length === 3) c = c.split('').map(x => x + x).join('');
    const num = parseInt(c, 16);
    return `rgba(${(num >> 16) & 255}, ${(num >> 8) & 255}, ${num & 255}, ${alpha})`;
  }

  function getPolygonBBox(polygon) {
    // 包围盒唯一实现在 MolBracketRegion（先于本文件加载），此处只做转发以免两套算法漂移
    if (window.MolBracketRegion && window.MolBracketRegion.polygonBBox) {
      return window.MolBracketRegion.polygonBBox(polygon);
    }
    return { minX: 0, minY: 0, maxX: 0, maxY: 0, cx: 0, cy: 0, width: 0, height: 0 };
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
     * 几何优先：括号是用户此刻的编辑意图，实时解析才不会被历史 repeat_units 误导；
     * 仅在括号缺少多边形等几何失效时，才回退到 group_id 精确匹配的语义重复单元。
     */
    getContainedAtomsForBracketGroup(brackets, atoms, groupId, repeatUnits = null, bonds = null, bracketIdx = null) {
      if (!atoms || atoms.length === 0) return new Set();

      if (window.MolBracketRegion && Array.isArray(brackets) && brackets.length > 0) {
        const region = window.MolBracketRegion.getContainedAtoms(brackets, atoms, groupId, bonds, bracketIdx);
        if (region && region.size > 0) return region;
      }

      const contained = new Set();
      if (Array.isArray(repeatUnits)) {
        const ru = repeatUnits.find(u => (u.group_id || 1) === groupId);
        const insideList = ru ? (ru.inside_atoms || ru.atom_indices) : null;
        if (Array.isArray(insideList)) {
          insideList.forEach(idx => {
            const num = parseInt(idx, 10);
            if (!isNaN(num) && num >= 0 && num < atoms.length) contained.add(num);
          });
        }
      }
      return contained;
    },

    /**
     * 为新画的括号分配 group_id：新的一对永远自增，绝不与前一组共用。
     * - 左括号：一律 maxGid + 1 开启新基团（绝不因"仍有括号处于选中态"而复用上一对）
     * - 右括号：补齐最近的、尚无右括号的那一组（显式选中且该组还没有右括号时优先）
     * - 下标：跟随选中括号，否则归入最近一个还没有下标的组
     */
    nextGroupId(brackets, bType, selectedIdx = null) {
      const list = Array.isArray(brackets) ? brackets : [];
      const gidOf = b => ((b && (b.group_id || 1)) || 1);
      const maxGid = list.reduce((m, b) => (b ? Math.max(m, gidOf(b)) : m), 0);
      const groupHas = (gid, type) => list.some(b => b && b.type === type && gidOf(b) === gid);
      const selected = (selectedIdx !== null && selectedIdx !== undefined) ? list[selectedIdx] : null;
      const selGid = selected ? gidOf(selected) : null;

      if (bType === 'left') return maxGid + 1;

      if (bType === 'right') {
        if (selGid !== null && !groupHas(selGid, 'right')) return selGid;
        for (let i = list.length - 1; i >= 0; i -= 1) {
          const b = list[i];
          if (b && b.type === 'left' && !groupHas(gidOf(b), 'right')) return gidOf(b);
        }
        return selGid !== null ? selGid : maxGid + 1;
      }

      if (selGid !== null) return selGid;
      if (bType === 'subscript') {
        for (let i = list.length - 1; i >= 0; i -= 1) {
          const b = list[i];
          if (b && !groupHas(gidOf(b), 'subscript')) return gidOf(b);
        }
      }
      return maxGid + 1;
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

        // 选中时绘制把手与变换边框（矩形括号：4 个角 + 4 条边中点）
        if (isSel) {
          const shape = window.MolBracketShape ? window.MolBracketShape.handlePoints(b.polygon, scale) : null;
          const vSize = 6 / scale;
          ctx.fillStyle = '#ffffff';
          ctx.strokeStyle = '#2563eb';
          ctx.lineWidth = 1.5 / scale;
          const cornerPts = shape ? shape.corners : b.polygon.map(pt => ({ x: pt[0], y: pt[1] }));
          for (const pt of cornerPts) {
            ctx.fillRect(pt.x - vSize / 2, pt.y - vSize / 2, vSize, vSize);
            ctx.strokeRect(pt.x - vSize / 2, pt.y - vSize / 2, vSize, vSize);
          }
          if (shape) {
            const eSize = 3 / scale;
            for (const pt of shape.edges) {
              ctx.beginPath();
              ctx.arc(pt.x, pt.y, eSize, 0, Math.PI * 2);
              ctx.fill();
              ctx.stroke();
            }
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

    hitTestBracketHandles(bracket, worldX, worldY, scale, options) {
      if (!bracket || !bracket.polygon || bracket.polygon.length < 3) return null;
      const bbox = getPolygonBBox(bracket.polygon);
      const rSq = (8 / scale) ** 2;

      // 1. 旋转把手
      const rotY = bbox.minY - 20 / scale;
      if ((bbox.cx - worldX) ** 2 + (rotY - worldY) ** 2 <= rSq) return 'rot';

      // 2. 矩形模式：4 个角 + 4 条边中点（按矩形缩放，不会拖成梯形）
      //    Alt 键强制走顶点模式，便于临时自由变形
      if (window.MolBracketShape && !(options && options.forceVertex)) {
        const rectHandle = window.MolBracketShape.hitHandle(bracket.polygon, worldX, worldY, scale);
        if (rectHandle) return rectHandle;
      }

      // 3. 顶点把手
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
