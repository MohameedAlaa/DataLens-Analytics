import axios from 'axios';

/**
 * Safely extracts a user-friendly error message from any error response.
 * Handles FastAPI Pydantic arrays, string details, object details, HTML error pages, and network dropouts.
 * Guarantees a clean string output without raw stack traces or raw objects that crash React rendering.
 */
export function extractErrorMessage(error, defaultMsg = 'An unexpected error occurred') {
  if (!error) return defaultMsg;

  // 1. If it's already a clean string
  if (typeof error === 'string') return error;

  // 2. Axios response error
  if (error.response) {
    const data = error.response.data;
    const status = error.response.status;

    // Check if response is HTML (e.g. 502/504 Bad Gateway from proxy)
    if (typeof data === 'string') {
      if (data.trim().startsWith('<!DOCTYPE') || data.trim().startsWith('<html')) {
        return `Server error (${status}): Service temporarily unavailable.`;
      }
      return data;
    }

    if (data && typeof data === 'object') {
      const detail = data.detail;

      // Case A: Pydantic validation error array: [{loc: [...], msg: "..."}] or string array
      if (Array.isArray(detail)) {
        return detail
          .map((err) => {
            if (typeof err === 'string') return err;
            const loc = Array.isArray(err.loc) ? err.loc.join('.') : '';
            return loc ? `${err.msg} (${loc})` : err.msg || 'Invalid field';
          })
          .join('; ');
      }

      // Case B: Detail is an object
      if (detail && typeof detail === 'object') {
        try {
          return JSON.stringify(detail);
        } catch {
          return defaultMsg;
        }
      }

      // Case C: Detail is a string
      if (typeof detail === 'string') {
        return detail;
      }

      // Case D: Error or message field
      if (data.error && typeof data.error === 'string') {
        return data.error;
      }
      if (data.message && typeof data.message === 'string') {
        return data.message;
      }
    }

    return `Request failed with status ${status}`;
  }

  // 3. Request aborted / cancelled
  if (axios.isCancel(error) || error.name === 'CanceledError' || error.name === 'AbortError') {
    return 'Request was cancelled';
  }

  // 4. Network error / timeout
  if (error.code === 'ECONNABORTED' || error.message?.includes('timeout')) {
    return 'Request timed out. Please try again.';
  }
  if (error.message === 'Network Error') {
    return 'Network error: Please check your connection to the server.';
  }

  // 5. Standard Error object
  if (error.message && typeof error.message === 'string') {
    return error.message;
  }

  return defaultMsg;
}

/**
 * Parses an error into a structured object for Actionable Error Recovery Cards (DL-GAP-08).
 * Extracts title, user-facing explanation, category, retryability, and contextual recovery actions.
 */
