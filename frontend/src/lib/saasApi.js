const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api';

const STORAGE_ACCESS = 'nexora_access_token';
const STORAGE_REFRESH = 'nexora_refresh_token';
const STORAGE_ORG = 'nexora_active_org_id';
const RESUME_KEY_PREFIX = 'nexora_upload_resume_';

// Monotonic session epoch incremented on login, logout, user switch, and org switch.
// Async callers capture this before sending a request and discard results if it changed.
let _sessionEpoch = 0;
let _activeUserId = null;

export function getSessionEpoch() {
  return _sessionEpoch;
}

export function bumpSessionEpoch() {
  _sessionEpoch += 1;
  return _sessionEpoch;
}

export function getActiveUserId() {
  return _activeUserId;
}

export function setActiveUserId(userId) {
  _activeUserId = userId || null;
}

export const tokenStore = {
  getAccess: () => {
    try { return localStorage.getItem(STORAGE_ACCESS) || ''; } catch { return ''; }
  },
  getRefresh: () => {
    try { return localStorage.getItem(STORAGE_REFRESH) || ''; } catch { return ''; }
  },
  getOrgId: () => {
    try { return localStorage.getItem(STORAGE_ORG) || ''; } catch { return ''; }
  },
  save: ({ access_token, refresh_token, active_organization_id }) => {
    try {
      if (access_token) localStorage.setItem(STORAGE_ACCESS, access_token);
      if (refresh_token) localStorage.setItem(STORAGE_REFRESH, refresh_token);
      if (active_organization_id !== undefined) {
        if (active_organization_id) localStorage.setItem(STORAGE_ORG, active_organization_id);
        else localStorage.removeItem(STORAGE_ORG);
      }
    } catch {
      // ignore storage errors
    }
  },
  setOrgId: (orgId) => {
    try {
      if (orgId) localStorage.setItem(STORAGE_ORG, orgId);
      else localStorage.removeItem(STORAGE_ORG);
    } catch {
      // ignore
    }
  },
  clear: () => {
    try {
      localStorage.removeItem(STORAGE_ACCESS);
      localStorage.removeItem(STORAGE_REFRESH);
      localStorage.removeItem(STORAGE_ORG);
      // Clear any pending resumable upload session IDs belonging to the previous account
      const keysToRemove = [];
      for (let i = 0; i < localStorage.length; i += 1) {
        const k = localStorage.key(i);
        if (k && (k.startsWith(RESUME_KEY_PREFIX) || k.startsWith('nexora_chat_') || k.startsWith('nexora_conv_'))) {
          keysToRemove.push(k);
        }
      }
      keysToRemove.forEach((k) => localStorage.removeItem(k));
    } catch {
      // ignore
    }
    _activeUserId = null;
    bumpSessionEpoch();
  },
};

export function authHeaders(extra = {}) {
  const headers = { ...extra };
  const token = tokenStore.getAccess();
  const orgId = tokenStore.getOrgId();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (orgId) headers['X-Organization-Id'] = orgId;
  return headers;
}

async function parseJson(res) {
  if (res.status === 204) return null;
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('application/json') ? await res.json() : await res.text();
  if (!res.ok) {
    const msg =
      (data && data.error && data.error.message) ||
      (data && data.detail) ||
      (typeof data === 'string' && data) ||
      `Request failed (${res.status})`;
    const err = new Error(msg);
    err.status = res.status;
    err.code = data?.error?.code;
    throw err;
  }
  return data;
}

