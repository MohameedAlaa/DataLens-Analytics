/** Reads the email and one-time code that the button in a DataLens email puts in the URL fragment. */
export function readEmailedCode(hash) {
  const params = new URLSearchParams(hash.slice(1));
  const code = params.get('code') || '';
  return /^\d{6}$/.test(code) ? { email: params.get('email') || '', code } : { email: '', code: '' };
}
