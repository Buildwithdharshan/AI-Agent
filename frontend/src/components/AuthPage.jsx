import { useState } from 'react';
import { ArrowLeft, Building2, CheckCircle2, Eye, EyeOff, KeyRound, Lock, Mail, User } from 'lucide-react';
import { NexoraLogo } from './NexoraLogo';
import { useAuth } from '../context/AuthContext';
import { saasApi } from '../lib/saasApi';

export function AuthPage({ onBackToLanding, onAuthenticated }) {
  const { login, register } = useAuth();
  const [mode, setMode] = useState('login'); // login | register | reset
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [orgName, setOrgName] = useState('');
  const [resetToken, setResetToken] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [resetStep, setResetStep] = useState('request'); // request | confirm
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setInfo('');
    setLoading(true);
    try {
      if (mode === 'login') {
        await login(email.trim(), password);
        onAuthenticated?.();
      } else if (mode === 'register') {
        await register({
          email: email.trim(),
          fullName: fullName.trim(),
          password,
          organizationName: orgName.trim(),
        });
        onAuthenticated?.();
      } else if (mode === 'reset') {
        if (resetStep === 'request') {
          const res = await saasApi.requestPasswordReset(email.trim());
          setInfo(res.message || 'Reset instructions issued.');
          if (res.dev_reset_token) {
            setResetToken(res.dev_reset_token);
          }
          setResetStep('confirm');
        } else {
          const res = await saasApi.confirmPasswordReset(resetToken.trim(), newPassword);
          setInfo(res.message || 'Password updated. Please sign in.');
          setMode('login');
          setResetStep('request');
          setShowNewPassword(false);
          setNewPassword('');
        }
      }
    } catch (err) {
      setError(err.message || 'Authentication failed.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="relative flex min-h-screen w-full items-center justify-center bg-[#02081a] px-4 py-10 text-slate-100 overflow-hidden">
      <div className="pointer-events-none fixed inset-0" aria-hidden="true">
        <div className="absolute -top-36 left-1/4 h-[480px] w-[480px] rounded-full bg-[#01e5d4]/12 blur-[140px]" />
        <div className="absolute bottom-0 right-1/4 h-[440px] w-[440px] rounded-full bg-[#8b5cf6]/16 blur-[140px]" />
      </div>

      <div className="relative z-10 w-full max-w-md space-y-6 animate-fade-in">
        <div className="flex flex-col items-center text-center">
          <NexoraLogo size="lg" showWordmark showTagline onDark className="justify-center" />
          <h1 className="mt-6 text-2xl font-bold tracking-tight text-white">
            {mode === 'login' && 'Sign in to your workspace'}
            {mode === 'register' && 'Create your Nexora AI account'}
            {mode === 'reset' && 'Reset your password'}
          </h1>
          <p className="mt-1.5 text-xs text-[#9cb2d3]">
            Secure multi-organization AI with strict tenant isolation &amp; grounded RAG.
          </p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="rounded-3xl bg-[#081330]/78 p-7 shadow-[0_32px_80px_-20px_rgba(0,2,12,0.94),0_0_40px_-24px_rgba(1,229,212,0.28),inset_0_1px_0_rgba(200,232,255,0.10)] backdrop-blur-2xl space-y-4"
        >
          {error && (
            <div className="glass-alert-error rounded-2xl px-3.5 py-2.5 text-xs text-rose-200">
              {error}
            </div>
          )}
          {info && (
            <div className="glass-alert-success flex items-start gap-2 rounded-2xl px-3.5 py-2.5 text-xs text-[#5eead4]">
              <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{info}</span>
            </div>
          )}

          {mode === 'register' && (
            <label className="block space-y-1.5 text-xs">
              <span className="font-medium text-[#b4c5e0]">Full Name</span>
              <div className="relative">
                <User className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[#6c83a6]" />
                <input
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Alex Mercer"
                  className="nexora-dark-input w-full rounded-xl bg-[#040c22]/75 py-2.5 pl-10 pr-3 text-sm text-white placeholder-[#5c7296] shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),inset_0_1px_0_rgba(180,212,255,0.06)] outline-none focus:bg-[#071330]/90 focus:shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),0_0_0_2px_rgba(1,229,212,0.48),0_0_20px_-6px_rgba(1,229,212,0.32)] transition"
                />
              </div>
            </label>
          )}

          {(mode !== 'reset' || resetStep === 'request') && (
            <label className="block space-y-1.5 text-xs">
              <span className="font-medium text-[#b4c5e0]">Email Address</span>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[#6c83a6]" />
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@company.com"
                  className="nexora-dark-input w-full rounded-xl bg-[#040c22]/75 py-2.5 pl-10 pr-3 text-sm text-white placeholder-[#5c7296] shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),inset_0_1px_0_rgba(180,212,255,0.06)] outline-none focus:bg-[#071330]/90 focus:shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),0_0_0_2px_rgba(1,229,212,0.48),0_0_20px_-6px_rgba(1,229,212,0.32)] transition"
                />
              </div>
            </label>
          )}

          {(mode === 'login' || mode === 'register') && (
            <label className="block space-y-1.5 text-xs">
              <span className="font-medium text-[#b4c5e0]">Password</span>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[#6c83a6]" />
                <input
                  type={showPassword ? 'text' : 'password'}
                  required
                  minLength={mode === 'register' ? 8 : 1}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={mode === 'register' ? 'Minimum 8 characters' : '••••••••'}
                  className="nexora-dark-input w-full rounded-xl bg-[#040c22]/75 py-2.5 pl-10 pr-10 text-sm text-white placeholder-[#5c7296] shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),inset_0_1px_0_rgba(180,212,255,0.06)] outline-none focus:bg-[#071330]/90 focus:shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),0_0_0_2px_rgba(1,229,212,0.48),0_0_20px_-6px_rgba(1,229,212,0.32)] transition"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  aria-pressed={showPassword}
                  title={showPassword ? 'Hide password' : 'Show password'}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1 text-[#8ea9d0] hover:text-[#01e5d4] transition"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </label>
          )}

          {mode === 'register' && (
            <label className="block space-y-1.5 text-xs">
              <span className="font-medium text-[#b4c5e0]">Organization Name <span className="text-[#6c83a6]">(optional)</span></span>
              <div className="relative">
                <Building2 className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[#6c83a6]" />
                <input
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value)}
                  placeholder="Acme Workspace"
                  className="nexora-dark-input w-full rounded-xl bg-[#040c22]/75 py-2.5 pl-10 pr-3 text-sm text-white placeholder-[#5c7296] shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),inset_0_1px_0_rgba(180,212,255,0.06)] outline-none focus:bg-[#071330]/90 focus:shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),0_0_0_2px_rgba(1,229,212,0.48),0_0_20px_-6px_rgba(1,229,212,0.32)] transition"
                />
              </div>
            </label>
          )}

          {mode === 'reset' && resetStep === 'confirm' && (
            <>
              <label className="block space-y-1.5 text-xs">
                <span className="font-medium text-[#b4c5e0]">Reset Token</span>
                <div className="relative">
                  <KeyRound className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[#6c83a6]" />
                  <input
                    required
                    value={resetToken}
                    onChange={(e) => setResetToken(e.target.value)}
                    placeholder="Paste reset token"
                    className="nexora-dark-input w-full rounded-xl bg-[#040c22]/75 py-2.5 pl-10 pr-3 text-sm text-white placeholder-[#5c7296] shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),inset_0_1px_0_rgba(180,212,255,0.06)] outline-none focus:bg-[#071330]/90 focus:shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),0_0_0_2px_rgba(1,229,212,0.48),0_0_20px_-6px_rgba(1,229,212,0.32)] transition"
                  />
                </div>
              </label>
              <label className="block space-y-1.5 text-xs">
                <span className="font-medium text-[#b4c5e0]">New Password</span>
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[#6c83a6]" />
                  <input
                    type={showNewPassword ? 'text' : 'password'}
                    required
                    minLength={8}
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="Minimum 8 characters"
                    className="nexora-dark-input w-full rounded-xl bg-[#040c22]/75 py-2.5 pl-10 pr-10 text-sm text-white placeholder-[#5c7296] shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),inset_0_1px_0_rgba(180,212,255,0.06)] outline-none focus:bg-[#071330]/90 focus:shadow-[inset_0_2px_6px_rgba(0,3,14,0.55),0_0_0_2px_rgba(1,229,212,0.48),0_0_20px_-6px_rgba(1,229,212,0.32)] transition"
                  />
                  <button
                    type="button"
                    onClick={() => setShowNewPassword((prev) => !prev)}
                    aria-label={showNewPassword ? 'Hide new password' : 'Show new password'}
                    aria-pressed={showNewPassword}
                    title={showNewPassword ? 'Hide new password' : 'Show new password'}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1 text-[#8ea9d0] hover:text-[#01e5d4] transition"
                  >
                    {showNewPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </label>
            </>
          )}

          <button
            type="submit"
            disabled={loading}
            className="nexora-btn-primary w-full rounded-2xl py-3 text-sm mt-1"
          >
            {loading
              ? 'Please wait...'
              : mode === 'login'
                ? 'Sign In'
                : mode === 'register'
                  ? 'Create Account'
                  : resetStep === 'request'
                    ? 'Request Reset Token'
                    : 'Confirm New Password'}
          </button>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 text-[11px] text-[#8ea9d0]">
            {mode === 'login' ? (
              <>
                <button type="button" onClick={() => { setMode('register'); setShowPassword(false); setError(''); setInfo(''); }} className="hover:text-[#01e5d4] transition">
                  Need an account? Register
                </button>
                <button type="button" onClick={() => { setMode('reset'); setResetStep('request'); setShowPassword(false); setShowNewPassword(false); setError(''); setInfo(''); }} className="hover:text-[#01e5d4] transition">
                  Forgot password?
                </button>
              </>
            ) : (
              <button type="button" onClick={() => { setMode('login'); setShowPassword(false); setShowNewPassword(false); setError(''); setInfo(''); }} className="hover:text-[#01e5d4] transition">
                Back to Sign In
              </button>
            )}
          </div>
        </form>

        {onBackToLanding && (
          <div className="text-center">
            <button
              type="button"
              onClick={onBackToLanding}
              className="inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs text-[#8ea9d0] hover:bg-white/[0.05] hover:text-[#01e5d4] transition"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Back to Nexora AI home
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
