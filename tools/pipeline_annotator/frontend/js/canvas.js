/**
 * Dual-Layer Canvas Viewport Engine for Pipeline Annotator
 * Handles HiDPI / DevicePixelRatio, crisp zero-jitter zoom and pan, and dual-layer rendering.
 */
class CanvasEngine {
  constructor(bottomCanvas, topCanvas, onRenderTop) {
    this.bottomCanvas = bottomCanvas;
    this.topCanvas = topCanvas;
    this.ctxBottom = bottomCanvas.getContext('2d');
    this.ctxTop = topCanvas.getContext('2d');
    this.onRenderTop = onRenderTop;
    this.onZoomChange = null;

    // Viewport transforms
    this.scale = 1.0;
    this.panX = 0;
    this.panY = 0;

    // Background image
    this.bgImage = null;
    this.imageSize = [800, 600];

    // Layer options
    this.imageOpacity = 0.85;
    this.molOpacity = 1.0;
    this.invertImage = false;
    this.showGrid = false;
    this.isPeeking = false;

    this.dpr = window.devicePixelRatio || 1;
    this._resizeHandler = null;
    this._wheelHandler = null;
    this._resizeTimeout = null;
    this.initResizeObserver();
    this.initWheelZoom();
  }

  initResizeObserver() {
    this._resizeHandler = () => {
      const parent = this.topCanvas?.parentElement;
      if (!parent) return;
      const rect = parent.getBoundingClientRect();
      const w = Math.floor(rect.width);
      const h = Math.floor(rect.height);
      if (w <= 0 || h <= 0) return;

      this.dpr = window.devicePixelRatio || 1;

      if (this.bottomCanvas && this.topCanvas) {
        this.bottomCanvas.width = Math.floor(w * this.dpr);
        this.bottomCanvas.height = Math.floor(h * this.dpr);
        this.topCanvas.width = Math.floor(w * this.dpr);
        this.topCanvas.height = Math.floor(h * this.dpr);

        this.bottomCanvas.style.width = `${w}px`;
        this.bottomCanvas.style.height = `${h}px`;
        this.topCanvas.style.width = `${w}px`;
        this.topCanvas.style.height = `${h}px`;

        this.ctxBottom.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
        this.ctxTop.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);

        this.render();
      }
    };

