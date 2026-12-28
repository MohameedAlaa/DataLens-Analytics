import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { extractErrorMessage } from '../../utils/apiClient';
import AuthLayout from './AuthLayout';
import { AlertCircle, ArrowLeft, KeyRound, Mail, RefreshCw } from 'lucide-react';

export default function ForgotPassword() {
  const { forgotPassword } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setLoading(true);

    try {
      await forgotPassword(email);
      // Navigate to reset password page with email param
      navigate(`/reset-password?email=${encodeURIComponent(email)}`);
    } catch (err) {
      setErrorMsg(extractErrorMessage(err, 'Failed to dispatch password recovery code. Please try again.'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      title="Reset Account Password"
      subtitle="Enter your verified email to receive a single-use 6-digit recovery code."
      badgeText="ACCOUNT RECOVERY"
    >
      {/* Icon Badge */}
      <div className="w-12 h-12 rounded-2xl bg-brand-400/10 border border-brand-400/20 text-brand-400 mb-6 flex items-center justify-center">
        <KeyRound className="w-6 h-6" />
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
        <div>
          <label
            className="block text-xs font-semibold text-content-secondary mb-1.5 tracking-tight"
            htmlFor="forgot-email"
          >
            Registered Email Address
          </label>
          <div className="relative">
            <Mail className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="forgot-email"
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

        <button
          type="submit"
          disabled={loading || !email}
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
              <span>Sending Code…</span>
            </>
          ) : (
            <span>Send Recovery Code</span>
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
          <span>Back to sign in</span>
        </Link>
      </div>
    </AuthLayout>
  );
}
