import { useState } from 'react';
import { Building2, Check, ChevronDown, Plus, X } from 'lucide-react';
import { useAuth } from '../context/AuthContext';

export function OrganizationSwitcher({ collapsed = false, onSwitched }) {
  const {
    organizations,
    activeOrg,
    activeOrgId,
    role,
    switchOrganization,
    createOrganization,
  } = useAuth();
  const canCreateOrg =
    organizations.length === 0 || organizations.some((o) => o.role === 'admin');
  const [open, setOpen] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [desc, setDesc] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const handleSwitch = async (orgId) => {
    setOpen(false);
    if (orgId === activeOrgId) return;
    try {
      await switchOrganization(orgId);
      onSwitched?.(orgId);
    } catch {
      // handled cleanly by UI
    }
  };

  const handleCreate = async (e) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError('');
    try {
      const org = await createOrganization(name.trim(), desc.trim(), activeOrgId || null);
      setName('');
      setDesc('');
      setShowCreate(false);
      setOpen(false);
      onSwitched?.(org.id);
    } catch (err) {
      setError(err.message || 'Could not create organization.');
    } finally {
      setBusy(false);
    }
  };

  if (collapsed) {
    return (
      <button
        onClick={() => {
          if (canCreateOrg) setShowCreate(true);
        }}
        title={activeOrg ? `${activeOrg.display_name || activeOrg.name} (${role})` : (canCreateOrg ? 'Create organization' : 'Organization')}
        className={`glass-icon-btn-surface mx-auto flex h-10 w-10 items-center justify-center rounded-xl text-teal-700 dark:text-[#01e5d4] ${canCreateOrg ? 'cursor-pointer' : 'cursor-default'}`}
      >
        <Building2 className="h-4 w-4" />
      </button>
    );
  }

  return (
    <div className="relative px-3">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="glass-card-subtle flex w-full items-center justify-between gap-2.5 rounded-2xl px-3 py-2.5 text-left text-xs transition hover:bg-[var(--surface-glass-hover)]"
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#01e5d4]/14 text-teal-700 dark:text-[#01e5d4]">
            <Building2 className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="truncate text-[12.5px] font-semibold text-slate-900 dark:text-white">
              {activeOrg?.display_name || activeOrg?.name || 'No organization'}
            </div>
            <div className="text-[10px] font-medium uppercase tracking-[0.06em] text-slate-500 dark:text-[#7f98bc]">
              {role === 'admin' ? 'Admin / Owner' : role === 'member' ? 'Member' : 'Select org'}
            </div>
          </div>
        </div>
        <ChevronDown className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform duration-200 ${open ? 'rotate-180' : ''}`} />
      </button>

      {open && (
        <div className="glass-dropdown absolute left-3 right-3 top-full z-40 mt-2 rounded-2xl p-1.5 animate-scale-in">
          <div className="max-h-48 overflow-y-auto space-y-0.5">
            {organizations.map((org) => {
              const active = org.id === activeOrgId;
              return (
                <button
                  key={org.id}
                  type="button"
                  onClick={() => handleSwitch(org.id)}
                  className={`flex w-full items-center justify-between gap-2 rounded-xl px-3 py-2 text-left text-xs transition ${
                    active
                      ? 'glass-conv-item-active text-teal-800 dark:text-[#01e5d4]'
                      : 'text-slate-700 dark:text-slate-300 hover:bg-slate-200/60 dark:hover:bg-white/[0.06]'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="truncate font-medium">{org.display_name || org.name}</div>
                    <div className="text-[10px] opacity-70 capitalize">{org.role}</div>
                  </div>
                  {active && <Check className="h-3.5 w-3.5 shrink-0" />}
                </button>
              );
            })}
          </div>
          {canCreateOrg && (
            <div className="glass-separator-top mt-1.5 pt-1.5">
              <button
                type="button"
                onClick={() => { setOpen(false); setError(''); setShowCreate(true); }}
                className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-xs font-medium text-teal-700 dark:text-[#01e5d4] hover:bg-slate-200/60 dark:hover:bg-white/[0.06] transition"
              >
                <Plus className="h-3.5 w-3.5" />
                Create organization
              </button>
            </div>
          )}
        </div>
      )}

      {showCreate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 p-4 backdrop-blur-md">
          <div className="glass-modal w-full max-w-md rounded-3xl p-6 text-slate-900 dark:text-slate-100 space-y-4 animate-scale-in">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold tracking-tight">Create Organization</h3>
              <button
                onClick={() => setShowCreate(false)}
                className="glass-icon-btn rounded-xl p-1.5"
                aria-label="Close modal"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            {error && (
              <div className="glass-alert-error rounded-2xl px-3.5 py-2.5 text-xs text-rose-700 dark:text-rose-200">
                {error}
              </div>
            )}
            <form onSubmit={handleCreate} className="space-y-3">
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Organization name (e.g. Acme Engineering)"
                className="glass-input w-full rounded-xl px-3.5 py-2.5 text-sm"
              />
              <input
                value={desc}
                onChange={(e) => setDesc(e.target.value)}
                placeholder="Short description (optional)"
                className="glass-input w-full rounded-xl px-3.5 py-2.5 text-sm"
              />
              <button disabled={busy} className="nexora-btn-primary w-full rounded-xl py-2.5 text-sm mt-1">
                {busy ? 'Creating...' : 'Create & Become Admin'}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
