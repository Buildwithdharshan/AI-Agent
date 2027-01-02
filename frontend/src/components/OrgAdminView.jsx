import { useCallback, useEffect, useState } from 'react';
import {
  Ban,
  Building2,
  CheckCircle2,
  Copy,
  FileText,
  History,
  KeyRound,
  Link2,
  Pencil,
  RefreshCw,
  RotateCcw,
  Shield,
  Trash2,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { saasApi } from '../lib/saasApi';
import { MemberDocumentPickerModal } from './MemberDocumentPickerModal';
import { OrgLifecyclePanel } from './OrgLifecyclePanel';

function generateSecureTempPassword() {
  const charset = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789!@#$%&*';
  const buf = new Uint32Array(16);
  if (globalThis.crypto?.getRandomValues) {
    globalThis.crypto.getRandomValues(buf);
  } else {
    for (let i = 0; i < buf.length; i++) buf[i] = Math.floor(Math.random() * 2**32);
  }
  return Array.from(buf, (n) => charset[n % charset.length]).join('');
}

export function OrgAdminView({ documents = [] }) {
  const { activeOrgId, activeOrg, isAdmin, user, refreshProfile, switchOrganization } = useAuth();
  const [overview, setOverview] = useState(null);
  const [orgDetails, setOrgDetails] = useState(null);
  const [editingOrg, setEditingOrg] = useState(false);
  const [orgForm, setOrgForm] = useState({
    name: '',
    display_name: '',
    description: '',
    website: '',
    contact_number: '',
    address: '',
    logo_url: '',
  });
  const [savingOrg, setSavingOrg] = useState(false);
  const [includeRemoved, setIncludeRemoved] = useState(false);
  const [members, setMembers] = useState([]);
  const [auditLogs, setAuditLogs] = useState([]);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [assignModalMember, setAssignModalMember] = useState(null);
  const [savingAssignments, setSavingAssignments] = useState(false);

  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [phoneNumber, setPhoneNumber] = useState('');
  const [tempPassword, setTempPassword] = useState('');
  const [role, setRole] = useState('member');
  const [creating, setCreating] = useState(false);

  const [oneTimeCreds, setOneTimeCreds] = useState(null);
  const [copied, setCopied] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');

  const loadAll = useCallback(async () => {
    if (!activeOrgId || !isAdmin) return;
    try {
      const [ov, orgInfo, mems, logs] = await Promise.all([
        saasApi.getOverview(activeOrgId),
        saasApi.getOrganization(activeOrgId),
        saasApi.listMembers(activeOrgId, includeRemoved),
        saasApi.listAuditLogs(activeOrgId, 40),
      ]);
      setOverview(ov);
      setOrgDetails(orgInfo);
      if (orgInfo) {
        setOrgForm({
          name: orgInfo.name || '',
          display_name: orgInfo.display_name || '',
          description: orgInfo.description || '',
          website: orgInfo.website || '',
          contact_number: orgInfo.contact_number || '',
          address: orgInfo.address || '',
          logo_url: orgInfo.logo_url || '',
        });
      }
      setMembers(mems || []);
      setAuditLogs(logs || []);
    } catch (err) {
      setError(err.message || 'Could not load organization admin data.');
    }
  }, [activeOrgId, isAdmin, includeRemoved]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleSaveOrgDetails = async (e) => {
    e.preventDefault();
    setSavingOrg(true);
    setError('');
    setStatus('');
    try {
      await saasApi.updateOrganization(activeOrgId, {
        name: orgForm.name.trim(),
        display_name: orgForm.display_name.trim() || null,
        description: orgForm.description.trim() || null,
        website: orgForm.website.trim() || null,
        contact_number: orgForm.contact_number.trim() || null,
        address: orgForm.address.trim() || null,
        logo_url: orgForm.logo_url.trim() || null,
      });
      setEditingOrg(false);
      await refreshProfile();
      await loadAll();
      setStatus('Organization details updated.');
    } catch (err) {
      setError(err.message || 'Could not update organization details.');
    } finally {
      setSavingOrg(false);
    }
  };

  const handleRestoreMember = async (member) => {
    setError('');
    setStatus('');
    try {
      await saasApi.restoreMember(activeOrgId, member.user_id);
      setStatus(`Restored ${member.email} to ${orgDetails?.display_name || activeOrg?.name}. No duplicate user or memory records were created.`);
      loadAll();
    } catch (err) {
      setError(err.message || 'Could not restore member.');
    }
  };

  if (!isAdmin) {
    return (
      <div className="mx-auto max-w-2xl p-8 text-center">
        <div className="glass-card rounded-3xl p-8">
          <Shield className="mx-auto h-10 w-10 text-amber-400" />
          <h2 className="mt-4 text-lg font-bold text-slate-900 dark:text-white">Admin Access Required</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-[#9cb2d3]">
            Only organization administrators can manage members, permissions, document assignments, and audit logs.
          </p>
        </div>
      </div>
    );
  }

  const resetCreateForm = () => {
    setFullName('');
    setEmail('');
    setPhoneNumber('');
    setTempPassword('');
    setRole('member');
  };

  const openCreateModal = () => {
    setError('');
    resetCreateForm();
    setTempPassword(generateSecureTempPassword());
    setShowCreateModal(true);
  };

  const handleCreateMember = async (e) => {
    e.preventDefault();
    setCreating(true);
    setError('');
    setStatus('');
    setOneTimeCreds(null);
    try {
      const res = await saasApi.createMemberDirectly(activeOrgId, {
        full_name: fullName.trim(),
        email: email.trim(),
        phone_number: phoneNumber.trim() || null,
        temporary_password: tempPassword.trim() || null,
        role,
      });
      setShowCreateModal(false);
      resetCreateForm();
      if (res.created_new_user && res.temporary_password) {
        setOneTimeCreds({
          full_name: res.full_name,
          email: res.email,
          temporary_password: res.temporary_password,
          expires_at: res.temporary_password_expires_at,
        });
        setStatus(`Created member account for ${res.full_name} (${res.email}).`);
      } else {
        setStatus(
          `Added existing Nexora AI user ${res.email} to ${activeOrg?.name} as ${res.role}. Their existing password was preserved.`
        );
      }
      loadAll();
    } catch (err) {
      setError(err.message || 'Could not create member account.');
    } finally {
      setCreating(false);
    }
  };

  const handleResetAccess = async (member) => {
    setError('');
    setStatus('');
    setOneTimeCreds(null);
    try {
      const res = await saasApi.resetMemberAccess(activeOrgId, member.user_id);
      setOneTimeCreds({
        full_name: member.full_name,
        email: res.email,
        temporary_password: res.temporary_password,
        expires_at: res.temporary_password_expires_at,
      });
      setStatus(`Issued a new temporary password for ${member.email}. Previous sessions were revoked.`);
      loadAll();
    } catch (err) {
      setError(err.message || 'Could not reset member access.');
    }
  };

  const handleToggleMembershipStatus = async (member) => {
    setError('');
    setStatus('');
    const nextStatus = member.status === 'disabled' ? 'active' : 'disabled';
    try {
      await saasApi.updateMember(activeOrgId, member.user_id, { status: nextStatus });
      setStatus(`${member.email} membership ${nextStatus === 'active' ? 'reactivated' : 'disabled'}.`);
      loadAll();
    } catch (err) {
      setError(err.message || 'Could not update membership status.');
    }
  };

  const handleSaveMemberAssignments = async (documentIds) => {
    if (!assignModalMember) return;
    setSavingAssignments(true);
    setError('');
    setStatus('');
    try {
      await saasApi.setMemberAssignments(activeOrgId, assignModalMember.user_id, documentIds);
      setStatus(
        `Updated document assignments for ${assignModalMember.full_name} (${documentIds.length} assigned).`
      );
      setAssignModalMember(null);
      await loadAll();
    } catch (err) {
      setError(err.message || 'Could not save document assignments.');
    } finally {
      setSavingAssignments(false);
    }
  };

  const handleRemoveSingleAssignedDoc = async (member, docId, docName) => {
    setError('');
    setStatus('');
    try {
      await saasApi.removeSingleAssignment(activeOrgId, member.user_id, docId);
      setStatus(`Revoked '${docName}' from ${member.full_name}.`);
      await loadAll();
    } catch (err) {
      setError(err.message || 'Could not revoke document assignment.');
    }
  };

  const handleChangeRole = async (member, nextRole) => {
    try {
      await saasApi.updateMember(activeOrgId, member.user_id, { role: nextRole });
      loadAll();
    } catch (err) {
      setError(err.message || 'Could not change role.');
    }
  };

  const handleRemove = async (member) => {
    const ok = window.confirm(
      `Remove ${member.email} from ${orgDetails?.display_name || activeOrg?.name}?\n\nAccess will be revoked immediately. Their account identity, historical conversations, personal memories, and audit logs will be safely preserved.`
    );
    if (!ok) return;
    try {
      await saasApi.removeMember(activeOrgId, member.user_id);
      setStatus(`Removed ${member.email} from ${orgDetails?.display_name || activeOrg?.name}. Access was revoked immediately while preserving historical data.`);
      loadAll();
    } catch (err) {
      setError(err.message || 'Could not remove member.');
    }
  };

  const copyCredentials = () => {
    if (!oneTimeCreds) return;
    const text = `Nexora AI Login Details\nName: ${oneTimeCreds.full_name}\nEmail: ${oneTimeCreds.email}\nTemporary Password: ${oneTimeCreds.temporary_password}\n(You will be required to change this password on first sign-in.)`;
    navigator.clipboard?.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="mx-auto max-w-6xl p-4 sm:p-6 lg:p-8 space-y-6 animate-fade-in">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-teal-700 dark:text-[#01e5d4]">
            <Building2 className="h-3.5 w-3.5" />
            Organization Admin
          </div>
          <h2 className="mt-1 text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            {activeOrg?.name}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-[#9cb2d3] max-w-2xl">
            Create member accounts directly, assign each member one document, and review organization audit logs. Standard features (AI Chat, Calculator, Weather, Tasks, and personal chat history) are automatically enabled for all members.
          </p>
        </div>
        <button
          type="button"
          onClick={openCreateModal}
          className="nexora-btn-primary inline-flex items-center gap-2 rounded-2xl px-5 py-2.5 text-xs"
        >
          <UserPlus className="h-4 w-4" />
          Create Member
        </button>
      </div>

      {error && (
        <div className="glass-alert-error rounded-2xl px-4 py-3 text-xs text-rose-700 dark:text-rose-200">
          {error}
        </div>
      )}
      {status && (
        <div className="glass-alert-success flex items-start gap-2 rounded-2xl px-4 py-3 text-xs text-teal-800 dark:text-[#5eead4]">
          <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
          <span>{status}</span>
        </div>
      )}

      {/* One-Time Temporary Credentials Banner */}
      {oneTimeCreds && (
        <div className="glass-alert-warning rounded-3xl p-5 space-y-3 text-xs">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="font-bold text-amber-900 dark:text-amber-200">
                One-Time Temporary Login Credentials — Save or Share Now
              </div>
              <p className="mt-0.5 text-[11px] text-amber-800 dark:text-amber-300/90">
                No email delivery is configured. Share these credentials securely — the member must change this password on first login. Closing this card clears it permanently.
              </p>
            </div>
            <button
              onClick={() => setOneTimeCreds(null)}
              className="glass-icon-btn rounded-xl p-1 text-amber-700 dark:text-amber-300"
              title="Dismiss credentials"
              aria-label="Dismiss credentials"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="glass-card-subtle grid grid-cols-1 sm:grid-cols-2 gap-2.5 rounded-2xl p-3.5 font-mono text-[11px]">
            <div>
              <span className="text-slate-500 dark:text-[#8ea9d0]">Email: </span>
              <span className="text-slate-900 dark:text-white font-semibold">{oneTimeCreds.email}</span>
            </div>
            <div>
              <span className="text-slate-500 dark:text-[#8ea9d0]">Temp Password: </span>
              <span className="text-teal-700 dark:text-[#01e5d4] font-semibold select-all">
                {oneTimeCreds.temporary_password}
              </span>
            </div>
          </div>
          <button
            type="button"
            onClick={copyCredentials}
            className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-[11px] font-medium text-teal-800 dark:text-[#01e5d4]"
          >
            <Copy className="h-3.5 w-3.5" />
            {copied ? 'Copied login details' : 'Copy login details'}
          </button>
        </div>
      )}

      {/* Real DB Overview Cards — elevated glass, accent glow only on primary stat */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3.5">
        {[
          { label: 'Members', value: overview?.members_count ?? '—', icon: Users, accent: true },
          { label: 'Documents', value: overview?.documents_count ?? '—', icon: FileText },
          { label: 'Assignments', value: overview?.assignments_count ?? '—', icon: Link2 },
          { label: 'My Conversations', value: overview?.conversations_count ?? '—', icon: Shield },
          { label: 'Tasks', value: overview?.tasks_count ?? '—', icon: CheckCircle2 },
        ].map(({ label, value, icon: Icon, accent }) => (
          <div
            key={label}
            className={`${accent ? 'glass-card-accent' : 'glass-card-interactive'} rounded-2xl p-5`}
          >
            <div className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[#01e5d4]/14 text-teal-700 dark:text-[#01e5d4]">
              <Icon className="h-4 w-4" />
            </div>
            <div className="mt-3 text-2xl font-bold tracking-tight text-slate-900 dark:text-white tabular-nums">{value}</div>
            <div className="mt-0.5 text-[11px] font-medium text-slate-500 dark:text-[#8ea9d0]">{label}</div>
          </div>
        ))}
      </div>

      {/* Organization Profile & Edit Organization Details */}
      <div className="glass-card rounded-3xl p-5 sm:p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            {orgDetails?.logo_url ? (
              <img
                src={orgDetails.logo_url}
                alt={`${orgDetails.display_name || orgDetails.name} logo`}
                className="h-10 w-10 rounded-xl object-cover bg-white/10"
              />
            ) : (
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#01e5d4]/14 text-teal-700 dark:text-[#01e5d4]">
                <Building2 className="h-5 w-5" />
              </div>
            )}
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                Organization Profile
              </h3>
              <p className="text-xs text-slate-500 dark:text-[#8ea9d0]">
                {orgDetails?.display_name || orgDetails?.name || activeOrg?.name}
                {orgDetails?.website ? ` · ${orgDetails.website}` : ''}
              </p>
            </div>
          </div>
          {!editingOrg && (
            <button
              type="button"
              onClick={() => setEditingOrg(true)}
              className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-medium"
            >
              <Pencil className="h-3.5 w-3.5" />
              Edit Organization Details
            </button>
          )}
        </div>

        {!editingOrg ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
            <div className="glass-card-subtle rounded-2xl p-3.5">
              <div className="text-[10px] uppercase tracking-wider text-slate-400 dark:text-[#6c83a6]">Organization Name</div>
              <div className="mt-1 font-semibold text-slate-900 dark:text-white">{orgDetails?.name || '—'}</div>
            </div>
            <div className="glass-card-subtle rounded-2xl p-3.5">
              <div className="text-[10px] uppercase tracking-wider text-slate-400 dark:text-[#6c83a6]">Display Name</div>
              <div className="mt-1 font-semibold text-slate-900 dark:text-white">{orgDetails?.display_name || orgDetails?.name || '—'}</div>
            </div>
            <div className="glass-card-subtle rounded-2xl p-3.5">
              <div className="text-[10px] uppercase tracking-wider text-slate-400 dark:text-[#6c83a6]">Contact Number</div>
              <div className="mt-1 font-semibold text-slate-900 dark:text-white">{orgDetails?.contact_number || 'Not set'}</div>
            </div>
            <div className="glass-card-subtle rounded-2xl p-3.5 sm:col-span-2">
              <div className="text-[10px] uppercase tracking-wider text-slate-400 dark:text-[#6c83a6]">Description</div>
              <div className="mt-1 text-slate-700 dark:text-[#b4c5e0]">{orgDetails?.description || 'No description added yet.'}</div>
            </div>
            <div className="glass-card-subtle rounded-2xl p-3.5">
              <div className="text-[10px] uppercase tracking-wider text-slate-400 dark:text-[#6c83a6]">Business Address</div>
              <div className="mt-1 text-slate-700 dark:text-[#b4c5e0]">{orgDetails?.address || 'Not set'}</div>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSaveOrgDetails} className="space-y-3.5 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <label className="block space-y-1">
                <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Organization Name</span>
                <input
                  required
                  minLength={2}
                  value={orgForm.name}
                  onChange={(e) => setOrgForm((f) => ({ ...f, name: e.target.value }))}
                  className="glass-input w-full rounded-xl px-3.5 py-2"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Company Display Name</span>
                <input
                  value={orgForm.display_name}
                  onChange={(e) => setOrgForm((f) => ({ ...f, display_name: e.target.value }))}
                  placeholder="Shown in greetings & header"
                  className="glass-input w-full rounded-xl px-3.5 py-2"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Website</span>
                <input
                  value={orgForm.website}
                  onChange={(e) => setOrgForm((f) => ({ ...f, website: e.target.value }))}
                  placeholder="https://company.com"
                  className="glass-input w-full rounded-xl px-3.5 py-2"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Business Contact Number</span>
                <input
                  value={orgForm.contact_number}
                  onChange={(e) => setOrgForm((f) => ({ ...f, contact_number: e.target.value }))}
                  placeholder="+91 98765 43210"
                  className="glass-input w-full rounded-xl px-3.5 py-2"
                />
              </label>
              <label className="block space-y-1 sm:col-span-2">
                <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Description</span>
                <textarea
                  rows={2}
                  value={orgForm.description}
                  onChange={(e) => setOrgForm((f) => ({ ...f, description: e.target.value }))}
                  className="glass-input w-full rounded-xl px-3.5 py-2 resize-none"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Business Address</span>
                <input
                  value={orgForm.address}
                  onChange={(e) => setOrgForm((f) => ({ ...f, address: e.target.value }))}
                  className="glass-input w-full rounded-xl px-3.5 py-2"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Organization Logo URL</span>
                <input
                  value={orgForm.logo_url}
                  onChange={(e) => setOrgForm((f) => ({ ...f, logo_url: e.target.value }))}
                  placeholder="https://company.com/logo.png"
                  className="glass-input w-full rounded-xl px-3.5 py-2"
                />
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setEditingOrg(false)}
                className="glass-btn-secondary rounded-xl px-4 py-2 font-medium"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={savingOrg}
                className="nexora-btn-primary rounded-xl px-5 py-2 font-bold"
              >
                {savingOrg ? 'Saving...' : 'Save Changes'}
              </button>
            </div>
          </form>
        )}
      </div>

      {/* Organizations & Archive Lifecycle */}
      <OrgLifecyclePanel
        activeOrgId={activeOrgId}
        activeOrgDetails={orgDetails}
        members={members}
        onOrgChanged={async () => {
          await refreshProfile();
          await loadAll();
        }}
        onSwitchOrg={async (targetOrgId) => {
          await switchOrganization(targetOrgId);
        }}
        onStatus={setStatus}
        onError={setError}
      />

      {/* Organization Members List */}
      <div className="glass-card rounded-3xl overflow-hidden">
        <div className="glass-separator-bottom flex flex-wrap items-center justify-between gap-2 px-5 py-4">
          <div className="flex items-center gap-2.5 text-sm font-bold text-slate-900 dark:text-white">
            <Users className="h-4 w-4 text-teal-600 dark:text-[#01e5d4]" />
            Organization Members ({members.length})
          </div>
          <div className="flex items-center gap-3">
            <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-[#8ea9d0] cursor-pointer">
              <input
                type="checkbox"
                checked={includeRemoved}
                onChange={(e) => setIncludeRemoved(e.target.checked)}
                className="h-3.5 w-3.5 rounded accent-[#01e5d4]"
              />
              Show removed
            </label>
            <span className="text-[11px] text-slate-500 dark:text-[#7f98bc]">Multi-document access control</span>
          </div>
        </div>
        <div className="glass-divide-y">
          {members.map((m) => (
            <div key={m.user_id} className="p-4 sm:px-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4 hover:bg-[var(--surface-glass-hover)] transition">
              <div className="min-w-0 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-slate-900 dark:text-white">{m.full_name}</span>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold uppercase ${
                      m.role === 'admin'
                        ? 'bg-[#01e5d4]/16 text-teal-800 dark:text-[#5eead4]'
                        : 'bg-[#8b5cf6]/18 text-violet-800 dark:text-[#d8b4fe]'
                    }`}
                  >
                    {m.role}
                  </span>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold uppercase ${
                      m.status === 'active'
                        ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                        : 'bg-rose-500/16 text-rose-700 dark:text-rose-300'
                    }`}
                  >
                    {m.status}
                  </span>
                  {m.must_change_password && (
                    <span className="rounded-full bg-amber-500/16 text-amber-800 dark:text-amber-300 px-2.5 py-0.5 text-[10px] font-semibold">
                      Temp PW
                    </span>
                  )}
                  {m.user_id === user?.id && <span className="text-[10px] text-slate-400">(You)</span>}
                </div>
                <div className="text-xs text-slate-500 dark:text-[#8ea9d0]">
                  {m.email}
                  {m.phone_number ? ` · ${m.phone_number}` : ''}
                </div>
                {m.role !== 'admin' && (
                  <div className="space-y-1.5 pt-0.5">
                    <div className="text-[11px] text-slate-500 dark:text-[#6c83a6]">
                      All standard features enabled · Access restricted to{' '}
                      <strong className="text-slate-700 dark:text-[#b4c5e0]">
                        {(m.assigned_documents || []).length} assigned document{(m.assigned_documents || []).length === 1 ? '' : 's'}
                      </strong>
                    </div>
                    {(m.assigned_documents || []).length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {m.assigned_documents.map((ad) => (
                          <span
                            key={ad.id}
                            className="inline-flex items-center gap-1 rounded-full bg-[#01e5d4]/12 px-2.5 py-0.5 text-[10px] font-medium text-teal-800 dark:text-[#5eead4]"
                          >
                            <FileText className="h-2.5 w-2.5" />
                            <span className="max-w-[160px] truncate">{ad.document_name}</span>
                            {m.status !== 'removed' && (
                              <button
                                type="button"
                                onClick={() => handleRemoveSingleAssignedDoc(m, ad.id, ad.document_name)}
                                className="ml-0.5 rounded-full hover:bg-rose-500/20 hover:text-rose-400 transition p-0.5"
                                title={`Remove ${ad.document_name}`}
                                aria-label={`Remove ${ad.document_name} from ${m.full_name}`}
                              >
                                <X className="h-2.5 w-2.5" />
                              </button>
                            )}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {m.status !== 'removed' && (
                  <button
                    type="button"
                    onClick={() => setAssignModalMember(m)}
                    className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-teal-700 dark:text-[#01e5d4]"
                    title={`Manage assigned documents for ${m.full_name}`}
                  >
                    <Link2 className="h-3.5 w-3.5" />
                    Assign Docs ({(m.assigned_documents || []).length})
                  </button>
                )}

                <select
                  value={m.role}
                  disabled={m.user_id === user?.id}
                  onChange={(e) => handleChangeRole(m, e.target.value)}
                  aria-label={`Role for ${m.full_name}`}
                  className="glass-input rounded-xl px-3 py-1.5 text-xs cursor-pointer disabled:opacity-50"
                >
                  <option value="member">Member</option>
                  <option value="admin">Admin</option>
                </select>

                {m.user_id !== user?.id && m.status === 'removed' && (
                  <button
                    type="button"
                    onClick={() => handleRestoreMember(m)}
                    className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-teal-700 dark:text-[#01e5d4]"
                    title="Restore removed member without duplicating user or memory data"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    Restore
                  </button>
                )}

                {m.user_id !== user?.id && m.status !== 'removed' && (
                  <>
                    <button
                      type="button"
                      onClick={() => handleResetAccess(m)}
                      className="glass-icon-btn-surface rounded-xl p-2 text-amber-600 dark:text-amber-300 hover:text-amber-500"
                      title="Reset member access (issue temp password)"
                      aria-label="Reset member access"
                    >
                      <KeyRound className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleToggleMembershipStatus(m)}
                      className="glass-icon-btn-surface rounded-xl p-2"
                      title={m.status === 'disabled' ? 'Reactivate membership' : 'Disable membership'}
                      aria-label={m.status === 'disabled' ? 'Reactivate membership' : 'Disable membership'}
                    >
                      <Ban className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleRemove(m)}
                      className="glass-icon-btn-surface rounded-xl p-2 text-rose-600 dark:text-rose-400 hover:text-rose-500"
                      title="Remove member"
                      aria-label="Remove member"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Audit Logs */}
      <div className="glass-card rounded-3xl overflow-hidden">
        <div className="glass-separator-bottom flex items-center gap-2.5 px-5 py-4 text-sm font-bold text-slate-900 dark:text-white">
          <History className="h-4 w-4 text-teal-600 dark:text-[#01e5d4]" />
          Organization Audit Logs ({auditLogs.length})
        </div>
        <div className="glass-divide-y max-h-72 overflow-y-auto text-xs">
          {auditLogs.length === 0 ? (
            <p className="p-6 text-center text-slate-500 dark:text-[#8ea9d0]">No audit events recorded yet.</p>
          ) : (
            auditLogs.map((log) => (
              <div key={log.id} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 hover:bg-[var(--surface-glass-hover)] transition">
                <div className="flex items-center gap-2.5">
                  <span className="rounded-lg bg-[#01e5d4]/14 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-teal-800 dark:text-[#5eead4]">
                    {log.action}
                  </span>
                  <span className="text-slate-600 dark:text-[#9cb2d3]">{log.resource_type || ''}</span>
                </div>
                <div className="text-[11px] text-slate-500 dark:text-[#6c83a6]">
                  {new Date(log.created_at).toLocaleString()} · {log.status}
                </div>
              </div>
            ))
          )}
        </div>
      </div>

      {/* Create Organization Member Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 p-4 backdrop-blur-md">
          <div className="glass-modal w-full max-w-lg rounded-3xl p-6 text-slate-900 dark:text-slate-100 space-y-5 animate-scale-in">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold tracking-tight">Create Organization Member</h3>
              <button
                onClick={() => setShowCreateModal(false)}
                className="glass-icon-btn rounded-xl p-1.5"
                aria-label="Close modal"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleCreateMember} className="space-y-4 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="block space-y-1.5">
                  <span className="font-medium text-slate-700 dark:text-[#b4c5e0]">Full Name</span>
                  <input
                    required
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Priya Kumar"
                    className="glass-input w-full rounded-xl px-3.5 py-2.5 text-xs"
                  />
                </label>
                <label className="block space-y-1.5">
                  <span className="font-medium text-slate-700 dark:text-[#b4c5e0]">Phone Number (optional)</span>
                  <input
                    value={phoneNumber}
                    onChange={(e) => setPhoneNumber(e.target.value)}
                    placeholder="+91 98765 43210"
                    className="glass-input w-full rounded-xl px-3.5 py-2.5 text-xs"
                  />
                </label>
              </div>

              <label className="block space-y-1.5">
                <span className="font-medium text-slate-700 dark:text-[#b4c5e0]">Email Address</span>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="priya@company.com"
                  className="glass-input w-full rounded-xl px-3.5 py-2.5 text-xs"
                />
                <span className="text-[10px] text-slate-500 dark:text-[#6c83a6]">
                  If this email already belongs to a Nexora AI account, they will be added without changing their existing password.
                </span>
              </label>

              <label className="block space-y-1.5">
                <span className="font-medium text-slate-700 dark:text-[#b4c5e0]">Temporary Password (new users only)</span>
                <div className="flex gap-2">
                  <input
                    required
                    minLength={8}
                    value={tempPassword}
                    onChange={(e) => setTempPassword(e.target.value)}
                    className="glass-input flex-1 rounded-xl px-3.5 py-2.5 font-mono text-teal-800 dark:text-[#01e5d4]"
                  />
                  <button
                    type="button"
                    onClick={() => setTempPassword(generateSecureTempPassword())}
                    className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 font-medium"
                    title="Generate secure temporary password"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    Generate
                  </button>
                </div>
                <span className="text-[10px] text-slate-500 dark:text-[#6c83a6]">
                  Expires in 72 hours. Member must set their own password on first login.
                </span>
              </label>

              <label className="block space-y-1.5">
                <span className="font-medium text-slate-700 dark:text-[#b4c5e0]">Organization Role</span>
                <select
                  value={role}
                  onChange={(e) => setRole(e.target.value)}
                  className="glass-input w-full rounded-xl px-3.5 py-2.5 cursor-pointer"
                >
                  <option value="member">Member (assigned document only)</option>
                  <option value="admin">Admin (full organization management)</option>
                </select>
              </label>

              {role === 'member' && (
                <div className="glass-card-subtle rounded-2xl px-4 py-3 text-[11px] text-slate-600 dark:text-[#9cb2d3]">
                  Members automatically get access to <strong className="text-slate-900 dark:text-white">AI Chat, Calculator, Weather, Tasks</strong>, and their private chat history. Only document access is restricted to the single document you assign.
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="glass-btn-secondary rounded-xl px-4 py-2 font-medium"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="nexora-btn-primary rounded-xl px-5 py-2 font-bold"
                >
                  {creating ? 'Creating...' : 'Create Member'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      <MemberDocumentPickerModal
        open={Boolean(assignModalMember)}
        member={assignModalMember}
        documents={documents}
        busy={savingAssignments}
        onSave={handleSaveMemberAssignments}
        onClose={() => setAssignModalMember(null)}
      />
    </div>
  );
}
