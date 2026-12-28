import React, { useState, useCallback } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { extractErrorMessage } from '../../utils/apiClient';
import AuthLayout from './AuthLayout';
import GoogleSignInButton from './GoogleSignInButton';
import { AlertCircle, Check, Eye, EyeOff, Lock, Mail, RefreshCw, User as UserIcon } from 'lucide-react';

export default function Signup() {
  const { signup } = useAuth();
  const navigate = useNavigate();

  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  // Password Validation Rules
  const hasMinLength = password.length >= 8;
  const hasLetter = /[a-zA-Z]/.test(password);
  const hasNumber = /[0-9]/.test(password);
  const doPasswordsMatch = password && confirmPassword && password === confirmPassword;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');

    if (!hasMinLength) {
      setErrorMsg('Password must be at least 8 characters long.');
      return;
    }

    if (!doPasswordsMatch) {
      setErrorMsg('Passwords do not match. Please verify your entries.');
      return;
    }

    setLoading(true);

    try {
      const resData = await signup(name, email, password);
      // Navigate to verification page with email prefilled and any server notice
      navigate(`/verify-email?email=${encodeURIComponent(email)}`, {
        state: { signupMessage: resData?.message || '' },
      });
    } catch (err) {
      setErrorMsg(extractErrorMessage(err, 'Failed to create account. Please try again.'));
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleStart = useCallback(() => {
    setErrorMsg('');
  }, []);

  const handleGoogleError = useCallback((msg) => {
    setErrorMsg(msg);
  }, []);

  const handleGoogleSuccess = useCallback(() => {
    setErrorMsg('');
    navigate('/app', { replace: true });
  }, [navigate]);

  return (
    <AuthLayout
      title="Create Workspace Account"
      subtitle="Start exploring datasets with deterministic statistics and AI citations."
      badgeText="ONBOARDING"
    >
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
        {/* Name Field */}
        <div>
          <label
            className="block text-xs font-semibold text-content-secondary mb-1.5 tracking-tight"
            htmlFor="signup-name"
          >
            Full Name <span className="text-content-muted font-normal">(Optional)</span>
          </label>
          <div className="relative">
            <UserIcon className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="signup-name"
              type="text"
              autoComplete="name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Dr. Alex Vance"
              className="w-full h-11 pl-10 pr-3.5 rounded-xl bg-surface-elevated/70 border border-surface-border
                         text-sm text-content-primary placeholder-content-muted/60
                         focus:border-brand-400 focus:ring-1 focus:ring-brand-400/40 focus:outline-none
                         hover:border-surface-borderStrong transition-all"
            />
          </div>
        </div>

        {/* Email Field */}
        <div>
          <label
            className="block text-xs font-semibold text-content-secondary mb-1.5 tracking-tight"
            htmlFor="signup-email"
          >
            Email Address
          </label>
          <div className="relative">
            <Mail className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="signup-email"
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

        {/* Password Field */}
        <div>
          <label
            className="block text-xs font-semibold text-content-secondary mb-1.5 tracking-tight"
            htmlFor="signup-password"
          >
            Password
          </label>
          <div className="relative">
            <Lock className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="signup-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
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

        {/* Confirm Password Field */}
        <div>
          <label
            className="block text-xs font-semibold text-content-secondary mb-1.5 tracking-tight"
            htmlFor="signup-confirm-password"
          >
            Confirm Password
          </label>
          <div className="relative">
            <Lock className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="signup-confirm-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              required
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter password"
              className="w-full h-11 pl-10 pr-3.5 rounded-xl bg-surface-elevated/70 border border-surface-border
                         text-sm text-content-primary placeholder-content-muted/60
                         focus:border-brand-400 focus:ring-1 focus:ring-brand-400/40 focus:outline-none
                         hover:border-surface-borderStrong transition-all font-mono"
            />
          </div>
        </div>

        {/* Interactive Validation Telemetry Meter */}
        {password.length > 0 && (
          <div className="p-3 rounded-xl bg-surface-elevated/60 border border-surface-border space-y-1.5 text-[11px] font-mono">
            <div className="label-caps !text-content-muted mb-1">PASSWORD SECURITY PROFILE</div>
            <div className="flex items-center gap-2">
              <span
                className={`w-4 h-4 rounded-full flex items-center justify-center text-[10px] ${
                  hasMinLength ? 'bg-brand-400/20 text-brand-400' : 'bg-surface-border text-content-muted'
                }`}
              >
                {hasMinLength ? <Check className="w-2.5 h-2.5" /> : '•'}
              </span>
              <span className={hasMinLength ? 'text-content-primary' : 'text-content-muted'}>
                At least 8 characters
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span
                className={`w-4 h-4 rounded-full flex items-center justify-center text-[10px] ${
                  hasLetter && hasNumber ? 'bg-brand-400/20 text-brand-400' : 'bg-surface-border text-content-muted'
                }`}
              >
                {hasLetter && hasNumber ? <Check className="w-2.5 h-2.5" /> : '•'}
              </span>
              <span className={hasLetter && hasNumber ? 'text-content-primary' : 'text-content-muted'}>
                Contains letters and numbers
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
          disabled={loading}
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
              <span>Creating Account…</span>
            </>
          ) : (
            <span>Register & Receive OTP</span>
          )}
        </button>
      </form>

      {/* Divider */}
      <div className="relative my-6">
        <div className="absolute inset-0 flex items-center" aria-hidden="true">
          <div className="w-full border-t border-surface-border" />
        </div>
        <div className="relative flex justify-center text-[10px]">
          <span className="px-3 bg-surface-card label-caps !text-content-muted">
            OR REGISTER WITH
          </span>
        </div>
      </div>

      {/* Google Sign-In */}
      <GoogleSignInButton
        onStart={handleGoogleStart}
        onError={handleGoogleError}
        onSuccess={handleGoogleSuccess}
      />

      {/* Sign In Link */}
      <div className="mt-6 text-center text-xs text-content-secondary">
        Already have an account?{' '}
        <Link
          to="/login"
          className="font-bold text-brand-400 hover:text-brand-300 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 rounded"
        >
          Sign in
        </Link>
      </div>
    </AuthLayout>
  );
}
