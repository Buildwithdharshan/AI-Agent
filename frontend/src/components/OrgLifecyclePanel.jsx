import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Archive,
  ArchiveRestore,
  ArrowRightLeft,
  Building2,
  Plus,
  Trash2,
  UserCheck,
  X,
} from 'lucide-react';
import { saasApi } from '../lib/saasApi';

/**
 * Clean, glassmorphic organization lifecycle management panel.
 * Supports creating organizations, archiving/restoring, ownership transfer,
 * dependency validation, and confirmed permanent deletion without exposing
 * internal hierarchy labels in the UI.
 */
export function OrgLifecyclePanel({
  activeOrgId,
  activeOrgDetails,
  members = [],
  onOrgChanged,
  onSwitchOrg,
  onStatus,
  onError,
}) {
  const [managedOrgs, setManagedOrgs] = useState([]);
  const [showCreate, setShowCreate] = useState(false);
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [creating, setCreating] = useState(false);

  const [archiveTarget, setArchiveTarget] = useState(null);
  const [archiveDeps, setArchiveDeps] = useState(null);
  const [busyAction, setBusyAction] = useState(false);

  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleteDeps, setDeleteDeps] = useState(null);
  const [confirmName, setConfirmName] = useState('');
  const [confirmEarlyPurge, setConfirmEarlyPurge] = useState(false);

  const [transferTarget, setTransferTarget] = useState(null);
  const [transferCandidates, setTransferCandidates] = useState([]);
  const [selectedNewOwner, setSelectedNewOwner] = useState('');

  const loadManaged = useCallback(async () => {
    if (!activeOrgId) return;
    try {
      const list = await saasApi.listManagedOrganizations(activeOrgId, true);
      setManagedOrgs(Array.isArray(list) ? list : []);
    } catch {
      setManagedOrgs([]);
    }
  }, [activeOrgId]);

  useEffect(() => {
    loadManaged();
  }, [loadManaged]);

  const handleCreate = async (e) => {
    e.preventDefault();
    if (!newName.trim()) return;
    setCreating(true);
    onError?.('');
    onStatus?.('');
    try {
      await saasApi.createOrganization(newName.trim(), newDesc.trim(), activeOrgId);
      setNewName('');
      setNewDesc('');
      setShowCreate(false);
      await loadManaged();
      await onOrgChanged?.();
      onStatus?.(`Created organization '${newName.trim()}'.`);
    } catch (err) {
      onError?.(err.message || 'Could not create organization.');
    } finally {
      setCreating(false);
    }
  };

  const openArchiveModal = async (org) => {
    setArchiveTarget(org);
    setArchiveDeps(null);
    onError?.('');
    try {
      const deps = await saasApi.getOrganizationDependencies(org.id);
      setArchiveDeps(deps);
    } catch (err) {
      onError?.(err.message || 'Could not load organization dependencies.');
    }
  };

  const handleConfirmArchive = async () => {
    if (!archiveTarget) return;
    setBusyAction(true);
    onError?.('');
    onStatus?.('');
    try {
      await saasApi.archiveOrganization(archiveTarget.id);
      const name = archiveTarget.display_name || archiveTarget.name;
      setArchiveTarget(null);
      setArchiveDeps(null);
      await loadManaged();
      await onOrgChanged?.();
      onStatus?.(`Archived '${name}'. Access is disabled while all data remains preserved for recovery.`);
    } catch (err) {
      onError?.(err.message || 'Could not archive organization.');
    } finally {
      setBusyAction(false);
    }
  };

  const handleRestore = async (org) => {
    setBusyAction(true);
    onError?.('');
    onStatus?.('');
    try {
      await saasApi.restoreOrganization(org.id);
      await loadManaged();
      await onOrgChanged?.();
      onStatus?.(`Restored '${org.display_name || org.name}'. Access has been re-enabled.`);
    } catch (err) {
      onError?.(err.message || 'Could not restore organization.');
    } finally {
      setBusyAction(false);
    }
  };

  const openDeleteModal = async (org) => {
    setDeleteTarget(org);
    setDeleteDeps(null);
    setConfirmName('');
    setConfirmEarlyPurge(false);
    onError?.('');
    try {
      const deps = await saasApi.getOrganizationDependencies(org.id);
      setDeleteDeps(deps);
    } catch (err) {
      onError?.(err.message || 'Could not verify dependencies.');
    }
  };

  const handleConfirmDelete = async (e) => {
    e.preventDefault();
    if (!deleteTarget) return;
    setBusyAction(true);
    onError?.('');
    onStatus?.('');
    try {
      await saasApi.deleteOrganizationPermanently(
        deleteTarget.id,
        confirmName.trim(),
        confirmEarlyPurge
      );
      const name = deleteTarget.name;
      setDeleteTarget(null);
      setDeleteDeps(null);
      setConfirmName('');
      setConfirmEarlyPurge(false);
      await loadManaged();
      await onOrgChanged?.();
      onStatus?.(`Permanently deleted '${name}' and recorded an audit trail entry.`);
    } catch (err) {
      onError?.(err.message || 'Could not permanently delete organization.');
    } finally {
      setBusyAction(false);
    }
  };

  const openTransferModal = async (org, isCurrentOrg = false) => {
    setTransferTarget(org);
    setSelectedNewOwner('');
    onError?.('');
    try {
      const list = isCurrentOrg ? members : await saasApi.listMembers(org.id, false);
      const eligible = (list || []).filter(
        (m) => m.status === 'active' && m.role === 'admin' && m.user_id !== org.owner_user_id
      );
      setTransferCandidates(eligible);
      setSelectedNewOwner(eligible[0]?.user_id || '');
    } catch (err) {
      setTransferCandidates([]);
      onError?.(err.message || 'Could not load eligible administrators.');
    }
  };

  const handleConfirmTransfer = async (e) => {
    e.preventDefault();
    if (!transferTarget || !selectedNewOwner) return;
    setBusyAction(true);
    onError?.('');
    onStatus?.('');
    try {
      await saasApi.transferOrganizationOwnership(transferTarget.id, selectedNewOwner);
      setTransferTarget(null);
      setSelectedNewOwner('');
      await loadManaged();
      await onOrgChanged?.();
      onStatus?.(`Ownership of '${transferTarget.display_name || transferTarget.name}' was transferred.`);
    } catch (err) {
      onError?.(err.message || 'Could not transfer ownership.');
    } finally {
      setBusyAction(false);
    }
  };

  return (
    <div className="glass-card rounded-3xl p-5 sm:p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <Building2 className="h-4 w-4 text-teal-600 dark:text-[#01e5d4]" />
            Organizations &amp; Lifecycle
          </h3>
          <p className="mt-0.5 text-[11px] text-slate-500 dark:text-[#8ea9d0]">
            Create and manage organizations safely with archive protection, recovery periods, ownership transfer, and dependency checks.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {activeOrgDetails?.can_transfer_ownership && (
            <button
              type="button"
              onClick={() => openTransferModal(activeOrgDetails, true)}
              className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-medium"
            >
              <ArrowRightLeft className="h-3.5 w-3.5" />
              Transfer Ownership
            </button>
          )}
          {activeOrgDetails?.can_archive && (
            <button
              type="button"
              onClick={() => openArchiveModal(activeOrgDetails)}
              className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-medium text-amber-700 dark:text-amber-300"
            >
              <Archive className="h-3.5 w-3.5" />
              Archive Current
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              setNewName('');
              setNewDesc('');
              setShowCreate(true);
            }}
            className="nexora-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-bold"
          >
            <Plus className="h-3.5 w-3.5" />
            Create Organization
          </button>
        </div>
      </div>

      {managedOrgs.length === 0 ? (
        <div className="glass-card-subtle rounded-2xl px-4 py-5 text-center text-xs text-slate-500 dark:text-[#8ea9d0]">
          No additional organizations created yet. Use <strong className="text-slate-700 dark:text-slate-200">Create Organization</strong> to add one.
        </div>
      ) : (
        <div className="glass-divide-y rounded-2xl glass-card-subtle overflow-hidden">
          {managedOrgs.map((org) => {
            const isArchived = org.lifecycle_status !== 'active' || !org.is_active;
            return (
              <div
                key={org.id}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5 text-xs hover:bg-[var(--surface-glass-hover)] transition"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-slate-900 dark:text-white truncate">
                      {org.display_name || org.name}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        isArchived
                          ? 'bg-amber-500/16 text-amber-800 dark:text-amber-300'
                          : 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                      }`}
                    >
                      <span className="h-1.5 w-1.5 rounded-full bg-current" />
                      {isArchived ? 'Archived' : 'Active'}
                    </span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-slate-500 dark:text-[#8ea9d0]">
                    <span>{org.member_count} member{org.member_count === 1 ? '' : 's'}</span>
                    <span>{org.document_count} document{org.document_count === 1 ? '' : 's'}</span>
                    {org.owner_name && <span>Owner: {org.owner_name}</span>}
                    {isArchived && org.purge_after_at && (
                      <span>
                        Recovery until {new Date(org.purge_after_at).toLocaleDateString()}
                      </span>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  {org.can_switch && !isArchived && (
                    <button
                      type="button"
                      onClick={() => onSwitchOrg?.(org.id)}
                      className="glass-btn-secondary rounded-xl px-3 py-1.5 text-[11px] font-medium"
                    >
                      Open
                    </button>
                  )}
                  {org.can_transfer_ownership && !isArchived && (
                    <button
                      type="button"
                      onClick={() => openTransferModal(org, false)}
                      className="glass-icon-btn-surface rounded-xl p-1.5"
                      title="Transfer ownership"
                      aria-label={`Transfer ownership of ${org.name}`}
                    >
                      <ArrowRightLeft className="h-3.5 w-3.5" />
                    </button>
                  )}
                  {!isArchived && org.can_archive && (
                    <button
                      type="button"
                      disabled={busyAction}
                      onClick={() => openArchiveModal(org)}
                      className="glass-btn-secondary inline-flex items-center gap-1 rounded-xl px-3 py-1.5 text-[11px] font-medium text-amber-700 dark:text-amber-300"
                    >
                      <Archive className="h-3.5 w-3.5" />
                      Archive
                    </button>
                  )}
                  {isArchived && org.can_restore && (
                    <button
                      type="button"
                      disabled={busyAction}
                      onClick={() => handleRestore(org)}
                      className="glass-btn-secondary inline-flex items-center gap-1 rounded-xl px-3 py-1.5 text-[11px] font-medium text-teal-700 dark:text-[#01e5d4]"
                    >
                      <ArchiveRestore className="h-3.5 w-3.5" />
                      Restore
                    </button>
                  )}
                  {isArchived && org.can_delete && (
                    <button
                      type="button"
                      disabled={busyAction}
                      onClick={() => openDeleteModal(org)}
                      className="glass-icon-btn-surface rounded-xl p-1.5 text-rose-600 dark:text-rose-400 hover:text-rose-500"
                      title="Permanently delete"
                      aria-label={`Permanently delete ${org.name}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Create Organization Modal */}
      {showCreate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 p-4 backdrop-blur-md">
          <div className="glass-modal w-full max-w-md rounded-3xl p-6 text-slate-900 dark:text-slate-100 space-y-4 animate-scale-in">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold tracking-tight">Create Organization</h3>
              <button onClick={() => setShowCreate(false)} className="glass-icon-btn rounded-xl p-1.5" aria-label="Close modal">
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleCreate} className="space-y-3 text-xs">
              <label className="block space-y-1.5">
                <span className="font-medium text-slate-700 dark:text-[#b4c5e0]">Organization Name</span>
                <input
                  required
                  minLength={2}
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="e.g. Regional Operations"
                  className="glass-input w-full rounded-xl px-3.5 py-2.5 text-sm"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="font-medium text-slate-700 dark:text-[#b4c5e0]">Description (optional)</span>
                <input
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder="Short description"
                  className="glass-input w-full rounded-xl px-3.5 py-2.5 text-sm"
                />
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setShowCreate(false)} className="glass-btn-secondary rounded-xl px-4 py-2 font-medium">
                  Cancel
                </button>
                <button type="submit" disabled={creating} className="nexora-btn-primary rounded-xl px-5 py-2 font-bold">
                  {creating ? 'Creating...' : 'Create'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Archive Confirmation Modal */}
      {archiveTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 p-4 backdrop-blur-md">
          <div className="glass-modal w-full max-w-md rounded-3xl p-6 text-slate-900 dark:text-slate-100 space-y-4 animate-scale-in">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold tracking-tight flex items-center gap-2">
                <Archive className="h-4 w-4 text-amber-500" />
                Archive Organization
              </h3>
              <button onClick={() => setArchiveTarget(null)} className="glass-icon-btn rounded-xl p-1.5" aria-label="Close modal">
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="text-xs leading-relaxed text-slate-600 dark:text-[#b4c5e0]">
              Archiving <strong className="text-slate-900 dark:text-white">{archiveTarget.display_name || archiveTarget.name}</strong> immediately disables workspace access and revokes active sessions. All documents, chats, tasks, members, and audit logs remain safely preserved and can be restored during the recovery period.
            </p>
            {archiveDeps && archiveDeps.archive_blockers?.length > 0 && (
              <div className="glass-alert-error rounded-2xl p-3 text-xs text-rose-700 dark:text-rose-200 space-y-1">
                {archiveDeps.archive_blockers.map((b) => (
                  <div key={b}>• {b}</div>
                ))}
              </div>
            )}
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setArchiveTarget(null)} className="glass-btn-secondary rounded-xl px-4 py-2 text-xs font-medium">
                Cancel
              </button>
              <button
                type="button"
                disabled={busyAction || (archiveDeps && !archiveDeps.can_archive)}
                onClick={handleConfirmArchive}
                className="rounded-xl bg-amber-500/90 px-4 py-2 text-xs font-bold text-[#02081a] hover:bg-amber-400 disabled:opacity-45 transition"
              >
                {busyAction ? 'Archiving...' : 'Archive'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Transfer Ownership Modal */}
      {transferTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 p-4 backdrop-blur-md">
          <div className="glass-modal w-full max-w-md rounded-3xl p-6 text-slate-900 dark:text-slate-100 space-y-4 animate-scale-in">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold tracking-tight flex items-center gap-2">
                <UserCheck className="h-4 w-4 text-teal-600 dark:text-[#01e5d4]" />
                Transfer Ownership
              </h3>
              <button onClick={() => setTransferTarget(null)} className="glass-icon-btn rounded-xl p-1.5" aria-label="Close modal">
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleConfirmTransfer} className="space-y-4 text-xs">
              <p className="text-slate-600 dark:text-[#b4c5e0] leading-relaxed">
                Choose another active administrator for <strong className="text-slate-900 dark:text-white">{transferTarget.display_name || transferTarget.name}</strong>.
              </p>
              {transferCandidates.length === 0 ? (
                <div className="glass-alert-warning rounded-2xl p-3 text-amber-800 dark:text-amber-200">
                  No other active administrators exist in this organization. Promote another member to Admin first.
                </div>
              ) : (
                <select
                  required
                  value={selectedNewOwner}
                  onChange={(e) => setSelectedNewOwner(e.target.value)}
                  className="glass-input w-full rounded-xl px-3.5 py-2.5 cursor-pointer"
                >
                  {transferCandidates.map((m) => (
                    <option key={m.user_id} value={m.user_id}>
                      {m.full_name} ({m.email})
                    </option>
                  ))}
                </select>
              )}
              <div className="flex justify-end gap-2">
                <button type="button" onClick={() => setTransferTarget(null)} className="glass-btn-secondary rounded-xl px-4 py-2 font-medium">
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={busyAction || !selectedNewOwner}
                  className="nexora-btn-primary rounded-xl px-5 py-2 font-bold"
                >
                  {busyAction ? 'Transferring...' : 'Transfer'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Permanent Deletion Confirmation Modal */}
      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 p-4 backdrop-blur-md">
          <div className="glass-modal w-full max-w-md rounded-3xl p-6 text-slate-900 dark:text-slate-100 space-y-4 animate-scale-in">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold tracking-tight flex items-center gap-2 text-rose-600 dark:text-rose-400">
                <AlertTriangle className="h-4 w-4" />
                Delete Permanently
              </h3>
              <button onClick={() => setDeleteTarget(null)} className="glass-icon-btn rounded-xl p-1.5" aria-label="Close modal">
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleConfirmDelete} className="space-y-3.5 text-xs">
              <p className="text-slate-600 dark:text-[#b4c5e0] leading-relaxed">
                This permanently removes <strong className="text-slate-900 dark:text-white">{deleteTarget.name}</strong> and its scoped data. This action cannot be undone.
              </p>

              {deleteDeps?.counts && (
                <div className="glass-card-subtle grid grid-cols-2 gap-2 rounded-2xl p-3 text-[11px]">
                  <div>Members: <strong>{deleteDeps.counts.members}</strong></div>
                  <div>Documents: <strong>{deleteDeps.counts.documents}</strong></div>
                  <div>Conversations: <strong>{deleteDeps.counts.conversations}</strong></div>
                  <div>Tasks: <strong>{deleteDeps.counts.tasks}</strong></div>
                </div>
              )}

              {deleteDeps?.delete_blockers?.length > 0 && (
                <div className="glass-alert-error rounded-2xl p-3 text-rose-700 dark:text-rose-200 space-y-1">
                  {deleteDeps.delete_blockers.map((b) => (
                    <div key={b}>• {b}</div>
                  ))}
                </div>
              )}

              {deleteDeps?.in_recovery_period && (
                <label className="flex items-start gap-2 rounded-2xl bg-amber-500/12 p-3 text-amber-800 dark:text-amber-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={confirmEarlyPurge}
                    onChange={(e) => setConfirmEarlyPurge(e.target.checked)}
                    className="mt-0.5 accent-amber-500"
                  />
                  <span>
                    I understand this organization is still within its recovery period until{' '}
                    <strong>{new Date(deleteDeps.purge_after_at).toLocaleDateString()}</strong> and want to permanently delete it early.
                  </span>
                </label>
              )}

              <label className="block space-y-1.5">
                <span className="font-medium text-slate-700 dark:text-[#b4c5e0]">
                  Type <strong>{deleteTarget.name}</strong> to confirm
                </span>
                <input
                  required
                  value={confirmName}
                  onChange={(e) => setConfirmName(e.target.value)}
                  placeholder={deleteTarget.name}
                  className="glass-input w-full rounded-xl px-3.5 py-2.5 text-sm"
                />
              </label>

              <div className="flex justify-end gap-2 pt-1">
                <button type="button" onClick={() => setDeleteTarget(null)} className="glass-btn-secondary rounded-xl px-4 py-2 font-medium">
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={
                    busyAction ||
                    confirmName.trim() !== deleteTarget.name ||
                    (deleteDeps && !deleteDeps.can_delete) ||
                    Boolean(deleteDeps?.in_recovery_period && !confirmEarlyPurge)
                  }
                  className="rounded-xl bg-rose-600 px-4 py-2 font-bold text-white hover:bg-rose-500 disabled:opacity-40 transition"
                >
                  {busyAction ? 'Deleting...' : 'Delete Permanently'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
