/**
 * MarkushReco Demo Space - Input Management (File, Dropzone, Clipboard)
 */
(function () {
  'use strict';

  window.MRDemo = window.MRDemo || {};

  const ALLOWED_MIME = new Set([
    'image/png',
    'image/jpeg',
    'image/webp',
    'image/bmp',
  ]);
  const MAX_FILE_SIZE = 8 * 1024 * 1024; // 8 MB

  let currentBlobUrl = null;

  MRDemo.initInput = function (onFileSelected, onCleared) {
    const dropzone = document.getElementById('dropzone');
    const fileInput = document.getElementById('file-input');
    const promptWrap = document.getElementById('upload-prompt-wrap');
    const previewWrap = document.getElementById('upload-preview-wrap');
    const previewImg = document.getElementById('upload-preview');
    const btnRemove = document.getElementById('btn-remove-img');

    function cleanupUrl() {
      if (currentBlobUrl) {
        URL.revokeObjectURL(currentBlobUrl);
        currentBlobUrl = null;
      }
    }

    function processFile(file) {
      if (!file) return;
      if (!ALLOWED_MIME.has(file.type) && !file.name.match(/\.(png|jpe?g|webp|bmp)$/i)) {
        MRDemo.toast(MRDemo.t('err.format'), 'error');
        return;
      }
      if (file.size > MAX_FILE_SIZE) {
        MRDemo.toast(MRDemo.t('err.size'), 'error');
        return;
      }

      cleanupUrl();
      currentBlobUrl = URL.createObjectURL(file);
      previewImg.src = currentBlobUrl;
      promptWrap.style.display = 'none';
      previewWrap.style.display = 'flex';

      if (typeof onFileSelected === 'function') {
        onFileSelected(file, currentBlobUrl);
      }
    }

    MRDemo.setInputFromUrl = function (imageUrl, title) {
      cleanupUrl();
      previewImg.src = imageUrl;
      promptWrap.style.display = 'none';
      previewWrap.style.display = 'flex';
    };

    MRDemo.clearInputView = function () {
      cleanupUrl();
      fileInput.value = '';
      previewImg.src = '';
      previewWrap.style.display = 'none';
      promptWrap.style.display = 'flex';
      if (typeof onCleared === 'function') {
        onCleared();
      }
    };

    // Dropzone interactions
    dropzone.addEventListener('click', (e) => {
      if (e.target.closest('#btn-remove-img')) return;
      fileInput.click();
    });

    dropzone.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        fileInput.click();
      }
    });

    fileInput.addEventListener('change', () => {
      if (fileInput.files && fileInput.files[0]) {
        processFile(fileInput.files[0]);
      }
    });

    dropzone.addEventListener('dragenter', (e) => {
      e.preventDefault();
      dropzone.classList.add('dragover');
    });

    dropzone.addEventListener('dragover', (e) => {
      e.preventDefault();
      dropzone.classList.add('dragover');
    });

    dropzone.addEventListener('dragleave', (e) => {
      if (!dropzone.contains(e.relatedTarget)) {
        dropzone.classList.remove('dragover');
      }
    });

    dropzone.addEventListener('drop', (e) => {
      e.preventDefault();
      dropzone.classList.remove('dragover');
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        processFile(e.dataTransfer.files[0]);
      }
    });

    btnRemove.addEventListener('click', (e) => {
      e.stopPropagation();
      MRDemo.clearInputView();
    });

    // Global Clipboard Paste Listener
    document.addEventListener('paste', (e) => {
      const activeEl = document.activeElement;
      if (activeEl && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA' || activeEl.isContentEditable)) {
        return;
      }
      if (e.clipboardData && e.clipboardData.items) {
        for (const item of e.clipboardData.items) {
          if (item.type.indexOf('image') !== -1) {
            const blob = item.getAsFile();
            if (blob) {
              const file = new File([blob], 'clipboard_sample.png', { type: blob.type || 'image/png' });
              processFile(file);
              break;
            }
          }
        }
      }
    });
  };
})();