export const saasApi = {
  // Authentication
  register: (payload) =>
    fetch(`${API_BASE}/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(parseJson),

  login: (payload) =>
    fetch(`${API_BASE}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(parseJson),

  refresh: (refresh_token) =>
    fetch(`${API_BASE}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token }),
    }).then(parseJson),

  logout: (tokenOverride = null) => {
    const hdrs = tokenOverride
      ? { Authorization: `Bearer ${tokenOverride}` }
      : authHeaders();
    return fetch(`${API_BASE}/auth/logout`, {
      method: 'POST',
      headers: hdrs,
    }).catch(() => null);
  },

  me: () =>
    fetch(`${API_BASE}/auth/me`, {
      headers: authHeaders(),
    }).then(parseJson),

  requestPasswordReset: (email) =>
    fetch(`${API_BASE}/auth/password-reset/request`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    }).then(parseJson),

  confirmPasswordReset: (token, new_password) =>
    fetch(`${API_BASE}/auth/password-reset/confirm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token, new_password }),
    }).then(parseJson),

  updateProfile: (payload) =>
    fetch(`${API_BASE}/auth/me`, {
      method: 'PATCH',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
    }).then(parseJson),

  changePassword: (current_password, new_password, confirm_password = null) =>
    fetch(`${API_BASE}/auth/change-password`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({
        current_password,
        new_password,
        ...(confirm_password !== null ? { confirm_password } : {}),
      }),
    }).then(parseJson),

  // Organizations
  getOrganization: (orgId) =>
    fetch(`${API_BASE}/organizations/${orgId}`, { headers: authHeaders() }).then(parseJson),

  listOrganizations: () =>
    fetch(`${API_BASE}/organizations`, { headers: authHeaders() }).then(parseJson),

  createOrganization: (name, description = '', parentOrganizationId = null) =>
    fetch(`${API_BASE}/organizations`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({
        name,
        description: description || null,
        ...(parentOrganizationId ? { parent_organization_id: parentOrganizationId } : {}),
      }),
    }).then(parseJson),

  listManagedOrganizations: (orgId, includeArchived = true) =>
    fetch(`${API_BASE}/organizations/${orgId}/managed${includeArchived ? '?include_archived=true' : '?include_archived=false'}`, {
      headers: authHeaders(),
    }).then(parseJson),

  getOrganizationDependencies: (orgId) =>
    fetch(`${API_BASE}/organizations/${orgId}/dependencies`, {
      headers: authHeaders(),
    }).then(parseJson),

  archiveOrganization: (orgId) =>
    fetch(`${API_BASE}/organizations/${orgId}/archive`, {
      method: 'POST',
      headers: authHeaders(),
    }).then(parseJson),

  restoreOrganization: (orgId) =>
    fetch(`${API_BASE}/organizations/${orgId}/restore`, {
      method: 'POST',
      headers: authHeaders(),
    }).then(parseJson),

  transferOrganizationOwnership: (orgId, new_owner_user_id) =>
    fetch(`${API_BASE}/organizations/${orgId}/transfer-ownership`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ new_owner_user_id }),
    }).then(parseJson),

  deleteOrganizationPermanently: (orgId, confirmName, confirmEarlyPurge = false) => {
    const params = new URLSearchParams({ confirm_name: confirmName });
    if (confirmEarlyPurge) params.set('confirm_early_purge', 'true');
    return fetch(`${API_BASE}/organizations/${orgId}?${params.toString()}`, {
      method: 'DELETE',
      headers: authHeaders(),
    }).then(parseJson);
  },

  switchOrganization: (orgId) =>
    fetch(`${API_BASE}/organizations/${orgId}/switch`, {
      method: 'POST',
      headers: authHeaders(),
    }).then(parseJson),

  getOverview: (orgId) =>
    fetch(`${API_BASE}/organizations/${orgId}/overview`, {
      headers: authHeaders(),
    }).then(parseJson),

  updateOrganization: (orgId, payload) =>
    fetch(`${API_BASE}/organizations/${orgId}`, {
      method: 'PATCH',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
    }).then(parseJson),

  // Members & Permissions
  listMembers: (orgId, includeRemoved = false) =>
    fetch(`${API_BASE}/organizations/${orgId}/members${includeRemoved ? '?include_removed=true' : ''}`, {
      headers: authHeaders(),
    }).then(parseJson),

  restoreMember: (orgId, userId) =>
    fetch(`${API_BASE}/organizations/${orgId}/members/${userId}/restore`, {
      method: 'POST',
      headers: authHeaders(),
    }).then(parseJson),

  createMemberDirectly: (orgId, payload) =>
    fetch(`${API_BASE}/organizations/${orgId}/members/create`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
    }).then(parseJson),

  resetMemberAccess: (orgId, userId) =>
    fetch(`${API_BASE}/organizations/${orgId}/members/${userId}/reset-access`, {
      method: 'POST',
      headers: authHeaders(),
    }).then(parseJson),

  inviteMember: (orgId, payload) =>
    fetch(`${API_BASE}/organizations/${orgId}/members`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
    }).then(parseJson),

  acceptInvitation: (token) =>
    fetch(`${API_BASE}/organizations/invitations/accept`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ token }),
    }).then(parseJson),

  updateMember: (orgId, userId, payload) =>
    fetch(`${API_BASE}/organizations/${orgId}/members/${userId}`, {
      method: 'PATCH',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
    }).then(parseJson),

  removeMember: (orgId, userId) =>
    fetch(`${API_BASE}/organizations/${orgId}/members/${userId}`, {
      method: 'DELETE',
      headers: authHeaders(),
    }).then(parseJson),

  // Document Assignments (multi-document per member)
  listAssignments: (orgId) =>
    fetch(`${API_BASE}/organizations/${orgId}/assignments`, {
      headers: authHeaders(),
    }).then(parseJson),

  assignDocument: (orgId, user_id, document_id) =>
    fetch(`${API_BASE}/organizations/${orgId}/assignments`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ user_id, document_id }),
    }).then(parseJson),

  setMemberAssignments: (orgId, userId, document_ids) =>
    fetch(`${API_BASE}/organizations/${orgId}/assignments/${userId}`, {
      method: 'PUT',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ document_ids }),
    }).then(parseJson),

  removeSingleAssignment: (orgId, userId, documentId) =>
    fetch(`${API_BASE}/organizations/${orgId}/assignments/${userId}/${documentId}`, {
      method: 'DELETE',
      headers: authHeaders(),
    }).then(parseJson),

  removeAssignment: (orgId, userId) =>
    fetch(`${API_BASE}/organizations/${orgId}/assignments/${userId}`, {
      method: 'DELETE',
      headers: authHeaders(),
    }).then(parseJson),

  getMyAssignment: (orgId) =>
    fetch(`${API_BASE}/organizations/${orgId}/my-assignment`, {
      headers: authHeaders(),
    }).then(parseJson),

  // Audit Logs
  listAuditLogs: (orgId, limit = 60) =>
    fetch(`${API_BASE}/organizations/${orgId}/audit-logs?limit=${limit}`, {
      headers: authHeaders(),
    }).then(parseJson),
};
