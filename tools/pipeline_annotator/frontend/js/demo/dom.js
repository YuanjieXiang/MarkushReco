/**
 * MarkushReco Demo Space - DOM & Clipboard Utilities
 */
(function () {
  'use strict';

  window.MRDemo = window.MRDemo || {};

  /**
   * Safe HTML element builder avoiding XSS from string interpolation.
   */
  MRDemo.h = function h(tag, attrs = {}, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === 'class') {
        el.className = v;
      } else if (k === 'dataset' && typeof v === 'object') {
        Object.assign(el.dataset, v);
      } else if (k.startsWith('on') && typeof v === 'function') {
        el.addEventListener(k.slice(2).toLowerCase(), v);
      } else if (v !== null && v !== undefined && v !== false) {
        el.setAttribute(k, v);
      }
    }
    for (const child of children.flat()) {
      if (child !== null && child !== undefined) {
        el.append(child instanceof Node ? child : String(child));
      }
    }
    return el;
  };

  /**
   * Safe clipboard copy with fallback and visual feedback.
   */
  MRDemo.copyText = async function copyText(text, btn) {
    if (!text) return;
    let copied = false;
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        copied = true;
      } catch (_) {}
    }
    if (!copied) {
      try {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.top = '-9999px';
        ta.style.left = '-9999px';
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        copied = document.execCommand('copy');
        ta.remove();
      } catch (e) {
        const failPrefix = MRDemo.t ? MRDemo.t('err.copy') : 'Copy failed';
        MRDemo.toast(failPrefix + ': ' + e.message, 'error');
        return;
      }
    }
    if (copied) {
      if (btn) {
        btn.classList.add('copied');
        const origText = btn.textContent;
        btn.textContent = MRDemo.t('btn.copied') || 'Copied!';
        setTimeout(() => {
          btn.classList.remove('copied');
          btn.textContent = origText;
        }, 1500);
      }
      MRDemo.toast(MRDemo.t('toast.copied') || 'Copied to clipboard', 'info');
    }
  };

  /**
   * Minimal non-blocking toast notification.
   */
  MRDemo.toast = function toast(msg, type = 'info') {
    let container = document.getElementById('toast-container');
    if (!container) {
      container = MRDemo.h('div', { id: 'toast-container', class: 'toast-container' });
      document.body.appendChild(container);
    }
    const item = MRDemo.h('div', { class: `toast ${type}` }, msg);
    container.appendChild(item);
    setTimeout(() => {
      item.remove();
    }, 3000);
  };
})();
