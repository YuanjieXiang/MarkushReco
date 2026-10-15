/**
 * MarkushReco Pipeline Annotator - Position Variation Interactive Editing & Ring Analysis
 * Implements ring detection, candidate vacancy validation, interactive creation & modification,
 * same-ring constraint enforcement, and 1.0 valence unit linkage.
 */
(function (window) {
  'use strict';

  const MolPositionVariation = {
    findRings(atoms, bonds) {
      if (!atoms?.length || !bonds?.length) return [];
      const n = atoms.length;
      const adj = Array.from({ length: n }, () => []);
      const edgeList = [];

      for (let i = 0; i < bonds.length; i++) {
        const b = bonds[i];
        const u = parseInt(Array.isArray(b) ? b[0] : (b.u ?? b.atom1), 10);
        const v = parseInt(Array.isArray(b) ? b[1] : (b.v ?? b.atom2), 10);
        if (isNaN(u) || isNaN(v) || u < 0 || v < 0 || u >= n || v >= n || u === v) continue;
        adj[u].push({ to: v, edgeIdx: i });
        adj[v].push({ to: u, edgeIdx: i });
        edgeList.push({ u, v, idx: i });
      }

      const rings = [];
      const ringKeys = new Set();
      for (const edge of edgeList) {
        const { u: start, v: target, idx: skipEdge } = edge;
        const queue = [start], prev = new Map(), visited = new Set([start]);
        let found = false;

        while (queue.length > 0) {
          const curr = queue.shift();
          if (curr === target) { found = true; break; }
          for (const next of adj[curr]) {
            if (next.edgeIdx === skipEdge || visited.has(next.to)) continue;
            visited.add(next.to);
            prev.set(next.to, curr);
            queue.push(next.to);
          }
        }

        if (found) {
          const path = [];
          for (let c = target; c !== undefined; c = prev.get(c)) path.push(c);
          if (path.length >= 3 && path.length <= 12) {
            const sortedKey = [...path].sort((a, b) => a - b).join(',');
            if (!ringKeys.has(sortedKey)) {
              ringKeys.add(sortedKey);
              rings.push(path.reverse());
            }
          }
        }
      }
      return rings;
    },

    _getAtomValenceLimit(atomIdx) {
      const a = this.atoms?.[atomIdx];
      if (!a) return 4;
      const sym = a.symbol || 'C', chg = parseInt(a.charge) || 0;
      const limits = window.ChemConstants?.VALENCE_LIMITS || {
        C: 4, N: 3, O: 2, S: 2, P: 3, B: 3, Si: 4, Se: 2, Te: 2, F: 1, Cl: 1, Br: 1, I: 1, H: 1
      };
      let limit = limits[sym] ?? ((sym === '*' || a.label) ? 4 : 4);
      if (['N', 'P', 'O', 'S'].includes(sym)) limit += chg;
      else if (sym === 'C') limit -= Math.abs(chg);
      return limit;
    },

    _getAtomBondOrders(atomIdx, excludeNeighbor = -1) {
      let sum = 0.0;
      for (const b of (this.bonds || [])) {
        const u = b[0], v = b[1];
        if ((u === atomIdx && v !== excludeNeighbor) || (v === atomIdx && u !== excludeNeighbor)) {
          const bt = b[2];
          sum += (bt === 2 ? 2.0 : (bt === 3 ? 3.0 : (bt === 4 ? 1.5 : 1.0)));
        }
      }
      return sum;
    },

    canAtomBeAnchor(atomIdx, excludePvIndex = null) {
      if (atomIdx == null || !this.atoms?.[atomIdx]) return false;
      const a = this.atoms[atomIdx];
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const isTaken = (this.position_variations || []).some((p, pi) => p?.anchor_idx === atomIdx && pi !== excludePvIndex);
      if (isTaken) {
        window.showToast?.(isEn ? `Atom #${atomIdx} is already used as anchor for another group` : `原子 #${atomIdx} 已作为其他可变位置基团的锚点`, 'warning', 2500);
        return false;
      }
      const used = this._getAtomBondOrders(atomIdx);
      const limit = this._getAtomValenceLimit(atomIdx);
      if (used + 1.0 > limit) {
        const sym = a.symbol || 'C';
        window.showToast?.(isEn ? `Atom #${atomIdx} (${sym}) valence full (${used} used, dashed bond needs 1, max ${limit})` : `原子 #${atomIdx} (${sym}) 价键已满 (已占 ${used} 价, 虚线需 1 价, 上限 ${limit})`, 'warning', 2500);
        return false;
      }
      return true;
    },

    checkAnchorBondConstraint(u, v) {
      if (!this.position_variations?.length) return true;
      const checkOne = (anchorIdx, otherIdx) => {
        if (!this.position_variations.some(pv => pv.anchor_idx === anchorIdx)) return true;
        const used = this._getAtomBondOrders(anchorIdx, otherIdx);
        const limit = this._getAtomValenceLimit(anchorIdx);
        if (used + 1.0 + 1.0 > limit) {
          const sym = this.atoms[anchorIdx]?.symbol || 'C';
          const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
          window.showToast?.(isEn ? `Var-pos atom #${anchorIdx} (${sym}) valence exceeded: dashed bond takes 1, cannot attach more normal bonds` : `可变位置原子 #${anchorIdx} (${sym}) 价键超限: 虚线占 1 价，无法连接更多正常键`, 'warning', 2500);
          return false;
        }
        return true;
      };
      return checkOne(u, v) && (v < 0 || checkOne(v, u));
    },

    startVarPosCreate(initialAnchorIdx = null) {
      const anchor = (initialAnchorIdx ?? (this.selectedAtoms?.size === 1 ? Array.from(this.selectedAtoms)[0] : null));
      this.varPosEditing = { pvIndex: null, anchorIdx: null, candidateAtoms: [], ringAtoms: [] };
      this.activeTool = 'var-pos';
      this.updateToolbarActiveTool();
      this.updateCursor();

      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (anchor != null && this.atoms?.[anchor] && this.canAtomBeAnchor(anchor)) {
        this.varPosEditing.anchorIdx = anchor;
        window.showToast?.(isEn ? `Selected atom #${anchor}. Click ring candidate atoms to link dashed bonds (takes 1 valence, press Enter to save)` : `已选定原子 #${anchor}，请点击同环候选原子引入虚线连接 (共占 1 价，按 Enter 保存)`, 'info', 3000);
      } else {
        window.showToast?.(isEn ? 'Var-Pos (P): Link dashed bonds from an atom to ring candidate atoms (takes 1 valence)' : '变位虚线 (P): 从普通原子引入虚线连接至同环多个候选原子 (共占1条化学价)', 'info', 3000);
      }
      this.engine?.render();
    },

    startVarPosEdit(pvIndex) {
      const pv = this.position_variations?.[pvIndex];
      if (!pv) return;
      this.varPosEditing = {
        pvIndex, anchorIdx: pv.anchor_idx,
        candidateAtoms: [...(pv.candidate_atoms || [])],
        ringAtoms: [...(pv.ring_atoms || [])]
      };
      this.activeTool = 'var-pos';
      this.updateToolbarActiveTool();
      this.updateCursor();
      this.engine?.render();
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      window.showToast?.(isEn ? `Editing Var-Pos #${pvIndex + 1}: Click ring atoms to toggle dashed bonds, press Enter to save` : `已进入可变连接 #${pvIndex + 1} 编辑模式：点击同环原子添加/移除虚线，按 Enter 保存`, 'info', 3000);
    },

    cancelVarPosEdit() {
      this.varPosEditing = null;
      this.activeTool = 'select';
      this.updateToolbarActiveTool();
      this.updateCursor();
      this.engine?.render();
    },

    finishVarPosEdit() {
      if (!this.varPosEditing || this.varPosEditing.anchorIdx == null) {
        this.cancelVarPosEdit();
        return;
      }
      const edit = this.varPosEditing;
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (!edit.candidateAtoms || edit.candidateAtoms.length < 2) {
        window.showToast?.(isEn ? 'Please select at least 2 ring candidate atoms for variable attachment' : '请至少选定 2 个同环候选原子以形成可变连接', 'warning', 2500);
        return;
      }

      if (!this.position_variations) this.position_variations = [];
      const pvObj = {
        anchor_idx: edit.anchorIdx,
        candidate_atoms: [...edit.candidateAtoms].sort((a, b) => a - b),
        ring_atoms: [...(edit.ringAtoms || [])].sort((a, b) => a - b),
        branch_nodes: [edit.anchorIdx],
        ring_id: edit.pvIndex != null ? (this.position_variations[edit.pvIndex]?.ring_id || 0) : 0,
      };

      if (edit.pvIndex != null && edit.pvIndex < this.position_variations.length) {
        this.position_variations[edit.pvIndex] = pvObj;
        this.selectedPositionVariation = edit.pvIndex;
      } else {
        this.position_variations.push(pvObj);
        this.selectedPositionVariation = this.position_variations.length - 1;
      }

      this.varPosEditing = null;
      this.activeTool = 'select';
      this.updateToolbarActiveTool();
      this.updateCursor();
      this.commitChange(true);
      window.showToast?.(isEn ? 'Variable attachment saved successfully!' : '可变连接保存成功！', 'success', 2000);
    },

    handleVarPosAtomClick(atomIdx) {
      if (!this.varPosEditing) {
        this.varPosEditing = { pvIndex: null, anchorIdx: null, candidateAtoms: [], ringAtoms: [] };
      }
      const edit = this.varPosEditing;
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;

      if (edit.anchorIdx == null) {
        if (!this.canAtomBeAnchor(atomIdx, edit.pvIndex)) return;
        edit.anchorIdx = atomIdx;
        window.showToast?.(isEn ? `Selected atom #${atomIdx}. Click ring atoms to link dashed bonds (takes 1 valence)` : `已选定原子 #${atomIdx}，请点击同环原子引入虚线连接 (共占 1 价)`, 'info', 3000);
        this.engine?.render();
        return;
      }

      if (atomIdx === edit.anchorIdx) {
        window.showToast?.(isEn ? 'Cannot use the variable position atom itself as ring attachment site' : '不能将可变位置原子自身作为环连接位点', 'warning', 2000);
        return;
      }

      const existPos = edit.candidateAtoms.indexOf(atomIdx);
      if (existPos !== -1) {
        edit.candidateAtoms.splice(existPos, 1);
        window.showToast?.(isEn ? `Removed site #${atomIdx} (${edit.candidateAtoms.length} selected)` : `已移除位点 #${atomIdx} (当前已选 ${edit.candidateAtoms.length} 个)`, 'info', 1500);
        this.engine?.render();
        return;
      }

      const rings = window.ChemUtils ? window.ChemUtils.findRings(this.atoms, this.bonds) : [];
      if (!rings || rings.length === 0) {
        window.showToast?.(isEn ? 'No valid ring detected in molecule. Dashed bonds can only connect atoms on the same ring' : '分子中未检测到有效环结构，虚线键只能指定同一个环上的原子连接', 'warning', 2500);
        return;
      }

      const ringsForAtom = window.ChemUtils?.getRingsForAtom(atomIdx, rings) || [];
      if (!ringsForAtom.length) {
        window.showToast?.(isEn ? 'Dashed bonds can only connect atoms on the same ring (selected atom belongs to no ring)' : '虚线键只能指定同一个环上的原子连接 (所选原子不属于任何环)', 'warning', 2500);
        return;
      }

      if (edit.candidateAtoms.length > 0) {
        const commonRings = window.ChemUtils?.getCommonRings([...edit.candidateAtoms, atomIdx], rings) || [];
        if (!commonRings.length) {
          window.showToast?.(isEn ? 'Dashed bonds can only connect atoms on the same ring' : '虚线键只能指定同一个环上的原子连接', 'warning', 2500);
          return;
        }
        edit.ringAtoms = [...commonRings[0]].sort((a, b) => a - b);
      } else {
        edit.ringAtoms = [...ringsForAtom[0]].sort((a, b) => a - b);
      }

      edit.candidateAtoms.push(atomIdx);
      edit.candidateAtoms.sort((a, b) => a - b);
      const msg = edit.candidateAtoms.length >= 2
        ? (isEn ? `Selected site #${atomIdx} (${edit.candidateAtoms.length} total, press Enter or click Done to save)` : `已选候选位点 #${atomIdx} (共 ${edit.candidateAtoms.length} 个，按 Enter 或点击完成保存)`)
        : (isEn ? `Selected site #${atomIdx} (please select at least 2 ring candidate atoms)` : `已选候选位点 #${atomIdx} (请继续选定至少 2 个同环候选原子)`);
      window.showToast?.(msg, 'info', 2000);
      this.engine?.render();
    },

    handleVarPosHudClick(screenX, screenY) {
      if (!this._varPosHudBounds) return false;
      const { btnFinish, btnCancel } = this._varPosHudBounds;
      const inside = (b) => b && screenX >= b.x && screenX <= b.x + b.w && screenY >= b.y && screenY <= b.y + b.h;
      if (inside(btnFinish)) { this.finishVarPosEdit(); return true; }
      if (inside(btnCancel)) { this.cancelVarPosEdit(); return true; }
      return false;
    },

    remapPositionVariationsOnAtomDeleted(deletedIdx) {
      if (!this.position_variations?.length) return;
      const remap = (idx) => (idx > deletedIdx ? idx - 1 : idx);
      const updated = [];

      for (const pv of this.position_variations) {
        if (!pv || pv.anchor_idx === deletedIdx) continue;
        const newAnchor = remap(pv.anchor_idx);
        const newCandidates = (pv.candidate_atoms || []).filter(a => a !== deletedIdx).map(remap);
        const newRings = (pv.ring_atoms || []).filter(a => a !== deletedIdx).map(remap);
        const newBranches = (pv.branch_nodes || []).filter(a => a !== deletedIdx).map(remap);

        if (newCandidates.length < 2) continue;
        updated.push({
          ...pv, anchor_idx: newAnchor, candidate_atoms: newCandidates,
          ring_atoms: newRings, branch_nodes: newBranches.length ? newBranches : [newAnchor],
        });
      }

      this.position_variations = updated;
      if (this.selectedPositionVariation != null && this.selectedPositionVariation >= this.position_variations.length) {
        this.selectedPositionVariation = null;
      }
    },

    deletePositionVariation(pvIdx) {
      if (!this.position_variations || pvIdx < 0 || pvIdx >= this.position_variations.length) return;
      this.position_variations.splice(pvIdx, 1);
      if (this.selectedPositionVariation === pvIdx) this.selectedPositionVariation = null;
      else if (this.selectedPositionVariation > pvIdx) this.selectedPositionVariation--;
      this.commitChange(true);
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      window.showToast?.(isEn ? 'Variable attachment deleted' : '已删除可变连接', 'info', 1500);
    },

    updateToolbarActiveTool() {
      const container = document.getElementById('stage-mol');
      if (!container) return;
      container.querySelectorAll('.tool-btn[data-tool]').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.tool === this.activeTool);
      });
    },

    drawVarPosEditingOverlay(ctx, scale, editor) {
      if (!editor.varPosEditing) return;
      const edit = editor.varPosEditing;
      const isDark = document.body.classList.contains('theme-dark');

      if (edit.anchorIdx != null && editor.atoms[edit.anchorIdx]) {
        const anchor = editor.atoms[edit.anchorIdx];
        ctx.save();
        ctx.beginPath();
        ctx.arc(anchor.x, anchor.y, 16 / scale, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(232, 121, 249, 0.28)';
        ctx.fill();
        ctx.strokeStyle = '#e879f9';
        ctx.lineWidth = 2.2 / scale;
        ctx.setLineDash([4 / scale, 3 / scale]);
        ctx.stroke();
        ctx.restore();

        ctx.save();
        ctx.strokeStyle = '#e879f9';
        ctx.lineWidth = 2.2 / scale;
        ctx.setLineDash([4 / scale, 4 / scale]);
        ctx.shadowColor = 'rgba(232, 121, 249, 0.7)';
        ctx.shadowBlur = 8 / scale;

        for (const cIdx of edit.candidateAtoms) {
          const target = editor.atoms[cIdx];
          if (!target) continue;
          ctx.beginPath();
          ctx.moveTo(anchor.x, anchor.y);
          ctx.lineTo(target.x, target.y);
          ctx.stroke();

          ctx.save();
          ctx.beginPath();
          ctx.arc(target.x, target.y, 13 / scale, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(232, 121, 249, 0.35)';
          ctx.fill();
          ctx.strokeStyle = '#e879f9';
          ctx.lineWidth = 1.6 / scale;
          ctx.setLineDash([]);
          ctx.stroke();
          ctx.restore();
        }
        ctx.restore();
      }

      ctx.save();
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const statusText = edit.anchorIdx == null
        ? (isEn ? '💡 Var-Pos (P): Click an atom to link dashed bonds to ring candidate atoms (1 valence)' : '💡 变位虚线 (P): 请点击普通原子引入虚线连接至同环候选原子 (共占1条化学价)')
        : (isEn ? `🔗 Var-Pos (P) Editing: Anchor #${edit.anchorIdx} | Ring candidates: ${edit.candidateAtoms.length}` : `🔗 可变连接 (P) 编辑中: 变位原子 #${edit.anchorIdx} | 已选同环候选原子: ${edit.candidateAtoms.length} 个`);
      ctx.font = 'bold 12px sans-serif';
      const textWidth = ctx.measureText(statusText).width;
      const barW = textWidth + 160, barH = 32;
      const barX = (ctx.canvas.width / (editor.engine?.dpr || 1) - barW) / 2, barY = 12;

      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.fillStyle = isDark ? 'rgba(30, 27, 75, 0.94)' : 'rgba(245, 243, 255, 0.96)';
      ctx.strokeStyle = '#a855f7';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.roundRect(barX, barY, barW, barH, 6);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = isDark ? '#f3e8ff' : '#6b21a8';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(statusText, barX + 12, barY + barH / 2);

      const canSave = edit.candidateAtoms.length >= 2;
      const btnOkX = barX + textWidth + 20, btnOkY = barY + 4, btnOkW = 66, btnOkH = 24;
      ctx.fillStyle = canSave ? '#10b981' : '#64748b';
      ctx.beginPath();
      ctx.roundRect(btnOkX, btnOkY, btnOkW, btnOkH, 4);
      ctx.fill();
      ctx.fillStyle = '#ffffff';
      ctx.font = 'bold 11px sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(isEn ? '✓ Done' : '✓ 完成', btnOkX + btnOkW / 2, btnOkY + btnOkH / 2);

      const btnCancelX = btnOkX + btnOkW + 6, btnCancelY = barY + 4, btnCancelW = 54, btnCancelH = 24;
      ctx.fillStyle = '#ef4444';
      ctx.beginPath();
      ctx.roundRect(btnCancelX, btnCancelY, btnCancelW, btnCancelH, 4);
      ctx.fill();
      ctx.fillStyle = '#ffffff';
      ctx.fillText(isEn ? '✕ Cancel' : '✕ 取消', btnCancelX + btnCancelW / 2, btnCancelY + btnCancelH / 2);

      editor._varPosHudBounds = {
        btnFinish: { x: btnOkX, y: btnOkY, w: btnOkW, h: btnOkH },
        btnCancel: { x: btnCancelX, y: btnCancelY, w: btnCancelW, h: btnCancelH },
      };
      ctx.restore();
    }
  };

  window.MolPositionVariation = MolPositionVariation;
})(window);