export function parseApiError(error, defaultMsg = 'An unexpected error occurred') {
  const extractedMsg = extractErrorMessage(error, defaultMsg);
  const status = error?.response?.status || (error?.code === 'ECONNABORTED' ? 504 : null);
  const data = error?.response?.data;

  // Defaults
  let category = 'general';
  let retryable = false;
  let recoveryActions = [];
  let title = 'Operation Failed';
  let operation = 'Request';

  // 1. If backend provided structured fields in response body
  if (data && typeof data === 'object') {
    if (data.category) category = data.category;
    if (typeof data.retryable === 'boolean') retryable = data.retryable;
    if (Array.isArray(data.recovery_actions)) {
      recoveryActions = data.recovery_actions;
    }
  }

  // 2. Normalize and specialize category, title, operation, and actions
  const msgLower = (extractedMsg || '').toLowerCase();
  const url = error?.config?.url || '';

  if (status === 429 || category === 'ai_rate_limit' || msgLower.includes('rate limit')) {
    category = 'ai_rate_limit';
    title = 'AI Copilot Rate Limit Exceeded';
    operation = 'AI Copilot';
    retryable = true;
    if (!recoveryActions.length) {
      recoveryActions = [{ action: 'retry_prompt', label: 'Retry Query' }];
    }
  } else if (status === 504 || category === 'timeout' || error?.code === 'ECONNABORTED' || msgLower.includes('timed out') || msgLower.includes('timeout')) {
    category = 'timeout';
    title = 'Request Timed Out';
    operation = 'Data Service';
    retryable = true;
    if (!recoveryActions.length) {
      recoveryActions = [{ action: 'retry_operation', label: 'Retry Operation' }];
    }
  } else if (
    category === 'upload' ||
    ((status === 400 || status === null) && (url.includes('/upload') || msgLower.includes('csv') || msgLower.includes('upload') || msgLower.includes('empty file') || msgLower.includes('uploaded file')))
  ) {
    category = 'upload';
    title = 'Dataset Upload Failed';
    operation = 'Dataset Ingestion';
    retryable = false;
    if (!recoveryActions.length) {
      recoveryActions = [
        { action: 'select_file', label: 'Choose Another File' },
        { action: 'switch_sample', label: 'Explore with Sample Dataset' },
        { action: 'format_guidance', label: 'CSV Format Guidance' },
      ];
    }
  } else if (category === 'calculation' || (status >= 500 && (url.includes('/stats') || url.includes('/profile') || url.includes('/filter')))) {
    category = 'calculation';
    title = 'Analytics Calculation Failed';
    operation = 'Data Calculations';
    retryable = true;
    if (!recoveryActions.length) {
      recoveryActions = [
        { action: 'retry_operation', label: 'Retry Calculation' },
        { action: 'switch_sample', label: 'Try Sample Dataset' },
      ];
    }
  } else if (status === 422 || category === 'validation') {
    category = 'validation';
    title = 'Validation Error';
    operation = 'Data Validation';
    retryable = false;
    if (!recoveryActions.length) {
      recoveryActions = [{ action: 'correct_input', label: 'Review Input and Retry' }];
    }
  } else if (status >= 500) {
    category = 'system';
    title = 'Server Error Encountered';
    operation = 'System';
    retryable = true;
    if (!recoveryActions.length) {
      recoveryActions = [{ action: 'retry_operation', label: 'Retry Operation' }];
    }
  } else if (msgLower.includes('network') || error?.message === 'Network Error' || (error?.isAxiosError && !error?.response)) {
    category = 'network';
    title = 'Connection Error';
    operation = 'Network Connection';
    retryable = true;
    if (!recoveryActions.length) {
      recoveryActions = [{ action: 'retry_operation', label: 'Retry Operation' }];
    }
  }

  // Fallback recovery actions if none were assigned
  if (!recoveryActions.length) {
    if (retryable) {
      recoveryActions = [{ action: 'retry_operation', label: 'Retry Operation' }];
    } else {
      recoveryActions = [{ action: 'switch_sample', label: 'Explore with Sample Dataset' }];
    }
  }

  return {
    title,
    message: extractedMsg,
    category,
    operation,
    status,
    retryable,
    recoveryActions,
    requestId: data?.request_id || null,
  };
}

/**
 * Resolves the API base URL.
 * In production with a persistent FastAPI backend (Option A), VITE_API_BASE_URL directs
 * requests directly to the persistent backend (e.g. 'https://api.datalens.example.com').
 * Defaults to '/api' for local dev proxying and single-origin deployments.
 */
const getApiBaseUrl = () => {
  try {
    if (typeof import.meta !== 'undefined' && import.meta.env) {
      if (import.meta.env.VITE_API_BASE_URL) {
        return import.meta.env.VITE_API_BASE_URL.trim().replace(/\/+$/, '');
      }
      if (import.meta.env.PROD && typeof window !== 'undefined') {
        console.warn(
          '[DataLens] VITE_API_BASE_URL is not configured in this production build. Requests will route to relative "/api". ' +
          'Ensure requests reach the persistent FastAPI backend rather than serverless adapters.'
        );
      }
    }
  } catch {
    // In test / non-Vite environments
  }
  return '/api';
};

/**
 * Creates a configured axios instance for DataLens API requests
 */
export const apiClient = axios.create({
  baseURL: getApiBaseUrl(),
  timeout: 30000, // 30s timeout
  withCredentials: true, // Send HttpOnly refresh cookie
  headers: {
    'Accept': 'application/json',
  },
});

let getAccessTokenFn = null;
let onTokenRefreshedFn = null;
let onLogoutFn = null;

