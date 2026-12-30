import React, { useEffect, useState } from 'react';
import { useSearchParams, useNavigate, useLocation, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { extractErrorMessage } from '../../utils/apiClient';
import { readEmailedCode } from '../../utils/emailedCode';
import AuthLayout from './AuthLayout';
import { AlertCircle, ArrowLeft, Check, Eye, EyeOff, Lock, Mail, RefreshCw, ShieldAlert } from 'lucide-react';

export default function ResetPassword() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const { resetPassword } = useAuth();

  const [emailed] = useState(() => readEmailedCode(location.hash));
  const initialEmail = emailed.email || searchParams.get('email') || '';
  const [email, setEmail] = useState(initialEmail);
  const [code, setCode] = useState(emailed.code);
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  // The code is single-use; do not leave it in the address bar or browser history.
  useEffect(() => {
    if (emailed.code) navigate({ search: location.search }, { replace: true, state: location.state });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const isPasswordLongEnough = newPassword.length >= 8;
  const doPasswordsMatch = newPassword && confirmPassword && newPassword === confirmPassword;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');

    if (code.trim().length !== 6) {
      setErrorMsg('Please enter the 6-digit recovery code from your email.');
      return;
    }

    if (!isPasswordLongEnough) {
      setErrorMsg('Password must be at least 8 characters long.');
      return;
    }

    if (!doPasswordsMatch) {
      setErrorMsg('Passwords do not match. Please verify your entries.');
      return;
    }

    setLoading(true);

    try {
      await resetPassword(email, code.trim(), newPassword);
      // Redirect to login with status notice
      navigate('/login', {
        state: { notice: 'Password reset successfully. Please sign in with your new credentials.' },
        replace: true,
      });
    } catch (err) {
      setErrorMsg(extractErrorMessage(err, 'Failed to reset password. Please check your recovery code.'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      title="Create New Password"
      subtitle="Enter your single-use recovery code and choose a secure password."
      badgeText="CREDENTIAL RESET"
    >
      {/* Icon Badge */}
      <div className="w-12 h-12 rounded-2xl bg-brand-400/10 border border-brand-400/20 text-brand-400 mb-6 flex items-center justify-center">
        <ShieldAlert className="w-6 h-6" />
      </div>

      {/* Error Alert */}
      {errorMsg && (
        <div
          role="alert"
          className="mb-5 p-3.5 rounded-xl bg-red-500/10 border border-red-500/30 flex items-start gap-2.5 text-xs text-red-400 animate-in fade-in-50 duration-200"
        >
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Form */}
      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        {/* Email Field */}
        <div>
          <label
            className="block text-xs font-semibold text-content-secondary mb-1.5 tracking-tight"
            htmlFor="reset-email"
          >
            Registered Email
          </label>
          <div className="relative">
            <Mail className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="reset-email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@organization.com"
              className="w-full h-11 pl-10 pr-3.5 rounded-xl bg-surface-elevated/70 border border-surface-border
                         text-sm text-content-primary placeholder-content-muted/60
                         focus:border-brand-400 focus:ring-1 focus:ring-brand-400/40 focus:outline-none
                         hover:border-surface-borderStrong transition-all"
            />
          </div>
        </div>

        {/* 6-Digit Code */}
        <div>
          <div className="flex items-center justify-between mb-1.5">
            <label
              className="text-xs font-semibold text-content-secondary tracking-tight"
              htmlFor="reset-code"
            >
              6-Digit Recovery Code
            </label>
            <span className="text-[10px] font-mono text-content-muted">
              FROM EMAIL
            </span>
          </div>
          <input
            id="reset-code"
            type="text"
            inputMode="numeric"
            maxLength={6}
            required
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
            placeholder="000000"
            className="w-full h-11 px-3.5 rounded-xl bg-surface-elevated/70 border border-surface-border
                       text-base text-content-primary placeholder-content-muted/40 font-mono tracking-widest text-center
                       focus:border-brand-400 focus:ring-1 focus:ring-brand-400/40 focus:outline-none
                       hover:border-surface-borderStrong transition-all"
          />
        </div>

        {/* New Password */}
        <div>
          <label
            className="block text-xs font-semibold text-content-secondary mb-1.5 tracking-tight"
            htmlFor="reset-new-password"
          >
            New Password
          </label>
          <div className="relative">
            <Lock className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="reset-new-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              required
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Minimum 8 characters"
              className="w-full h-11 pl-10 pr-10 rounded-xl bg-surface-elevated/70 border border-surface-border
                         text-sm text-content-primary placeholder-content-muted/60
                         focus:border-brand-400 focus:ring-1 focus:ring-brand-400/40 focus:outline-none
                         hover:border-surface-borderStrong transition-all font-mono"
            />
            <button
              type="button"
              onClick={() => setShowPassword(!showPassword)}
              aria-label={showPassword ? 'Hide password' : 'Show password'}
              className="absolute right-3 top-1/2 -translate-y-1/2 p-1 text-content-muted hover:text-content-primary transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 rounded"
            >
              {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
            </button>
          </div>
        </div>

        {/* Confirm New Password */}
        <div>
          <label
            className="block text-xs font-semibold text-content-secondary mb-1.5 tracking-tight"
            htmlFor="reset-confirm-password"
          >
            Confirm New Password
          </label>
          <div className="relative">
            <Lock className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="reset-confirm-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              required
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter new password"
              className="w-full h-11 pl-10 pr-3.5 rounded-xl bg-surface-elevated/70 border border-surface-border
                         text-sm text-content-primary placeholder-content-muted/60
                         focus:border-brand-400 focus:ring-1 focus:ring-brand-400/40 focus:outline-none
                         hover:border-surface-borderStrong transition-all font-mono"
            />
          </div>
        </div>

        {/* Validation Telemetry */}
        {newPassword.length > 0 && (
          <div className="p-3 rounded-xl bg-surface-elevated/60 border border-surface-border space-y-1.5 text-[11px] font-mono">
            <div className="flex items-center gap-2">
              <span
                className={`w-4 h-4 rounded-full flex items-center justify-center text-[10px] ${
                  isPasswordLongEnough ? 'bg-brand-400/20 text-brand-400' : 'bg-surface-border text-content-muted'
                }`}
              >
                {isPasswordLongEnough ? <Check className="w-2.5 h-2.5" /> : '•'}
              </span>
              <span className={isPasswordLongEnough ? 'text-content-primary' : 'text-content-muted'}>
                At least 8 characters
              </span>
            </div>
            {confirmPassword.length > 0 && (
              <div className="flex items-center gap-2">
                <span
                  className={`w-4 h-4 rounded-full flex items-center justify-center text-[10px] ${
                    doPasswordsMatch ? 'bg-brand-400/20 text-brand-400' : 'bg-red-500/20 text-red-400'
                  }`}
                >
                  {doPasswordsMatch ? <Check className="w-2.5 h-2.5" /> : '×'}
                </span>
                <span className={doPasswordsMatch ? 'text-content-primary' : 'text-red-400'}>
                  Passwords match
                </span>
              </div>
            )}
          </div>
        )}

        {/* Submit Button */}
        <button
          type="submit"
          disabled={loading || code.length !== 6 || !isPasswordLongEnough}
          className="w-full h-11 rounded-xl text-xs font-bold uppercase tracking-wider text-[#111215]
                     bg-brand-400 hover:bg-brand-500 active:scale-[0.98]
                     border border-brand-300/40 shadow-sm shadow-brand-400/20
                     focus-visible:ring-2 focus-visible:ring-brand-400 focus-visible:outline-none
                     disabled:opacity-50 disabled:cursor-not-allowed transition-all duration-150
                     flex items-center justify-center gap-2 mt-2"
        >
          {loading ? (
            <>
              <RefreshCw className="w-4 h-4 animate-spin text-[#111215]" />
              <span>Updating Password…</span>
            </>
          ) : (
            <span>Update Password & Revoke Sessions</span>
          )}
        </button>
      </form>

      {/* Back to Login */}
      <div className="mt-6 text-center">
        <Link
          to="/login"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-content-secondary hover:text-content-primary transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 rounded px-2 py-1"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          <span>Return to sign in</span>
        </Link>
      </div>
    </AuthLayout>
  );
}
