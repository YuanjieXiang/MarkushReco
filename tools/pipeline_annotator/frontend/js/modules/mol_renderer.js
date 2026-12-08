/**
 * MarkushReco Pipeline Annotator - Molecular Graph Renderer
 * Specialized in rendering atoms, chemical bonds, formal charge superscripts,
 * dynamic inverse scaling, and glow highlights.
 */
(function (window) {
  'use strict';

  const MolRenderer = {
    /**
     * 绘制原子集合及相关光晕、标签与电荷角标
     */
    drawAtoms(ctx, scale, editor) {
      if (!editor.atoms || editor.atoms.length === 0) return;

      // 当前激活括号对涵盖的内含原子集合（解析逻辑集中在 MolBracketRegion）
      const activeRegion = window.MolBracketRegion
        ? window.MolBracketRegion.resolveActiveRegion(editor)
        : { indices: new Set(), groupId: 1 };
      const containedAtomIndices = activeRegion.indices;

      const glowColor = (activeRegion.groupId % 2 === 1) ? '#8b5cf6' : '#06b6d4';
      const isDark = (window.ChemUtils && window.ChemUtils.isDarkTheme) ? window.ChemUtils.isDarkTheme() : document.body.classList.contains('theme-dark');

      // 动态逆缩放：无论放大到 200% 还是 500%，尺寸保持屏幕固定像素
      const fontSize = 12 / scale;
      const chgFontSize = 9.5 / scale;
      const nodeRadius = 5 / scale;

      for (let i = 0; i < editor.atoms.length; i++) {
        const a = editor.atoms[i];
        if (!a) continue;

        const isSel = editor.selectedAtoms.has(i);
        const isHover = (editor.hoverAtomIdx === i);
        const isInvalid = editor.invalidAtomIndices && editor.invalidAtomIndices.has(i);
        const isContained = containedAtomIndices.has(i);

        const hasCustomLabel = !!a.label;
        const isAP = (a.symbol === '*' && (!a.label || a.label === '_AP')) || (a.label === '_AP');
        const isSuper = hasCustomLabel && a.label !== '_AP';

        ctx.save();

        // 1. 括号内含原子柔和光晕高亮 (Soft Glow for Contained Atoms in Repeat Unit)
        if (isContained && window.MolBracketRegion) {
          window.MolBracketRegion.drawRegionGlow(ctx, scale, a, glowColor);
        }

        // 2. AI vs Human 留痕着色 (AI: 浅绿 / 人工: 亮橙)
        if (editor.diffHighlightEnabled) {
          ctx.save();
          ctx.beginPath();
          ctx.arc(a.x, a.y, 14 / scale, 0, Math.PI * 2);
          ctx.fillStyle = a.is_human ? 'rgba(249, 115, 22, 0.7)' : 'rgba(34, 197, 94, 0.45)';
          ctx.fill();
          ctx.strokeStyle = a.is_human ? '#f97316' : '#22c55e';
          ctx.lineWidth = 1.5 / scale;
          ctx.stroke();
          ctx.restore();
        }

        // 3. 价键自检异常红圈告警 (Valence Watchdog Warning)
        if (isInvalid) {
          ctx.beginPath();
          ctx.arc(a.x, a.y, 16 / scale, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(255, 68, 68, 0.45)';
          ctx.fill();
          ctx.strokeStyle = '#ef4444';
          ctx.lineWidth = 2.2 / scale;
          ctx.stroke();

          ctx.save();
          ctx.setLineDash([3 / scale, 2.5 / scale]);
          ctx.beginPath();
          ctx.arc(a.x, a.y, 21 / scale, 0, Math.PI * 2);
          ctx.strokeStyle = '#dc2626';
          ctx.lineWidth = 1.5 / scale;
          ctx.stroke();
          ctx.restore();
        }

        // 4. 选中 / 悬停呼吸微光外环 (Hover Focus & Selection Glow)
        if (isHover) {
          const pulse = 0.32 + 0.16 * Math.sin(Date.now() / 200);
          ctx.beginPath();
          ctx.arc(a.x, a.y, 13 / scale, 0, Math.PI * 2);
          ctx.fillStyle = `rgba(59, 130, 246, ${pulse})`;
          ctx.fill();
          ctx.strokeStyle = '#3b82f6';
          ctx.lineWidth = 1.8 / scale;
          ctx.stroke();
        } else if (isSel) {
          ctx.beginPath();
          ctx.arc(a.x, a.y, 12 / scale, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(37, 99, 235, 0.25)';
          ctx.fill();
          ctx.strokeStyle = '#2563eb';
          ctx.lineWidth = 1.5 / scale;
          ctx.stroke();
        }

        // 5. 节点圆盘与标签统一配色 (碳深灰黑 / 杂原子蓝 / 超原子橙黄 / 可变基团紫)
        const atomColor = (window.ChemUtils && window.ChemUtils.getAtomColor)
          ? window.ChemUtils.getAtomColor(a.symbol, a.label)
          : (isAP ? '#7d5ba6' : (isSuper ? '#d97706' : (a.symbol === 'C' ? '#1e293b' : '#2563eb')));

        ctx.beginPath();
        ctx.arc(a.x, a.y, nodeRadius, 0, Math.PI * 2);
        ctx.fillStyle = atomColor;
        ctx.fill();
        ctx.strokeStyle = isInvalid ? '#ef4444' : '#ffffff';
        ctx.lineWidth = 1.5 / scale;
        ctx.stroke();

        // 6. 标签文字 (仅非 C 原子或带超原子标签展示)
        const displayLabel = a.label || (a.symbol !== 'C' ? a.symbol : null);
        if (displayLabel) {
          ctx.font = `bold ${fontSize}px sans-serif`;
          const metrics = ctx.measureText(displayLabel);

          const lx = a.x + 7 / scale;
          const ly = a.y - 7 / scale;

          // 背景微胶囊
          ctx.fillStyle = isDark ? 'rgba(17, 24, 39, 0.88)' : 'rgba(255, 255, 255, 0.92)';
          ctx.beginPath();
          ctx.roundRect(lx - 2 / scale, ly - fontSize, metrics.width + 4 / scale, fontSize + 3 / scale, 3 / scale);
          ctx.fill();

          ctx.fillStyle = atomColor;
          ctx.textAlign = 'left';
          ctx.textBaseline = 'bottom';
          ctx.fillText(displayLabel, lx, ly + 2 / scale);
        }

        // 7. 形式电荷角标展示 (Chemistry Formal Charge Superscript: +, -, 2+, 2-, etc.)
        if (a.charge) {
          const absCharge = Math.abs(a.charge);
          const sign = a.charge > 0 ? '+' : '−';
          const chgTxt = absCharge === 1 ? sign : `${absCharge}${sign}`;
          ctx.font = `bold ${chgFontSize}px sans-serif`;
          const chgMetrics = ctx.measureText(chgTxt);

          let chgX, chgY;
          if (displayLabel) {
            ctx.font = `bold ${fontSize}px sans-serif`;
            const metrics = ctx.measureText(displayLabel);
            chgX = a.x + 7 / scale + metrics.width + 1.5 / scale;
            chgY = a.y - 7 / scale - fontSize * 0.35;
          } else {
            chgX = a.x + 6 / scale;
            chgY = a.y - 6 / scale;
          }

          ctx.fillStyle = isDark ? 'rgba(15, 23, 42, 0.9)' : 'rgba(255, 255, 255, 0.92)';
          ctx.beginPath();
          ctx.roundRect(chgX - 1 / scale, chgY - chgFontSize * 0.8, chgMetrics.width + 2.5 / scale, chgFontSize + 1 / scale, 2 / scale);
          ctx.fill();

          ctx.font = `bold ${chgFontSize}px sans-serif`;
          ctx.fillStyle = a.charge > 0 ? '#3b82f6' : '#ef4444';
          ctx.textAlign = 'left';
          ctx.textBaseline = 'alphabetic';
          ctx.fillText(chgTxt, chgX, chgY);
        }

        ctx.restore();
      }
    },

    /**
     * 绘制化学键集合 (单键、双键、三键、芳香键、楔形键)
     */
    drawBonds(ctx, scale, editor) {
      if (!editor.bonds || editor.bonds.length === 0) return;

      for (let i = 0; i < editor.bonds.length; i++) {
        const b = editor.bonds[i];
        if (!b) continue;
        const u = Array.isArray(b) ? b[0] : (b.u !== undefined ? b.u : (b.atom1 !== undefined ? b.atom1 : 0));
        const v = Array.isArray(b) ? b[1] : (b.v !== undefined ? b.v : (b.atom2 !== undefined ? b.atom2 : 1));
        const a1 = editor.atoms[u];
        const a2 = editor.atoms[v];
        if (!a1 || !a2) continue;

        const isSel = editor.selectedBonds.has(i);
        const isHover = (editor.hoverBondIdx === i);
        const bType = Array.isArray(b) ? (parseInt(b[2]) || 1) : (parseInt(b.type !== undefined ? b.type : (b.order !== undefined ? b.order : 1)) || 1);

        // AI vs Human Diff Highlight
        if (editor.diffHighlightEnabled) {
          ctx.save();
          const isHumanBond = !!b[3] || a1.is_human || a2.is_human;
          ctx.strokeStyle = isHumanBond ? 'rgba(249, 115, 22, 0.7)' : 'rgba(34, 197, 94, 0.45)';
          ctx.lineWidth = 6.0 / scale;
          ctx.lineCap = 'round';
          ctx.beginPath();
          ctx.moveTo(a1.x, a1.y);
          ctx.lineTo(a2.x, a2.y);
          ctx.stroke();
          ctx.restore();
        }

        ctx.save();
        const bondColor = window.ChemUtils ? window.ChemUtils.getBondColor(bType, isSel, isHover) : '#0f172a';
        ctx.strokeStyle = bondColor;
        ctx.fillStyle = bondColor;

        if (isSel) {
          ctx.lineWidth = 3.8 / scale;
          ctx.shadowColor = 'rgba(37, 99, 235, 0.45)';
          ctx.shadowBlur = 6 / scale;
        } else if (isHover) {
          ctx.lineWidth = 4.2 / scale;
          ctx.shadowColor = 'rgba(59, 130, 246, 0.55)';
          ctx.shadowBlur = 6 / scale;
        } else {
          const baseWidth = (window.ChemUtils?.BOND_TYPES[bType]?.width) || 2.2;
          ctx.lineWidth = baseWidth / scale;
        }

        const dx = a2.x - a1.x;
        const dy = a2.y - a1.y;
        const len = Math.hypot(dx, dy);
        if (len === 0) { ctx.restore(); continue; }

        const nx = -dy / len;
        const ny = dx / len;
        const bondDist = 3.2 / scale;

        if (bType === 1) {
          // 单键
          ctx.beginPath();
          ctx.moveTo(a1.x, a1.y);
          ctx.lineTo(a2.x, a2.y);
          ctx.stroke();
        } else if (bType === 2) {
          // 双键
          ctx.beginPath();
          ctx.moveTo(a1.x + nx * bondDist, a1.y + ny * bondDist);
          ctx.lineTo(a2.x + nx * bondDist, a2.y + ny * bondDist);
          ctx.moveTo(a1.x - nx * bondDist, a1.y - ny * bondDist);
          ctx.lineTo(a2.x - nx * bondDist, a2.y - ny * bondDist);
          ctx.stroke();
        } else if (bType === 3) {
          // 三键
          ctx.beginPath();
          ctx.moveTo(a1.x, a1.y);
          ctx.lineTo(a2.x, a2.y);
          ctx.moveTo(a1.x + nx * bondDist * 1.35, a1.y + ny * bondDist * 1.35);
          ctx.lineTo(a2.x + nx * bondDist * 1.35, a2.y + ny * bondDist * 1.35);
          ctx.moveTo(a1.x - nx * bondDist * 1.35, a1.y - ny * bondDist * 1.35);
          ctx.lineTo(a2.x - nx * bondDist * 1.35, a2.y - ny * bondDist * 1.35);
          ctx.stroke();
        } else if (bType === 4) {
          // 芳香键
          ctx.setLineDash([4 / scale, 3 / scale]);
          ctx.beginPath();
          ctx.moveTo(a1.x, a1.y);
          ctx.lineTo(a2.x, a2.y);
          ctx.stroke();
        } else if (bType === 5) {
          // 实心楔形键
          const w = 4.5 / scale;
          ctx.beginPath();
          ctx.moveTo(a1.x, a1.y);
          ctx.lineTo(a2.x + nx * w, a2.y + ny * w);
          ctx.lineTo(a2.x - nx * w, a2.y - ny * w);
          ctx.closePath();
          ctx.fill();
        } else if (bType === 6) {
          // 虚线楔形键
          const steps = 7;
          const wMax = 4.5 / scale;
          for (let s = 1; s <= steps; s++) {
            const t = s / steps;
            const px = a1.x + dx * t;
            const py = a1.y + dy * t;
            const cw = wMax * t;
            ctx.beginPath();
            ctx.moveTo(px - nx * cw, py - ny * cw);
            ctx.lineTo(px + nx * cw, py + ny * cw);
            ctx.stroke();
          }
        }
        ctx.restore();
      }
    },

    /**
     * 绘制多选包围盒与调节手柄
     */
    drawTransformBBox(ctx, scale, bbox) {
      if (!bbox) return;
      ctx.save();

      ctx.strokeStyle = '#2563eb';
      ctx.lineWidth = 1.0 / scale;
      ctx.setLineDash([4 / scale, 4 / scale]);
      ctx.strokeRect(bbox.minX, bbox.minY, bbox.width, bbox.height);
      ctx.setLineDash([]);

      const rotY = bbox.minY - 24 / scale;
      ctx.beginPath();
      ctx.moveTo(bbox.cx, bbox.minY);
      ctx.lineTo(bbox.cx, rotY);
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(bbox.cx, rotY, 5 / scale, 0, Math.PI * 2);
      ctx.fillStyle = '#2563eb';
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.5 / scale;
      ctx.stroke();

      const hSize = 6 / scale;
      const handles = [
        { x: bbox.minX, y: bbox.minY },
        { x: bbox.maxX, y: bbox.minY },
        { x: bbox.maxX, y: bbox.maxY },
        { x: bbox.minX, y: bbox.maxY },
        { x: bbox.cx, y: bbox.minY },
        { x: bbox.cx, y: bbox.maxY },
        { x: bbox.minX, y: bbox.cy },
        { x: bbox.maxX, y: bbox.cy },
      ];

      ctx.fillStyle = '#2563eb';
      for (const h of handles) {
        ctx.fillRect(h.x - hSize / 2, h.y - hSize / 2, hSize, hSize);
      }

      // 必须与开头的 ctx.save() 严格配对：漏掉此 restore 会让画布变换矩阵
      // 在多选包围盒绘制时永久滞留，导致后续每一帧都再叠加一次 translate/scale，
      // 分子图因此不断向右下角漂移直至画布不可用。
      ctx.restore();
    },

    /**
     * 绘制可变位置基团专用渲染层 (Position Variation Dashed Connections & Halos - Unified Blue)
     * 默认视图：从锚点 (anchor_idx) 向母环中心 (Centroid) 绘制单根整洁的蓝色虚线连接，与重复单元紫色彻底区分
     * 交互视图 (悬停/选中/编辑)：动态高亮环心虚线，并辐射展开候选环原子的定位光环与发散细线
     */
    drawPositionVariations(ctx, scale, editor) {
      if (editor.varPosEditing && typeof editor.drawVarPosEditingOverlay === 'function') {
        editor.drawVarPosEditingOverlay(ctx, scale, editor);
      }
      if (!editor.position_variations?.length || !editor.atoms?.length) return;

      const isDark = document.body.classList.contains('theme-dark') ||
                     (window.ChemUtils && window.ChemUtils.isDarkTheme && window.ChemUtils.isDarkTheme());
      const baseDashColor = isDark ? 'rgba(96, 165, 250, 0.85)' : 'rgba(37, 99, 235, 0.80)';
      const activeDashColor = isDark ? 'rgba(147, 197, 253, 0.95)' : 'rgba(59, 130, 246, 0.95)';
      const activeHaloFill = isDark ? 'rgba(59, 130, 246, 0.35)' : 'rgba(59, 130, 246, 0.25)';

      ctx.save();
      for (let pvIdx = 0; pvIdx < editor.position_variations.length; pvIdx++) {
        const pv = editor.position_variations[pvIdx];
        if (!pv) continue;
        const anchor = editor.atoms[pv.anchor_idx];
        if (!anchor) continue;

        let candidates = pv.candidate_atoms;
        if (!candidates || candidates.length === 0) {
          if (window.ChemUtils && typeof window.ChemUtils.calculateRingVacancies === 'function') {
            candidates = window.ChemUtils.calculateRingVacancies(editor.atoms, editor.bonds, pv.ring_atoms, pv.branch_nodes);
            pv.candidate_atoms = candidates;
          } else {
            candidates = pv.ring_atoms || [];
          }
        }
        if (!candidates?.length && pv.ring_atoms?.length) candidates = pv.ring_atoms;
        if (!candidates?.length) continue;

        // 计算母环几何中心 (Centroid)
        const ringList = (pv.ring_atoms && pv.ring_atoms.length) ? pv.ring_atoms : candidates;
        let cx = 0, cy = 0, cCount = 0;
        for (const rIdx of ringList) {
          const at = editor.atoms[rIdx];
          if (at) { cx += at.x; cy += at.y; cCount++; }
        }
        if (cCount > 0) { cx /= cCount; cy /= cCount; } else { cx = anchor.x; cy = anchor.y; }

        const isPvSelected = (editor.selectedPositionVariation === pvIdx) || (editor.hoveredPvIdx === pvIdx);
        const isAnchorSelected = editor.selectedAtoms?.has(pv.anchor_idx);
        const isBranchSelected = (pv.branch_nodes || []).some(n => editor.selectedAtoms?.has(n));
        const isEditingThis = editor.varPosEditing && editor.varPosEditing.pvIndex === pvIdx;
        const isActive = isPvSelected || isAnchorSelected || isBranchSelected || isEditingThis;

        const strokeColor = isActive ? activeDashColor : baseDashColor;
        const lineWidth = (isActive ? 2.2 : 1.5) / scale;

        // 1. 单根中心连接虚线 (从真实锚点直连母环几何中心，保持画面极致清爽)
        ctx.save();
        ctx.strokeStyle = strokeColor;
        ctx.lineWidth = lineWidth;
        ctx.lineCap = 'round';
        ctx.setLineDash([4 / scale, 4 / scale]);
        if (isActive) {
          ctx.shadowColor = isDark ? 'rgba(59, 130, 246, 0.7)' : 'rgba(37, 99, 235, 0.55)';
          ctx.shadowBlur = 8 / scale;
        }
        ctx.beginPath();
        ctx.moveTo(anchor.x, anchor.y);
        ctx.lineTo(cx, cy);
        ctx.stroke();

        // 环心精巧定位圆点
        ctx.beginPath();
        ctx.arc(cx, cy, (isActive ? 3.5 : 2.5) / scale, 0, Math.PI * 2);
        ctx.fillStyle = strokeColor;
        ctx.fill();
        ctx.restore();

        // 2. 交互激活态 (悬停/选中/编辑时)：动态高亮环上候选原子光环与发散微弱引线
        if (isActive) {
          for (const cIdx of candidates) {
            const target = editor.atoms[cIdx];
            if (!target) continue;
            ctx.save();
            ctx.beginPath();
            ctx.arc(target.x, target.y, 12 / scale, 0, Math.PI * 2);
            ctx.fillStyle = activeHaloFill;
            ctx.fill();
            ctx.strokeStyle = activeDashColor;
            ctx.lineWidth = 1.4 / scale;
            ctx.stroke();
            ctx.restore();

            ctx.save();
            ctx.strokeStyle = isDark ? 'rgba(96, 165, 250, 0.55)' : 'rgba(37, 99, 235, 0.55)';
            ctx.lineWidth = 1.2 / scale;
            ctx.setLineDash([3 / scale, 3 / scale]);
            ctx.beginPath();
            ctx.moveTo(cx, cy);
            ctx.lineTo(target.x, target.y);
            ctx.stroke();
            ctx.restore();
          }
        }

        // 3. 真实可变位置原子精致标记 (外围虚线环与右上角 PV 微标)
        ctx.save();
        ctx.beginPath();
        ctx.arc(anchor.x, anchor.y, (isActive ? 15 : 13) / scale, 0, Math.PI * 2);
        ctx.fillStyle = isActive ? 'rgba(59, 130, 246, 0.18)' : 'rgba(37, 99, 235, 0.10)';
        ctx.fill();
        ctx.setLineDash([3 / scale, 2.5 / scale]);
        ctx.strokeStyle = strokeColor;
        ctx.lineWidth = (isActive ? 1.5 : 1.2) / scale;
        ctx.stroke();

        const badgeX = anchor.x + 9 / scale, badgeY = anchor.y - 10 / scale;
        const bw = 15 / scale, bh = 10 / scale;
        ctx.setLineDash([]);
        ctx.fillStyle = isActive ? (isDark ? '#60a5fa' : '#3b82f6') : (isDark ? '#3b82f6' : '#2563eb');
        ctx.beginPath();
        ctx.roundRect(badgeX - bw / 2, badgeY - bh / 2, bw, bh, 3 / scale);
        ctx.fill();
        ctx.font = `bold ${7.5 / scale}px sans-serif`;
        ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText('PV', badgeX, badgeY + 0.5 / scale);
        ctx.restore();
      }
      ctx.restore();
    }
  };


  window.MolRenderer = MolRenderer;
})(window);
