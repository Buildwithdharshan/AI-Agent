const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api';

async function parseResponse(res) {
  if (res.status === 204) return null;
  const contentType = res.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await res.json() : await res.text();
  if (!res.ok) {
    const message =
      (data && data.error && data.error.message) ||
      (data && data.detail) ||
      (typeof data === 'string' && data) ||
      `Request failed (${res.status})`;
    const err = new Error(message);
    err.status = res.status;
    err.code = data?.error?.code;
    throw err;
  }
  return data;
}

export const api = {
  // Health, Settings, Diagnostics & Dashboard
  getHealth: () => fetch(`${API_BASE}/health`).then(parseResponse),
  getSettings: () => fetch(`${API_BASE}/settings`).then(parseResponse),
  getDashboardSummary: () => fetch(`${API_BASE}/dashboard/summary`).then(parseResponse),
  listSecurityEvents: (limit = 40) =>
    fetch(`${API_BASE}/security/events?limit=${limit}`).then(parseResponse),
  getLlmTestCases: () => fetch(`${API_BASE}/diagnostics/llm-tests/cases`).then(parseResponse),
  runLlmTests: () =>
    fetch(`${API_BASE}/diagnostics/llm-tests/run`, { method: 'POST' }).then(parseResponse),

  // Unified & Legacy Conversations
  listConversations: (chatType = null, search = '') => {
    const params = new URLSearchParams();
    if (chatType) params.set('chat_type', chatType);
    if (search && search.trim()) params.set('q', search.trim());
    const qs = params.toString();
    return fetch(`${API_BASE}/conversations${qs ? `?${qs}` : ''}`).then(parseResponse);
  },
  createConversation: (payload = {}) =>
    fetch(`${API_BASE}/conversations`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(parseResponse),
  getConversation: (id) => fetch(`${API_BASE}/conversations/${id}`).then(parseResponse),
  renameConversation: (id, title, extra = {}) =>
    fetch(`${API_BASE}/conversations/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...(title !== undefined ? { title } : {}), ...extra }),
    }).then(parseResponse),
  deleteConversation: (id) =>
    fetch(`${API_BASE}/conversations/${id}`, { method: 'DELETE' }).then(parseResponse),

  // Streaming Unified Chat (SSE)
  async streamChat({
    message,
    conversationId,
    chatType = 'general',
    useRag = true,
    documentIds = null,
    selectedDocumentId = null,
    selectedVersionId = null,
    confirmAction = false,
    signal,
    onEvent,
  }) {
    const res = await fetch(`${API_BASE}/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message,
        conversation_id: conversationId || null,
        chat_type: chatType,
        use_rag: useRag,
        document_ids: documentIds && documentIds.length ? documentIds : null,
        selected_document_id: selectedDocumentId || null,
        selected_version_id: selectedVersionId || null,
        confirm_action: confirmAction,
      }),
      signal,
    });

    if (!res.ok) await parseResponse(res);

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const parts = buffer.split('\n\n');
      buffer = parts.pop() || '';

      for (const chunk of parts) {
        const line = chunk.split('\n').find((l) => l.startsWith('data:'));
        if (!line) continue;
        const jsonStr = line.slice(5).trim();
        if (!jsonStr) continue;
        try {
          onEvent?.(JSON.parse(jsonStr));
        } catch {
          // ignore malformed SSE line
        }
      }
    }
  },

  // Legacy RAG Conversations (kept for compatibility with existing history)
  listRagConversations: (search = '') => {
    const qs = search.trim() ? `?q=${encodeURIComponent(search.trim())}` : '';
    return fetch(`${API_BASE}/rag/conversations${qs}`).then(parseResponse);
  },
  getRagConversation: (id) => fetch(`${API_BASE}/rag/conversations/${id}`).then(parseResponse),
  renameRagConversation: (id, title, documentIds) =>
    fetch(`${API_BASE}/rag/conversations/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, ...(documentIds !== undefined ? { document_ids: documentIds } : {}) }),
    }).then(parseResponse),
  deleteRagConversation: (id) =>
    fetch(`${API_BASE}/rag/conversations/${id}`, { method: 'DELETE' }).then(parseResponse),

  // Documents, Versions, Async Live Upload Jobs & Diff
  listDocuments: () => fetch(`${API_BASE}/documents`).then(parseResponse),
  uploadDocument: (file) => {
    const form = new FormData();
    form.append('file', file);
    return fetch(`${API_BASE}/rag/upload`, {
      method: 'POST',
      body: form,
    }).then(parseResponse);
  },
  uploadDocumentAsync: (file, { mode = 'auto', targetDocumentId = null, useOcr = false, onProgress, onCancelRef } = {}) =>
    new Promise((resolve, reject) => {
      const form = new FormData();
      form.append('file', file);
      form.append('mode', mode);
      if (targetDocumentId) form.append('target_document_id', targetDocumentId);
      form.append('use_ocr', String(Boolean(useOcr)));

      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${API_BASE}/documents/upload/async`, true);
      xhr.timeout = 60000;

      if (onCancelRef) {
        onCancelRef.current = () => xhr.abort();
      }

      xhr.upload.onprogress = (evt) => {
        if (evt.lengthComputable && onProgress) {
          // Reserve 0-12% for byte transfer so 100% is never shown before ingestion finishes
          const pct = Math.min(12, Math.max(1, Math.round((evt.loaded / evt.total) * 12)));
          onProgress(pct, evt.loaded, evt.total);
        }
      };

      xhr.onload = () => {
        let data = null;
        try {
          data = xhr.responseText ? JSON.parse(xhr.responseText) : null;
        } catch {
          data = null;
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(data);
          return;
        }
        let message =
          (data && data.error && data.error.message) ||
          (data && data.detail) ||
          '';
        if (xhr.status === 404) {
          message = 'Upload endpoint not found. Please restart the backend server to load the latest version.';
        } else if (xhr.status === 413) {
          message = message || 'This file exceeds the maximum allowed upload size.';
        } else if (xhr.status === 415 || xhr.status === 422) {
          message = message || 'This file type or format is not supported.';
        } else if (xhr.status >= 500) {
          message = message || 'The backend encountered an error while saving the file.';
        } else if (!message) {
          message = `Upload failed (HTTP ${xhr.status}).`;
        }
        const err = new Error(message);
        err.status = xhr.status;
        err.code = data?.error?.code;
        reject(err);
      };

      xhr.onerror = () => {
        const err = new Error('Cannot reach the backend server. Please make sure the backend is running on port 8000.');
        err.code = 'backend_unavailable';
        reject(err);
      };

      xhr.ontimeout = () => {
        const err = new Error('Upload timed out. Please check your connection and try again.');
        err.code = 'upload_timeout';
        reject(err);
      };

      xhr.onabort = () => {
        const err = new Error('Upload cancelled.');
        err.code = 'upload_cancelled';
        err.aborted = true;
        reject(err);
      };

      xhr.send(form);
    }),
  cancelJob: (jobId) =>
    fetch(`${API_BASE}/documents/jobs/${jobId}/cancel`, { method: 'POST' }).then(parseResponse),
  searchDocuments: (q = '', fileType = 'all') => {
    const params = new URLSearchParams();
    if (q.trim()) params.set('q', q.trim());
    if (fileType && fileType !== 'all') params.set('file_type', fileType);
    const qs = params.toString();
    return fetch(`${API_BASE}/documents/search${qs ? `?${qs}` : ''}`).then(parseResponse);
  },
  listJobs: (limit = 15) => fetch(`${API_BASE}/documents/jobs?limit=${limit}`).then(parseResponse),
  getJob: (jobId) => fetch(`${API_BASE}/documents/jobs/${jobId}`).then(parseResponse),
  subscribeJobStream(jobId, onUpdate, onError) {
    const es = new EventSource(`${API_BASE}/documents/jobs/${jobId}/stream`);
    es.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data);
        onUpdate?.(data);
        if (['completed', 'failed', 'awaiting_decision', 'cancelled'].includes(data.status)) {
          es.close();
        }
      } catch {
        // ignore parse error
      }
    };
    es.onerror = (err) => {
      es.close();
      onError?.(err);
    };
    return () => es.close();
  },
  decideJob: (jobId, action, targetDocumentId = null) =>
    fetch(`${API_BASE}/documents/jobs/${jobId}/decide`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, target_document_id: targetDocumentId }),
    }).then(parseResponse),
  retryJob: (jobId, useOcr = false) =>
    fetch(`${API_BASE}/documents/jobs/${jobId}/retry`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ use_ocr: useOcr }),
    }).then(parseResponse),

  listVersions: (documentId) =>
    fetch(`${API_BASE}/documents/${documentId}/versions`).then(parseResponse),
  getVersionDetail: (documentId, versionId) =>
    fetch(`${API_BASE}/documents/${documentId}/versions/${versionId}`).then(parseResponse),
  previewDocumentPage: (documentId, versionId, page = null) => {
    const qs = page ? `?page=${page}` : '';
    return fetch(`${API_BASE}/documents/${documentId}/versions/${versionId}/preview${qs}`).then(parseResponse);
  },
  retryVersionOcr: (documentId, versionId) =>
    fetch(`${API_BASE}/documents/${documentId}/versions/${versionId}/retry-ocr`, {
      method: 'POST',
    }).then(parseResponse),
  compareVersions: (documentId, versionA, versionB) =>
    fetch(
      `${API_BASE}/documents/${documentId}/compare?version_a=${encodeURIComponent(versionA)}&version_b=${encodeURIComponent(versionB)}`
    ).then(parseResponse),
  getDocumentFileUrl: (documentId, versionId = null) =>
    `${API_BASE}/documents/${documentId}/file${versionId ? `?version_id=${encodeURIComponent(versionId)}` : ''}`,
  deleteDocument: (id) =>
    fetch(`${API_BASE}/documents/${id}`, { method: 'DELETE' }).then(parseResponse),
  ragQuery: (payload) =>
    fetch(`${API_BASE}/rag/query`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(parseResponse),

  // Tasks
  listTasks: (status, priority) => {
    const params = new URLSearchParams();
    if (status && status !== 'all') params.set('status', status);
    if (priority && priority !== 'all') params.set('priority', priority);
    const qs = params.toString();
    return fetch(`${API_BASE}/tasks${qs ? `?${qs}` : ''}`).then(parseResponse);
  },
  getTodaysTasks: () => fetch(`${API_BASE}/tasks/today`).then(parseResponse),
  getWeeklySummary: () => fetch(`${API_BASE}/tasks/summary/weekly`).then(parseResponse),
  createTask: (payload) =>
    fetch(`${API_BASE}/tasks`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(parseResponse),
  updateTask: (id, payload) =>
    fetch(`${API_BASE}/tasks/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(parseResponse),
  completeTask: (id) =>
    fetch(`${API_BASE}/tasks/${id}/complete`, { method: 'POST' }).then(parseResponse),
  deleteTask: (id) =>
    fetch(`${API_BASE}/tasks/${id}`, { method: 'DELETE' }).then(parseResponse),

  // Weather
  getWeather: (city, days = 5) =>
    fetch(`${API_BASE}/weather?city=${encodeURIComponent(city)}&days=${days}`).then(parseResponse),
  getCurrentWeather: (city) =>
    fetch(`${API_BASE}/weather/current${city ? `?city=${encodeURIComponent(city)}` : ''}`).then(parseResponse),
  getWeatherForecast: (city, days = 7) =>
    fetch(`${API_BASE}/weather/forecast?days=${days}${city ? `&city=${encodeURIComponent(city)}` : ''}`).then(parseResponse),

  // Tools
  listTools: () => fetch(`${API_BASE}/tools`).then(parseResponse),
  executeTool: (payload) =>
    fetch(`${API_BASE}/tools/execute`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(parseResponse),
  listToolLogs: (limit = 40) =>
    fetch(`${API_BASE}/tools/logs?limit=${limit}`).then(parseResponse),
};
