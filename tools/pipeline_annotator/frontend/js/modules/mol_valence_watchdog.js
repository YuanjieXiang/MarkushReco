/**
 * Molecular Structure Editor - Realtime Valence Watchdog & Warning Tooltips
 * 负责在原子/键编辑时防抖调用化学价自检并渲染红圈与浮动告警
 */
(function (window) {
  'use strict';

  const MolValenceWatchdog = {
    getOrCreateValenceTooltip() {
      let el = document.getElementById('mol-valence-tooltip');
      if (!el) {
        el = document.createElement('div');
        el.id = 'mol-valence-tooltip';
        el.style.position = 'fixed';
        el.style.zIndex = '99999';
        el.style.pointerEvents = 'none';
        el.style.display = 'none';
        el.style.backgroundColor = 'rgba(15, 23, 42, 0.94)';
        el.style.border = '1.5px solid #ef4444';
        el.style.borderRadius = '6px';
        el.style.padding = '6px 10px';
        el.style.color = '#fecaca';
        el.style.fontSize = '12px';
        el.style.lineHeight = '1.4';
        el.style.boxShadow = '0 8px 24px rgba(239, 68, 68, 0.25), 0 2px 8px rgba(0,0,0,0.6)';
        el.style.whiteSpace = 'nowrap';
        el.style.backdropFilter = 'blur(6px)';
        document.body.appendChild(el);
      }
      return el;
    },

    showValenceTooltip(text, clientX, clientY) {
      const el = this.getOrCreateValenceTooltip();
      if (!el) return;
      const warnIcon = window.MRIcons ? window.MRIcons.get('alertTriangle', { className: 'mr-icon mr-icon-xs', size: 12, color: '#f87171' }) : '';
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const title = isEn ? 'Valence Warning' : '价键异常告警';
      el.innerHTML = `${warnIcon} <strong style="color:#f87171; margin-left:3px;">${title}</strong>: <span>${text}</span>`;
      el.style.left = `${clientX + 16}px`;
      el.style.top = `${clientY - 16}px`;
      el.style.display = 'block';
    },

    hideValenceTooltip() {
      const el = document.getElementById('mol-valence-tooltip');
      if (el) el.style.display = 'none';
    },

    triggerValenceCheck() {
      if (this.valenceDebounceTimer) {
        clearTimeout(this.valenceDebounceTimer);
      }
      this.valenceDebounceTimer = setTimeout(() => {
        if (!this.atoms || this.atoms.length === 0) {
          this.invalidAtomIndices.clear();
          this.valenceWarnings = [];
          this.hideValenceTooltip();
          if (this.engine) this.engine.render();
          return;
        }

        if (window.API && typeof window.API.checkValence === 'function') {
          const payloadAtoms = this.atoms.map(a => ({
            symbol: a.symbol || 'C',
            charge: a.charge || 0,
            label: a.label || null
          }));
          const payloadBonds = this.bonds.map(b => [b[0], b[1], b[2] || 1]);
          // 虚线键只给游离基团算价键，不给环上的原子算价键；传递 position_variations 由后端精确校验
          const payloadPvs = this.position_variations || [];

          window.API.checkValence(payloadAtoms, payloadBonds, payloadPvs).then((res) => {
            this.invalidAtomIndices.clear();
            this.valenceWarnings = [];
            if (res && res.valid === false && Array.isArray(res.warnings)) {
              this.valenceWarnings = res.warnings;
              for (const w of res.warnings) {
                if (w.atom_index !== undefined && w.atom_index !== null) {
                  this.invalidAtomIndices.add(w.atom_index);
                }
              }
            }
            if (this.engine) this.engine.render();
          }).catch(() => {});
        }
      }, 250);
    }
  };

  window.MolValenceWatchdog = MolValenceWatchdog;
})(window);
