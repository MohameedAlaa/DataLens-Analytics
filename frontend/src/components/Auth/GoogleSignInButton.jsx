import React, { useEffect, useState, useRef } from 'react';
import { useAuth } from '../../context/AuthContext';
import { extractErrorMessage } from '../../utils/apiClient';
import { AlertCircle, RefreshCw } from 'lucide-react';

let initializedClientId = null;
let activeGsiResponseHandler = null;

export function resolveGoogleClientId(envObj) {
  const source =
    envObj !== undefined
      ? envObj
      : typeof import.meta !== 'undefined'
        ? import.meta.env
        : undefined;
  return (source?.VITE_GOOGLE_CLIENT_ID || '').trim();
}

export default function GoogleSignInButton({ onStart, onError, onSuccess, showInlineError }) {
  const { googleLogin } = useAuth();
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [gsiRendered, setGsiRendered] = useState(false);
  const googleBtnRef = useRef(null);
  const delegateErrorToParent = typeof onError === 'function' && showInlineError !== true;
  const callbacksRef = useRef({ googleLogin, onStart, onError, onSuccess, delegateErrorToParent });
  callbacksRef.current = { googleLogin, onStart, onError, onSuccess, delegateErrorToParent };

  const googleClientId = resolveGoogleClientId();

  useEffect(() => {
    if (!googleClientId) {
      setGsiRendered(false);
      return;
    }

    activeGsiResponseHandler = async (response) => {
      if (!response?.credential) return;
      const {
        googleLogin: fnLogin,
        onStart: fnStart,
        onError: fnError,
        onSuccess: fnSuccess,
        delegateErrorToParent: isDelegated,
      } = callbacksRef.current;
      setLoading(true);
      setErrorMsg('');
      if (fnStart) fnStart();
      try {
        const user = await fnLogin(response.credential);
        setErrorMsg('');
        if (fnSuccess) fnSuccess(user);
      } catch (err) {
        const msg = extractErrorMessage(err, 'Google Sign-In failed.');
        if (!isDelegated) {
          setErrorMsg(msg);
        }
        if (fnError) fnError(msg);
      } finally {
        setLoading(false);
      }
    };

    // Load Google Identity Services script if not already present
    const scriptId = 'google-gsi-script';
    let script = document.getElementById(scriptId);

    const initializeGoogle = () => {
      if (window.google?.accounts?.id && googleBtnRef.current) {
        try {
          if (initializedClientId !== googleClientId) {
            window.google.accounts.id.initialize({
              client_id: googleClientId,
              callback: (response) => {
                if (activeGsiResponseHandler) {
                  activeGsiResponseHandler(response);
                }
              },
            });
            initializedClientId = googleClientId;
          }

          window.google.accounts.id.renderButton(googleBtnRef.current, {
            theme: 'filled_black',
            size: 'large',
            shape: 'rectangular',
            width: 340,
            text: 'continue_with',
            locale: 'en',
          });
          setGsiRendered(true);
        } catch {
          // Failed to render standard GSI button
          setGsiRendered(false);
        }
      }
    };

    if (!script) {
      script = document.createElement('script');
      script.id = scriptId;
      script.src = 'https://accounts.google.com/gsi/client';
      script.async = true;
      script.defer = true;
      script.onload = initializeGoogle;
      document.body.appendChild(script);
    } else if (window.google?.accounts?.id) {
      initializeGoogle();
    } else {
      script.addEventListener('load', initializeGoogle);
      return () => script.removeEventListener('load', initializeGoogle);
    }
  }, [googleClientId]);

  const handleManualClick = async () => {
    const { onStart: fnStart, onError: fnError, delegateErrorToParent: isDelegated } = callbacksRef.current;
    setErrorMsg('');
    if (fnStart) fnStart();
    if (!googleClientId) {
      const msg = 'Google Sign-In is not configured in this environment (VITE_GOOGLE_CLIENT_ID missing).';
      if (!isDelegated) {
        setErrorMsg(msg);
      }
      if (fnError) fnError(msg);
      return;
    }
    if (window.google?.accounts?.id) {
      window.google.accounts.id.prompt();
    }
  };

  return (
    <div className="w-full flex flex-col items-center gap-2">
      {!delegateErrorToParent && errorMsg && (
        <div
          role="alert"
          className="w-full p-3 rounded-xl bg-red-500/10 border border-red-500/30 flex items-start gap-2.5 text-xs text-red-400"
        >
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Render target for official Google One-Tap/button */}
      <div ref={googleBtnRef} className="w-full flex justify-center overflow-hidden" />

      {/* Fallback branded button if GSI script is blocked, offline, or unconfigured */}
      {(!googleClientId || !gsiRendered) && (
        <button
          type="button"
          onClick={handleManualClick}
          disabled={loading}
          className="w-full h-11 px-4 rounded-xl border border-surface-border bg-surface-elevated/70 hover:bg-surface-elevated hover:border-surface-borderStrong active:scale-[0.98]
                     transition-all flex items-center justify-center gap-3 text-xs font-semibold text-content-primary
                     focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
        >
          {loading ? (
            <RefreshCw className="w-4 h-4 animate-spin text-brand-400" />
          ) : (
            <svg className="w-4 h-4" viewBox="0 0 24 24" aria-hidden="true">
              <path
                fill="#4285F4"
                d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.66-5.17 3.66-9.17z"
              />
              <path
                fill="#34A853"
                d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.1-6.72-4.93H1.25v3.15C3.26 21.36 7.33 24 12 24z"
              />
              <path
                fill="#FBBC05"
                d="M5.28 14.27c-.25-.72-.38-1.49-.38-2.27s.13-1.55.38-2.27V6.58H1.25C.45 8.18 0 9.99 0 12s.45 3.82 1.25 5.42l4.03-3.15z"
              />
              <path
                fill="#EA4335"
                d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.33 0 3.26 2.64 1.25 6.58l4.03 3.15c.95-2.83 3.6-4.98 6.72-4.98z"
              />
            </svg>
          )}
          <span>Continue with Google</span>
        </button>
      )}
    </div>
  );
}
