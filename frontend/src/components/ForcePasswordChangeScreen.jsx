import { useState } from 'react';
import { Eye, EyeOff, Lock, LogOut, ShieldCheck } from 'lucide-react';
import { NexoraLogo } from './NexoraLogo';
import { useAuth } from '../context/AuthContext';
import { saasApi } from '../lib/saasApi';

export function ForcePasswordChangeScreen() {
  const { user, refreshProfile, logout } = useAuth();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    if (newPassword.length < 8) {
      setError('New password must be at least 8 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('New password and confirmation do not match.');
      return;
    }
    setLoading(true);
    try {
      await saasApi.changePassword(currentPassword, newPassword);
      await refreshProfile();
    } catch (err) {
      setError(err.message || 'Could not update password.');
    } finally {
      setLoading(false);
    }
  };

  const inputCls =
    'nexora-dark-input w-full rounded-xl bg-[#040c22]/75 py-2.5 pl-10 pr-10 text-sm text-white placeholder-[#5c7296] shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),inset_0_1px_0_rgba(180,212,255,0.06)] outline-none focus:bg-[#071330]/90 focus:shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),0_0_0_2px_rgba(1,229,212,0.48),0_0_20px_-6px_rgba(1,229,212,0.32)] transition';

  return (
    <div className="relative flex min-h-screen w-full items-center justify-center bg-[#02081a] px-4 py-10 text-slate-100 overflow-hidden">
      <div className="pointer-events-none fixed inset-0" aria-hidden="true">
        <div className="absolute -top-36 left-1/4 h-[480px] w-[480px] rounded-full bg-[#01e5d4]/10 blur-[140px]" />
        <div className="absolute bottom-0 right-1/4 h-[440px] w-[440px] rounded-full bg-[#8b5cf6]/14 blur-[140px]" />
      </div>

      <div className="relative z-10 w-full max-w-md space-y-6 animate-fade-in">
        <div className="flex flex-col items-center text-center">
          <NexoraLogo size="lg" showWordmark showTagline onDark className="justify-center" />
          <div className="mt-5 inline-flex items-center gap-1.5 rounded-full bg-[#01e5d4]/14 px-3.5 py-1 text-[11px] font-semibold text-[#5eead4]">
            <ShieldCheck className="h-3.5 w-3.5" />
            Security Step Required
          </div>
          <h1 className="mt-3 text-2xl font-bold tracking-tight text-white">Change your temporary password</h1>
          <p className="mt-1 text-xs text-[#9cb2d3]">
            Signed in as <span className="text-white font-medium">{user?.email}</span>. Choose a private password before continuing.
          </p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="rounded-3xl bg-[#081330]/78 p-7 shadow-[0_32px_80px_-20px_rgba(0,2,12,0.94),inset_0_1px_0_rgba(200,232,255,0.10)] backdrop-blur-2xl space-y-4"
        >
          {error && (
            <div className="glass-alert-error rounded-2xl px-3.5 py-2.5 text-xs text-rose-200">
              {error}
            </div>
          )}

          <label className="block space-y-1.5 text-xs">
            <span className="font-medium text-[#b4c5e0]">Temporary Password</span>
            <div className="relative">
              <Lock className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[#6c83a6]" />
              <input
                type={showCurrent ? 'text' : 'password'}
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                placeholder="Enter temporary password"
                className={inputCls}
              />
              <button
                type="button"
                onClick={() => setShowCurrent((p) => !p)}
                aria-label={showCurrent ? 'Hide temporary password' : 'Show temporary password'}
                aria-pressed={showCurrent}
                title={showCurrent ? 'Hide password' : 'Show password'}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1 text-[#8ea9d0] hover:text-[#01e5d4] transition"
              >
                {showCurrent ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </label>

          <label className="block space-y-1.5 text-xs">
            <span className="font-medium text-[#b4c5e0]">New Password</span>
            <div className="relative">
              <Lock className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[#6c83a6]" />
              <input
                type={showNew ? 'text' : 'password'}
                required
                minLength={8}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="Minimum 8 characters"
                className={inputCls}
              />
              <button
                type="button"
                onClick={() => setShowNew((p) => !p)}
                aria-label={showNew ? 'Hide new password' : 'Show new password'}
                aria-pressed={showNew}
                title={showNew ? 'Hide password' : 'Show password'}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1 text-[#8ea9d0] hover:text-[#01e5d4] transition"
              >
                {showNew ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </label>

          <label className="block space-y-1.5 text-xs">
            <span className="font-medium text-[#b4c5e0]">Confirm New Password</span>
            <div className="relative">
              <Lock className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[#6c83a6]" />
              <input
                type={showConfirm ? 'text' : 'password'}
                required
                minLength={8}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Re-enter new password"
                className={inputCls}
              />
              <button
                type="button"
                onClick={() => setShowConfirm((p) => !p)}
                aria-label={showConfirm ? 'Hide confirm password' : 'Show confirm password'}
                aria-pressed={showConfirm}
                title={showConfirm ? 'Hide password' : 'Show password'}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1 text-[#8ea9d0] hover:text-[#01e5d4] transition"
              >
                {showConfirm ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </label>

          <button
            type="submit"
            disabled={loading}
            className="nexora-btn-primary w-full rounded-2xl py-3 text-sm"
          >
            {loading ? 'Updating...' : 'Save Password & Continue'}
          </button>

          <button
            type="button"
            onClick={logout}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl py-2 text-xs text-[#8ea9d0] hover:bg-white/[0.04] hover:text-rose-300 transition"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign Out
          </button>
        </form>
      </div>
    </div>
  );
}
