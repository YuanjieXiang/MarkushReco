/**
 * MarkushReco - Chemical & Scientific Vector Iconography System
 * Standardized SVG icons replacing all raw emojis with industrial-grade UI visuals.
 */

(function (window) {
  'use strict';

  const SVG_DEFS = {
    // Basic navigation & actions
    plus: '<path d="M12 5v14M5 12h14"/>',
    plusSquare: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M12 8v8M8 12h8"/>',
    minus: '<path d="M5 12h14"/>',
    clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    folder: '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 8 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
    folderOpen: '<path d="m6 14 1.5-6.5A2 2 0 0 1 9.4 6H20a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.6 1.9H18"/>',
    folderSearch: '<path d="M11 20H4a2 2 0 0 1-2-2V5c0-1.1.9-2 2-2h3.93a2 2 0 0 1 1.66.9l.82 1.2a2 2 0 0 0 1.66.9H20a2 2 0 0 1 2 2v2"/><circle cx="17" cy="17" r="3"/><path d="m21 21-1.9-1.9"/>',
    save: '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7"/><path d="M7 3v4a1 1 0 0 0 1 1h7"/>',
    download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>',
    upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" x2="12" y1="3" y2="15"/>',
    logOut: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" x2="21" y1="12" y2="12"/><line x1="9" x2="21" y1="12" y2="12"/>',
    undo: '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/>',
    redo: '<path d="M21 7v6h-6"/><path d="M3 17a9 9 0 0 1 9-9 9 9 0 0 1 6 2.3l3 2.7"/>',
    trash: '<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" x2="10" y1="11" y2="17"/><line x1="14" x2="14" y1="11" y2="17"/>',
    refresh: '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M3 21v-5h5"/>',
    search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    target: '<circle cx="12" cy="12" r="10"/><line x1="22" x2="18" y1="12" y2="12"/><line x1="6" x2="2" y1="12" y2="12"/><line x1="12" x2="12" y1="6" y2="2"/><line x1="12" x2="12" y1="22" y2="18"/>',
    fit: '<polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><polyline points="21 15 21 21 15 21"/><polyline points="3 9 3 3 9 3"/>',
    actualSize: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M8 10v4M12 10v4M16 10v4"/>',
    chevronLeft: '<path d="m15 18-6-6 6-6"/>',
    chevronRight: '<path d="m9 18 6-6-6-6"/>',
    chevronDown: '<path d="m6 9 6 6 6-6"/>',
    chevronUp: '<path d="m18 15-6-6-6 6"/>',
    theme: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
    zap: '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
    keyboard: '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="M6 8h.01M10 8h.01M14 8h.01M18 8h.01M8 12h.01M12 12h.01M16 12h.01M7 16h10"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    checkCircle: '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
    checkCheck: '<path d="m18 6-9 9-4-4"/><path d="m22 10-9 9-2-2"/>',
    checkSquare: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="m9 12 2 2 4-4"/>',
    square: '<rect width="18" height="18" x="3" y="3" rx="2"/>',
    xSquare: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="m15 9-6 6M9 9l6 6"/>',
    close: '<path d="m18 6-12 12M6 6l12 12"/>',
    xCircle: '<circle cx="12" cy="12" r="10"/><path d="m15 9-6 6M9 9l6 6"/>',
    alertTriangle: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" x2="12" y1="9" y2="13"/><line x1="12" x2="12.01" y1="17" y2="17"/>',
    alertCircle: '<circle cx="12" cy="12" r="10"/><line x1="12" x2="12" y1="8" y2="12"/><line x1="12" x2="12.01" y1="16" y2="16"/>',
    rocket: '<path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z"/><path d="m12 15-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/><path d="M9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0"/><path d="M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"/>',
    play: '<polygon points="6 3 20 12 6 21 6 3"/>',
    compass: '<circle cx="12" cy="12" r="10"/><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/>',

    // Scientific & Chemistry Specific Icons
    flask: '<path d="M10 2v7.31L4.14 20a2 2 0 0 0 1.72 3h12.28a2 2 0 0 0 1.72-3L14 9.31V2"/><path d="M8.5 2h7M7 16h10"/>',
    atom: '<circle cx="12" cy="12" r="1.5" fill="currentColor"/><ellipse cx="12" cy="12" rx="9.5" ry="3.8" transform="rotate(30 12 12)"/><ellipse cx="12" cy="12" rx="9.5" ry="3.8" transform="rotate(90 12 12)"/><ellipse cx="12" cy="12" rx="9.5" ry="3.8" transform="rotate(150 12 12)"/>',
    molecule: '<polygon points="12 3 19.5 7.5 19.5 16.5 12 21 4.5 16.5 4.5 7.5"/><circle cx="12" cy="12" r="4.2" stroke-dasharray="2,2"/><circle cx="12" cy="3" r="1.5" fill="currentColor"/><circle cx="19.5" cy="7.5" r="1.5" fill="currentColor"/><circle cx="19.5" cy="16.5" r="1.5" fill="currentColor"/><circle cx="12" cy="21" r="1.5" fill="currentColor"/><circle cx="4.5" cy="16.5" r="1.5" fill="currentColor"/><circle cx="4.5" cy="7.5" r="1.5" fill="currentColor"/>',
    markush: '<polygon points="9 6.5 15 3 21 6.5 21 13.5 15 17 9 13.5"/><line x1="21" y1="10" x2="25" y2="10" stroke-dasharray="1.5,1.5"/><circle cx="26" cy="10" r="1.5" fill="currentColor"/><line x1="15" y1="17" x2="15" y2="21" stroke-dasharray="1.5,1.5"/><circle cx="15" cy="21.5" r="1.5" fill="currentColor"/><line x1="9" y1="10" x2="5" y2="10" stroke-dasharray="1.5,1.5"/><circle cx="4" cy="10" r="1.5" fill="currentColor"/>',
    microscope: '<path d="M6 18h8"/><path d="M3 22h18"/><path d="m14 22 3-3-3-3"/><path d="M9 14h2"/><path d="M9 12a2 2 0 0 1-2-2V6h6v4a2 2 0 0 1-2 2Z"/><path d="m12 6 1-4H9l1 4"/>',
    bondSingle: '<line x1="4" y1="12" x2="20" y2="12" stroke-width="2.5"/>',
    bondWedge: '<polygon points="3 14 21 8 21 16" fill="currentColor"/>',
    varPos: '<circle cx="6" cy="12" r="2" fill="currentColor"/><path d="M8 12h3M11 12l5-6M11 12l5 6" stroke-dasharray="2,2"/><circle cx="18" cy="6" r="2"/><circle cx="18" cy="18" r="2"/>',

    // Document, Editor & Layout Icons
    scissors: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><line x1="20" x2="8.12" y1="4" y2="15.88"/><line x1="14.47" x2="20" y1="14.48" y2="20"/><line x1="8.12" x2="10.5" y1="8.12" y2="10.5"/>',
    crop: '<path d="M6 2v14a2 2 0 0 0 2 2h14"/><path d="M18 22V8a2 2 0 0 0-2-2H2"/>',
    fileText: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><polyline points="14 2 14 8 20 8"/><line x1="16" x2="8" y1="13" y2="13"/><line x1="16" x2="8" y1="17" y2="17"/><line x1="10" x2="8" y1="9" y2="9"/>',
    fileImage: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><polyline points="14 2 14 8 20 8"/><circle cx="10" cy="13" r="2"/><path d="m20 17-3.5-3.5a2 2 0 0 0-2.83 0L7 20"/>',
    image: '<rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
    table: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18M3 15h18M9 3v18M15 3v18"/>',
    cards: '<rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/>',
    copy: '<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
    edit: '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/><path d="m15 5 4 4"/>',
    sliders: '<line x1="4" x2="20" y1="21" y2="21"/><line x1="4" x2="20" y1="14" y2="14"/><line x1="4" x2="20" y1="7" y2="7"/><circle cx="8" cy="7" r="2"/><circle cx="16" cy="14" r="2"/><circle cx="12" cy="21" r="2"/>',
    barChart: '<line x1="12" x2="12" y1="20" y2="10"/><line x1="18" x2="18" y1="20" y2="4"/><line x1="6" x2="6" y1="20" y2="16"/><line x1="2" x2="22" y1="20" y2="20"/>',
    lightbulb: '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
    palette: '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.461 2 12 2z"/>',
    cursor: '<path d="m4 4 7.07 17 2.51-7.39L21 11.07z"/>',
    hand: '<path d="M18 11V6a2 2 0 0 0-2-2a2 2 0 0 0-2 2v0M14 10V4a2 2 0 0 0-2-2a2 2 0 0 0-2 2v6M10 10.5V6a2 2 0 0 0-2-2a2 2 0 0 0-2 2v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"/>',
    lock: '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    unlock: '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/>',
    sparkles: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3z"/>',
    map: '<polygon points="3 6 9 3 15 6 21 3 21 18 15 21 9 18 3 21"/><line x1="9" x2="9" y1="3" y2="18"/><line x1="15" x2="15" y1="6" y2="21"/>',
    code: '<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/>',
    database: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5V19A9 3 0 0 0 21 19V5"/><path d="M3 12A9 3 0 0 0 21 12"/>',
    scanText: '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M7 8h10"/><path d="M7 12h10"/><path d="M7 16h6"/>',
    arrowLeft: '<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>',
    arrowRight: '<path d="m12 5 7 7-7 7"/><path d="M5 12h14"/>',
    arrowRightLong: '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>',
    checkCircle2: '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>'
  };

  const STAGE_ICON_MAP = {
    separator: 'crop',
    mol: 'molecule',
    doc_layout: 'scanText',
    doc_ocr: 'table',
    doc: 'fileText',
    compound: 'markush'
  };

  const MRIcons = {
    defs: SVG_DEFS,

    /**
     * Get inline SVG string for an icon
     * @param {string} name
     * @param {object} options
     * @returns {string}
     */
    get(name, options = {}) {
      const pathContent = SVG_DEFS[name] || SVG_DEFS.info;
      const cls = options.className || 'mr-icon';
      const sizeAttr = options.size ? ` width="${options.size}" height="${options.size}"` : '';
      const color = options.color || 'currentColor';
      const strokeWidth = options.strokeWidth || 1.8;
      const extraStyle = options.style ? ` style="${options.style}"` : '';
      return `<svg class="${cls}"${sizeAttr} viewBox="0 0 24 24" fill="none" stroke="${color}" stroke-width="${strokeWidth}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${extraStyle}>${pathContent}</svg>`;
    },

    /**
     * Alias for get
     */
    html(name, options) {
      return this.get(name, options);
    },

    /**
     * Get standard icon for a pipeline stage
     */
    stageIcon(stage, options = {}) {
      const iconName = STAGE_ICON_MAP[stage] || 'molecule';
      return this.get(iconName, options);
    },

    /**
     * Large SVG illustrations for empty states
     */
    illustration(type) {
      if (type === 'markushEmpty') {
        return `
        <svg class="mr-illustration-markush" viewBox="0 0 72 72" width="56" height="56" fill="none" style="margin-bottom:12px; opacity:0.85;">
          <defs>
            <linearGradient id="mr-ill-core" x1="12" y1="12" x2="60" y2="60" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#0284c7" />
              <stop offset="100%" stop-color="#38bdf8" />
            </linearGradient>
            <linearGradient id="mr-ill-r" x1="20" y1="20" x2="65" y2="65" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#06b6d4" />
              <stop offset="100%" stop-color="#22d3ee" />
            </linearGradient>
          </defs>
          <!-- Hexagonal Core -->
          <polygon points="36,16 52,25 52,43 36,52 20,43 20,25" stroke="url(#mr-ill-core)" stroke-width="2.2" stroke-linejoin="round" fill="rgba(14,165,233,0.06)" />
          <circle cx="36" cy="34" r="10" stroke="#38bdf8" stroke-width="1.4" stroke-dasharray="3,3" stroke-opacity="0.6" />
          <!-- Substituent branches -->
          <line x1="52" y1="25" x2="64" y2="18" stroke="url(#mr-ill-r)" stroke-width="2" stroke-linecap="round" stroke-dasharray="2,2" />
          <circle cx="64" cy="18" r="3.5" fill="#0ea5e9" stroke="#bae6fd" stroke-width="1.2" />
          <line x1="52" y1="43" x2="64" y2="50" stroke="url(#mr-ill-r)" stroke-width="2" stroke-linecap="round" stroke-dasharray="2,2" />
          <circle cx="64" cy="50" r="3.5" fill="#06b6d4" stroke="#cffafe" stroke-width="1.2" />
          <line x1="20" y1="34" x2="8" y2="34" stroke="url(#mr-ill-r)" stroke-width="2" stroke-linecap="round" stroke-dasharray="2,2" />
          <circle cx="8" cy="34" r="3.5" fill="#2563eb" stroke="#93c5fd" stroke-width="1.2" />
        </svg>`;
      }
      if (type === 'docEmpty') {
        return `
        <svg class="mr-illustration-doc" viewBox="0 0 72 72" width="56" height="56" fill="none" style="margin-bottom:12px; opacity:0.85;">
          <rect x="16" y="10" width="40" height="52" rx="4" stroke="#0ea5e9" stroke-width="2" fill="rgba(14,165,233,0.05)" />
          <line x1="24" y1="22" x2="48" y2="22" stroke="#38bdf8" stroke-width="2" stroke-linecap="round" />
          <line x1="24" y1="30" x2="48" y2="30" stroke="#94a3b8" stroke-width="1.6" stroke-linecap="round" />
          <rect x="24" y="38" width="24" height="16" rx="2" stroke="#0284c7" stroke-width="1.4" stroke-dasharray="2,2" fill="rgba(2,132,199,0.08)" />
          <line x1="36" y1="38" x2="36" y2="54" stroke="#0284c7" stroke-width="1.2" />
          <line x1="24" y1="46" x2="48" y2="46" stroke="#0284c7" stroke-width="1.2" />
        </svg>`;
      }
      return '';
    }
  };

  window.MRIcons = MRIcons;
})(window);