    if (window.ResizeObserver && this.topCanvas?.parentElement) {
      this.resizeObserver = new ResizeObserver(() => {
        if (this._resizeHandler) this._resizeHandler();
      });
      this.resizeObserver.observe(this.topCanvas.parentElement);
    }
    window.addEventListener('resize', this._resizeHandler);
    this._resizeTimeout = setTimeout(() => {
      if (this._resizeHandler) this._resizeHandler();
    }, 50);
  }

  initWheelZoom() {
    this._wheelHandler = (e) => {
      e.preventDefault();
      if (!this.topCanvas) return;
      const rect = this.topCanvas.getBoundingClientRect();
      const screenX = e.clientX - rect.left;
      const screenY = e.clientY - rect.top;

      const factor = e.deltaY < 0 ? 1.15 : (1 / 1.15);
      this.zoomAt(screenX, screenY, factor);

      if (typeof this.onZoomChange === 'function') {
        this.onZoomChange(this.scale);
      }
    };
    this.topCanvas.addEventListener('wheel', this._wheelHandler, { passive: false });
  }

  destroy() {
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }
    if (this._resizeHandler) {
      window.removeEventListener('resize', this._resizeHandler);
      this._resizeHandler = null;
    }
    if (this._resizeTimeout) {
      clearTimeout(this._resizeTimeout);
      this._resizeTimeout = null;
    }
    if (this._wheelHandler && this.topCanvas) {
      this.topCanvas.removeEventListener('wheel', this._wheelHandler);
      this._wheelHandler = null;
    }
    this.bgImage = null;
    this.onRenderTop = null;
    this.onZoomChange = null;
  }

  setImage(imageElement, size) {
    this.bgImage = imageElement;
    if (size && size.length >= 2) {
      this.imageSize = size;
    } else if (imageElement) {
      this.imageSize = [imageElement.naturalWidth || imageElement.width || 800, imageElement.naturalHeight || imageElement.height || 600];
    }
    if (this._resizeHandler) {
      this._resizeHandler();
    }
    this.fitToScreen();
  }

  fitToScreen() {
    const parent = this.topCanvas.parentElement;
    if (!parent) return;
    const rect = parent.getBoundingClientRect();
    const padding = 30;
    const availW = Math.max(50, rect.width - padding * 2);
    const availH = Math.max(50, rect.height - padding * 2);
    const [imgW, imgH] = this.imageSize;

    if (imgW <= 0 || imgH <= 0) return;

    const scaleX = availW / imgW;
    const scaleY = availH / imgH;
    this.scale = Math.min(scaleX, scaleY, 2.5);
    this.scale = Math.max(this.scale, 0.1);

    this.panX = (rect.width - imgW * this.scale) / 2;
    this.panY = (rect.height - imgH * this.scale) / 2;
    this.render();

    if (typeof this.onZoomChange === 'function') {
      this.onZoomChange(this.scale);
    }
  }

  resetZoom() {
    const parent = this.topCanvas.parentElement;
    if (!parent) return;
    const rect = parent.getBoundingClientRect();
    const [imgW, imgH] = this.imageSize;
    this.scale = 1.0;
    this.panX = (rect.width - imgW) / 2;
    this.panY = (rect.height - imgH) / 2;
    this.render();

    if (typeof this.onZoomChange === 'function') {
      this.onZoomChange(this.scale);
    }
  }

  zoomIn() {
    const parent = this.topCanvas.parentElement;
    const rect = parent ? parent.getBoundingClientRect() : { width: 800, height: 600 };
    this.zoomAt(rect.width / 2, rect.height / 2, 1.25);
  }

  zoomOut() {
    const parent = this.topCanvas.parentElement;
    const rect = parent ? parent.getBoundingClientRect() : { width: 800, height: 600 };
    this.zoomAt(rect.width / 2, rect.height / 2, 1 / 1.25);
  }

  pan(dx, dy) {
    this.panX += dx;
    this.panY += dy;
    this.render();
  }

  zoomAt(screenX, screenY, factor) {
    const prevScale = this.scale;
    const newScale = Math.min(Math.max(prevScale * factor, 0.05), 15.0);
    if (prevScale === newScale) return;

    // Keep world coordinate under screen pointer invariant (0 jitter)
    const world = this.screenToWorld(screenX, screenY);
    this.scale = newScale;
    this.panX = screenX - world.x * newScale;
    this.panY = screenY - world.y * newScale;
    this.render();
    if (typeof this.onZoomChange === 'function') this.onZoomChange(this.scale);
  }

  screenToWorld(sx, sy) {
    return { x: (sx - this.panX) / this.scale, y: (sy - this.panY) / this.scale };
  }

  worldToScreen(wx, wy) {
    return { x: wx * this.scale + this.panX, y: wy * this.scale + this.panY };
  }

  setPeeking(peeking) {
    if (this.isPeeking === peeking) return;
    this.isPeeking = !!peeking;
    this.renderBottom();
  }

  render(immediate = false) {
    if (immediate) {
      if (this._renderRafId) {
        cancelAnimationFrame(this._renderRafId);
        this._renderRafId = null;
      }
      this.renderBottom();
      this.renderTop();
      return;
    }
    if (this._renderRafId) return;
    this._renderRafId = requestAnimationFrame(() => {
      this._renderRafId = null;
      this.renderBottom();
      this.renderTop();
    });
  }

  /**
   * Hard-reset a layer context to the device-pixel base transform.
   *
   * Draw callbacks are expected to balance save()/restore(), but a single leaked
   * save() (or an exception thrown between save() and restore()) makes the matrix
   * accumulate frame after frame: every renderTop() then translates/scales the
   * already transformed matrix, so the molecule drifts to the bottom-right until
   * nothing is left on screen. Never inherit transform state from a previous frame.
   */
  resetLayerTransform(ctx) {
    if (!ctx) return;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
  }

  renderBottom() {
    const ctx = this.ctxBottom;
    const w = this.bottomCanvas.width / this.dpr;
    const h = this.bottomCanvas.height / this.dpr;
    this.resetLayerTransform(ctx);
    ctx.clearRect(0, 0, w, h);

    const isDark = typeof ChemUtils !== 'undefined' && ChemUtils.isDarkTheme ? ChemUtils.isDarkTheme() : true;
    if (this.showGrid) this.drawGrid(ctx, w, h, isDark);

    if (!this.bgImage) {
      ctx.fillStyle = isDark ? '#94a3b8' : '#64748b';
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      ctx.fillText(isEn ? 'Loading image...' : '正在加载原图...', w / 2, h / 2);
      return;
    }

    ctx.save();
    ctx.translate(this.panX, this.panY);
    ctx.scale(this.scale, this.scale);
    ctx.globalAlpha = this.imageOpacity;
    ctx.filter = this.invertImage ? 'invert(1) hue-rotate(180deg)' : 'none';
    ctx.drawImage(this.bgImage, 0, 0, this.imageSize[0], this.imageSize[1]);

    // Semi-transparent contrast mask: enhances upper chemical vectors (bonds/atoms) sharpness; hidden when peeking original
    if (!this.isPeeking) {
      ctx.fillStyle = isDark ? 'rgba(15, 23, 42, 0.42)' : 'rgba(255, 255, 255, 0.48)';
      ctx.fillRect(0, 0, this.imageSize[0], this.imageSize[1]);
    }

    // Border line around original image
    ctx.strokeStyle = isDark ? 'rgba(71, 85, 105, 0.6)' : 'rgba(148, 163, 184, 0.6)';
    ctx.lineWidth = 1 / this.scale;
    ctx.setLineDash([4 / this.scale, 4 / this.scale]);
    ctx.strokeRect(0, 0, this.imageSize[0], this.imageSize[1]);
    ctx.restore();
  }

  renderTop() {
    const ctx = this.ctxTop;
    const w = this.topCanvas.width / this.dpr;
    const h = this.topCanvas.height / this.dpr;
    this.resetLayerTransform(ctx);
    ctx.clearRect(0, 0, w, h);
    ctx.save();
    try {
      ctx.translate(this.panX, this.panY);
      ctx.scale(this.scale, this.scale);
      ctx.globalAlpha = this.molOpacity;
      if (typeof this.onRenderTop === 'function') this.onRenderTop(ctx, this.scale);
    } finally {
      // Always unwind, even when a draw module throws mid-frame, otherwise the
      // viewport transform leaks into the next render pass (see resetLayerTransform).
      ctx.restore();
    }
  }

  drawGrid(ctx, w, h, isDark) {
    ctx.save();
    ctx.strokeStyle = isDark ? 'rgba(255, 255, 255, 0.05)' : 'rgba(0, 0, 0, 0.05)';
    ctx.lineWidth = 1;
    const gridSize = 30 * this.scale;
    const startX = this.panX % gridSize;
    const startY = this.panY % gridSize;
    ctx.beginPath();
    for (let x = startX; x < w; x += gridSize) { ctx.moveTo(x, 0); ctx.lineTo(x, h); }
    for (let y = startY; y < h; y += gridSize) { ctx.moveTo(0, y); ctx.lineTo(w, y); }
    ctx.stroke();
    ctx.restore();
  }
}

if (typeof window !== 'undefined') window.CanvasEngine = CanvasEngine;
