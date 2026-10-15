/**
 * MarkushReco Pipeline Annotator - Stage 4: Compound Minimap Integration
 * Directly reuses the shared PipMinimap core engine for full-page overview,
 * mouse wheel zooming (1.0x - 10.0x), drag-to-pan, and bidirectional card synchronization.
 * Strictly <= 500 lines rule compliant.
 */
(function (window) {
  'use strict';

  const StageCompoundMap = {
    _pipEngine: null,
    _activeMolId: null,

    init(compoundData, task) {
      // Remove any legacy misplaced floating minimap on document.body
      const legacyPip = document.body.querySelector(':scope > #compound-pip-container');
      if (legacyPip && !legacyPip.closest('#sidebar-inspector-cards')) legacyPip.remove();

      const allTaskMols = window.PipelineApp?.taskMolecules?.[task?.id] || compoundData?.molecules || [];

      this._pipEngine = new window.PipMinimap({
        containerId: 'compound-pip-container',
        headerId: 'compound-pip-header',
        arrowId: 'compound-pip-arrow',
        bodyId: 'compound-pip-body',
        canvasId: 'compound-pip-canvas',
        resizerId: 'compound-pip-resize-handle',
        zoomBadgeId: 'compound-pip-zoom-badge',
        getImageUrl: () => {
          const curTask = task || (window.app?.getCurrentTask ? window.app.getCurrentTask() : null);
          const imgPath = curTask?.image_path || curTask?.doc_image_path;
          return (imgPath && window.API) ? window.API.getImageUrl(imgPath) : (imgPath || '');
        },
        getItems: () => {
          const items = [];
          // 1. Markush scaffolds
          (compoundData?.markush_systems || []).forEach(ms => {
            items.push({
              id: ms.scaffold_id,
              mol_id: ms.scaffold_id,
              label: ms.scaffold_id,
              name: ms.name || ms.scaffold_id,
              bbox: ms.bbox || [0, 0, 0, 0],
              role: 'scaffold',
              type: 'markush'
            });
          });
          // 2. Discrete compounds
          (compoundData?.discrete_compounds || []).forEach(c => {
            items.push({
              id: c.id,
              mol_id: c.id,
              label: c.id,
              name: c.label || c.name || c.id,
              bbox: c.bbox || [0, 0, 0, 0],
              role: 'general',
              type: 'discrete'
            });
          });
          // 3. Fallback bbox resolution
          items.forEach(it => {
            if (!it.bbox || it.bbox.length < 4 || (it.bbox[0] === 0 && it.bbox[2] === 0)) {
              const matched = allTaskMols.find(m => (m.mol_id === it.id || m.id === it.id));
              if (matched?.bbox?.length === 4) it.bbox = matched.bbox;
            }
          });
          return items;
        },
        getActiveId: () => this._activeMolId,
        onSelect: (item) => {
          this.focusMol(item.id, true);
        }
      });

      this._pipEngine.bindEvents();
      if (window.InspectorDockManager) {
        window.InspectorDockManager.init('stage_compound');
      }
      setTimeout(() => {
        if (this._pipEngine) this._pipEngine.render();
      }, 50);
    },

    focusMol(molId, scrollIntoView = true) {
      this._activeMolId = molId;

      if (this._pipEngine) {
        const items = this._pipEngine.options.getItems();
        const target = items.find(it => it.id === molId);
        if (target?.bbox?.length === 4) {
          this._pipEngine.centerOnBbox(target.bbox);
        } else {
          this._pipEngine.render();
        }
      }

      if (scrollIntoView) {
        const card = document.getElementById('compound-card-' + molId);
        if (card) {
          card.scrollIntoView({ behavior: 'smooth', block: 'center' });
          card.style.transition = 'box-shadow 0.3s ease, border-color 0.3s ease';
          card.style.borderColor = '#06b6d4';
          card.style.boxShadow = '0 0 20px rgba(6, 182, 212, 0.6)';
          setTimeout(() => {
            card.style.borderColor = '';
            card.style.boxShadow = '';
          }, 2500);
        }
      }
    }
  };

  window.StageCompoundMap = StageCompoundMap;
})(window);
