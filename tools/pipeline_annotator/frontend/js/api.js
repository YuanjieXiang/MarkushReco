/**
 * Pipeline API Client
 */
const API = {
  baseUrl: (typeof window !== 'undefined' && (window.location.protocol === 'http:' || window.location.protocol === 'https:')) ? '' : 'http://127.0.0.1:8788',

  _formatError(err, statusText = '') {
    const isEn = typeof window !== 'undefined' && window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
    if (!err) return statusText || (isEn ? 'Network request failed' : '网络请求失败');
    if (typeof err === 'string') return err;
    if (typeof err.detail === 'string') return err.detail;
    if (Array.isArray(err.detail)) {
      return err.detail.map(d => {
        if (typeof d === 'string') return d;
        const loc = Array.isArray(d.loc) ? d.loc.filter(x => x !== 'body').join('.') : '';
        return loc ? `${loc}: ${d.msg || (isEn ? 'Format error' : '格式错误')}` : (d.msg || JSON.stringify(d));
      }).join('; ');
    }
    if (err.message && typeof err.message === 'string') return err.message;
    if (err.error && typeof err.error === 'string') return err.error;
    try {
      return JSON.stringify(err);
    } catch (_) {
      return statusText || (isEn ? 'Unknown error' : '未知错误');
    }
  },

  getToken() { return (typeof window !== 'undefined' && window.sessionStorage) ? window.sessionStorage.getItem('annotator_token') : null; },
  setToken(token) { if (typeof window !== 'undefined' && window.sessionStorage) { if (token) window.sessionStorage.setItem('annotator_token', token); else window.sessionStorage.removeItem('annotator_token'); } },

  async request(endpoint, options = {}) {
    const timeoutMs = options.timeout || 45000;
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timeoutId = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
    const token = this.getToken();

    try {
      const res = await fetch(`${this.baseUrl}${endpoint}`, {
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { 'X-Annotator-Token': token } : {}),
          ...(options.headers || {}),
        },
        signal: controller ? controller.signal : undefined,
        ...options,
      });
      if (timeoutId) clearTimeout(timeoutId);

      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        if (res.status === 403 && (err?.role === 'guest' || (typeof err?.detail === 'string' && err.detail.includes('Guest')))) {
          if (typeof window !== 'undefined' && window.DialogAuth) window.DialogAuth.checkCanEdit();
        }
        if (err?.error === 'AssetMissingError' || err?.code === 'CUSTOM_MODEL_MISSING' || err?.code === 'OPEN_ASSET_MISSING') {
          if (typeof window !== 'undefined' && window.app?.showErrorDialog) {
            window.app.showErrorDialog({
              code: err.code || 'CUSTOM_MODEL_MISSING',
              title: err.code === 'CUSTOM_MODEL_MISSING' ? '核心微调模型缺失' : '开源依赖缺失',
              message: err.detail || err.message,
              details: err.payload || err,
              suggestion: err.payload?.guide || '',
              target_path: err.payload?.target_path || '',
              name: err.payload?.name || '',
            });
          }
        }
        const formatted = this._formatError(err, res.statusText);
        const errorObj = new Error(formatted);
        errorObj.status = res.status;
        errorObj.data = err;
        throw errorObj;
      }
      return res.json();
    } catch (fetchErr) {
      if (timeoutId) clearTimeout(timeoutId);
      if (fetchErr.name === 'AbortError') {
        const isEn = typeof window !== 'undefined' && window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        throw new Error(isEn ? `Request timed out (${Math.round(timeoutMs / 1000)}s). Please check backend service` : `请求超时 (${Math.round(timeoutMs / 1000)} 秒)，请检查后端服务`);
      }
      throw fetchErr;
    }
  },

  // Sessions
  createSession(payload) {
    return this.request('/api/sessions', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  listSessions() { return this.request('/api/sessions'); },

  getSession(sessionId) { return this.request(`/api/sessions/${sessionId}`); },

  listTasks(sessionId) { return this.request(`/api/sessions/${sessionId}/tasks`); },

  getSessionTree(sessionId) { return this.request(`/api/sessions/${sessionId}/tree`); },

  getTasks(sessionId) {
    return this.listTasks(sessionId);
  },

  startSession(sessionId) { return this.request(`/api/sessions/${sessionId}/start`, { method: 'POST' }); },

  checkSessionName(name, excludeId = null) {
    const params = new URLSearchParams({ name });
    if (excludeId) params.append('exclude_id', excludeId);
    return this.request(`/api/sessions/check-name?${params.toString()}`);
  },

  activateSession(sessionId) { return this.request(`/api/sessions/${sessionId}/activate`, { method: 'POST' }); },

  updateSession(sessionId, payload) {
    return this.request(`/api/sessions/${sessionId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  deleteSession(sessionId) {
    return this.request(`/api/sessions/${sessionId}`, {
      method: 'DELETE',
    });
  },

  batchDeleteSessions(sessionIds) {
    return this.request('/api/sessions/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ session_ids: sessionIds }),
    });
  },

  batchConfirm(sessionId, taskIds, stage) {
    return this.request(`/api/sessions/${sessionId}/batch-confirm`, {
      method: 'POST',
      body: JSON.stringify({ task_ids: taskIds, stage: stage }),
    });
  },

  getTask(taskId) { return this.request(`/api/tasks/${taskId}`); },

  deleteTask(taskId) {
    return this.request(`/api/tasks/${taskId}`, {
      method: 'DELETE',
    });
  },

  archiveTask(taskId, isArchived = true) {
    return this.request(`/api/tasks/${taskId}/archive`, {
      method: 'POST',
      body: JSON.stringify({ is_archived: isArchived }),
    });
  },

  batchArchiveTasks(sessionId, taskIds, isArchived = true) {
    return this.request(`/api/sessions/${sessionId}/tasks/batch-archive`, {
      method: 'POST',
      body: JSON.stringify({ task_ids: taskIds, is_archived: isArchived }),
    });
  },

  // System Local Pickers & Path Validation
  validatePath(path, mode = 'full') {
    return this.request('/api/system/validate-path', { method: 'POST', body: JSON.stringify({ path, mode }) });
  },

  uploadSession(formData) {
    const token = this.getToken(), headers = token ? { 'X-Annotator-Token': token } : {};
    return fetch(`${this.baseUrl}/api/sessions/upload`, { method: 'POST', headers, body: formData }).then(async (res) => {
      const data = await res.json().catch(() => ({}));
      if (res.status === 403 && typeof window !== 'undefined' && window.DialogAuth) {
        if (window.DialogAuth.authStatus && !window.DialogAuth.authStatus.is_localhost) window.DialogAuth.authStatus.role = 'guest';
        window.DialogAuth.updateTopbarUI?.(); window.DialogAuth.checkCanEdit?.();
      }
      if (!res.ok) {
        const isEn = typeof window !== 'undefined' && window.MRI18n ? window.MRI18n.currentLang === 'en-US' : true;
        throw new Error(this._formatError(data, isEn ? `Upload failed (HTTP ${res.status})` : `上传失败 (HTTP ${res.status})`));
      }
      return data;
    });
  },

  pickDirectory(initialdir = '') {
    return this.request('/api/system/pick-directory', { method: 'POST', body: JSON.stringify({ initialdir }) });
  },

  pickFiles(initialdir = '') {
    return this.request('/api/system/pick-files', { method: 'POST', body: JSON.stringify({ initialdir }) });
  },

  // Stage Data & Confirmation
  getStageData(taskId, stageName, refresh = false) {
    const q = refresh ? '?refresh=true' : '';
    return this.request(`/api/tasks/${taskId}/stage/${stageName}${q}`);
  },

  confirmStage(taskId, stageName, payload, recalcCompound = true) {
    const bodyPayload = (payload && typeof payload === 'object' && payload.recalc_compound === undefined)
      ? { ...payload, recalc_compound: recalcCompound }
      : payload;
    return this.request(`/api/tasks/${taskId}/stage/${stageName}/confirm`, {
      method: 'POST',
      body: JSON.stringify(bodyPayload),
    });
  },

  saveStageData(taskId, stageName, payload, recalcCompound = true) {
    return this.confirmStage(taskId, stageName, payload, recalcCompound);
  },

  precalcCompound(taskId) {
    return this.request(`/api/tasks/${taskId}/stage/compound/precalc`, {
      method: 'POST',
    });
  },

  reRecognizeSeparator(taskId, payload) {
    return this.request(`/api/tasks/${taskId}/stage/separator/re-recognize`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  getTaskQueueStatus(taskId, stage = '') {
    const q = stage ? `?stage=${encodeURIComponent(stage)}` : '';
    return this.request(`/api/tasks/${taskId}/queue-status${q}`);
  },

  prioritizeTask(taskId, stage = '') {
    const q = stage ? `?stage=${encodeURIComponent(stage)}` : '';
    return this.request(`/api/tasks/${taskId}/prioritize${q}`, {
      method: 'POST',
    });
  },

  retryStage(taskId, stageName) {
    return this.request(`/api/tasks/${taskId}/stage/${stageName}/retry`, {
      method: 'POST',
    });
  },

  setTaskReviewStatus(taskId, reviewStatus) {
    return this.request(`/api/tasks/${taskId}/review-status`, {
      method: 'POST',
      body: JSON.stringify({ review_status: reviewStatus }),
    });
  },

  // Interactive Re-OCR
  reOcr(taskId, bbox, category = 'text', useVlm = false, mols = null) {
    const body = { bbox, category, use_vlm: Boolean(useVlm) };
    if (Array.isArray(mols)) body.mols = mols;
    return this.request(`/api/tasks/${taskId}/re-ocr`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },

  calcSmiles(atoms, bonds, brackets = [], position_variations = [], repeat_units = []) {
    return this.request('/api/calc-smiles', {
      method: 'POST',
      body: JSON.stringify({ atoms, bonds, brackets, position_variations, repeat_units }),
    });
  },

  smilesToCoords(smiles) {
    return this.request('/api/chem/smiles-to-coords', {
      method: 'POST',
      body: JSON.stringify({ smiles }),
    });
  },

  validateValence(molecule) {
    return this.request('/api/chem/validate-valence', {
      method: 'POST',
      body: JSON.stringify(molecule),
    });
  },

  checkValence(atoms, bonds, position_variations = []) {
    return this.request('/api/chem/validate-valence', {
      method: 'POST',
      body: JSON.stringify({ atoms, bonds, position_variations }),
    });
  },

  expandMarkush(payload) {
    return this.request('/api/markush/expand', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  extractStructuredMarkush(payload) {
    return this.request('/api/markush/extract-structured', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  reocrAtomPatch(payload) {
    return this.request('/api/chem/reocr-atom-patch', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  reRecognizeMolRoi(taskId, cropBox, molIndex = null) {
    return this.request(`/api/tasks/${taskId}/stage/mol/re-recognize-roi`, {
      method: 'POST',
      body: JSON.stringify({
        crop_box: cropBox,
        mol_index: molIndex,
      }),
    });
  },

  expandSuperatoms(payload) {
    return this.request('/api/chem/expand-superatoms', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  exportSession(sessionId, exportPath = null) {
    return this.request(`/api/sessions/${sessionId}/export`, {
      method: 'POST',
      body: JSON.stringify({ export_path: exportPath }),
    });
  },

  downloadExport(sessionId, options = {}) {
    const params = new URLSearchParams({
      include_json: options.includeJson ?? true,
      include_sdf: options.includeSdf ?? true,
      include_csv: options.includeCsv ?? true,
    });
    const url = `${this.baseUrl}/api/sessions/${sessionId}/export-download?${params.toString()}`;
    const a = document.createElement('a');
    a.href = url;
    a.download = '';
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      if (document.body.contains(a)) document.body.removeChild(a);
    }, 100);
  },

  getImageUrl(absPath) {
    if (!absPath) return '';
    return `/api/image?path=${encodeURIComponent(absPath)}`;
  },

  // SSE Events
  listenEvents(onMessage) {
    const es = new EventSource('/api/events');
    es.addEventListener('stage_status', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('stage_status', data);
      } catch (err) {}
    });
    es.addEventListener('stage_progress', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('stage_progress', data);
      } catch (err) {}
    });
    es.addEventListener('task_status', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('task_status', data);
      } catch (err) {}
    });
    es.addEventListener('task_archived', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('task_archived', data);
      } catch (err) {}
    });
    es.addEventListener('task_review_status', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('task_review_status', data);
      } catch (err) {}
    });
    es.addEventListener('session_status', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('session_status', data);
      } catch (err) {}
    });
    es.addEventListener('queue_updated', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('queue_updated', data);
      } catch (err) {}
    });
    es.addEventListener('tasks_discovered', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('tasks_discovered', data);
      } catch (err) {}
    });
    es.addEventListener('tree_updated', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('tree_updated', data);
      } catch (err) {}
    });
    es.addEventListener('sync', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('sync', data);
      } catch (err) {}
    });
    es.addEventListener('asset_progress', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('asset_progress', data);
      } catch (err) {}
    });
    es.addEventListener('asset_installed', (e) => {
      try {
        const data = JSON.parse(e.data);
        onMessage('asset_installed', data);
      } catch (err) {}
    });
    return es;
  },

  getSystemSettings() { return this.request('/api/system/settings'); },

  updateSystemSettings(data) {
    return this.request('/api/system/settings', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
  },

  // LAN Auth & Concurrency
  getAuthStatus() { return this.request('/api/auth/status'); },

  loginOperator(password) {
    return this.request('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ password }),
    });
  },

  logoutOperator() {
    return this.request('/api/auth/logout', {
      method: 'POST',
    });
  },

  sendHeartbeat() {
    return this.request('/api/auth/heartbeat', {
      method: 'POST',
    });
  },

  getSystemMetrics() { return this.request('/api/system/metrics'); },

  cleanMemory(unloadModels = false) {
    return this.request(`/api/system/clean-memory?unload_models=${Boolean(unloadModels)}`, {
      method: 'POST',
    });
  },

  getSystemDoctor() { return this.request('/api/system/doctor'); },

  installAssets(assetIds = null, tier = 'core') {
    return this.request('/api/system/assets/install', {
      method: 'POST',
      body: JSON.stringify({ asset_ids: assetIds, tier }),
    });
  },
};

window.API = API;
