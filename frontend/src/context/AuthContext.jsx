import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import { apiClient, setupApiClientAuth, refreshAuthSession } from '../utils/apiClient';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [accessToken, setAccessToken] = useState(null);
  const [sessionGeneration, setSessionGeneration] = useState(0);
  const sessionGenerationRef = useRef(0);
  const sessionInvalidationListenersRef = useRef(new Set());
  const [loading, setLoading] = useState(true);
  const tokenExpiryTimerRef = useRef(null);

  // Keep ref to latest access token for synchronous retrieval in apiClient request interceptor
  const accessTokenRef = useRef(null);
  accessTokenRef.current = accessToken;

  // Clear silent refresh timer
  const clearExpiryTimer = useCallback(() => {
    if (tokenExpiryTimerRef.current) {
      clearTimeout(tokenExpiryTimerRef.current);
      tokenExpiryTimerRef.current = null;
    }
  }, []);

  // Schedule silent refresh 1 minute before access token expires (or at 14m of 15m)
  const scheduleTokenRefresh = useCallback((expiresInSeconds = 900) => {
    clearExpiryTimer();
    const refreshDelayMs = Math.max((expiresInSeconds - 60) * 1000, 10000); // at least 10s
    tokenExpiryTimerRef.current = setTimeout(async () => {
      try {
        const res = await refreshAuthSession();
        const { access_token, user: refreshedUser, expires_in } = res.data;
        if (access_token) {
          setAccessToken(access_token);
          if (refreshedUser) setUser(refreshedUser);
          scheduleTokenRefresh(expires_in || 900);
        }
      } catch {
        // Silent refresh failed in background
        setAccessToken(null);
        setUser(null);
      }
    }, refreshDelayMs);
  }, [clearExpiryTimer]);

  // Set session helper
  const handleSessionEstablished = useCallback((token, userData, expiresIn = 900) => {
    setAccessToken(token);
    setUser(userData);
    sessionGenerationRef.current += 1;
    setSessionGeneration((prev) => prev + 1);
    scheduleTokenRefresh(expiresIn);
  }, [scheduleTokenRefresh]);

  // Handle logout
  const logout = useCallback(async () => {
    clearExpiryTimer();
    // Invalidate session immediately before awaiting backend request
    sessionGenerationRef.current += 1;
    setSessionGeneration((prev) => prev + 1);
    sessionInvalidationListenersRef.current.forEach((cb) => {
      try {
        cb();
      } catch {
        // Safe listener execution
      }
    });

    try {
      await apiClient.post('/auth/logout');
    } catch {
      // Ignore network errors during logout
    } finally {
      // Clear credentials after logout call attempt finishes
      setAccessToken(null);
      setUser(null);
    }
  }, [clearExpiryTimer]);

  // Initialize and register callbacks with apiClient
  useEffect(() => {
    setupApiClientAuth({
      getAccessToken: () => accessTokenRef.current,
      onTokenRefreshed: (newToken, newUser) => {
        setAccessToken(newToken);
        if (newUser) setUser(newUser);
        scheduleTokenRefresh(900);
      },
      onLogout: () => {
        clearExpiryTimer();
        setAccessToken(null);
        setUser(null);
        sessionGenerationRef.current += 1;
        setSessionGeneration((prev) => prev + 1);
        sessionInvalidationListenersRef.current.forEach((cb) => {
          try {
            cb();
          } catch {
            // Safe listener execution
          }
        });
      },
    });

    // Attempt initial session restoration on app boot
    let isMounted = true;
    async function restoreSession() {
      try {
        const res = await refreshAuthSession();
        if (!isMounted) return;
        const { access_token, user: restoredUser, expires_in } = res.data;
        if (access_token && restoredUser) {
          handleSessionEstablished(access_token, restoredUser, expires_in);
        }
      } catch {
        // No active or valid refresh cookie on boot
      } finally {
        if (isMounted) setLoading(false);
      }
    }

    restoreSession();

    return () => {
      isMounted = false;
      clearExpiryTimer();
    };
  }, [handleSessionEstablished, scheduleTokenRefresh, clearExpiryTimer]);

  // 1. Sign In
  const login = useCallback(async (email, password) => {
    const res = await apiClient.post('/auth/signin', { email, password });
    const { access_token, user: authedUser, expires_in } = res.data;
    handleSessionEstablished(access_token, authedUser, expires_in);
    return authedUser;
  }, [handleSessionEstablished]);

  // 2. Sign Up
  const signup = useCallback(async (name, email, password) => {
    const res = await apiClient.post('/auth/signup', { name, email, password });
    return res.data;
  }, []);

  // 3. Verify Email OTP
  const verifyEmail = useCallback(async (email, code) => {
    const res = await apiClient.post('/auth/verify-email', { email, code });
    const { access_token, user: verifiedUser, expires_in } = res.data;
    handleSessionEstablished(access_token, verifiedUser, expires_in);
    return verifiedUser;
  }, [handleSessionEstablished]);

  // 4. Resend Verification OTP
  const resendVerification = useCallback(async (email) => {
    const res = await apiClient.post('/auth/resend-verification', { email });
    return res.data;
  }, []);

  // 5. Forgot Password
  const forgotPassword = useCallback(async (email) => {
    const res = await apiClient.post('/auth/forgot-password', { email });
    return res.data;
  }, []);

  // 6. Reset Password
  const resetPassword = useCallback(async (email, code, newPassword) => {
    const res = await apiClient.post('/auth/reset-password', {
      email,
      code,
      new_password: newPassword,
    });
    return res.data;
  }, []);

  // 7. Google Sign-In
  const googleLogin = useCallback(async (idToken) => {
    const res = await apiClient.post('/auth/google', { id_token: idToken });
    const { access_token, user: googleUser, expires_in } = res.data;
    handleSessionEstablished(access_token, googleUser, expires_in);
    return googleUser;
  }, [handleSessionEstablished]);

  // 8. Update local user state (e.g. after PATCH /settings/profile)
  const updateUser = useCallback((partialUser) => {
    if (!partialUser) return;
    setUser((prev) => (prev ? { ...prev, ...partialUser } : partialUser));
  }, []);

  // 9. Logout all active sessions across devices
  const logoutAll = useCallback(async () => {
    clearExpiryTimer();
    // Invalidate session immediately before awaiting backend request
    sessionGenerationRef.current += 1;
    setSessionGeneration((prev) => prev + 1);
    sessionInvalidationListenersRef.current.forEach((cb) => {
      try {
        cb();
      } catch {
        // Safe listener execution
      }
    });

    try {
      await apiClient.post('/auth/logout-all');
    } catch {
      // Ignore network errors during logout-all
    } finally {
      // Clear credentials after logout-all call attempt finishes
      setAccessToken(null);
      setUser(null);
    }
  }, [clearExpiryTimer]);

  const getSessionGeneration = useCallback(() => sessionGenerationRef.current, []);

  const subscribeSessionInvalidation = useCallback((callback) => {
    sessionInvalidationListenersRef.current.add(callback);
    return () => {
      sessionInvalidationListenersRef.current.delete(callback);
    };
  }, []);

  const value = {
    user,
    accessToken,
    sessionGeneration,
    getSessionGeneration,
    subscribeSessionInvalidation,
    loading,
    isAuthenticated: Boolean(user && accessToken),
    login,
    signup,
    verifyEmail,
    resendVerification,
    forgotPassword,
    resetPassword,
    logout,
    logoutAll,
    googleLogin,
    updateUser,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
