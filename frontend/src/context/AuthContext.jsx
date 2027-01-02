import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import {
  bumpSessionEpoch,
  getSessionEpoch,
  saasApi,
  setActiveUserId,
  tokenStore,
} from '../lib/saasApi';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [organizations, setOrganizations] = useState([]);
  const [activeOrgId, setActiveOrgId] = useState(() => tokenStore.getOrgId() || null);
  const [loading, setLoading] = useState(true);
  const [orgVersion, setOrgVersion] = useState(0); // increments on login, logout, user switch, or org switch
  const cleanupHandlersRef = useRef(new Set());

  const registerSessionCleanup = useCallback((handler) => {
    cleanupHandlersRef.current.add(handler);
    return () => {
      cleanupHandlersRef.current.delete(handler);
    };
  }, []);

  const runSessionCleanups = useCallback((reason = 'logout') => {
    bumpSessionEpoch();
    cleanupHandlersRef.current.forEach((fn) => {
      try {
        fn(reason);
      } catch {
        // never let one cleanup handler block logout
      }
    });
  }, []);

  const applyAuthPayload = useCallback(
    (data, { reason = 'login' } = {}) => {
      // Always wipe previous user-scoped UI state & cancel in-flight requests BEFORE hydrating the new account
      runSessionCleanups(reason);
      tokenStore.save({
        access_token: data.access_token,
        refresh_token: data.refresh_token,
        active_organization_id: data.active_organization_id,
      });
      setActiveUserId(data.user?.id || null);
      setUser(data.user || null);
      setOrganizations(data.organizations || []);
      setActiveOrgId(data.active_organization_id || data.organizations?.[0]?.id || null);
      setOrgVersion((v) => v + 1);
    },
    [runSessionCleanups]
  );

  const clearSession = useCallback(
    (reason = 'logout') => {
      runSessionCleanups(reason);
      tokenStore.clear();
      setActiveUserId(null);
      setUser(null);
      setOrganizations([]);
      setActiveOrgId(null);
      setOrgVersion((v) => v + 1);
    },
    [runSessionCleanups]
  );

  const refreshProfile = useCallback(async () => {
    const token = tokenStore.getAccess();
    if (!token) {
      setActiveUserId(null);
      setLoading(false);
      return;
    }
    const epochAtStart = getSessionEpoch();
    try {
      const data = await saasApi.me();
      if (getSessionEpoch() !== epochAtStart) return;
      setActiveUserId(data.user?.id || null);
      setUser(data.user);
      setOrganizations(data.organizations || []);
      const nextOrg =
        data.active_organization_id ||
        data.organizations?.[0]?.id ||
        null;
      tokenStore.setOrgId(nextOrg);
      setActiveOrgId(nextOrg);
    } catch {
      if (getSessionEpoch() !== epochAtStart) return;
      const rt = tokenStore.getRefresh();
      if (rt) {
        try {
          const refreshed = await saasApi.refresh(rt);
          if (getSessionEpoch() !== epochAtStart) return;
          applyAuthPayload(refreshed, { reason: 'refresh' });
        } catch {
          if (getSessionEpoch() === epochAtStart) clearSession('auth_expired');
        }
      } else {
        clearSession('auth_expired');
      }
    } finally {
      setLoading(false);
    }
  }, [applyAuthPayload, clearSession]);

  useEffect(() => {
    refreshProfile();
  }, [refreshProfile]);

  const login = useCallback(
    async (email, password) => {
      // Clear any leftover state from a previous session immediately
      runSessionCleanups('pre_login');
      const data = await saasApi.login({ email, password });
      applyAuthPayload(data, { reason: 'login' });
      return data;
    },
    [applyAuthPayload, runSessionCleanups]
  );

  const register = useCallback(
    async ({ email, fullName, password, organizationName }) => {
      runSessionCleanups('pre_register');
      const data = await saasApi.register({
        email,
        full_name: fullName,
        password,
        organization_name: organizationName || null,
      });
      applyAuthPayload(data, { reason: 'register' });
      return data;
    },
    [applyAuthPayload, runSessionCleanups]
  );

  const logout = useCallback(async () => {
    // 1. Capture token to revoke server-side before clearing client storage
    const accessToken = tokenStore.getAccess();
    // 2. Immediately stop new requests, cancel pending requests/streams, and clear all user-specific UI/cache state
    clearSession('logout');
    // 3. Invalidate the authenticated session on the backend
    if (accessToken) {
      await saasApi.logout(accessToken);
    }
  }, [clearSession]);

  const createOrganization = useCallback(
    async (name, description = '', parentOrgId = null) => {
      const org = await saasApi.createOrganization(name, description, parentOrgId);
      runSessionCleanups('org_switch');
      tokenStore.setOrgId(org.id);
      const list = await saasApi.listOrganizations();
      setOrganizations(list || []);
      setActiveOrgId(org.id);
      setOrgVersion((v) => v + 1);
      return org;
    },
    [runSessionCleanups]
  );

  const switchOrganization = useCallback(
    async (orgId) => {
      runSessionCleanups('org_switch');
      const res = await saasApi.switchOrganization(orgId);
      tokenStore.setOrgId(res.active_organization_id);
      setActiveOrgId(res.active_organization_id);
      setOrganizations((prev) =>
        prev.map((o) =>
          o.id === res.active_organization_id
            ? { ...o, role: res.role, permissions: res.permissions }
            : o
        )
      );
      setOrgVersion((v) => v + 1);
      return res;
    },
    [runSessionCleanups]
  );

  const acceptInvitation = useCallback(
    async (token) => {
      const res = await saasApi.acceptInvitation(token);
      runSessionCleanups('org_switch');
      tokenStore.setOrgId(res.organization_id);
      const list = await saasApi.listOrganizations();
      setOrganizations(list || []);
      setActiveOrgId(res.organization_id);
      setOrgVersion((v) => v + 1);
      return res;
    },
    [runSessionCleanups]
  );

  const activeOrg = useMemo(
    () => organizations.find((o) => o.id === activeOrgId) || null,
    [organizations, activeOrgId]
  );

  const role = activeOrg?.role || null;
  const permissions = useMemo(() => new Set(activeOrg?.permissions || []), [activeOrg]);
  const isAdmin = role === 'admin';
  const hasPermission = useCallback(
    (perm) => isAdmin || permissions.has(perm),
    [isAdmin, permissions]
  );

  const value = useMemo(
    () => ({
      user,
      organizations,
      activeOrg,
      activeOrgId,
      role,
      isAdmin,
      permissions,
      hasPermission,
      loading,
      orgVersion,
      isAuthenticated: Boolean(user),
      registerSessionCleanup,
      login,
      register,
      logout,
      createOrganization,
      switchOrganization,
      acceptInvitation,
      refreshProfile,
    }),
    [
      user,
      organizations,
      activeOrg,
      activeOrgId,
      role,
      isAdmin,
      permissions,
      hasPermission,
      loading,
      orgVersion,
      registerSessionCleanup,
      login,
      register,
      logout,
      createOrganization,
      switchOrganization,
      acceptInvitation,
      refreshProfile,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
