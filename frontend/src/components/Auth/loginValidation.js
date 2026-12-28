import { extractErrorMessage } from '../../utils/apiClient.js';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * Client-side validation for the Login form (EXP-03).
 * Returns a clean, accessible user-facing validation message or an empty string if valid.
 */
export function validateLoginForm(email, password) {
  const trimmedEmail = typeof email === 'string' ? email.trim() : '';
  const rawPassword = typeof password === 'string' ? password : '';

  if (!trimmedEmail && !rawPassword) {
    return 'Please enter your email address and password.';
  }
  if (!trimmedEmail) {
    return 'Please enter your email address.';
  }
  if (!EMAIL_PATTERN.test(trimmedEmail)) {
    return 'Please enter a valid email address.';
  }
  if (!rawPassword) {
    return 'Please enter your password.';
  }
  return '';
}

/**
 * Normalizes Login API errors so raw backend Pydantic validation paths (e.g.
 * "body → email: value is not a valid email address...") are never exposed to users.
 */
export function formatLoginError(error, defaultMsg = 'Sign-in failed. Please verify your email and password.') {
  const status = error?.response?.status;
  const rawMessage = extractErrorMessage(error, defaultMsg);

  const looksLikePydanticValidation =
    status === 422 ||
    /\bbody\s*(?:→|->|\.)\s*/i.test(rawMessage) ||
    /\(body\.[a-z0-9_.]+\)/i.test(rawMessage) ||
    /value is not a valid email address/i.test(rawMessage);

  if (looksLikePydanticValidation) {
    const lower = rawMessage.toLowerCase();
    if (lower.includes('email')) {
      return 'Please enter a valid email address.';
    }
    if (lower.includes('password')) {
      return 'Please enter your password.';
    }
    return 'Please enter a valid email address and password.';
  }

  return rawMessage || defaultMsg;
}
