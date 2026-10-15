/**
 * MarkushReco Pipeline Annotator - Stage 2: Molecule Triage Wall
 * Dedicated module for rendering molecule slice original image overlays
 * and the rapid multi-grid inspection screen.
 */
(function (window) {
  'use strict';

  const StageMolTriage = {
    /**
     * 在切片原图上高对比度叠加矢量骨架 (Neon Vector Overlay on Crop Image)
     */
    renderMoleculeOverlayOnCanvas(canvas, cropImgUrl, mol) {
      if (!canvas) return;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      const img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = () => {
        const nw = img.naturalWidth || 400;
        const nh = img.naturalHeight || 300;
        canvas.width = nw;
        canvas.height = nh;

        // 1. 绘制切片底图
        ctx.drawImage(img, 0, 0, nw, nh);

        if (!mol) return;
        const atoms = mol.atoms || [];
        const bonds = mol.bonds || [];
        const brackets = mol.brackets || [];

        // 2. 绘制化学键 (高对比度荧光青色发光描边 #00f0ff)
        ctx.save();
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';
        for (const b of bonds) {
          const a1 = atoms[b[0]];
          const a2 = atoms[b[1]];
          if (!a1 || !a2) continue;

          const bType = parseInt(b[2]) || 1;
          const dx = a2.x - a1.x;
          const dy = a2.y - a1.y;
          const len = Math.hypot(dx, dy);
          if (len === 0) continue;

          const nx = -dy / len;
          const ny = dx / len;
          const bondDist = 3.2;

          ctx.save();
          ctx.strokeStyle = '#00f0ff';
          ctx.fillStyle = '#00f0ff';
          ctx.shadowColor = 'rgba(0, 240, 255, 0.7)';
          ctx.shadowBlur = 5;
          ctx.lineWidth = 2.4;

          if (bType === 1) {
            ctx.beginPath();
            ctx.moveTo(a1.x, a1.y);
            ctx.lineTo(a2.x, a2.y);
            ctx.stroke();
          } else if (bType === 2) {
            ctx.beginPath();
            ctx.moveTo(a1.x + nx * bondDist, a1.y + ny * bondDist);
            ctx.lineTo(a2.x + nx * bondDist, a2.y + ny * bondDist);
            ctx.moveTo(a1.x - nx * bondDist, a1.y - ny * bondDist);
            ctx.lineTo(a2.x - nx * bondDist, a2.y - ny * bondDist);
            ctx.stroke();
          } else if (bType === 3) {
            ctx.beginPath();
            ctx.moveTo(a1.x, a1.y);
            ctx.lineTo(a2.x, a2.y);
            ctx.moveTo(a1.x + nx * bondDist * 1.4, a1.y + ny * bondDist * 1.4);
            ctx.lineTo(a2.x + nx * bondDist * 1.4, a2.y + ny * bondDist * 1.4);
            ctx.moveTo(a1.x - nx * bondDist * 1.4, a1.y - ny * bondDist * 1.4);
            ctx.lineTo(a2.x - nx * bondDist * 1.4, a2.y - ny * bondDist * 1.4);
            ctx.stroke();
          } else if (bType === 4) {
            ctx.setLineDash([4, 3]);
            ctx.beginPath();
            ctx.moveTo(a1.x, a1.y);
            ctx.lineTo(a2.x, a2.y);
            ctx.stroke();
          } else if (bType === 5) {
            const w = 4.5;
            ctx.beginPath();
            ctx.moveTo(a1.x, a1.y);
            ctx.lineTo(a2.x + nx * w, a2.y + ny * w);
            ctx.lineTo(a2.x - nx * w, a2.y - ny * w);
            ctx.closePath();
            ctx.fill();
          } else if (bType === 6) {
            const steps = 6;
            const wMax = 4.5;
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
        ctx.restore();

        // 3. 绘制原子与形式电荷
        ctx.save();
        for (let i = 0; i < atoms.length; i++) {
          const a = atoms[i];
          if (!a) continue;
          const sym = a.symbol || 'C';
          const label = a.label;
          const isAP = (sym === '*' && (!label || label === '_AP')) || (label === '_AP');
          const isSuper = !!label && label !== '_AP';
          const isCarbon = (sym === 'C' && !isSuper && !isAP && !a.charge);

          if (isCarbon) {
            ctx.fillStyle = 'rgba(0, 240, 255, 0.9)';
            ctx.beginPath();
            ctx.arc(a.x, a.y, 2.5, 0, Math.PI * 2);
            ctx.fill();
          } else {
            let text = label || sym;
            if (isAP) text = '*';

            const colorMap = {
              'N': '#38bdf8', 'O': '#ef4444', 'S': '#eab308', 'P': '#f97316',
              'F': '#10b981', 'Cl': '#10b981', 'Br': '#b45309', 'I': '#8b5cf6',
              '*': '#ec4899', 'H': '#94a3b8'
            };
            const atomColor = colorMap[sym] || (isSuper ? '#ec4899' : '#38bdf8');

            ctx.font = 'bold 12px sans-serif';
            const metrics = ctx.measureText(text);
            const tw = metrics.width;
            const th = 12;

            ctx.fillStyle = 'rgba(15, 23, 42, 0.92)';
            ctx.strokeStyle = atomColor;
            ctx.lineWidth = 1.2;
            ctx.beginPath();
            ctx.roundRect(a.x - tw / 2 - 3, a.y - th / 2 - 2, tw + 6, th + 4, 3);
            ctx.fill();
            ctx.stroke();

            ctx.fillStyle = atomColor;
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText(text, a.x, a.y);

            if (a.charge) {
              const chgText = a.charge === 1 ? '+' : (a.charge === -1 ? '−' : (a.charge > 0 ? `+${a.charge}` : `${a.charge}`));
              ctx.font = 'bold 9.5px sans-serif';
              ctx.fillStyle = a.charge > 0 ? '#38bdf8' : '#f87171';
              ctx.fillText(chgText, a.x + tw / 2 + 5, a.y - 4);
            }
          }
        }
        ctx.restore();

        // 4. 绘制括号与连线
        if (brackets && brackets.length > 0) {
          ctx.save();
          for (const br of brackets) {
            if (!br.polygon || br.polygon.length < 2) continue;
            ctx.strokeStyle = '#ec4899';
            ctx.lineWidth = 2.0;
            ctx.setLineDash([3, 2]);
            ctx.beginPath();
            ctx.moveTo(br.polygon[0][0], br.polygon[0][1]);
            for (let k = 1; k < br.polygon.length; k++) {
              ctx.lineTo(br.polygon[k][0], br.polygon[k][1]);
            }
            ctx.closePath();
            ctx.stroke();
          }
          ctx.restore();
        }
      };

      if (cropImgUrl) {
        img.src = cropImgUrl;
      }
    }
  };

  window.StageMolTriage = StageMolTriage;
})(window);