export function setupApiClientAuth({ getAccessToken, onTokenRefreshed, onLogout }) {
  getAccessTokenFn = getAccessToken;
  onTokenRefreshedFn = onTokenRefreshed;
  onLogoutFn = onLogout;
}

const AUTH_NON_REFRESH_ENDPOINTS = [
  '/auth/signin',
  '/auth/signup',
  '/auth/refresh',
  '/auth/logout',
  '/auth/logout-all',
  '/auth/google',
  '/auth/verify-email',
  '/auth/resend-verification',
  '/auth/forgot-password',
  '/auth/reset-password',
];

/**
 * Classifies registered authentication endpoints that must never trigger an automatic
 * /auth/refresh retry when they return 401 (preserving original errors and preventing
 * refresh recursion). Protected Bearer routes such as /auth/me remain refreshable.
 */
export function isNonRefreshableAuthEndpoint(url) {
  if (!url || typeof url !== 'string') return false;
  let pathname = url.trim();
  if (!pathname) return false;
  try {
    if (/^https?:\/\//i.test(pathname)) {
      pathname = new URL(pathname).pathname;
    }
  } catch {
    // Preserve raw string if URL parsing fails
  }
  pathname = pathname.split(/[?#]/, 1)[0].replace(/\/+$/, '');
  if (!pathname.startsWith('/')) {
    pathname = `/${pathname}`;
  }
  if (pathname.startsWith('/api/')) {
    pathname = pathname.slice(4);
  }
  return AUTH_NON_REFRESH_ENDPOINTS.includes(pathname);
}

let inFlightRefreshPromise = null;
let inFlightRefreshState = null;

/**
 * Deduplicates concurrent /auth/refresh calls across boot restoration, proactive
 * refresh timers, React.StrictMode double-mount, and the Axios 401 response
 * interceptor so single-use rotating refresh cookies are never submitted twice
 * concurrently.
 */
export function refreshAuthSession() {
  if (!inFlightRefreshPromise) {
    const state = { tokenNotified: false, logoutNotified: false };
    inFlightRefreshState = state;
    const promise = apiClient
      .post('/auth/refresh', {}, { _skipAuthRefresh: true })
      .finally(() => {
        if (inFlightRefreshPromise === promise) {
          inFlightRefreshPromise = null;
          inFlightRefreshState = null;
        }
      });
    inFlightRefreshPromise = promise;
  }
  return inFlightRefreshPromise;
}

// Request interceptor: attach in-memory Bearer token
apiClient.interceptors.request.use((config) => {
  if (getAccessTokenFn) {
    const token = getAccessTokenFn();
    if (token && !config.headers.Authorization) {
      config.headers.Authorization = `Bearer ${token}`;
    }
  }
  return config;
});

// Response interceptor: coordinate single-flight silent refresh on 401 via refreshAuthSession()
apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error?.config;
    if (!originalRequest) return Promise.reject(error);

    const url = originalRequest.url || '';
    const isAuthEndpoint = isNonRefreshableAuthEndpoint(url);

    if (
      error.response?.status === 401 &&
      !originalRequest._retry &&
      !originalRequest._skipAuthRefresh &&
      !isAuthEndpoint
    ) {
      originalRequest._retry = true;
      const refreshPromise = refreshAuthSession();
      const refreshState = inFlightRefreshState;

      try {
        const refreshRes = await refreshPromise;
        const newToken = refreshRes?.data?.access_token;
        if (newToken) {
          if (refreshState && !refreshState.tokenNotified) {
            refreshState.tokenNotified = true;
            if (onTokenRefreshedFn) {
              onTokenRefreshedFn(newToken, refreshRes.data?.user, refreshRes.data?.expires_in);
            }
          }
          originalRequest.headers = originalRequest.headers || {};
          originalRequest.headers.Authorization = `Bearer ${newToken}`;
          return apiClient(originalRequest);
        }
        if (refreshState && !refreshState.logoutNotified) {
          refreshState.logoutNotified = true;
          if (onLogoutFn) onLogoutFn();
        }
        return Promise.reject(error);
      } catch (refreshErr) {
        if (refreshState && !refreshState.logoutNotified) {
          refreshState.logoutNotified = true;
          if (onLogoutFn) onLogoutFn();
        }
        return Promise.reject(refreshErr);
      }
    }
    return Promise.reject(error);
  }
);
