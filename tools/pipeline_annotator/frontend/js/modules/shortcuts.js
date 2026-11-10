/**
 * MarkushReco Pipeline Annotator - Shortcuts & Navigation Module
 * Unified keyboard event dispatcher, shortcuts modal, and canvas zoom/pan controls.
 */
(function (window) {
  'use strict';

  const PipelineShortcutsModule = {
    applyBoxCategoryShortcut(category) {
      if ((this.pipelineMode === 'mol_extract' || this.currentSession?.mode === 'mol_extract') && category !== 'molecule') return;
      const editor = this.currentStage === 'separator' ? this.boxEditor : this.docBoxEditor;
      if (!editor) return;
      if (editor.options) editor.options.defaultCategory = category;

      const isEn = window.MRI18n && typeof window.MRI18n.getLanguage === 'function' && window.MRI18n.getLanguage() === 'en-US';
      const catNames = {
        molecule: isEn ? 'Molecule' : '分子',
        text: isEn ? 'Text' : '文本',
        table: isEn ? 'Table' : '表格',
      };
      const catLabel = catNames[category] || category;

      const selected = editor.getSelectedBoxes ? editor.getSelectedBoxes() : (editor.selectedBox ? [editor.selectedBox] : []);
      if (selected.length > 0) {
        const unlocked = selected.filter((b) => !(editor.isBoxLocked ? editor.isBoxLocked(b) : b?.locked));
        if (unlocked.length === 0) return;
        if (typeof editor.pushHistory === 'function') editor.pushHistory();
        unlocked.forEach((b) => {
          if (b.category !== category) { b.category = category; if (editor.syncBoxDirty) editor.syncBoxDirty(b); else b.is_dirty = true; }
        });
        editor.render();
        if (typeof editor._notifyChange === 'function') editor._notifyChange();
        window.UnifiedWorkbench?.updateDirtyBadge(editor, document.getElementById('doc-dirty-badge') || document.getElementById('sep-dirty-badge'));
        if (typeof this.selectDocRegion === 'function' && this.currentStage !== 'separator') this.selectDocRegion(editor.selectedBox, editor.getBoxes(), selected);
        this.showToast(isEn ? `Set ${unlocked.length} box(es) to [${catLabel}]` : `已将 ${unlocked.length} 个选区分类设为「${catLabel}」`, 'info', 1400);
      } else {
        this.showToast(isEn ? `Default draw category: [${catLabel}]` : `默认拉框分类已切换为「${catLabel}」`, 'info', 1400);
      }
    },

    handleGlobalKeydown(e) {
      // Escape to close active modal
      if (e.key === 'Escape') {
        this.closeAllModals();
        return;
      }

      // Ctrl + S to save / confirm current stage (works globally)
      if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 's' || e.key === 'S')) {
        e.preventDefault();
        this.confirmCurrentStage();
        return;
      }

      // Peek Original: Alt key hides top canvas & contrast mask in mol stage
      if (e.key === 'Alt' && this.currentStage === 'mol') {
        const topCanvas = document.getElementById('canvas-mol-top');
        if (topCanvas) {
          topCanvas.style.opacity = '0';
          topCanvas.style.pointerEvents = 'none';
        }
        if (this.canvasEngine && typeof this.canvasEngine.setPeeking === 'function') {
          this.canvasEngine.setPeeking(true);
        }
        document.getElementById('btn-peek-original')?.classList.add('active');
      }

      // Do not intercept typing inside form controls or contenteditable elements
      const activeEl = document.activeElement;
      if (activeEl && (['INPUT', 'TEXTAREA', 'SELECT'].includes(activeEl.tagName) || activeEl.isContentEditable)) {
        return;
      }

      const key = (e.key || '').toLowerCase();
      const cfg = window.ShortcutsConfig;

      // Global Navigation (Q = Previous, E = Next, strictly within same stage scope)
      if (!e.ctrlKey && !e.metaKey && !e.altKey) {
        const isPrev = (cfg && cfg.matches(e, 'global.prev')) || (!cfg && key === 'q');
        const isNext = (cfg && cfg.matches(e, 'global.next')) || (!cfg && key === 'e');
        if (isPrev || isNext) {
          e.preventDefault();
          this.navigateScopedItem(isNext);
          return;
        }
      }

      const isBoxStage = (
        this.currentStage === 'doc' ||
        this.currentStage === 'separator' ||
        this.currentStage === 'doc_layout' ||
        this.currentStage === 'doc_ocr'
      );

      // General Non-editable Shortcuts in Box Workbench: Ctrl+A (Select All), Ctrl+Z / Ctrl+Y (Undo/Redo)
      if (isBoxStage && (e.ctrlKey || e.metaKey) && !e.altKey) {
        const activeEditor = this.currentStage === 'separator' ? this.boxEditor : this.docBoxEditor;
        if (key === 'a') {
          e.preventDefault();
          activeEditor?.selectAll?.();
          return;
        }
        if (key === 'z') {
          if (!e.defaultPrevented) {
            e.preventDefault();
            (e.shiftKey ? activeEditor?.redo?.() : activeEditor?.undo?.());
          }
          return;
        }
        if (key === 'y') {
          if (!e.defaultPrevented) {
            e.preventDefault();
            activeEditor?.redo?.();
          }
          return;
        }
      }

      // Box Workbench Shortcuts: Draw (R), Category 1/2/3, Delete (Del/Backspace)
      if (isBoxStage) {
        if ((cfg && cfg.matches(e, 'stage1.draw')) || (!cfg && key === 'r' && !e.ctrlKey && !e.altKey)) {
          e.preventDefault();
          (this.currentStage === 'separator' ? document.getElementById('btn-sep-draw') : document.getElementById('btn-doc-draw'))?.click();
          return;
        }
        if ((cfg && cfg.matches(e, 'stage_doc.catMol')) || (!cfg && key === '1' && !e.ctrlKey && !e.altKey)) { e.preventDefault(); this.applyBoxCategoryShortcut('molecule'); return; }
        if ((cfg && cfg.matches(e, 'stage_doc.catText')) || (!cfg && key === '2' && !e.ctrlKey && !e.altKey)) { e.preventDefault(); this.applyBoxCategoryShortcut('text'); return; }
        if ((cfg && cfg.matches(e, 'stage_doc.catTable')) || (!cfg && key === '3' && !e.ctrlKey && !e.altKey)) { e.preventDefault(); this.applyBoxCategoryShortcut('table'); return; }
        if ((e.key === 'Delete' || e.key === 'Backspace') && !e.defaultPrevented) {
          e.preventDefault();
          (this.currentStage === 'separator' ? document.getElementById('btn-sep-del') : document.getElementById('btn-doc-del'))?.click();
          return;
        }
      }

      // Ctrl + C / Ctrl + V for SMILES in mol stage
      if (e.ctrlKey && (e.key === 'c' || e.key === 'C')) {
        const selection = window.getSelection()?.toString();
        if (!selection && this.currentStage === 'mol') {
          e.preventDefault();
          this.copyCurrentMoleculeSmiles();
          return;
        }
      }
      if (e.ctrlKey && (e.key === 'v' || e.key === 'V') && this.currentStage === 'mol') {
        if (this.molEditor?.locked) return;
        e.preventDefault();
        this.pasteSmilesFromClipboard();
        return;
      }

      // Stage 2 Shortcuts (Handled via MolEditor, supporting ChemDraw in-place hover hotkeys)
      if (this.currentStage === 'mol' && this.molEditor) {
        if (this.molEditor.handleHoverHotkey(e)) return;
        if (this.molEditor.varPosEditing) {
          if (e.key === 'Enter') { e.preventDefault(); this.molEditor.finishVarPosEdit?.(); return; }
          if (e.key === 'Escape') { e.preventDefault(); this.molEditor.cancelVarPosEdit?.(); return; }
        }
        if (key === 'z' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); (e.shiftKey ? this.molEditor.redo() : this.molEditor.undo()); return; }
        if (key === 'y' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); this.molEditor.redo(); return; }
        if ((cfg && cfg.matches(e, 'stage2.diffHighlight')) || (!cfg && key === 'h' && !e.ctrlKey && !e.altKey)) {
          e.preventDefault(); this.toggleDiffHighlight?.(); return;
        }
        if ((cfg && cfg.matches(e, 'stage2.select')) || (!cfg && key === 'v')) this.setMolTool('select');
        else if ((cfg && cfg.matches(e, 'stage2.atom')) || (!cfg && key === 'a')) this.setMolTool('atom');
        else if ((cfg && cfg.matches(e, 'stage2.bond')) || (!cfg && key === 'b')) this.setMolTool('bond');
        else if ((cfg && cfg.matches(e, 'stage2.varPos')) || (!cfg && key === 'p')) this.setMolTool('var-pos');
        else if (['1', '2', '3', '4', '5', '6'].includes(key) && !e.ctrlKey && !e.altKey) this.setMolBondType(parseInt(key, 10));
        else if ((cfg && cfg.matches(e, 'stage2.bracketLeft')) || (!cfg && (key === '[' || key === 'l'))) this.setMolTool('bracket-left');
        else if ((cfg && cfg.matches(e, 'stage2.bracketRight')) || (!cfg && key === ']')) this.setMolTool('bracket-right');
        else if ((cfg && cfg.matches(e, 'stage2.bracketSub')) || (!cfg && key === 's')) this.setMolTool('bracket-sub');
      }
    },

    openShortcutsModal() {
      this.closeAllModals();
      const modal = document.getElementById('modal-shortcuts');
      if (modal) modal.style.display = 'flex';
    },

    closeShortcutsModal() {
      const modal = document.getElementById('modal-shortcuts');
      if (modal) modal.style.display = 'none';
    },

    fitScreen() {
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const msg = isEn ? 'Fitted canvas to view' : '已自适应画布视野';
      if (this.currentStage === 'separator' && this.boxEditor) {
        this.boxEditor.fitToScreen();
        this.showToast(msg, 'info', 1000);
      } else if (this.currentStage === 'mol' && this.canvasEngine) {
        this.canvasEngine.fitToScreen();
        this.showToast(msg, 'info', 1000);
      } else if ((this.currentStage === 'doc' || this.currentStage === 'doc_layout' || this.currentStage === 'doc_ocr') && this.docBoxEditor) {
        this.docBoxEditor.fitToScreen();
        this.showToast(msg, 'info', 1000);
      }
    },

    actualSize() {
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const msg = isEn ? 'Reset to 1:1 actual pixels' : '已重置为 1:1 实际物理像素';
      if (this.currentStage === 'separator' && this.boxEditor) {
        this.boxEditor.resetZoom();
        this.showToast(msg, 'info', 1000);
      } else if (this.currentStage === 'mol' && this.canvasEngine) {
        this.canvasEngine.resetZoom();
        this.showToast(msg, 'info', 1000);
      } else if ((this.currentStage === 'doc' || this.currentStage === 'doc_layout' || this.currentStage === 'doc_ocr') && this.docBoxEditor) {
        this.docBoxEditor.resetZoom();
        this.showToast(msg, 'info', 1000);
      }
    },

    zoom(factor) {
      if (this.currentStage === 'separator' && this.boxEditor) {
        const scale = this.boxEditor.viewport.scale * factor;
        this.boxEditor.viewport.scale = Math.max(0.1, Math.min(10.0, scale));
        this.boxEditor.render();
        const badge = document.getElementById('sep-zoom-badge') || document.getElementById('footer-zoom-level');
        if (badge) badge.textContent = `${Math.round(this.boxEditor.viewport.scale * 100)}%`;
      } else if (this.currentStage === 'mol' && this.canvasEngine) {
        const scale = this.canvasEngine.viewport.scale * factor;
        this.canvasEngine.viewport.scale = Math.max(0.1, Math.min(10.0, scale));
        this.canvasEngine.render();
        const badge = document.getElementById('mol-zoom-badge') || document.getElementById('footer-zoom-level');
        if (badge) badge.textContent = `${Math.round(this.canvasEngine.viewport.scale * 100)}%`;
      } else if ((this.currentStage === 'doc' || this.currentStage === 'doc_layout' || this.currentStage === 'doc_ocr') && this.docBoxEditor) {
        const scale = this.docBoxEditor.viewport.scale * factor;
        this.docBoxEditor.viewport.scale = Math.max(0.1, Math.min(10.0, scale));
        this.docBoxEditor.render();
        const badge = document.getElementById('doc-zoom-badge') || document.getElementById('footer-zoom-level');
        if (badge) badge.textContent = `${Math.round(this.docBoxEditor.viewport.scale * 100)}%`;
      }
    },

    handleGlobalKeyup(e) {
      // Peek Original: Alt keyup restores top vector canvas & contrast mask
      if (e.key === 'Alt') {
        if (this.currentStage === 'mol') {
          const topCanvas = document.getElementById('canvas-mol-top');
          if (topCanvas) {
            topCanvas.style.opacity = '1';
            topCanvas.style.pointerEvents = '';
          }
          if (this.canvasEngine && typeof this.canvasEngine.setPeeking === 'function') {
            this.canvasEngine.setPeeking(false);
          }
          document.getElementById('btn-peek-original')?.classList.remove('active');
        }
      }
    },

    navigateScopedItem(isForward) {
      if (this.autoSaveOnNav !== false && this.currentTaskId) {
        if (this.currentStage === 'mol' && this.molEditor && window.API?.saveStageData) {
          const mols = this.molEditor.getMolecules ? this.molEditor.getMolecules() : (this.taskMolecules?.[this.currentTaskId] || []);
          window.API.saveStageData(this.currentTaskId, 'mol', { molecules: mols }).catch(() => {});
        } else if (this.currentStage === 'doc' && this.docBoxEditor && window.API?.saveStageData) {
          window.API.saveStageData(this.currentTaskId, 'doc', { regions: this.docBoxEditor.getBoxes() }).catch(() => {});
        } else if (this.currentStage === 'separator' && this.boxEditor && window.API?.saveStageData) {
          const boxes = this.boxEditor.getBoxes ? this.boxEditor.getBoxes() : [];
          window.API.saveStageData(this.currentTaskId, 'separator', { boxes }).catch(() => {});
        }
      }
      const isEn = window.MRI18n && typeof window.MRI18n.getLang === 'function' && window.MRI18n.getLang() === 'en-US';
      if (this.currentStage === 'mol') {
        const curTask = this.getCurrentTask();
        if (!curTask) return;
        const mols = this.currentStageData?.molecules || this.taskMolecules?.[curTask.id] || [];
        if (mols.length <= 1) {
          if (isForward) this.nextTask?.();
          else this.prevTask?.();
          return;
        }
        const curIdx = (this.selectedMolIndex !== undefined && this.selectedMolIndex >= 0) ? this.selectedMolIndex : 0;
        if (isForward && curIdx === mols.length - 1) {
          this.nextTask?.();
          return;
        }
        if (!isForward && curIdx === 0) {
          this.prevTask?.();
          return;
        }
        const nextIdx = isForward ? curIdx + 1 : curIdx - 1;
        this.selectMolecule?.(nextIdx, mols);
        const mId = mols[nextIdx]?.mol_id || (`MOL_${nextIdx}`);
        this.showToast?.(isEn ? `Molecule: ${mId} (${nextIdx + 1}/${mols.length})` : `切换至分子: ${mId} (${nextIdx + 1}/${mols.length})`, 'info', 1300);
        return;
      }
      if (isForward) this.nextTask?.();
      else this.prevTask?.();
    },
  };

  window.PipelineShortcutsModule = PipelineShortcutsModule;
})(window);
