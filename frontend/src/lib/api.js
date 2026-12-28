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
  // Health, Settings & Dashboard
  getHealth: () => fetch(`${API_BASE}/health`).then(parseResponse),
  getSettings: () => fetch(`${API_BASE}/settings`).then(parseResponse),
  getDashboardSummary: () => fetch(`${API_BASE}/dashboard/summary`).then(parseResponse),

  // General & RAG Conversations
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
  renameConversation: (id, title, documentIds) =>
    fetch(`${API_BASE}/conversations/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, ...(documentIds !== undefined ? { document_ids: documentIds } : {}) }),
    }).then(parseResponse),
  deleteConversation: (id) =>
    fetch(`${API_BASE}/conversations/${id}`, { method: 'DELETE' }).then(parseResponse),

  // Streaming Chat (SSE)
  async streamChat({
    message,
    conversationId,
    chatType = 'general',
    useRag = true,
    documentIds = null,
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

  // Dedicated RAG endpoints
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
  ragChat: (payload) =>
    fetch(`${API_BASE}/rag/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(parseResponse),

  // Documents & RAG Upload/Query
  listDocuments: () => fetch(`${API_BASE}/documents`).then(parseResponse),
  uploadDocument: (file) => {
    const form = new FormData();
    form.append('file', file);
    return fetch(`${API_BASE}/rag/upload`, {
      method: 'POST',
      body: form,
    }).then(parseResponse);
  },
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

  // MCP Tools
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
