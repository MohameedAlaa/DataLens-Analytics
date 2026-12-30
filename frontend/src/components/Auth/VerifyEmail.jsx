import React, { useState, useEffect, useRef } from 'react';
import { useSearchParams, useNavigate, useLocation, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { extractErrorMessage } from '../../utils/apiClient';
import { readEmailedCode } from '../../utils/emailedCode';
import AuthLayout from './AuthLayout';
import { AlertCircle, CheckCircle, Mail, RefreshCw, ShieldCheck } from 'lucide-react';

export default function VerifyEmail() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const { verifyEmail, resendVerification } = useAuth();

  const [emailed] = useState(() => readEmailedCode(location.hash));
  const initialEmail = emailed.email || searchParams.get('email') || '';
  const initialMessage = location.state?.signupMessage || '';
  const deliveryFailedOnSignup = initialMessage.toLowerCase().includes('could not be delivered');

  const [email, setEmail] = useState(initialEmail);
  const [otpDigits, setOtpDigits] = useState(() => (emailed.code ? [...emailed.code] : Array(6).fill('')));
  const [loading, setLoading] = useState(false);
  const [resending, setResending] = useState(false);
  const [errorMsg, setErrorMsg] = useState(deliveryFailedOnSignup ? initialMessage : '');
  const [successNotice, setSuccessNotice] = useState(!deliveryFailedOnSignup && initialMessage ? initialMessage : '');
  const [cooldown, setCooldown] = useState(deliveryFailedOnSignup || emailed.code ? 0 : 60);

  const inputsRef = useRef([]);

  // The code is single-use; do not leave it in the address bar or browser history.
  useEffect(() => {
    if (emailed.code) navigate({ search: location.search }, { replace: true, state: location.state });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Auto-focus first input on mount
  useEffect(() => {
    if (inputsRef.current[0]) {
      inputsRef.current[0].focus();
    }
  }, []);

  // Cooldown timer
  useEffect(() => {
    if (cooldown <= 0) return;
    const interval = setInterval(() => {
      setCooldown((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(interval);
  }, [cooldown]);

  const handleDigitChange = (index, value) => {
    const clean = value.replace(/\D/g, '');
    if (!clean) {
      const updated = [...otpDigits];
      updated[index] = '';
      setOtpDigits(updated);
      return;
    }

    const updated = [...otpDigits];
    if (clean.length > 1) {
      // Pasted characters
      for (let i = 0; i < 6 && index + i < 6; i++) {
        updated[index + i] = clean[i] || '';
      }
      setOtpDigits(updated);
      const nextIndex = Math.min(index + clean.length, 5);
      inputsRef.current[nextIndex]?.focus();
      return;
    }

    updated[index] = clean.slice(-1);
    setOtpDigits(updated);

    if (index < 5 && clean) {
      inputsRef.current[index + 1]?.focus();
    }
  };

  const handleKeyDown = (index, e) => {
    if (e.key === 'Backspace' && !otpDigits[index] && index > 0) {
      inputsRef.current[index - 1]?.focus();
    }
  };

  const handlePaste = (e) => {
    e.preventDefault();
    const pasted = e.clipboardData.getData('text').replace(/\D/g, '').slice(0, 6);
    if (!pasted) return;

    const updated = ['', '', '', '', '', ''];
    for (let i = 0; i < pasted.length; i++) {
      updated[i] = pasted[i];
    }
    setOtpDigits(updated);
    const targetIdx = Math.min(pasted.length, 5);
    inputsRef.current[targetIdx]?.focus();
  };

  const fullCode = otpDigits.join('');

  const handleVerify = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setSuccessNotice('');

    if (!email) {
      setErrorMsg('Please enter your registered email address.');
      return;
    }

    if (fullCode.length !== 6) {
      setErrorMsg('Please enter all 6 digits of the verification code.');
      return;
    }

    setLoading(true);

    try {
      await verifyEmail(email, fullCode);
      navigate('/app', { replace: true });
    } catch (err) {
      setErrorMsg(extractErrorMessage(err, 'Invalid or expired verification code.'));
    } finally {
      setLoading(false);
    }
  };

  const handleResend = async () => {
    if (cooldown > 0 || resending || !email) return;
    setErrorMsg('');
    setSuccessNotice('');
    setResending(true);

    try {
      await resendVerification(email);
      setSuccessNotice('A fresh 6-digit verification code has been dispatched to your email.');
      setCooldown(60);
    } catch (err) {
      setErrorMsg(extractErrorMessage(err, 'Failed to resend code. Please try again shortly.'));
    } finally {
      setResending(false);
    }
  };

  return (
    <AuthLayout
      title="Verify Your Email"
      subtitle="Enter the 6-digit authentication challenge sent to your inbox."
      badgeText="SECURITY CHALLENGE"
    >
      {/* Notice Banner */}
      {successNotice && (
        <div
          role="status"
          className="mb-5 p-3.5 rounded-xl bg-brand-400/10 border border-brand-400/30 flex items-start gap-2.5 text-xs text-brand-300 animate-in fade-in-50 duration-200"
        >
          <CheckCircle className="w-4 h-4 shrink-0 mt-0.5 text-brand-400" />
          <span>{successNotice}</span>
        </div>
      )}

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
      <form onSubmit={handleVerify} className="space-y-5" noValidate>
        {/* Email Field */}
        <div>
          <label
            className="block text-xs font-semibold text-content-secondary mb-1.5 tracking-tight"
            htmlFor="verify-email"
          >
            Registered Email
          </label>
          <div className="relative">
            <Mail className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="verify-email"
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

        {/* 6-Digit OTP Boxes */}
        <div>
          <div className="flex items-center justify-between mb-2">
            <label
              className="text-xs font-semibold text-content-secondary tracking-tight"
              htmlFor="otp-digit-0"
            >
              6-Digit Security Code
            </label>
            <span className="text-[10px] font-mono text-content-muted">
              EXPIRES IN 10 MIN
            </span>
          </div>

          <div
            className="flex items-center justify-between gap-1.5 sm:gap-2.5"
            onPaste={handlePaste}
          >
            {otpDigits.map((digit, idx) => (
              <input
                key={idx}
                id={`otp-digit-${idx}`}
                ref={(el) => (inputsRef.current[idx] = el)}
                type="text"
                inputMode="numeric"
                pattern="[0-9]*"
                maxLength={1}
                value={digit}
                onChange={(e) => handleDigitChange(idx, e.target.value)}
                onKeyDown={(e) => handleKeyDown(idx, e)}
                aria-label={`Digit ${idx + 1} of 6`}
                className={`w-11 sm:w-12 h-13 sm:h-14 text-center font-mono text-xl sm:text-2xl font-bold rounded-xl
                           bg-surface-elevated border transition-all duration-150 focus:outline-none
                           ${
                             digit
                               ? 'border-brand-400/70 text-brand-300 bg-brand-400/[0.04]'
                               : 'border-surface-border text-content-primary hover:border-surface-borderStrong'
                           }
                           focus:border-brand-400 focus:ring-2 focus:ring-brand-400/30`}
              />
            ))}
          </div>
        </div>

        {/* Submit Button */}
        <button
          type="submit"
          disabled={loading || fullCode.length !== 6}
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
              <span>Verifying Challenge…</span>
            </>
          ) : (
            <span className="flex items-center gap-2">
              <ShieldCheck className="w-4 h-4" />
              <span>Verify & Launch Workspace</span>
            </span>
          )}
        </button>
      </form>

      {/* Resend Cooldown Section */}
      <div className="mt-6 pt-5 border-t border-surface-border/60 text-center">
        <p className="text-xs text-content-secondary mb-2">
          Did not receive your verification code?
        </p>
        <button
          type="button"
          onClick={handleResend}
          disabled={cooldown > 0 || resending || !email}
          className="text-xs font-semibold text-brand-400 hover:text-brand-300 disabled:text-content-muted
                     disabled:cursor-not-allowed transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 rounded px-2 py-1"
        >
          {resending ? (
            <span className="inline-flex items-center gap-1.5">
              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
              <span>Sending code…</span>
            </span>
          ) : cooldown > 0 ? (
            <span>Resend code in {cooldown}s</span>
          ) : (
            <span>Resend 6-digit code</span>
          )}
        </button>
      </div>

      {/* Back to Login */}
      <div className="mt-4 text-center">
        <Link
          to="/login"
          className="text-xs text-content-muted hover:text-content-primary transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 rounded"
        >
          Return to sign in
        </Link>
      </div>
    </AuthLayout>
  );
}
