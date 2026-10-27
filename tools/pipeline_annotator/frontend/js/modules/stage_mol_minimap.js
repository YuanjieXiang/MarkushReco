/**
 * MarkushReco Pipeline Annotator - Shared PIP Minimap Component & Stage 2 Adapter
 * Provides high-performance full-page overview, mouse wheel zooming (1.0x - 10.0x),
 * drag-to-pan, double-click reset, auto-centering on active molecules, and free resizing.
 * Reused across Stage 2 (OCSR) and Stage 4 (Compounds).
 * Strictly <= 500 lines rule compliant.
 */
(function (window) {
  'use strict';

  class PipMinimap {
    constructor(options) {
      this.options = options || {};
      this._zoom = 1.0;
      this._pan = { x: 0, y: 0 };
      this._isDragging = false;
      this._hasDragged = false;
      this._dragStart = { x: 0, y: 0, panX: 0, panY: 0 };
      this._imageCache = {};
      this._eventsBound = false;
    }

    get container() { return document.getElementById(this.options.containerId); }
    get header() { return document.getElementById(this.options.headerId); }
    get arrow() { return document.getElementById(this.options.arrowId); }
    get body() { return document.getElementById(this.options.bodyId); }
    get canvas() { return document.getElementById(this.options.canvasId); }
    get resizer() { return document.getElementById(this.options.resizerId); }
    get zoomBadge() { return document.getElementById(this.options.zoomBadgeId); }

    bindEvents() {
      const canvas = this.canvas;
      const header = this.header;
      const container = this.container;
      const resizer = this.resizer;
      const badge = this.zoomBadge;
      if (!canvas || !container) return;

      // 1. Header collapse toggle
      if (header && !header._pipBound) {
        header._pipBound = true;
        header.addEventListener('click', (e) => {
          if (window.InspectorDockManager) return;
          if (e.target.closest('.pip-zoom-badge') || e.target.closest('.btn-pip-workbench')) return;
          const isCollapsed = container.classList.toggle('pip-minimap-collapsed');
          if (this.arrow) this.arrow.textContent = isCollapsed ? '▲' : '▼';
        });
      }

      if (!this._dockBound) {
        this._dockBound = true;
        window.addEventListener('mri:panel-dock-change', (e) => {
          if (e.detail?.id === this.options.containerId) {
            setTimeout(() => {
              if (this.container && this.canvas) {
                if (e.detail.docked) {
                  this.canvas.width = this.container.offsetWidth || 220;
                  this.canvas.height = 140;
                }
                this.render();
              }
            }, 60);
          }
        });
        window.addEventListener('mri:layout-reset', () => setTimeout(() => this.render(), 60));
        window.addEventListener('mri:sidebar-resize', () => this.render());
        window.addEventListener('resize', () => this.render());
      }

      // 2. Click zoom badge to reset zoom
      if (badge && !badge._pipBound) {
        badge._pipBound = true;
        badge.addEventListener('click', (e) => {
          e.stopPropagation();
          this.resetZoom();
        });
      }

      // 3. Canvas interactions
      if (canvas && !canvas._pipBound) {
        canvas._pipBound = true;

        // Mouse Wheel Zoom (cursor-centered)
        canvas.addEventListener('wheel', (e) => {
          e.preventDefault();
          e.stopPropagation();

          const rect = canvas.getBoundingClientRect();
          const scaleX = canvas.width / (rect.width || 1);
          const scaleY = canvas.height / (rect.height || 1);
          const mouseX = (e.clientX - rect.left) * scaleX;
          const mouseY = (e.clientY - rect.top) * scaleY;

          const factor = e.deltaY < 0 ? 1.2 : (1 / 1.2);
          const oldZoom = this._zoom;
          let newZoom = Math.min(10.0, Math.max(1.0, oldZoom * factor));

          if (newZoom <= 1.02) {
            this.resetZoom();
            return;
          }

          this._pan.x = mouseX - (mouseX - this._pan.x) * (newZoom / oldZoom);
          this._pan.y = mouseY - (mouseY - this._pan.y) * (newZoom / oldZoom);
          this._zoom = newZoom;
          this._clampPan();
          this.render();
          this.updateZoomBadge();
        }, { passive: false });

        // Mouse Drag Pan (cleanly scoped to active drag)
        canvas.addEventListener('mousedown', (e) => {
          if (e.button !== 0 && e.button !== 1) return;
          this._isDragging = true;
          this._hasDragged = false;
          this._dragStart = { x: e.clientX, y: e.clientY, panX: this._pan.x, panY: this._pan.y };

          const onDragMove = (moveEv) => {
            if (!this._isDragging) return;
            const dx = moveEv.clientX - this._dragStart.x;
            const dy = moveEv.clientY - this._dragStart.y;
            if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
              this._hasDragged = true;
            }
            if (this._zoom > 1.001) {
              const c = this.canvas;
              const rect = c ? c.getBoundingClientRect() : { width: 1, height: 1 };
              const scaleX = (c?.width || 1) / (rect.width || 1);
              const scaleY = (c?.height || 1) / (rect.height || 1);
              this._pan.x = this._dragStart.panX + dx * scaleX;
              this._pan.y = this._dragStart.panY + dy * scaleY;
              this._clampPan();
              this.render();
            }
          };

          const onDragUp = () => {
            this._isDragging = false;
            window.removeEventListener('mousemove', onDragMove);
            window.removeEventListener('mouseup', onDragUp);
          };

          window.addEventListener('mousemove', onDragMove);
          window.addEventListener('mouseup', onDragUp);
        });

        // Double Click Reset
        canvas.addEventListener('dblclick', (e) => {
          e.preventDefault();
          this.resetZoom();
        });

        // Click on molecule box
        canvas.addEventListener('click', (e) => {
          if (this._hasDragged) return;
          const coords = this._getImgCoords(e);
          if (!coords) return;
          const items = (typeof this.options.getItems === 'function') ? this.options.getItems() : [];
          for (let i = 0; i < items.length; i++) {
            const item = items[i];
            const bbox = item.crop_box || item.bbox;
            if (!bbox || bbox.length < 4) continue;
            if (coords.imgX >= bbox[0] && coords.imgX <= bbox[2] && coords.imgY >= bbox[1] && coords.imgY <= bbox[3]) {
              if (typeof this.options.onSelect === 'function') {
                this.options.onSelect(item, i);
              }
              break;
            }
          }
        });

        // Hover cursor
        canvas.addEventListener('mousemove', (e) => {
          if (this._isDragging) return;
          const coords = this._getImgCoords(e);
          if (!coords) return;
          const items = (typeof this.options.getItems === 'function') ? this.options.getItems() : [];
          let hit = false;
          for (const item of items) {
            const bbox = item.crop_box || item.bbox;
            if (!bbox || bbox.length < 4) continue;
            if (coords.imgX >= bbox[0] && coords.imgX <= bbox[2] && coords.imgY >= bbox[1] && coords.imgY <= bbox[3]) {
              hit = true;
              break;
            }
          }
          canvas.style.cursor = hit ? 'pointer' : (this._zoom > 1.05 ? 'grab' : 'crosshair');
        });
      }

      // 4. Resizer Handle
      if (resizer && !resizer._pipBound) {
        resizer._pipBound = true;
        resizer.addEventListener('mousedown', (e) => {
          e.preventDefault();
          e.stopPropagation();

          const startX = e.clientX;
          const startY = e.clientY;
          const startW = container.offsetWidth;
          const startH = this.body ? this.body.offsetHeight : canvas.height;

          const onResizeMove = (moveEv) => {
            const deltaX = startX - moveEv.clientX;
            const deltaY = moveEv.clientY - startY;
            const newW = Math.round(Math.max(160, Math.min(650, startW + deltaX)));
            const newH = Math.round(Math.max(120, Math.min(550, startH + deltaY)));

            container.style.width = `${newW}px`;
            if (this.body) this.body.style.height = `${newH}px`;
            canvas.width = newW;
            canvas.height = newH;
            this.render();
          };

          const onResizeUp = () => {
            window.removeEventListener('mousemove', onResizeMove);
            window.removeEventListener('mouseup', onResizeUp);
          };

          window.addEventListener('mousemove', onResizeMove);
          window.addEventListener('mouseup', onResizeUp);
        });
      }
    }

    _clampPan() {
      const canvas = this.canvas;
      if (!canvas || !canvas._baseScale) return;
      const { dw, dh, ox, oy } = canvas._baseScale;
      const z = this._zoom;

      const maxPanX = canvas.width * 0.8 - ox * z;
      const minPanX = canvas.width * 0.2 - (ox + dw) * z;
      const maxPanY = canvas.height * 0.8 - oy * z;
      const minPanY = canvas.height * 0.2 - (oy + dh) * z;

      this._pan.x = Math.max(minPanX, Math.min(maxPanX, this._pan.x));
      this._pan.y = Math.max(minPanY, Math.min(maxPanY, this._pan.y));
    }

    resetZoom() {
      this._zoom = 1.0;
      this._pan = { x: 0, y: 0 };
      this.render();
      this.updateZoomBadge();
    }

    updateZoomBadge() {
      const badge = this.zoomBadge;
      if (badge) {
        const pct = Math.round(this._zoom * 100);
        badge.textContent = `${pct}%`;
        badge.style.display = (this._zoom > 1.05) ? 'inline-block' : 'none';
      }
    }

    centerOnBbox(bbox) {
      const canvas = this.canvas;
      if (!canvas || !canvas._baseScale || !bbox || bbox.length < 4) return;
      const { baseScale, ox, oy } = canvas._baseScale;
      this._zoom = Math.max(this._zoom, 2.2);
      const cx = ox + ((bbox[0] + bbox[2]) / 2) * baseScale;
      const cy = oy + ((bbox[1] + bbox[3]) / 2) * baseScale;
      this._pan.x = (canvas.width / 2) - cx * this._zoom;
      this._pan.y = (canvas.height / 2) - cy * this._zoom;
      this._clampPan();
      this.render();
      this.updateZoomBadge();
    }

    _getImgCoords(e) {
      const canvas = this.canvas;
      if (!canvas || !canvas._baseScale) return null;
      const rect = canvas.getBoundingClientRect();
      const scaleX = canvas.width / (rect.width || 1);
      const scaleY = canvas.height / (rect.height || 1);
      const canvasX = (e.clientX - rect.left) * scaleX;
      const canvasY = (e.clientY - rect.top) * scaleY;

      const localX = (canvasX - this._pan.x) / this._zoom;
      const localY = (canvasY - this._pan.y) / this._zoom;

      const { baseScale, ox, oy } = canvas._baseScale;
      const imgX = (localX - ox) / baseScale;
      const imgY = (localY - oy) / baseScale;
      return { imgX, imgY };
    }

    render() {
      const canvas = this.canvas;
      if (!canvas) return;
      const curW = canvas.offsetWidth || (this.container ? this.container.offsetWidth : 0);
      const curH = canvas.offsetHeight || (this.body ? this.body.offsetHeight : 0);
      if (curW > 0 && canvas.width !== curW) canvas.width = curW;
      if (curH > 0 && canvas.height !== curH) canvas.height = curH;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      const imgUrl = (typeof this.options.getImageUrl === 'function') ? this.options.getImageUrl() : '';
      if (!imgUrl) {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        return;
      }

      const draw = (img) => {
        const cw = canvas.width, ch = canvas.height;
        const nw = img.naturalWidth || 1, nh = img.naturalHeight || 1;
        const baseScale = Math.min(cw / nw, ch / nh);
        const dw = nw * baseScale, dh = nh * baseScale;
        const ox = (cw - dw) / 2, oy = (ch - dh) / 2;
        canvas._baseScale = { baseScale, ox, oy, dw, dh, nw, nh };

        const isLight = document.body.classList.contains('theme-light');
        ctx.fillStyle = isLight ? '#e6ebf2' : '#181b22';
        ctx.fillRect(0, 0, cw, ch);
        ctx.save();
        ctx.translate(this._pan.x, this._pan.y);
        ctx.scale(this._zoom, this._zoom);

        ctx.drawImage(img, ox, oy, dw, dh);

        const items = (typeof this.options.getItems === 'function') ? this.options.getItems() : [];
        const activeId = (typeof this.options.getActiveId === 'function') ? this.options.getActiveId() : null;

        for (let idx = 0; idx < items.length; idx++) {
          const item = items[idx];
          const bbox = item.crop_box || item.bbox;
          if (!bbox || bbox.length < 4) continue;

          const bx = ox + bbox[0] * baseScale;
          const by = oy + bbox[1] * baseScale;
          const bw = (bbox[2] - bbox[0]) * baseScale;
          const bh = (bbox[3] - bbox[1]) * baseScale;

          const isActive = (item.id === activeId || idx === activeId || item.mol_id === activeId);
          const r = item.role || (item.is_scaffold ? 'scaffold' : 'general');
          let strokeColor = '#3b82f6';
          let fillColor = 'rgba(59, 130, 246, 0.15)';
          if (r === 'scaffold') {
            strokeColor = '#a855f7';
            fillColor = 'rgba(168, 85, 247, 0.18)';
          } else if (r === 'substituent' || r === 'substituent_fragment') {
            strokeColor = '#f59e0b';
            fillColor = 'rgba(245, 158, 11, 0.18)';
          }

          if (isActive) {
            strokeColor = '#06b6d4';
            fillColor = 'rgba(6, 182, 212, 0.42)';
          }

          ctx.lineWidth = (isActive ? 2.5 : 1.2) / this._zoom;
          ctx.strokeStyle = strokeColor;
          ctx.fillStyle = fillColor;
          ctx.fillRect(bx, by, bw, bh);
          ctx.strokeRect(bx, by, bw, bh);

          ctx.fillStyle = strokeColor;
          const fontSize = Math.max(7, Math.round(9 / Math.sqrt(this._zoom)));
          ctx.font = `bold ${fontSize}px sans-serif`;
          const boxLabel = item.label || item.mol_id || item.id || `MOL_${idx}`;
          ctx.fillText(boxLabel, bx + 2, by + fontSize + 1);
        }

        ctx.restore();
      };

      if (this._imageCache[imgUrl] && this._imageCache[imgUrl].complete) {
        draw(this._imageCache[imgUrl]);
      } else {
        const img = new Image();
        img.onload = () => {
          this._imageCache[imgUrl] = img;
          draw(img);
        };
        img.src = imgUrl;
      }
    }
  }

  // Stage 2 Prototype Adapter
  const StageMolMinimap = {
    _initPipContainer(molecules) {
      if (!this._stage2PipEngine) {
        this._stage2PipEngine = new PipMinimap({
          containerId: 'pip-minimap-container',
          headerId: 'pip-minimap-header',
          arrowId: 'pip-minimap-arrow',
          bodyId: 'pip-minimap-body',
          canvasId: 'pip-minimap-canvas',
          resizerId: 'pip-resize-handle',
          zoomBadgeId: 'pip-minimap-zoom-badge',
          getImageUrl: () => {
            const task = this.getCurrentTask ? this.getCurrentTask() : null;
            const imgPath = task?.image_path;
            return (imgPath && window.API) ? window.API.getImageUrl(imgPath) : (imgPath || '');
          },
          getItems: () => {
            const mols = this.currentStageData?.molecules || molecules || [];
            const task = this.getCurrentTask ? this.getCurrentTask() : null;
            return mols.map((m, idx) => ({
              id: m.mol_id || `MOL_${idx}`,
              mol_id: m.mol_id || `MOL_${idx}`,
              name: m.mol_id || `MOL_${idx}`,
              crop_box: m.crop_box,
              bbox: m.crop_box || m.bbox || this.taskMolecules?.[task?.id]?.[idx]?.bbox,
              role: m.role || (m.is_scaffold ? 'scaffold' : 'general'),
              is_scaffold: m.is_scaffold,
            }));
          },
          getActiveId: () => {
            const mols = this.currentStageData?.molecules || molecules || [];
            const cur = mols[this.selectedMolIndex];
            return cur?.mol_id || this.selectedMolIndex;
          },
          onSelect: (item, idx) => {
            const mols = this.currentStageData?.molecules || molecules || [];
            if (idx !== this.selectedMolIndex) {
              this.selectMolecule(idx, mols);
            }
          }
        });
      }

      const isMolOnly = this.currentSession?.mode === 'mol_only' || this.pipelineMode === 'mol_only';
      const pipContainer = document.getElementById('pip-minimap-container');
      const btnWorkbench = document.getElementById('btn-pip-back-workbench');
      if (btnWorkbench) btnWorkbench.style.display = isMolOnly ? 'none' : '';
      if (pipContainer && pipContainer.style.display === 'none') pipContainer.style.display = '';

      this._stage2PipEngine.bindEvents();
      this._stage2PipEngine.render();
    },

    updatePipMinimap(molecules) {
      if (!this._stage2PipEngine) {
        this._initPipContainer(molecules);
        return;
      }
      const isMolOnly = this.currentSession?.mode === 'mol_only' || this.pipelineMode === 'mol_only';
      const pipContainer = document.getElementById('pip-minimap-container');
      const btnWorkbench = document.getElementById('btn-pip-back-workbench');
      if (btnWorkbench) btnWorkbench.style.display = isMolOnly ? 'none' : '';
      if (pipContainer && pipContainer.style.display === 'none') pipContainer.style.display = '';
      this._stage2PipEngine.bindEvents();

      const mols = molecules || this.currentStageData?.molecules || [];
      const curMol = mols[this.selectedMolIndex];
      const task = this.getCurrentTask ? this.getCurrentTask() : null;
      const bbox = curMol?.crop_box || curMol?.bbox || this.taskMolecules?.[task?.id]?.[this.selectedMolIndex]?.bbox;

      if (bbox && bbox.length === 4) {
        this._stage2PipEngine.centerOnBbox(bbox);
      } else {
        this._stage2PipEngine.render();
      }
    },

    // Backward-compatibility stubs
    handlePipMinimapMouseMove(e, molecules) {},
    handlePipMinimapClick(e, molecules) {},
    initPipMinimapResizer(molecules) {}
  };

  window.PipMinimap = PipMinimap;
  window.StageMolMinimap = StageMolMinimap;
})(window);
