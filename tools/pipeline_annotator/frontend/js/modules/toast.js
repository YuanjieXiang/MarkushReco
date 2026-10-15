/**
 * MarkushReco Pipeline Annotator - Toast Notification Module
 * Provides unified, professional toast feedback with vector iconography.
 */
(function (window) {
  'use strict';

  function showToast(message, type = 'info', duration = 3000) {
    const container = document.getElementById('toast-container');
    if (!container) return;

    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;

    const iconMap = {
      success: 'checkCircle',
      info: 'info',
      warning: 'alertTriangle',
      error: 'xCircle',
      danger: 'xCircle',
    };
    const iconName = iconMap[type] || 'info';
    const iconSvg = window.MRIcons
      ? window.MRIcons.get(iconName, { className: 'mr-icon toast-icon', size: 16 })
      : '';

    // Strip legacy emojis and ensure message is never "[object Object]"
    let rawText = '';
    if (typeof message === 'string') {
      rawText = message;
    } else if (message && typeof message.message === 'string') {
      rawText = message.message;
    } else if (message && typeof message.detail === 'string') {
      rawText = message.detail;
    } else if (message) {
      try {
        rawText = JSON.stringify(message);
      } catch (_) {
        rawText = String(message || '');
      }
    }

    const cleanMessage = rawText
      .replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B50}-\u{2B55}\u{203C}-\u{2049}\u{25AA}-\u{25FE}]/gu, '')
      .replace(/^[ \t\u200B\uFEFF\u00A0]+|[ \t\u200B\uFEFF\u00A0]+$/g, '');

    toast.innerHTML = `<span class="toast-icon-wrap">${iconSvg}</span><span class="toast-text">${cleanMessage}</span>`;
    container.appendChild(toast);

    setTimeout(() => {
      toast.classList.add('toast-hiding');
      setTimeout(() => toast.remove(), 300);
    }, duration);
  }

  // Support both standalone global usage and prototype mixin
  window.showToast = showToast;
  window.PipelineToastModule = {
    showToast,
  };
})(window);
