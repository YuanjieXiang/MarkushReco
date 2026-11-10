/**
 * MarkushReco Demo Space - Visual Canvas Overlay Renderer
 * Displays detected oriented bounding boxes (OBBs) with real OCR recognition text,
 * translucent chemical bond-friendly badges, and adaptive font sizing.
 */
(function () {
  'use strict';

  window.MRDemo = window.MRDemo || {};

  const TYPE_COLORS = {
    scaffold: '#8b5cf6',
    substituent: '#06b6d4',
    bracket: '#f59e0b',
    text: '#06b6d4',
  };

  function hexToRgba(hex, alpha) {
    if (!hex) return `rgba(6, 182, 212, ${alpha})`;
    let c = hex.replace('#', '');
    if (c.length === 3) c = c.split('').map((x) => x + x).join('');
    const num = parseInt(c, 16);
    if (isNaN(num)) return `rgba(6, 182, 212, ${alpha})`;
    const r = (num >> 16) & 255;
    const g = (num >> 8) & 255;
    const b = num & 255;
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }

  function drawRoundRect(ctx, x, y, w, h, r) {
    if (ctx.roundRect) {
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, r);
      return;
    }
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  /**
   * Render image with detected bounding boxes, translucent fills, and OCR label badges.
   */
  MRDemo.drawOverlay = function (canvas, imageUrl, boxes = []) {
    if (!canvas || !imageUrl) return;
    const ctx = canvas.getContext('2d');
    const img = new Image();
    img.crossOrigin = 'anonymous';

    img.onload = () => {
      const w = img.naturalWidth;
      const h = img.naturalHeight;
      canvas.width = w;
      canvas.height = h;

      ctx.clearRect(0, 0, w, h);
      ctx.drawImage(img, 0, 0, w, h);

      if (!boxes || boxes.length === 0) return;

      const scale = Math.max(1, w / 800);

      boxes.forEach((box) => {
        const color = box.color || TYPE_COLORS[box.type] || '#06b6d4';

        let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;

        if (box.points && box.points.length >= 3) {
          ctx.beginPath();
          box.points.forEach((pt, i) => {
            minX = Math.min(minX, pt[0]);
            minY = Math.min(minY, pt[1]);
            maxX = Math.max(maxX, pt[0]);
            maxY = Math.max(maxY, pt[1]);
            if (i === 0) ctx.moveTo(pt[0], pt[1]);
            else ctx.lineTo(pt[0], pt[1]);
          });
          ctx.closePath();
          // Translucent fill to reveal underlying molecular bonds
          ctx.fillStyle = hexToRgba(color, 0.12);
          ctx.fill();
          ctx.strokeStyle = color;
          ctx.lineWidth = Math.max(1.5, 2 * scale);
          ctx.stroke();
        } else if (box.bbox && box.bbox.length === 4) {
          const [x1, y1, x2, y2] = box.bbox;
          minX = x1; minY = y1; maxX = x2; maxY = y2;
          const bw = x2 - x1;
          const bh = y2 - y1;
          ctx.fillStyle = hexToRgba(color, 0.12);
          ctx.fillRect(x1, y1, bw, bh);
          ctx.strokeStyle = color;
          ctx.lineWidth = Math.max(1.5, 2 * scale);
          ctx.strokeRect(x1, y1, bw, bh);
        }

        if (!isFinite(minX)) return;

        const boxH = Math.max(12, maxY - minY);

        // Real OCR recognized text & confidence
        const labelText = (box.score !== null && box.score !== undefined)
          ? `${box.label || box.type} (${Math.round(box.score * 100)}%)`
          : (box.label || box.type);

        // Adaptive font size so small substituents are never obscured
        const fontSize = Math.max(10, Math.min(Math.round(13 * scale), Math.max(11, Math.round(boxH * 0.7))));
        ctx.font = `600 ${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, monospace`;

        const textMetrics = ctx.measureText(labelText);
        const paddingX = 6 * scale;
        const pillHeight = fontSize + 8 * scale;
        const pillWidth = textMetrics.width + paddingX * 2 + 6 * scale;

        // Badge placement: above the box if room, otherwise right below top edge
        let badgeX = Math.max(4, Math.min(w - pillWidth - 4, minX));
        let badgeY = minY - pillHeight - 3 * scale;
        if (badgeY < 2) {
          badgeY = minY + 3 * scale;
        }

        // Semi-transparent dark pill background (preserves bond visibility)
        ctx.save();
        drawRoundRect(ctx, badgeX, badgeY, pillWidth, pillHeight, 4 * scale);
        ctx.fillStyle = 'rgba(15, 23, 42, 0.78)';
        ctx.fill();
        ctx.strokeStyle = hexToRgba(color, 0.6);
        ctx.lineWidth = 1 * scale;
        ctx.stroke();

        // Left color accent bar
        ctx.fillStyle = color;
        drawRoundRect(ctx, badgeX + 3 * scale, badgeY + 3 * scale, 3 * scale, pillHeight - 6 * scale, 1.5 * scale);
        ctx.fill();

        // High contrast readable white text
        ctx.fillStyle = '#f8fafc';
        ctx.textBaseline = 'middle';
        ctx.fillText(labelText, badgeX + paddingX + 5 * scale, badgeY + pillHeight / 2);
        ctx.restore();
      });
    };

    img.src = imageUrl;
  };
})();
