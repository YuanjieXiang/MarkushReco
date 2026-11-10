/**
 * MarkushReco Demo Space - Interactive Molecule Canvas & Lightweight Editor
 * Directly powered by CanvasEngine and MolEditor (reusing workbench components).
 */
(function (window) {
  'use strict';

  window.MRDemo = window.MRDemo || {};

  class DemoMolCanvasView {
    constructor(container, bottomCanvas, topCanvas, options = {}) {
      this.container = container;
      this.bottomCanvas = bottomCanvas;
      this.topCanvas = topCanvas;
      this.onDataChange = options.onDataChange || null;
      this.currentMol = null;
      this.currentImage = null;
      this.currentImageUrl = null;
      this._calcDebounceTimer = null;

      // 1. Dual Canvas Engine (Image bottom layer + vector top layer)
      this.canvasEngine = new CanvasEngine(bottomCanvas, topCanvas, (ctx, scale) => {
        if (this.molEditor) {
          this.molEditor.render(ctx, scale);
        }
      });

      this.canvasEngine.onZoomChange = () => this._updateZoomBadge();

      // 2. Production MolEditor
      this.molEditor = new MolEditor(
        this.canvasEngine,
        (selection) => this._onSelectionChange(selection),
        () => this._handleDataModified()
      );

      // 3. Bind UI Toolbar Events
      this._bindToolbarEvents();
      this._bindZoomControls();
      this._bindGlobalHotkeys();
      this._bindCanvasInteractions();
    }

    setData(molData, imageUrl) {
      if (!molData) {
        this.currentMol = null;
        this.currentImage = null;
        this.currentImageUrl = null;
        if (this.molEditor) {
          this.molEditor.setData({ atoms: [], bonds: [], brackets: [], position_variations: [] });
        }
        if (this.canvasEngine) {
          this.canvasEngine.setImage(null, [800, 600]);
        }
        return;
      }

      this.currentMol = JSON.parse(JSON.stringify(molData));

      if (imageUrl && imageUrl !== this.currentImageUrl) {
        this.currentImageUrl = imageUrl;
        const img = new Image();
        img.crossOrigin = 'anonymous';
        img.onload = () => {
          this.currentImage = img;
          this.canvasEngine.setImage(img, [img.naturalWidth, img.naturalHeight]);
          this.molEditor.setData(this.currentMol);
          if (this.currentMol && this.currentMol.brackets && this.currentMol.brackets.length > 0) {
            this.molEditor.selectedBracket = 0;
          }
          this.canvasEngine.fitToScreen();
          this._updateZoomBadge();
        };
        img.onerror = () => {
          this.molEditor.setData(this.currentMol);
          if (this.currentMol && this.currentMol.brackets && this.currentMol.brackets.length > 0) {
            this.molEditor.selectedBracket = 0;
          }
          this.canvasEngine.fitToScreen();
          this._updateZoomBadge();
        };
        img.src = imageUrl;
      } else {
        this.molEditor.setData(this.currentMol);
        if (this.currentMol && this.currentMol.brackets && this.currentMol.brackets.length > 0) {
          this.molEditor.selectedBracket = 0;
        }
        this.canvasEngine.fitToScreen();
        this._updateZoomBadge();
      }
    }

    fitToScreen() {
      if (this.canvasEngine) {
        this.canvasEngine.fitToScreen();
        this._updateZoomBadge();
      }
    }

    zoomIn() {
      if (this.canvasEngine) {
        this.canvasEngine.zoomIn();
        this._updateZoomBadge();
      }
    }

    zoomOut() {
      if (this.canvasEngine) {
        this.canvasEngine.zoomOut();
        this._updateZoomBadge();
      }
    }

    _updateZoomBadge() {
      const badge = document.getElementById('mol-zoom-badge');
      if (badge && this.canvasEngine) {
        badge.textContent = `${Math.round(this.canvasEngine.scale * 100)}%`;
      }
    }

    _bindZoomControls() {
      document.getElementById('btn-mol-zoom-in')?.addEventListener('click', () => this.zoomIn());
      document.getElementById('btn-mol-zoom-out')?.addEventListener('click', () => this.zoomOut());
      document.getElementById('btn-mol-zoom-fit')?.addEventListener('click', () => this.fitToScreen());
    }

    _bindToolbarEvents() {
      // Element Chips
      document.querySelectorAll('#tbar-elem-group [data-symbol]').forEach((btn) => {
        btn.addEventListener('click', () => this.applyElement(btn.dataset.symbol));
      });

      // Special Substituent / R-Group Chips
      document.querySelectorAll('#tbar-sa-group [data-superatom]').forEach((btn) => {
        btn.addEventListener('click', () => this.applySuperatom(btn.dataset.superatom));
      });

      // Bond Order Buttons
      document.querySelectorAll('#mol-edit-toolbar [data-bond]').forEach((btn) => {
        btn.addEventListener('click', () => this.setBondType(parseInt(btn.dataset.bond, 10)));
      });

      // Delete Button
      document.getElementById('btn-tbar-delete')?.addEventListener('click', () => {
        this.molEditor.deleteSelected();
      });

      // Custom Group / Element Input
      const customInput = document.getElementById('mol-input-custom');
      const applyBtn = document.getElementById('btn-tbar-apply-custom');

      const triggerApply = () => {
        if (customInput && customInput.value) {
          this.applyCustomText(customInput.value);
        }
      };

      applyBtn?.addEventListener('click', triggerApply);
      customInput?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          triggerApply();
        }
      });

      // Undo / Redo
      document.getElementById('btn-tbar-undo')?.addEventListener('click', () => {
        this.molEditor.undo();
      });
      document.getElementById('btn-tbar-redo')?.addEventListener('click', () => {
        this.molEditor.redo();
      });
    }

    _bindCanvasInteractions() {
      if (!this.topCanvas) return;
      this.topCanvas.addEventListener('dblclick', (e) => {
        if (!this.canvasEngine || !this.molEditor) return;
        const rect = this.topCanvas.getBoundingClientRect();
        const screenX = e.clientX - rect.left;
        const screenY = e.clientY - rect.top;
        const worldPos = this.canvasEngine.screenToWorld(screenX, screenY);
        const hitIdx = this.molEditor.findAtomAt(worldPos.x, worldPos.y, 24);
        if (hitIdx !== null && hitIdx !== undefined) {
          this.molEditor.selectedAtoms.clear();
          this.molEditor.selectedBonds.clear();
          this.molEditor.selectedAtoms.add(hitIdx);
          this.canvasEngine.render();
          this._onSelectionChange();
          const customInput = document.getElementById('mol-input-custom');
          if (customInput) {
            customInput.focus();
            customInput.select();
          }
        }
      });
    }

    _bindGlobalHotkeys() {
      // Allow Ctrl+Z / Ctrl+Y within canvas view
      window.addEventListener('keydown', (e) => {
        const activeTag = document.activeElement ? document.activeElement.tagName : '';
        if (['INPUT', 'TEXTAREA'].includes(activeTag) || document.activeElement?.isContentEditable) return;

        if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z')) {
          if (e.shiftKey) {
            this.molEditor.redo();
          } else {
            this.molEditor.undo();
          }
          e.preventDefault();
        } else if ((e.ctrlKey || e.metaKey) && (e.key === 'y' || e.key === 'Y')) {
          this.molEditor.redo();
          e.preventDefault();
        }
      });
    }

    applyElement(sym) {
      if (!this.molEditor) return;
      this.molEditor.activeSymbol = sym;
      if (this.molEditor.selectedAtoms.size > 0) {
        for (const idx of this.molEditor.selectedAtoms) {
          const a = this.molEditor.atoms[idx];
          if (a) {
            a.symbol = sym;
            a.atom_symbol = sym;
            a.label = null;
            a.is_human = true;
            if (window.ChemUtils) window.ChemUtils.normalizeAtom(a);
          }
        }
        this.molEditor.commitChange(true);
      }
    }

    applySuperatom(sa) {
      if (!this.molEditor) return;
      if (this.molEditor.selectedAtoms.size > 0) {
        for (const idx of this.molEditor.selectedAtoms) {
          const a = this.molEditor.atoms[idx];
          if (a) {
            a.symbol = '*';
            a.atom_symbol = '*';
            a.label = sa;
            a.is_human = true;
            if (window.ChemUtils) window.ChemUtils.normalizeAtom(a);
          }
        }
        this.molEditor.commitChange(true);
      }
    }

    applyCustomText(rawVal) {
      if (!rawVal || !this.molEditor) return;
      const val = rawVal.trim();
      if (!val) return;

      if (this.molEditor.selectedAtoms.size === 0) {
        if (this.molEditor.atoms && this.molEditor.atoms.length > 0) {
          this.molEditor.selectedAtoms.add(0);
          this.canvasEngine.render();
        } else {
          return;
        }
      }

      // Check against standard periodic table elements
      let matchedElem = null;
      if (window.ChemConstants && Array.isArray(window.ChemConstants.PERIODIC_TABLE)) {
        matchedElem = window.ChemConstants.PERIODIC_TABLE.find(
          (el) => el.symbol.toLowerCase() === val.toLowerCase()
        );
      }

      const isRGroup = /^R\d*$/i.test(val) || val === '*' || val === '_AP';
      if (matchedElem && !isRGroup && val.length <= 2) {
        this.applyElement(matchedElem.symbol);
      } else {
        this.applySuperatom(val);
      }
    }

    setBondType(type) {
      if (!this.molEditor) return;
      this.molEditor.activeBondType = type;
      if (this.molEditor.selectedBonds.size > 0) {
        for (const idx of this.molEditor.selectedBonds) {
          const b = this.molEditor.bonds[idx];
          if (b) {
            b[2] = type;
            b[3] = true;
          }
        }
        this.molEditor.commitChange(true);
      }
    }

    _onSelectionChange(selection) {
      // Highlight matching toolbar elements if single atom/bond is selected
      if (this.molEditor.selectedAtoms.size === 1) {
        const idx = Array.from(this.molEditor.selectedAtoms)[0];
        const a = this.molEditor.atoms[idx];
        if (a) {
          const sym = a.symbol;
          const lbl = a.label;
          document.querySelectorAll('#tbar-elem-group [data-symbol]').forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.symbol === sym && !lbl);
          });
          document.querySelectorAll('#tbar-sa-group [data-superatom]').forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.superatom === lbl);
          });
          const customInput = document.getElementById('mol-input-custom');
          if (customInput && document.activeElement !== customInput) {
            customInput.value = lbl || (sym !== '*' ? sym : '');
          }
        }
      } else {
        document.querySelectorAll('#tbar-elem-group [data-symbol], #tbar-sa-group [data-superatom]').forEach((b) => b.classList.remove('active'));
      }

      if (this.molEditor.selectedBonds.size === 1) {
        const idx = Array.from(this.molEditor.selectedBonds)[0];
        const b = this.molEditor.bonds[idx];
        if (b) {
          const btype = b[2] || 1;
          document.querySelectorAll('#mol-edit-toolbar [data-bond]').forEach((btn) => {
            btn.classList.toggle('active', parseInt(btn.dataset.bond, 10) === btype);
          });
        }
      } else {
        document.querySelectorAll('#mol-edit-toolbar [data-bond]').forEach((b) => b.classList.remove('active'));
      }
    }

    _handleDataModified() {
      const curData = this.molEditor.getData();
      const atoms = curData.atoms || [];
      const bonds = curData.bonds || [];

      // Update atom/bond count in stats bar
      const statAtomsEl = document.getElementById('stat-atoms-val');
      const statBondsEl = document.getElementById('stat-bonds-val');
      if (statAtomsEl) statAtomsEl.textContent = `${atoms.length}`;
      if (statBondsEl) statBondsEl.textContent = `${bonds.length}`;

      if (typeof this.onDataChange === 'function') {
        this.onDataChange(atoms, bonds);
      }

      // Debounce server recalculation of CXSMILES
      clearTimeout(this._calcDebounceTimer);
      this._calcDebounceTimer = setTimeout(() => {
        this._recalcSmiles(curData);
      }, 250);
    }

    async _recalcSmiles(curData) {
      if (!curData.atoms || curData.atoms.length === 0) return;
      try {
        const res = await fetch('/api/calc-smiles', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            atoms: curData.atoms,
            bonds: curData.bonds,
            brackets: curData.brackets || [],
            position_variations: curData.position_variations || [],
            repeat_units: curData.repeat_units || [],
          }),
        });
        if (res.ok) {
          const result = await res.json();
          const cxsmiles = result.cxsmiles || result.smiles;
          const cxEl = document.getElementById('cxsmiles-text');
          if (cxEl && cxsmiles) {
            cxEl.textContent = cxsmiles;
            cxEl.classList.remove('highlight-flash');
            void cxEl.offsetWidth;
            cxEl.classList.add('highlight-flash');
          }
          // Refresh R-group chips dynamically
          if (window.MRDemo && typeof window.MRDemo.renderRGroupChipsFromAtoms === 'function') {
            window.MRDemo.renderRGroupChipsFromAtoms(curData.atoms, curData.position_variations);
          }
        }
      } catch (err) {
        console.warn('Smiles recalculation error:', err);
      }
    }
  }

  MRDemo.DemoMolCanvasView = DemoMolCanvasView;
})(window);
