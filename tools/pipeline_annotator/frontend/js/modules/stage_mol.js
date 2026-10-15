/**
 * MarkushReco Pipeline Annotator - Stage 2: Molecule Structure Module
 * 核心生命周期协调器：挂载双层画布引擎 (CanvasEngine & MolEditor)、组装工具栏/SMILES/属性栏模块
 */
(function (window) {
  'use strict';

  const PipelineStageMolModule = {
    renderMolStage(data) {
      this.destroyMolEditor();
      const task = this.getCurrentTask();
      let molecules = data.molecules;

      if (!molecules || molecules.length === 0) {
        let defaultImgPath = task?.image_path || '';
        if (this.pipelineMode !== 'mol_only' && this.taskMolecules[task?.id]?.length > 0) {
          defaultImgPath = this.taskMolecules[task?.id][0]?.crop_path || defaultImgPath;
        }
        molecules = [{ mol_id: 'MOL_00', crop_path: defaultImgPath, atoms: [], bonds: [], brackets: [] }];
      } else if (molecules.length === 1 && !molecules[0].crop_path && task?.image_path) {
        molecules[0].crop_path = task.image_path;
      }
      this.selectedMolIndex = Math.min(this.selectedMolIndex, Math.max(0, molecules.length - 1));
      const curMol = molecules[this.selectedMolIndex];
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      const t = (k, f, ef) => (window.MRI18n ? window.MRI18n.t(k, f, ef) : (isEn ? (ef || f) : f));
      let smilesText = curMol?.cxsmiles || curMol?.smiles || ((curMol?.atoms && curMol.atoms.length > 0) ? t('stage.mol.calculating', '计算中...', 'Calculating...') : t('stage.mol.noMol', '无分子结构', 'No molecule structure'));

      const getRoleTag = (m) => {
        const r = m?.role || (m?.is_scaffold ? 'scaffold' : 'general');
        if (r === 'scaffold') return isEn ? '[Scaffold]' : '[骨架]';
        if (r === 'substituent' || r === 'substituent_fragment') return isEn ? '[Substituent]' : '[取代基]';
        return isEn ? '[General]' : '[一般]';
      };
      const curRole = curMol?.role || (curMol?.is_scaffold ? 'scaffold' : 'general');
      const isMolOnly = this.pipelineMode === 'mol_only' || this.currentSession?.mode === 'mol_only';
      const curReview = typeof this.getTaskReviewStatus === 'function' ? this.getTaskReviewStatus(task) : (task?.review_status || 'pending');
      const isLocked = Boolean(curMol?.locked);
      const paletteHtml = window.StageMolToolbar ? window.StageMolToolbar.getPaletteHtml(t) : '';
      const smilesBarHtml = window.StageMolSmiles ? window.StageMolSmiles.getSmilesBarHtml(smilesText, t, Boolean(curMol?._superatomsExpanded), isLocked) : '';
      const cursorSvg = window.MRIcons ? window.MRIcons.get('cursor', { size: 13 }) : '↖';
      const lockSvg = window.MRIcons ? window.MRIcons.get(isLocked ? 'lock' : 'unlock', { size: 13 }) : '';

      const reviewOrLockHtml = isMolOnly ? `<div style="margin-top:8px; padding-top:8px; border-top:1px solid var(--border-color);">
          <div style="font-size:12px; font-weight:700; color:var(--text-main); margin-bottom:6px;" data-i18n="inspector.reviewLabel">${t('inspector.reviewLabel', '图像审核状态')}</div>
          <div class="review-status-group" id="mol-review-status-group">
            <button type="button" class="btn-review-opt ${curReview === 'pending' ? 'active-pending' : ''}" data-review="pending" data-i18n="inspector.reviewPending">${t('inspector.reviewPending', '待审核')}</button>
            <button type="button" class="btn-review-opt ${curReview === 'approved' ? 'active-approved' : ''}" data-review="approved" data-i18n="inspector.reviewApproved">${t('inspector.reviewApproved', '审核通过')}</button>
            <button type="button" class="btn-review-opt ${curReview === 'rejected' ? 'active-rejected' : ''}" data-review="rejected" data-i18n="inspector.reviewRejected">${t('inspector.reviewRejected', '不通过')}</button>
          </div></div>` : `<div style="margin-top:8px; padding-top:8px; border-top:1px solid var(--border-color);">
          <button type="button" id="btn-mol-lock-toggle" class="btn ${isLocked ? 'btn-primary' : 'btn-secondary'} btn-xs btn-block" style="display:flex; align-items:center; justify-content:center; gap:6px;">
            ${lockSvg}<span>${isLocked ? t('stage.mol.unlockMol', '已锁定分子 (点击解锁)') : t('stage.mol.lockMol', '锁定此分子结构')}</span>
          </button></div>`;

      this.el.stageMol.innerHTML = `
        <div class="mol-workbench">
          ${paletteHtml}
          <div class="mol-center-viewport">
            <div class="stage-toolbar">
              <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                <button type="button" class="btn btn-secondary btn-xs" id="btn-back-to-workbench" title="${t('workbench.backToWorkbenchTip', '返回全页标注工作台')}" style="display:flex; align-items:center; gap:4px; font-weight:600; color:var(--text-main);">← ${t('workbench.backToWorkbench', '返回工作台', 'Back to Workbench')}</button>
                <span style="font-weight:700; font-size:13px; display:flex; align-items:center; gap:6px; color:var(--text-main); white-space:nowrap;" data-i18n="stage.mol.title">${t('stage.mol.title', '分子纠错')}</span>
                <div class="mol-selector-wrap" style="display:flex; align-items:center; gap:6px; flex-shrink:0;">
                  <select id="mol-select-dropdown" class="form-select form-select-xs font-mono" style="padding:3px 6px; font-size:12px; font-weight:600; max-width:180px;">
                    ${molecules.map((m, idx) => `<option value="${idx}" ${idx === this.selectedMolIndex ? 'selected' : ''}>${getRoleTag(m)} ${m.mol_id || ('MOL_' + idx)}</option>`).join('')}
                  </select>
                </div>
                <div class="tool-btn-group" role="toolbar" aria-label="${isEn ? 'Molecule Editing Tools' : '分子编辑工具'}">
                  <button class="tool-btn active" data-tool="select" title="${t('stage.mol.toolSelectTip', '指针选择模式 (快捷键: V)')}" data-i18n-title="stage.mol.toolSelectTip"><span class="tool-icon" style="display:inline-flex;align-items:center;">${cursorSvg}</span><span class="tool-label" data-i18n="stage.mol.toolSelect">${t('stage.mol.toolSelect', '选择')}</span><kbd>V</kbd></button>
                  <button class="tool-btn" data-tool="atom" title="${t('stage.mol.toolAtomTip', '添加/修改原子 (快捷键: A)')}" data-i18n-title="stage.mol.toolAtomTip"><span class="tool-icon">A</span><span class="tool-label" data-i18n="stage.mol.toolAtom">${t('stage.mol.toolAtom', '原子')}</span><kbd>A</kbd></button>
                  <button class="tool-btn" data-tool="bond" title="${t('stage.mol.toolBondTip', '连接化学键 (快捷键: B)')}" data-i18n-title="stage.mol.toolBondTip"><span class="tool-icon">╱</span><span class="tool-label" data-i18n="stage.mol.toolBond">${t('stage.mol.toolBond', '连键')}</span><kbd>B</kbd></button>
                  <button class="tool-btn" data-tool="var-pos" id="btn-mol-tool-var-pos" title="${t('stage.mol.toolVarPosTip', '变位虚线 (快捷键: P): 从普通原子引入虚线连接至同环多个候选原子 (共占1条化学价)')}" data-i18n-title="stage.mol.toolVarPosTip"><span class="tool-icon">⤹</span><span class="tool-label" data-i18n="stage.mol.toolVarPos">${t('stage.mol.toolVarPos', '变位虚线')}</span><kbd>P</kbd></button>
                  <button class="tool-btn" data-tool="bracket-left" title="${t('stage.mol.toolBracketLeftTip', '添加左括号 (快捷键: [)')}" data-i18n-title="stage.mol.toolBracketLeftTip"><span class="tool-icon">〔</span><span class="tool-label" data-i18n="stage.mol.toolBracketLeft">${t('stage.mol.toolBracketLeft', '左括号')}</span><kbd>[</kbd></button>
                  <button class="tool-btn" data-tool="bracket-right" title="${t('stage.mol.toolBracketRightTip', '添加右括号 (快捷键: ])')}" data-i18n-title="stage.mol.toolBracketRightTip"><span class="tool-icon">〕</span><span class="tool-label" data-i18n="stage.mol.toolBracketRight">${t('stage.mol.toolBracketRight', '右括号')}</span><kbd>]</kbd></button>
                  <button class="tool-btn" data-tool="bracket-sub" title="${t('stage.mol.toolBracketSubTip', '添加聚合下标 (快捷键: S)')}" data-i18n-title="stage.mol.toolBracketSubTip"><span class="tool-icon">ₓ</span><span class="tool-label" data-i18n="stage.mol.toolBracketSub">${t('stage.mol.toolBracketSub', '下标')}</span><kbd>S</kbd></button>
                </div>
              </div>
            </div>
            ${smilesBarHtml}
            <div class="canvas-container" id="canvas-mol-container" style="flex:1; position:relative; width:100%; height:100%;">
              <canvas id="canvas-mol-bottom" style="position:absolute; inset:0; pointer-events:none;"></canvas>
              <canvas id="canvas-mol-top" style="position:absolute; inset:0; transition:opacity 0.08s ease;"></canvas>
              <div class="pip-minimap-container" id="pip-minimap-container">
                <div class="pip-minimap-header pip-header" id="pip-minimap-header" title="${t('stage.mol.pipTip', '点击折叠/展开缩略图')}" data-i18n-title="stage.mol.pipTip">
                  <span class="pip-title"><span data-i18n="stage.mol.pipTitle">${t('stage.mol.pipTitle', '全图缩略 (PIP)')}</span><span id="pip-minimap-zoom-badge" class="pip-zoom-badge" style="display:none;" title="${t('stage.compound.pipZoomTip', '滚轮缩放 / 拖拽平移 / 双击重置')}">100%</span></span>
                  <button type="button" class="btn-pip-workbench" id="btn-pip-back-workbench" title="${t('workbench.backToWorkbenchTip', '返回全页检测框工作台')}" data-i18n-title="workbench.backToWorkbenchTip" data-i18n="workbench.pipBackBtn">${t('workbench.pipBackBtn', '全页')}</button>
                  <span id="pip-minimap-arrow" class="pip-arrow">▼</span>
                </div>
                <div class="pip-minimap-body" id="pip-minimap-body">
                  <canvas id="pip-minimap-canvas" width="220" height="150"></canvas>
                  <div class="pip-resize-handle" id="pip-resize-handle" title="${t('stage.mol.pipResizeTip', '按住拖拽调整大小')}" data-i18n-title="stage.mol.pipResizeTip">⤢</div>
                </div>
              </div>
              <div class="shortcuts-banner shortcuts-banner-minimal">
                <span><kbd>Alt</kbd> <span data-i18n="shortcuts.mol.peek">${t('shortcuts.mol.peek', '透视底图')}</span></span>
                <span><kbd>H</kbd> <span data-i18n="stage.mol.toolDiff">${t('stage.mol.toolDiff', '留痕着色')}</span></span>
                <span><kbd>Space+Drag</kbd> <span data-i18n="shortcuts.mol.pan">${t('shortcuts.mol.pan', '平移画布')}</span></span>
                <span><kbd>Wheel</kbd> <span data-i18n="shortcuts.mol.zoom">${t('shortcuts.mol.zoom', '缩放')}</span></span>
                <span><kbd>P</kbd> <span data-i18n="stage.mol.toolVarPos">${t('stage.mol.toolVarPos', '变位虚线')}</span></span>
                <span><kbd>Ctrl+Z</kbd> <span data-i18n="shortcuts.mol.undo">${t('shortcuts.mol.undo', '撤销')}</span></span>
              </div>
            </div>
          </div>
        </div>
      `;

      const sidebarCards = document.getElementById('sidebar-inspector-cards');
      if (sidebarCards) {
        sidebarCards.innerHTML = `
          <div class="inspector-card" id="mol-inspector-card">
            <div class="card-header">
              <span class="dock-header-title" data-i18n="stage.mol.inspectorTitle">${t('stage.mol.inspectorTitle', '选中项属性')}</span>
              <span id="mol-sel-badge" class="brand-badge" style="background:var(--bg-input); color:var(--text-muted); border:1px solid var(--border-color); margin-left:6px;" data-i18n="inspector.unselectedBadge">${t('inspector.unselectedBadge', '未选')}</span>
            </div>
            <div class="card-body" id="mol-sel-body">
              <div style="font-size:12px; color:var(--text-muted); text-align:center; padding:16px 0;" data-i18n="inspector.clickTip">${t('inspector.clickTip', '在画布上点击原子、化学键或括号进行编辑修改。')}</div>
            </div>
          </div>
          <div class="inspector-card" id="mol-overview-card">
            <div class="card-header"><span class="dock-header-title" data-i18n="stage.mol.overviewTitle">${t('stage.mol.overviewTitle', '分子概览')}</span></div>
            <div class="card-body">
              <div class="info-row"><span class="info-label" data-i18n="stage.mol.infoMolId">${t('stage.mol.infoMolId', '分子编号:')}</span><span class="info-val font-mono" id="mol-info-id">${molecules[this.selectedMolIndex]?.mol_id || 'MOL_00'}</span></div>
              <div class="info-row"><span class="info-label" data-i18n="stage.mol.infoMolRole">${t('stage.mol.infoMolRole', '结构角色:')}</span>
                <select id="mol-role-select" class="form-select form-select-xs" style="padding:2px 4px; font-size:12px; max-width:160px;" ${isLocked ? 'disabled' : ''}>
                  <option value="scaffold" ${curRole === 'scaffold' ? 'selected' : ''}>${isEn ? 'Scaffold Core' : '母核骨架 (Scaffold)'}</option>
                  <option value="substituent" ${(curRole === 'substituent' || curRole === 'substituent_fragment') ? 'selected' : ''}>${isEn ? 'Substituent Fragment' : '取代基结构 (Substituent)'}</option>
                  <option value="general" ${curRole === 'general' ? 'selected' : ''}>${isEn ? 'General Compound' : '一般结构 (General)'}</option>
                </select>
              </div>
              <div class="info-row"><span class="info-label" data-i18n="stage.mol.infoAtoms">${t('stage.mol.infoAtoms', '原子总数:')}</span><span class="info-val font-mono" id="mol-info-atoms">${(molecules[this.selectedMolIndex]?.atoms || []).length}</span></div>
              <div class="info-row"><span class="info-label" data-i18n="stage.mol.infoBonds">${t('stage.mol.infoBonds', '化学键数:')}</span><span class="info-val font-mono" id="mol-info-bonds">${(molecules[this.selectedMolIndex]?.bonds || []).length}</span></div>
              <div class="info-row"><span class="info-label" data-i18n="stage.mol.infoPvs">${t('stage.mol.infoPvs', '可变位置基团:')}</span><span class="info-val font-mono" id="mol-info-pvs" style="color:var(--text-main); font-weight:600;">${(molecules[this.selectedMolIndex]?.position_variations || []).length} ${isEn ? 'groups' : '组'}</span></div>
              ${reviewOrLockHtml}
            </div>
          </div>
        `;
      }

      if (this.el.sidebarRight) {
        this.el.sidebarRight.style.display = 'flex';
        this.el.sidebarRight.classList.toggle('collapsed', this.isRightSidebarCollapsed);
        const sashMain = document.getElementById('ide-split-sash-main');
        if (sashMain) sashMain.style.display = this.isRightSidebarCollapsed ? 'none' : 'block';
      }
      document.getElementById('btn-pip-back-workbench')?.addEventListener('click', (e) => { e.stopPropagation(); window.UnifiedWorkbench?.returnToWorkbench(this); });
      document.getElementById('btn-back-to-workbench')?.addEventListener('click', () => window.UnifiedWorkbench?.returnToWorkbench(this));
      document.getElementById('mol-select-dropdown')?.addEventListener('change', (e) => this.selectMolecule(parseInt(e.target.value, 10), molecules));
      document.getElementById('mol-role-select')?.addEventListener('change', (e) => {
        const activeMol = (molecules || [])[this.selectedMolIndex];
        if (!activeMol || activeMol.locked) return;
        const val = e.target.value;
        activeMol.role = val;
        activeMol.is_scaffold = (val === 'scaffold');
        activeMol.is_confirmed = true;
        const opt = document.querySelector(`#mol-select-dropdown option[value="${this.selectedMolIndex}"]`);
        if (opt) opt.textContent = `${getRoleTag(activeMol)} ${activeMol.mol_id || ('MOL_' + this.selectedMolIndex)}`;
        this.updatePipMinimap(molecules);
        const toastMap = isEn ? {
          scaffold: 'Marked as Scaffold Core',
          substituent: 'Marked as Substituent Fragment',
          general: 'Marked as General Compound'
        } : {
          scaffold: '已标记为母核骨架 (通式母体)',
          substituent: '已标记为取代基结构 (连接位点)',
          general: '已标记为一般化合物结构 (独立分子)'
        };
        this.showToast?.(toastMap[val] || (isEn ? 'Structure role updated' : '结构角色已更新'), 'info', 1200);
      });
      document.querySelectorAll('#mol-review-status-group [data-review]').forEach(btn => {
        btn.addEventListener('click', async () => {
          const nextRev = btn.getAttribute('data-review');
          if (typeof this.updateTaskReviewStatus === 'function') await this.updateTaskReviewStatus(nextRev);
          document.querySelectorAll('#mol-review-status-group [data-review]').forEach(b => {
            b.className = `btn-review-opt ${b.getAttribute('data-review') === nextRev ? 'active-' + nextRev : ''}`;
          });
        });
      });
      document.getElementById('btn-mol-lock-toggle')?.addEventListener('click', () => this.toggleCurrentMolLock(molecules));

      if (window.StageMolToolbar) window.StageMolToolbar.bindToolbarEvents(this.el.stageMol, this, curMol);
      if (window.StageMolSmiles) window.StageMolSmiles.bindSmilesEvents(this.el.stageMol, this);

      const btnDiff = document.getElementById('btn-toggle-diff-highlight');
      if (btnDiff) {
        btnDiff.classList.toggle('active', !!this.molEditor?.diffHighlightEnabled);
        btnDiff.addEventListener('click', () => {
          if (!this.molEditor) return;
          this.molEditor.diffHighlightEnabled = !this.molEditor.diffHighlightEnabled;
          btnDiff.classList.toggle('active', this.molEditor.diffHighlightEnabled);
          this.canvasEngine?.renderTop();
          this.showToast(this.molEditor.diffHighlightEnabled ? t('toast.diffHighlightOn', '已开启留痕着色') : t('toast.diffHighlightOff', '已关闭留痕着色'), 'info', 1500);
        });
      }

      const btnToggleFull = document.getElementById('btn-mol-toggle-full-img');
      if (btnToggleFull) {
        btnToggleFull.classList.toggle('active', this.molBgMode === 'full');
        btnToggleFull.addEventListener('click', () => this.toggleMolBackgroundImage());
      }

      this._initPeekHandlers();
      this._initPipContainer(molecules);
      if (window.InspectorDockManager) window.InspectorDockManager.init('stage_mol');
      this.loadMoleculeIntoEditor(curMol);
      this.updatePipMinimap(molecules);
      this.updateBreadcrumbs?.();
      if (window.MRI18n) window.MRI18n.applyTranslations(this.el?.stageMol || document);
    },

    _initPeekHandlers() {
      const topCanvas = document.getElementById('canvas-mol-top');
      const btnPeek = document.getElementById('btn-peek-original');
      let isPeeking = false;

      const setPeekState = (peeking) => {
        if (isPeeking === peeking) return;
        isPeeking = peeking;
        if (topCanvas) { topCanvas.style.opacity = peeking ? '0' : '1'; topCanvas.style.pointerEvents = peeking ? 'none' : ''; }
        if (btnPeek) btnPeek.classList.toggle('active', peeking);
        this.canvasEngine?.setPeeking?.(peeking);
      };

      if (!this._peekKeydownHandler) {
        this._peekKeydownHandler = (e) => { if (this.currentStage === 'mol' && e.key === 'Alt') { e.preventDefault(); setPeekState(true); } };
        this._peekKeyupHandler = (e) => { if (e.key === 'Alt') setPeekState(false); };
        this._peekBlurHandler = () => setPeekState(false);
        window.addEventListener('keydown', this._peekKeydownHandler);
        window.addEventListener('keyup', this._peekKeyupHandler);
        window.addEventListener('blur', this._peekBlurHandler);
      }
      if (btnPeek) {
        ['mousedown', 'touchstart'].forEach(ev => btnPeek.addEventListener(ev, (e) => { e.preventDefault(); setPeekState(true); }, { passive: false }));
        ['mouseup', 'mouseleave', 'touchend', 'touchcancel'].forEach(ev => btnPeek.addEventListener(ev, () => setPeekState(false)));
      }
    },

    _initPipContainer(molecules) {
      if (typeof this.initStage2PipMinimap === 'function') {
        this.initStage2PipMinimap(molecules);
      }
    },

    initMolEditor() {
      const bottomCanvas = document.getElementById('canvas-mol-bottom');
      const topCanvas = document.getElementById('canvas-mol-top');
      if (!bottomCanvas || !topCanvas) return;
      if (this.canvasEngine || this.molEditor) this.destroyMolEditor();

      this.canvasEngine = new CanvasEngine(bottomCanvas, topCanvas, (ctx, scale) => {
        if (this.molEditor) this.molEditor.render(ctx, scale);
      });

      this.molEditor = new MolEditor(
        this.canvasEngine,
        () => {
          const mol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
          if (mol) this.updateMolSelectionInspector(mol);
        },
        () => {
          const mol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
          if (!mol) return;
          const curData = this.molEditor.getData();
          mol.atoms = curData.atoms; mol.bonds = curData.bonds; mol.brackets = curData.brackets;
          mol.position_variations = curData.position_variations || mol.position_variations || [];

          const infoAtoms = document.getElementById('mol-info-atoms');
          const infoBonds = document.getElementById('mol-info-bonds');
          const infoPvs = document.getElementById('mol-info-pvs');
          const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
          if (infoAtoms) infoAtoms.textContent = (mol.atoms || []).length;
          if (infoBonds) infoBonds.textContent = (mol.bonds || []).length;
          if (infoPvs) infoPvs.textContent = (mol.position_variations || []).length + (isEn ? ' groups' : ' 组');

          if (window.API?.calcSmiles) {
            window.API.calcSmiles(curData.atoms, curData.bonds, curData.brackets, curData.position_variations).then((res) => {
              mol.cxsmiles = res.cxsmiles; mol.smiles = res.smiles;
              const preview = document.getElementById('mol-smiles-preview');
              if (preview) {
                preview.textContent = res.cxsmiles || res.smiles || (isEn ? 'None' : '无');
                preview.classList.remove('highlight-flash');
                void preview.offsetWidth;
                preview.classList.add('highlight-flash');
              }
            }).catch(() => {});
          }
        }
      );
      this.molEditor.onReocrAtomPatch = (bbox, center) => this.reocrAtomPatch(bbox, center);
      this.molEditor.onReIdentifyRoi = (localBox) => this.handleMolRoiReidentify(localBox);
    },

    loadMoleculeIntoEditor(mol) {
      if (!mol) return;
      if (!this.canvasEngine || !this.molEditor) this.initMolEditor();
      if (!this.canvasEngine || !this.molEditor) return;

      this.molEditor.setData(mol);
      this._applyMolLockUIState(Boolean(mol?.locked));
      this.syncSuperatomToggleBtn?.(mol);
      this.updateMolSelectionInspector(mol);
      if (this.canvasEngine) this.canvasEngine.renderTop();

      const isMolOnly = this.pipelineMode === 'mol_only' || this.currentSession?.mode === 'mol_only';
      const taskImg = this.getCurrentTask()?.image_path;
      const hasDedicatedCrop = Boolean(mol.crop_path && mol.crop_path !== taskImg);
      let cropPath = (isMolOnly || this.molBgMode === 'full' || !hasDedicatedCrop) ? (taskImg || mol.crop_path) : mol.crop_path;
      if (!cropPath && mol.crop_path) cropPath = mol.crop_path;
      if (cropPath) {
        const cropUrl = window.API ? window.API.getImageUrl(cropPath) : cropPath;
        const img = new Image();
        img.onload = () => {
          if (!this.canvasEngine) return;
          const bbox = mol.crop_box || mol.bbox;
          const isValidBbox = Array.isArray(bbox) && bbox.length >= 4 && (bbox[2] - bbox[0] > 16) && (bbox[3] - bbox[1] > 16);
          if (!isMolOnly && !hasDedicatedCrop && this.molBgMode !== 'full' && isValidBbox) {
            const x1 = Math.max(0, Math.round(bbox[0])), y1 = Math.max(0, Math.round(bbox[1]));
            const cw = Math.round(bbox[2] - bbox[0]), ch = Math.round(bbox[3] - bbox[1]);
            const off = document.createElement('canvas');
            off.width = cw; off.height = ch;
            off.getContext('2d')?.drawImage(img, x1, y1, cw, ch, 0, 0, cw, ch);
            this.canvasEngine.setImage(off, [cw, ch]);
            return;
          }
          this.canvasEngine.setImage(img, [img.naturalWidth || 400, img.naturalHeight || 300]);
        };
        img.src = cropUrl;
      }
    },

    destroyMolEditor() {
      if (this.molEditor) {
        try { if (typeof this.molEditor.destroy === 'function') this.molEditor.destroy(); } catch (_) {}
        this.molEditor = null;
      }
      if (this.canvasEngine) {
        try { if (typeof this.canvasEngine.destroy === 'function') this.canvasEngine.destroy(); } catch (_) {}
        this.canvasEngine = null;
      }
      document.getElementById('mol-roi-confirm-card')?.remove();
    },

    _applyMolLockUIState(isLocked) {
      if (this.molEditor) {
        this.molEditor.locked = isLocked;
        if (isLocked && this.molEditor.activeTool !== 'select') this.setMolTool?.('select');
      }
      const roleSel = document.getElementById('mol-role-select');
      if (roleSel) roleSel.disabled = isLocked;
      const stageEl = this.el?.stageMol;
      if (stageEl) {
        stageEl.querySelectorAll('.mol-palette-left button, .mol-palette-left input').forEach(el => { el.disabled = isLocked; });
        stageEl.querySelectorAll('.tool-btn[data-tool]').forEach(btn => { if (btn.dataset.tool !== 'select') btn.disabled = isLocked; });
      }
      const saBtn = document.getElementById('btn-toggle-superatoms');
      if (saBtn) saBtn.disabled = isLocked;
    },

    _syncMolLockButton(mol) {
      const btn = document.getElementById('btn-mol-lock-toggle');
      if (!btn) return;
      const t = (k, f) => (window.MRI18n ? window.MRI18n.t(k, f) : (f || k));
      const isLocked = Boolean(mol?.locked);
      btn.className = `btn ${isLocked ? 'btn-primary' : 'btn-secondary'} btn-xs btn-block`;
      const lockSvg = window.MRIcons ? window.MRIcons.get(isLocked ? 'lock' : 'unlock', { size: 13 }) : '';
      btn.innerHTML = `${lockSvg}<span>${isLocked ? t('stage.mol.unlockMol', '已锁定分子 (点击解锁)') : t('stage.mol.lockMol', '锁定此分子结构')}</span>`;
    },

    async toggleCurrentMolLock(molecules) {
      const mols = molecules || this.currentStageData?.molecules || [];
      const curMol = mols[this.selectedMolIndex];
      if (!curMol) return;
      if (this.molEditor) {
        const savedRole = curMol.role, savedIsScaffold = curMol.is_scaffold;
        Object.assign(curMol, this.molEditor.getData());
        if (savedRole) curMol.role = savedRole;
        if (savedIsScaffold !== undefined) curMol.is_scaffold = savedIsScaffold;
      }
      const nextLocked = window.UnifiedWorkbench?.setEntityLock
        ? window.UnifiedWorkbench.setEntityLock(this, curMol)
        : (!curMol.locked);
      curMol.locked = nextLocked;
      curMol.is_confirmed = true;
      this._syncMolLockButton(curMol);
      this._applyMolLockUIState(nextLocked);
      this.updateMolSelectionInspector(curMol);
      const task = this.getCurrentTask?.();
      if (task && window.API?.confirmStage) {
        try {
          if (!this.stageData) this.stageData = {};
          this.stageData.mol = { molecules: mols };
          this.taskMolecules[task.id] = mols;
          await window.API.confirmStage(task.id, 'mol', { molecules: mols });
          if (Array.isArray(this.stageData?.doc?.regions)) await window.API.confirmStage(task.id, 'doc', { regions: this.stageData.doc.regions }).catch(() => {});
          this.updateTaskPill?.(task.id, 'mol', 'confirmed');
        } catch (err) { console.warn('Auto-save on molecule lock failed:', err); }
      }
      const t = (k, f) => (window.MRI18n ? window.MRI18n.t(k, f) : (f || k));
      this.showToast?.(nextLocked ? t('stage.mol.toastLocked', '已锁定当前分子结构并自动保存') : t('stage.mol.toastUnlocked', '已解锁当前分子结构并自动保存'), 'success', 1500);
    },

    selectMolecule(idx, molecules) {
      if (this.molEditor && (molecules || [])[this.selectedMolIndex]) {
        const oldMol = molecules[this.selectedMolIndex];
        const savedRole = oldMol.role, savedIsScaffold = oldMol.is_scaffold, savedLocked = oldMol.locked;
        Object.assign(oldMol, this.molEditor.getData());
        if (savedRole) oldMol.role = savedRole;
        if (savedIsScaffold !== undefined) oldMol.is_scaffold = savedIsScaffold;
        if (savedLocked !== undefined) oldMol.locked = savedLocked;
      }
      this.selectedMolIndex = idx;
      const curMol = (molecules || [])[idx];
      const molDropdown = document.getElementById('mol-select-dropdown');
      if (molDropdown) molDropdown.value = idx;
      const molInfoId = document.getElementById('mol-info-id');
      if (molInfoId) molInfoId.textContent = curMol?.mol_id || `MOL_${idx}`;
      const r = curMol?.role || (curMol?.is_scaffold ? 'scaffold' : 'general');
      const roleSel = document.getElementById('mol-role-select');
      if (roleSel) roleSel.value = (r === 'substituent_fragment') ? 'substituent' : r;
      this._syncMolLockButton(curMol);
      this.loadMoleculeIntoEditor(curMol);
      this.updatePipMinimap(molecules);
      this.updateBreadcrumbs?.();
    },

    toggleMolBackgroundImage() {
      const isMolOnly = this.pipelineMode === 'mol_only' || this.currentSession?.mode === 'mol_only';
      const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
      if (isMolOnly) { this.showToast(isEn ? 'Single molecule mode always shows original crop background' : '单分子模式已始终显示原始切片底图', 'info', 1500); return; }
      this.molBgMode = (this.molBgMode === 'full') ? 'crop' : 'full';
      const btn = document.getElementById('btn-mol-toggle-full-img');
      if (btn) btn.classList.toggle('active', this.molBgMode === 'full');
      const curMol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
      this.loadMoleculeIntoEditor(curMol);
      const t = (k, f) => (window.MRI18n ? window.MRI18n.t(k, f) : (f || k));
      this.showToast(this.molBgMode === 'full' ? t('toast.sepSwitchedOrig', '已切换至全图底图') : t('toast.sepSwitchedDoc', '已切换至分子切片'), 'info', 1500);
    },

    handleMolRoiReidentify(localBox) {
      if (!localBox || localBox.length < 4) return;
      const t = (k, f) => (window.MRI18n ? window.MRI18n.t(k, f) : (f || k));
      const curMol = (this.currentStageData?.molecules || [])[this.selectedMolIndex];
      const isFull = this.molBgMode === 'full' || !curMol?.bbox || curMol.bbox.length < 4;
      const [bx1, by1] = isFull ? [0, 0] : curMol.bbox;
      const ox1 = Math.round(bx1 + Math.min(localBox[0], localBox[2])), oy1 = Math.round(by1 + Math.min(localBox[1], localBox[3]));
      const ox2 = Math.round(bx1 + Math.max(localBox[0], localBox[2])), oy2 = Math.round(by1 + Math.max(localBox[1], localBox[3]));
      if (ox2 - ox1 < 8 || oy2 - oy1 < 8) return;
      const crop_box = [ox1, oy1, ox2, oy2];
      document.getElementById('mol-roi-confirm-card')?.remove();
      const card = document.createElement('div');
      card.id = 'mol-roi-confirm-card';
      card.className = 'mol-roi-confirm-card';
      card.innerHTML = `<div class="roi-confirm-header"><span data-i18n="stage.mol.roiConfirmTitle">${t('stage.mol.roiConfirmTitle', '选区分子重识 (ROI)')}</span><span class="roi-confirm-coords font-mono">[${crop_box.join(', ')}]</span></div><label style="display:flex; align-items:center; gap:6px; font-size:11px; margin-top:4px; cursor:pointer; color:var(--text-main);"><input type="checkbox" id="roi-chk-as-new" style="cursor:pointer;"><span data-i18n="stage.mol.roiAsNewMol">${t('stage.mol.roiAsNewMol', '作为新分子添加 (不覆盖当前)')}</span></label><div style="display:flex; justify-content:flex-end; gap:6px; margin-top:8px;"><button type="button" class="btn btn-xs btn-secondary" id="btn-roi-cancel" data-i18n="common.cancel">${t('common.cancel', '取消')}</button><button type="button" class="btn btn-xs btn-primary" id="btn-roi-submit" data-i18n="stage.mol.roiSubmit">${t('stage.mol.roiSubmit', '开始推理')}</button></div>`;
      const viewport = document.querySelector('.mol-center-viewport .canvas-container') || this.el.stageMol;
      viewport.appendChild(card);
      const cleanup = () => { card.remove(); window.removeEventListener('keydown', onKey); };
      const doSubmit = () => { const asNew = card.querySelector('#roi-chk-as-new')?.checked || false; cleanup(); this.executeMolRoiReidentify(crop_box, asNew ? null : this.selectedMolIndex); };
      const onKey = (e) => { if (e.key === 'Enter') { e.preventDefault(); doSubmit(); } else if (e.key === 'Escape') { e.preventDefault(); cleanup(); } };
      card.querySelector('#btn-roi-cancel')?.addEventListener('click', cleanup);
      card.querySelector('#btn-roi-submit')?.addEventListener('click', doSubmit);
      window.addEventListener('keydown', onKey);
    },

    async executeMolRoiReidentify(crop_box, targetMolIndex) {
      const t = (k, f) => (window.MRI18n ? window.MRI18n.t(k, f) : (f || k));
      const task = this.getCurrentTask();
      if (!task) return;
      this.showToast(t('stage.mol.roiStarting', '正在对选定区域执行分子结构推理识别...'), 'info', 2500);
      try {
        const res = await window.API.reRecognizeMolRoi(task.id, crop_box, targetMolIndex);
        const newMol = res?.molecule || res;
        const isEn = window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        if (!res || (res.status && res.status !== 'success') || !newMol || !newMol.atoms) {
          throw new Error(res?.error || res?.detail || (isEn ? 'Failed to recognize valid molecule' : '未识别出有效分子'));
        }
        if (!this.currentStageData) this.currentStageData = { molecules: [] };
        if (!this.currentStageData.molecules) this.currentStageData.molecules = [];
        const mols = this.currentStageData.molecules;
        let finalIdx = res.mol_index !== undefined ? res.mol_index : targetMolIndex;
        if (finalIdx !== null && finalIdx >= 0 && finalIdx < mols.length) mols[finalIdx] = newMol;
        else { mols.push(newMol); finalIdx = mols.length - 1; }
        if (this.taskMolecules) this.taskMolecules[task.id] = mols;
        this.selectedMolIndex = finalIdx;
        this.renderMolStage(this.currentStageData);
        this.showToast(t('stage.mol.roiSuccess', '选区重识成功！已更新分子结构'), 'success', 2500);
      } catch (err) {
        this.showToast(`${t('stage.mol.roiFailed', '选区重识失败:')} ${err.message || err}`, 'error', 3500);
      }
    }
  };

  if (window.StageMolToolbar) Object.assign(PipelineStageMolModule, window.StageMolToolbar);
  if (window.StageMolSmiles) Object.assign(PipelineStageMolModule, window.StageMolSmiles);
  if (window.StageMolInspector) Object.assign(PipelineStageMolModule, window.StageMolInspector);
  if (window.StageMolMinimap) Object.assign(PipelineStageMolModule, window.StageMolMinimap);
  if (window.StageMolTriage) Object.assign(PipelineStageMolModule, window.StageMolTriage);

  window.PipelineStageMolModule = PipelineStageMolModule;
})(window);
