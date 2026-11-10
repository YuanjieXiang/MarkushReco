/**
 * MarkushReco Demo Space - Output Tab & State Renderer
 * Manages Interactive Mol Canvas, Standard Markush SVG, and Detection Overlay.
 */
(function () {
  'use strict';

  window.MRDemo = window.MRDemo || {};

  let molCanvasView = null;

  function initMolCanvas() {
    if (molCanvasView) return molCanvasView;

    const container = document.getElementById('mol-canvas-container');
    const bottomCanvas = document.getElementById('canvas-mol-bottom');
    const topCanvas = document.getElementById('canvas-mol-top');

    if (!container || !bottomCanvas || !topCanvas) return null;
    if (typeof MRDemo.DemoMolCanvasView === 'undefined') return null;

    molCanvasView = new MRDemo.DemoMolCanvasView(container, bottomCanvas, topCanvas, {
      onDataChange: (atoms, bonds) => {
        updateDynamicStats(atoms.length, bonds.length);
      },
    });

    return molCanvasView;
  }

  function updateDynamicStats(atomCount, bondCount) {
    const atomEl = document.getElementById('stat-atoms-val');
    const bondEl = document.getElementById('stat-bonds-val');
    if (atomEl) atomEl.textContent = `${atomCount}`;
    if (bondEl) bondEl.textContent = `${bondCount}`;
  }

  MRDemo.getMolCanvasView = function () {
    return initMolCanvas();
  };

  MRDemo.renderRGroupChipsFromAtoms = function (atoms, positionVariations, repeatUnits) {
    const chipsContainer = document.getElementById('rgroup-chips-container');
    if (!chipsContainer) return;
    chipsContainer.innerHTML = '';

    (atoms || []).forEach((a, idx) => {
      const lbl = strVal(a.label);
      const sym = strVal(a.symbol || a.atom_symbol);
      const cleanLbl = lbl.replace(/[\[\]]/g, '');
      if (cleanLbl && !['C', 'N', 'O', 'S', 'H', '_AP'].includes(cleanLbl)) {
        appendChip(chipsContainer, `Atom #${a.id !== undefined ? a.id : idx}`, cleanLbl, 'substituent');
      } else if (sym === '*' || cleanLbl === '_AP') {
        appendChip(chipsContainer, `Atom #${a.id !== undefined ? a.id : idx}`, cleanLbl || '*', 'ap');
      }
    });

    (positionVariations || []).forEach((pv) => {
      const ring = (pv.ring_atoms || []).join(', ');
      const chip = document.createElement('span');
      chip.className = 'rgroup-chip variation';
      chip.textContent = `⚬ Var: Anchor #${pv.anchor_idx} ⇄ Ring [${ring}]`;
      chipsContainer.appendChild(chip);
    });

    (repeatUnits || []).forEach((ru) => {
      const sub = ru.subscript_label || 'n';
      const inside = (ru.inside_atoms || []).join(', ');
      const chip = document.createElement('span');
      chip.className = 'rgroup-chip bracket';
      chip.textContent = `⟦ Bracket [${inside}] : [${sub}] ⟧`;
      chipsContainer.appendChild(chip);
    });
  };

  function strVal(v) {
    return v ? String(v).trim() : '';
  }

  function appendChip(container, locant, val, type) {
    const chip = document.createElement('span');
    chip.className = `rgroup-chip ${type}`;
    chip.innerHTML = `<strong>${locant}</strong>: ${val}`;
    if (type === 'bracket') {
      chip.style.cursor = 'pointer';
      const isZh = window.MRDemo?.getLang ? window.MRDemo.getLang() === 'zh' : false;
      chip.title = isZh ? '点击聚焦并高亮聚合物/重复单元子图' : 'Click to focus & highlight repeat unit subgraph';
      chip.addEventListener('click', () => {
        const view = MRDemo.getMolCanvasView();
        if (view && view.molEditor) {
          view.molEditor.selectedBracket = 0;
          view.canvasEngine.render();
        }
      });
      chip.addEventListener('mouseenter', () => {
        const view = MRDemo.getMolCanvasView();
        if (view && view.molEditor) {
          view.molEditor.hoverBracketIdx = 0;
          view.canvasEngine.render();
        }
      });
      chip.addEventListener('mouseleave', () => {
        const view = MRDemo.getMolCanvasView();
        if (view && view.molEditor && view.molEditor.selectedBracket === null) {
          view.molEditor.hoverBracketIdx = null;
          view.canvasEngine.render();
        }
      });
    }
    container.appendChild(chip);
  }

  MRDemo.renderOutput = function (data, inputImageUrl) {
    const view = initMolCanvas();
    const annotCanvas = document.getElementById('annot-canvas');
    const svgDisplay = document.getElementById('svg-display');
    const cxsmilesEl = document.getElementById('cxsmiles-text');
    const chipsContainer = document.getElementById('rgroup-chips-container');
    const statAtomsEl = document.getElementById('stat-atoms-val');
    const statBondsEl = document.getElementById('stat-bonds-val');
    const statRgroupsEl = document.getElementById('stat-rgroups-val');
    const statLatencyEl = document.getElementById('stat-latency-val');

    if (!data) {
      if (view) view.setData(null, null);
      if (annotCanvas) {
        const ctx = annotCanvas.getContext('2d');
        ctx.clearRect(0, 0, annotCanvas.width, annotCanvas.height);
      }
      if (svgDisplay) {
        svgDisplay.innerHTML = `<span style="color:var(--text-muted);">${MRDemo.t('empty.struct')}</span>`;
      }
      if (cxsmilesEl) cxsmilesEl.textContent = '-';
      if (chipsContainer) chipsContainer.innerHTML = '';
      if (statAtomsEl) statAtomsEl.textContent = '-';
      if (statBondsEl) statBondsEl.textContent = '-';
      if (statRgroupsEl) statRgroupsEl.textContent = '-';
      if (statLatencyEl) statLatencyEl.textContent = '-';
      return;
    }

    const effectiveImageUrl = inputImageUrl || data.image_url;

    // 1. Interactive Mol Canvas View (Dual layer image + MolEditor vector graph)
    if (view && data.mol_graph) {
      view.setData(data.mol_graph, effectiveImageUrl);
    }

    // 2. Standard ChemDraw 2D SVG View (with R-groups & dashed position variations)
    if (svgDisplay) {
      svgDisplay.innerHTML = '';
      if (data.core_svg) {
        const parser = new DOMParser();
        const doc = parser.parseFromString(data.core_svg, 'image/svg+xml');
        const svgNode = doc.querySelector('svg');
        if (svgNode) {
          svgNode.setAttribute('width', '100%');
          svgNode.setAttribute('height', '360');
          svgDisplay.appendChild(document.importNode(svgNode, true));
        } else {
          svgDisplay.textContent = '2D Structure depiction unavailable';
        }
      } else {
        svgDisplay.innerHTML = `<span style="color:var(--text-muted);">${MRDemo.t('empty.struct')}</span>`;
      }
    }

    // 3. Visual Detection Overlay
    if (annotCanvas && effectiveImageUrl) {
      MRDemo.drawOverlay(annotCanvas, effectiveImageUrl, data.boxes || []);
    }

    // 4. CXSMILES Display
    if (cxsmilesEl) {
      cxsmilesEl.textContent = data.cxsmiles || '-';
    }

    // 5. Substituents & Position Variations Chips
    if (chipsContainer) {
      chipsContainer.innerHTML = '';

      if (Array.isArray(data.r_groups) && data.r_groups.length > 0) {
        data.r_groups.forEach((rg) => {
          const locant = rg.locant || 'R';
          const val = rg.group || rg.text || rg.smiles || rg.val || '';
          let chipType = 'substituent';
          if (rg.type === 'Attachment Point') chipType = 'ap';
          else if (rg.type === 'Repeat Unit' || (rg.type && rg.type.includes('Bracket'))) chipType = 'bracket';
          appendChip(chipsContainer, locant, val, chipType);
        });
      }

      const pvs = data.mol_graph?.position_variations || [];
      pvs.forEach((pv) => {
        const chip = document.createElement('span');
        chip.className = 'rgroup-chip variation';
        chip.textContent = `⚬ Var: Anchor #${pv.anchor_idx} ⇄ Ring [${(pv.ring_atoms || []).join(', ')}]`;
        chipsContainer.appendChild(chip);
      });
    }

    // 6. Statistics Bar
    const atomCount = data.mol_graph?.atoms?.length || 0;
    const bondCount = data.mol_graph?.bonds?.length || 0;
    const rgCount = (data.r_groups ? data.r_groups.length : 0) + (data.mol_graph?.position_variations?.length || 0);
    const latency = data.stats?.inference_time_ms || 0;
    const isCached = data.source === 'cached';
    const isZh = window.MRDemo?.getLang ? window.MRDemo.getLang() === 'zh' : true;
    const srcText = isCached ? (isZh ? '预置缓存' : 'cache') : (data.stats?.device || 'gpu');

    if (statAtomsEl) statAtomsEl.textContent = String(atomCount);
    if (statBondsEl) statBondsEl.textContent = String(bondCount);
    if (statRgroupsEl) statRgroupsEl.textContent = String(rgCount);
    if (statLatencyEl) {
      statLatencyEl.textContent = isCached ? (isZh ? '0ms (预置缓存)' : '0ms (cache)') : `${latency}ms (${srcText})`;
    }
  };
})();
