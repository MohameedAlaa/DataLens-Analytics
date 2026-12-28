import React, { useState, useCallback } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { validateLoginForm, formatLoginError } from './loginValidation';
import AuthLayout from './AuthLayout';
import GoogleSignInButton from './GoogleSignInButton';
import { AlertCircle, ArrowRight, Eye, EyeOff, Lock, Mail, RefreshCw } from 'lucide-react';

export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [isUnverified, setIsUnverified] = useState(false);

  const destination = location.state?.from?.pathname || '/app';
  const noticeMsg = location.state?.notice || '';

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setIsUnverified(false);

    const validationError = validateLoginForm(email, password);
    if (validationError) {
      setErrorMsg(validationError);
      return;
    }

    const trimmedEmail = email.trim();
    setLoading(true);

    try {
      await login(trimmedEmail, password);
      navigate(destination, { replace: true });
    } catch (err) {
      const msg = formatLoginError(err, 'Sign-in failed. Please verify your email and password.');
      setErrorMsg(msg);
      if (err.response?.status === 403 && msg.toLowerCase().includes('not verified')) {
        setIsUnverified(true);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleStart = useCallback(() => {
    setErrorMsg('');
    setIsUnverified(false);
  }, []);

  const handleGoogleError = useCallback((msg) => {
    setIsUnverified(false);
    setErrorMsg(msg);
  }, []);

  const handleGoogleSuccess = useCallback(() => {
    setErrorMsg('');
    setIsUnverified(false);
    navigate(destination, { replace: true });
  }, [navigate, destination]);

  return (
    <AuthLayout
      title="Sign in to DataLens"
      subtitle="Access your intelligent dataset workspace and grounded AI copilot."
      badgeText="AUTHENTICATION"
    >
      {/* Notice Banner (e.g. from password reset) */}
      {noticeMsg && (
        <div
          role="status"
          className="mb-5 p-3.5 rounded-xl bg-brand-400/10 border border-brand-400/30 flex items-start gap-2.5 text-xs text-brand-300"
        >
          <span className="w-1.5 h-1.5 rounded-full bg-brand-400 mt-1.5 shrink-0" />
          <span>{noticeMsg}</span>
        </div>
      )}

      {/* Error Alert */}
      {errorMsg && (
        <div
          role="alert"
          className="mb-5 p-3.5 rounded-xl bg-red-500/10 border border-red-500/30 flex items-start gap-2.5 text-xs text-red-400 animate-in fade-in-50 duration-200"
        >
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <div className="flex-1">
            <span>{errorMsg}</span>
            {isUnverified && (
              <div className="mt-2 pt-2 border-t border-red-500/20">
                <Link
                  to={`/verify-email?email=${encodeURIComponent(email)}`}
                  className="inline-flex items-center gap-1.5 font-semibold text-brand-400 hover:text-brand-300 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 rounded"
                >
                  <span>Verify your email with OTP</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </Link>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Form */}
      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        {/* Email Field */}
        <div>
          <label
            className="block text-xs font-semibold text-content-secondary mb-1.5 tracking-tight"
            htmlFor="login-email"
          >
            Email Address
          </label>
          <div className="relative">
            <Mail className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="login-email"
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
          <div className="flex items-center justify-between mb-1.5">
            <label
              className="text-xs font-semibold text-content-secondary tracking-tight"
              htmlFor="login-password"
            >
              Password
            </label>
            <Link
              to="/forgot-password"
              className="text-[11px] font-medium text-brand-400 hover:text-brand-300 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 rounded"
            >
              Forgot password?
            </Link>
          </div>
          <div className="relative">
            <Lock className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="login-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••••••"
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
              <span>Authenticating…</span>
            </>
          ) : (
            <span>Sign In to Workspace</span>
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
            OR CONTINUE WITH
          </span>
        </div>
      </div>

      {/* Google Sign-In */}
      <GoogleSignInButton
        onStart={handleGoogleStart}
        onError={handleGoogleError}
        onSuccess={handleGoogleSuccess}
      />

      {/* Sign Up Link */}
      <div className="mt-6 text-center text-xs text-content-secondary">
        Don&apos;t have an account?{' '}
        <Link
          to="/signup"
          className="font-bold text-brand-400 hover:text-brand-300 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 rounded"
        >
          Create workspace account
        </Link>
      </div>
    </AuthLayout>
  );
}
