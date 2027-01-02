import { useEffect, useState } from 'react';
import { CheckCircle2, Eye, EyeOff, Image, Lock, Mail, Phone, User, X } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { saasApi } from '../lib/saasApi';

export function ProfileModal({ open, onClose }) {
  const { user, refreshProfile } = useAuth();
  const [tab, setTab] = useState('profile');
  const [firstName, setFirstName] = useState(user?.first_name || '');
  const [lastName, setLastName] = useState(user?.last_name || '');
  const [fullName, setFullName] = useState(user?.full_name || '');
  const [displayName, setDisplayName] = useState(user?.display_name || '');
  const [phoneNumber, setPhoneNumber] = useState(user?.phone_number || '');
  const [avatarUrl, setAvatarUrl] = useState(user?.avatar_url || '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  useEffect(() => {
    if (open && user) {
      setFirstName(user.first_name || '');
      setLastName(user.last_name || '');
      setFullName(user.full_name || '');
      setDisplayName(user.display_name || '');
      setPhoneNumber(user.phone_number || '');
      setAvatarUrl(user.avatar_url || '');
      setError('');
      setSuccess('');
    }
  }, [open, user]);

  if (!open || !user) return null;

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    setSuccess('');
    try {
      await saasApi.updateProfile({
        full_name: fullName.trim(),
        first_name: firstName.trim() || null,
        last_name: lastName.trim() || null,
        display_name: displayName.trim() || null,
        phone_number: phoneNumber.trim() || null,
        avatar_url: avatarUrl.trim() || null,
      });
      await refreshProfile();
      setSuccess('Profile updated.');
    } catch (err) {
      setError(err.message || 'Could not update profile.');
    } finally {
      setBusy(false);
    }
  };

  const handleChangePassword = async (e) => {
    e.preventDefault();
    setError('');
    setSuccess('');
    if (newPassword !== confirmPassword) {
      setError('New password and confirmation do not match.');
      return;
    }
    setBusy(true);
    try {
      const res = await saasApi.changePassword(currentPassword, newPassword, confirmPassword);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setShowCurrent(false);
      setShowNew(false);
      setShowConfirm(false);
      await refreshProfile();
      setSuccess(res.message || 'Password updated.');
    } catch (err) {
      setError(err.message || 'Could not change password.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 p-4 backdrop-blur-md">
      <div className="glass-modal w-full max-w-md rounded-3xl p-6 text-slate-900 dark:text-slate-100 space-y-4 animate-scale-in">
        <div className="flex items-center justify-between">
          <h3 className="text-base font-bold tracking-tight">My Profile</h3>
          <button
            onClick={onClose}
            className="glass-icon-btn rounded-xl p-1.5"
            aria-label="Close modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="glass-card-subtle flex gap-1 rounded-2xl p-1 text-xs font-medium">
          <button
            type="button"
            onClick={() => { setTab('profile'); setError(''); setSuccess(''); }}
            className={`flex-1 rounded-xl py-2 transition ${tab === 'profile' ? 'glass-conv-item-active text-teal-800 dark:text-[#01e5d4]' : 'text-slate-500 dark:text-[#8ea9d0]'}`}
          >
            Profile Details
          </button>
          <button
            type="button"
            onClick={() => { setTab('password'); setError(''); setSuccess(''); }}
            className={`flex-1 rounded-xl py-2 transition ${tab === 'password' ? 'glass-conv-item-active text-teal-800 dark:text-[#01e5d4]' : 'text-slate-500 dark:text-[#8ea9d0]'}`}
          >
            Change Password
          </button>
        </div>

        {error && (
          <div className="glass-alert-error rounded-2xl px-3.5 py-2.5 text-xs text-rose-700 dark:text-rose-200">
            {error}
          </div>
        )}
        {success && (
          <div className="glass-alert-success flex items-center gap-2 rounded-2xl px-3.5 py-2.5 text-xs text-teal-800 dark:text-[#5eead4]">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{success}</span>
          </div>
        )}

        {tab === 'profile' ? (
          <form onSubmit={handleSaveProfile} className="space-y-3.5 text-xs">
            <label className="block space-y-1.5">
              <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Email Address (Read-only)</span>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400 dark:text-[#6c83a6]" />
                <input
                  type="email"
                  value={user.email}
                  readOnly
                  disabled
                  className="glass-input w-full rounded-xl py-2.5 pl-9 pr-3 text-slate-500 dark:text-[#7f98bc]"
                />
              </div>
            </label>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <label className="block space-y-1.5">
                <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">First Name</span>
                <input
                  value={firstName}
                  onChange={(e) => setFirstName(e.target.value)}
                  placeholder="First name"
                  className="glass-input w-full rounded-xl px-3.5 py-2.5"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Last Name</span>
                <input
                  value={lastName}
                  onChange={(e) => setLastName(e.target.value)}
                  placeholder="Last name"
                  className="glass-input w-full rounded-xl px-3.5 py-2.5"
                />
              </label>
            </div>

            <label className="block space-y-1.5">
              <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Full Name</span>
              <div className="relative">
                <User className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400 dark:text-[#6c83a6]" />
                <input
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="glass-input w-full rounded-xl py-2.5 pl-9 pr-3"
                />
              </div>
            </label>

            <label className="block space-y-1.5">
              <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Display Name (optional)</span>
              <input
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="How Nexora AI addresses you"
                className="glass-input w-full rounded-xl px-3.5 py-2.5"
              />
            </label>

            <label className="block space-y-1.5">
              <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Phone Number (optional)</span>
              <div className="relative">
                <Phone className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400 dark:text-[#6c83a6]" />
                <input
                  value={phoneNumber}
                  onChange={(e) => setPhoneNumber(e.target.value)}
                  placeholder="+1 555 0100"
                  className="glass-input w-full rounded-xl py-2.5 pl-9 pr-3"
                />
              </div>
            </label>

            <label className="block space-y-1.5">
              <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Profile Photo URL (optional)</span>
              <div className="relative">
                <Image className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400 dark:text-[#6c83a6]" />
                <input
                  value={avatarUrl}
                  onChange={(e) => setAvatarUrl(e.target.value)}
                  placeholder="https://example.com/photo.png"
                  className="glass-input w-full rounded-xl py-2.5 pl-9 pr-3"
                />
              </div>
            </label>

            <button disabled={busy} className="nexora-btn-primary w-full rounded-2xl py-2.5 text-xs mt-1">
              {busy ? 'Saving...' : 'Save Profile'}
            </button>
          </form>
        ) : (
          <form onSubmit={handleChangePassword} className="space-y-3.5 text-xs">
            <label className="block space-y-1.5">
              <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Current Password</span>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400 dark:text-[#6c83a6]" />
                <input
                  type={showCurrent ? 'text' : 'password'}
                  required
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  className="glass-input w-full rounded-xl py-2.5 pl-9 pr-9"
                />
                <button
                  type="button"
                  onClick={() => setShowCurrent((p) => !p)}
                  aria-label={showCurrent ? 'Hide current password' : 'Show current password'}
                  aria-pressed={showCurrent}
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg p-1 text-slate-400 hover:text-[#01e5d4] transition"
                >
                  {showCurrent ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                </button>
              </div>
            </label>
            <label className="block space-y-1.5">
              <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">New Password</span>
              <div className="relative">
                <input
                  type={showNew ? 'text' : 'password'}
                  required
                  minLength={8}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Minimum 8 characters"
                  className="glass-input w-full rounded-xl py-2.5 pl-3.5 pr-9"
                />
                <button
                  type="button"
                  onClick={() => setShowNew((p) => !p)}
                  aria-label={showNew ? 'Hide new password' : 'Show new password'}
                  aria-pressed={showNew}
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg p-1 text-slate-400 hover:text-[#01e5d4] transition"
                >
                  {showNew ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                </button>
              </div>
            </label>
            <label className="block space-y-1.5">
              <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Confirm New Password</span>
              <div className="relative">
                <input
                  type={showConfirm ? 'text' : 'password'}
                  required
                  minLength={8}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className="glass-input w-full rounded-xl py-2.5 pl-3.5 pr-9"
                />
                <button
                  type="button"
                  onClick={() => setShowConfirm((p) => !p)}
                  aria-label={showConfirm ? 'Hide confirm password' : 'Show confirm password'}
                  aria-pressed={showConfirm}
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg p-1 text-slate-400 hover:text-[#01e5d4] transition"
                >
                  {showConfirm ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                </button>
              </div>
            </label>
            <button disabled={busy} className="nexora-btn-primary w-full rounded-2xl py-2.5 text-xs mt-1">
              {busy ? 'Updating...' : 'Update Password'}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
