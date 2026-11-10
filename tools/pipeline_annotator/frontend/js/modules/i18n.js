/**
 * MarkushReco Pipeline Annotator - Internationalization (i18n) Core Engine
 * Manages multilingual dictionary merging, reactive language switching, and DOM translation
 */
(function (window) {
  'use strict';

  class I18nManager {
    constructor() {
      this.currentLang = this._resolveInitialLanguage();
      this.listeners = new Set();
      this.translations = {
        'en-US': (typeof window.MRLocaleEn !== 'undefined') ? window.MRLocaleEn : {},
        'zh-CN': (typeof window.MRLocaleZh !== 'undefined') ? window.MRLocaleZh : {},
      };
      try {
        document.documentElement.lang = this.currentLang;
      } catch (e) {
        /* ignore */
      }

      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => this.applyTranslations());
      } else {
        setTimeout(() => this.applyTranslations(), 0);
      }
    }

    /**
     * Language priority: User explicit choice (localStorage.mr_lang) > 'en-US' default.
     * Default locale is 'en-US' unless explicitly configured.
     */
    _resolveInitialLanguage() {
      const saved = localStorage.getItem('mr_lang');
      if (saved === 'zh-CN' || saved === 'en-US') return saved;

      let candidates = [];
      try {
        if (navigator.languages && navigator.languages.length) {
          candidates = Array.from(navigator.languages);
        } else if (navigator.language) {
          candidates = [navigator.language];
        }
      } catch (e) {
        candidates = [];
      }
      for (const lang of candidates) {
              // Default to 'en-US' globally unless saved preference exists in localStorage
      }
      return 'en-US';
    }

    getLanguage() {
      return this.currentLang;
    }

    getLang() {
      return this.currentLang;
    }

    setLanguage(lang) {
      if (!this.translations[lang]) return;
      this.currentLang = lang;
      localStorage.setItem('mr_lang', lang);
      try {
        localStorage.setItem('mr_demo_lang', lang === 'zh-CN' ? 'zh' : 'en');
      } catch (e) {
        /* ignore */
      }
      document.documentElement.lang = lang;
      this.applyTranslations();
      for (const fn of this.listeners) {
        try {
          fn(lang);
        } catch (e) {
          console.warn('i18n listener error:', e);
        }
      }
    }

    t(key, fallback = '', enFallback = '') {
      const isEn = this.currentLang === 'en-US';
      const dict = this.translations[this.currentLang] || this.translations['en-US'];
      const val = dict ? dict[key] : null;
      if (val !== undefined && val !== null) return val;

      if (isEn) {
        if (enFallback !== undefined && enFallback !== null && enFallback !== '') {
          return enFallback;
        }
        // Strict guard: Never leak Chinese strings into en-US mode
        if (typeof fallback === 'string' && /[\u4e00-\u9fa5]/.test(fallback)) {
          return key ? (key.split('.').pop() || key) : '';
        }
        if (fallback !== undefined && fallback !== null && fallback !== '') {
          return fallback;
        }
        return key;
      }

      if (fallback !== undefined && fallback !== null && fallback !== '') return fallback;
      return key;
    }

    onLanguageChange(fn) {
      if (typeof fn === 'function') this.listeners.add(fn);
    }

    applyTranslations(root) {
      const scope = (root && typeof root.querySelectorAll === 'function') ? root : document;
      scope.querySelectorAll('[data-i18n]').forEach((el) => {
        if (el.id === 'crumb-session-name' && window.app?.currentSession?.name) return;
        if (el.id === 'crumb-file-name' && (typeof window.app?.getCurrentTask === 'function' ? window.app.getCurrentTask() : window.app?.currentTask)) return;
        if (el.id === 'topbar-session-name' && window.app?.currentSession?.name) return;
        if (el.id === 'topbar-mode-badge' && window.app?.pipelineMode) return;
        if (el.id === 'progress-stats-text' || el.id === 'prog-text-ratio') return;

        const text = this.t(el.dataset.i18n);
        if (!text) return;

        if (el.children.length === 0) {
          el.textContent = text;
          return;
        }

        const targetChild = el.querySelector('.toggle-text, .menu-text, .i18n-text, [data-i18n-target]');
        if (targetChild && targetChild !== el) {
          targetChild.textContent = text;
          return;
        }

        let replaced = false;
        for (const child of el.childNodes) {
          if (child.nodeType === Node.TEXT_NODE && child.textContent.trim().length > 0) {
            const hasLeadingSpace = /^\s/.test(child.textContent);
            const hasTrailingSpace = /\s$/.test(child.textContent);
            child.textContent = (hasLeadingSpace ? ' ' : '') + text.trim() + (hasTrailingSpace ? ' ' : '');
            replaced = true;
            break;
          }
        }

        if (!replaced) {
          const firstTextNode = Array.from(el.childNodes).find(n => n.nodeType === Node.TEXT_NODE && n.textContent.trim().length > 0);
          if (firstTextNode) {
            firstTextNode.textContent = ' ' + text.trim();
          } else if (el.children.length === 0) {
            el.textContent = text;
          }
        }
      });

      scope.querySelectorAll('[data-i18n-html]').forEach((el) => {
        const html = this.t(el.dataset.i18nHtml);
        if (html) el.innerHTML = html;
      });

      scope.querySelectorAll('[data-i18n-title]').forEach((el) => {
        const text = this.t(el.dataset.i18nTitle);
        if (text) el.setAttribute('title', text);
      });
      scope.querySelectorAll('[data-i18n-placeholder]').forEach((el) => {
        const text = this.t(el.dataset.i18nPlaceholder);
        if (text) el.setAttribute('placeholder', text);
      });
      scope.querySelectorAll('[data-i18n-aria-label]').forEach((el) => {
        const text = this.t(el.dataset.i18nAriaLabel);
        if (text) el.setAttribute('aria-label', text);
      });
    }
  }

  window.MRI18n = new I18nManager();
})(window);
