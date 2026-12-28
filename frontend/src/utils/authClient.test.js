import test from 'node:test';
import assert from 'node:assert/strict';
import {
  apiClient,
  setupApiClientAuth,
  extractErrorMessage,
  refreshAuthSession,
  isNonRefreshableAuthEndpoint,
} from './apiClient.js';

test('apiClient: setupApiClientAuth attaches in-memory access token to request headers', async () => {
  let mockToken = 'mock-jwt-access-token-12345';
  setupApiClientAuth({
    getAccessToken: () => mockToken,
    onTokenRefreshed: () => {},
    onLogout: () => {},
  });

  const requestConfig = { headers: {} };
  // Find request interceptor
  const interceptor = apiClient.interceptors.request.handlers[0];
  assert.ok(interceptor, 'Request interceptor should be registered');

  const modifiedConfig = await interceptor.fulfilled(requestConfig);
  assert.equal(modifiedConfig.headers.Authorization, 'Bearer mock-jwt-access-token-12345');

  // Verify that empty or null token does not attach Authorization header
  mockToken = null;
  const emptyConfig = { headers: {} };
  const resultConfig = await interceptor.fulfilled(emptyConfig);
  assert.equal(resultConfig.headers.Authorization, undefined);
});

test('apiClient: extractErrorMessage handles auth 401, 403, 409, and 429 structured responses', () => {
  // 1. 401 Unauthorized
  const err401 = {
    response: {
      status: 401,
      data: { detail: 'Invalid email or password.' },
    },
  };
  assert.equal(extractErrorMessage(err401), 'Invalid email or password.');

  // 2. 403 Email not verified
  const err403 = {
    response: {
      status: 403,
      data: { detail: 'Email address is not verified. Please verify your email before signing in.' },
    },
  };
  assert.match(extractErrorMessage(err403), /not verified/i);

  // 3. 409 Conflict (Google unlinked account)
  const err409 = {
    response: {
      status: 409,
      data: { detail: 'An account with this email address already exists. Please sign in with your email and password.' },
    },
  };
  assert.match(extractErrorMessage(err409), /already exists/i);

  // 4. 429 Too Many Requests
  const err429 = {
    response: {
      status: 429,
      data: { detail: 'Please wait 45 seconds before requesting a new code.' },
    },
  };
  assert.match(extractErrorMessage(err429), /Please wait 45 seconds/i);
});

test('auth validation: 6-digit OTP passcode parsing and sanitization', () => {
  const sanitizeOtp = (raw) => raw.replace(/\D/g, '').slice(0, 6);

  assert.equal(sanitizeOtp('123456'), '123456');
  assert.equal(sanitizeOtp(' 123 456 '), '123456');
  assert.equal(sanitizeOtp('abc 12-34-56 xyz'), '123456');
  assert.equal(sanitizeOtp('123'), '123');
  assert.equal(sanitizeOtp('123456789'), '123456');
});

test('auth validation: password criteria validation logic', () => {
  const evaluatePassword = (pwd, confirmPwd) => {
    return {
      hasMinLength: pwd.length >= 8,
      hasLetter: /[a-zA-Z]/.test(pwd),
      hasNumber: /[0-9]/.test(pwd),
      doPasswordsMatch: Boolean(pwd && confirmPwd && pwd === confirmPwd),
    };
  };

  const weak = evaluatePassword('short', 'short');
  assert.equal(weak.hasMinLength, false);

  const noNumber = evaluatePassword('longpassword', 'longpassword');
  assert.equal(noNumber.hasMinLength, true);
  assert.equal(noNumber.hasNumber, false);

  const mismatch = evaluatePassword('ValidPass123', 'Different123');
  assert.equal(mismatch.hasMinLength, true);
  assert.equal(mismatch.hasLetter, true);
  assert.equal(mismatch.hasNumber, true);
  assert.equal(mismatch.doPasswordsMatch, false);

  const strong = evaluatePassword('ValidPass123', 'ValidPass123');
  assert.equal(strong.hasMinLength, true);
  assert.equal(strong.hasLetter, true);
  assert.equal(strong.hasNumber, true);
  assert.equal(strong.doPasswordsMatch, true);
});

test('auth routing: post-login destination resolution fallback', () => {
  const resolveDestination = (state) => state?.from?.pathname || '/app';

  assert.equal(resolveDestination(null), '/app');
  assert.equal(resolveDestination({}), '/app');
  assert.equal(resolveDestination({ from: { pathname: '/custom-dataset' } }), '/custom-dataset');
  assert.equal(resolveDestination({ from: { pathname: '/app' } }), '/app');
});

test('apiClient: default baseURL and auth endpoint path construction for signup and refresh', () => {
  assert.equal(apiClient.defaults.baseURL, '/api');
  assert.equal(apiClient.defaults.withCredentials, true);

  const buildFullPath = (endpoint) => `${apiClient.defaults.baseURL.replace(/\/+$/, '')}/${endpoint.replace(/^\/+/, '')}`;
  assert.equal(buildFullPath('/auth/signup'), '/api/auth/signup');
  assert.equal(buildFullPath('/auth/refresh'), '/api/auth/refresh');
  assert.equal(buildFullPath('/auth/verify-email'), '/api/auth/verify-email');
});

test('apiClient: extractErrorMessage handles 404 Not Found and 503 Service Unavailable', () => {
  const err404 = {
    response: {
      status: 404,
      data: { detail: 'Not Found' },
    },
  };
  assert.equal(extractErrorMessage(err404), 'Not Found');

  const err503 = {
    response: {
      status: 503,
      data: { detail: 'Email delivery service is currently unavailable. Please try again shortly.' },
    },
  };
  assert.match(extractErrorMessage(err503), /currently unavailable/i);
});

test('Google Sign-In configuration: client ID resolution when present vs missing', () => {
  const resolveClientId = (envObj) => (envObj?.VITE_GOOGLE_CLIENT_ID || '').trim();

  assert.equal(
    resolveClientId({ VITE_GOOGLE_CLIENT_ID: '  123456-abc.apps.googleusercontent.com  ' }),
    '123456-abc.apps.googleusercontent.com'
  );
  assert.equal(resolveClientId({ VITE_GOOGLE_CLIENT_ID: '' }), '');
  assert.equal(resolveClientId({}), '');
  assert.equal(resolveClientId(undefined), '');
});

test('auth verification transition: handles normal OTP dispatch vs email delivery failure notice', () => {
  const deriveVerifyState = (signupMessage = '') => {
    const failed = signupMessage.toLowerCase().includes('could not be delivered');
    return {
      errorMsg: failed ? signupMessage : '',
      successNotice: !failed && signupMessage ? signupMessage : '',
      cooldown: failed ? 0 : 60,
    };
  };

  const normalState = deriveVerifyState('Account created successfully. Please check your email for the verification code.');
  assert.equal(normalState.errorMsg, '');
  assert.match(normalState.successNotice, /check your email/i);
  assert.equal(normalState.cooldown, 60);

  const failedDeliveryState = deriveVerifyState(
    'Account created successfully, but the verification email could not be delivered. Please use the verification page to request a code once email service is available.'
  );
  assert.match(failedDeliveryState.errorMsg, /could not be delivered/i);
  assert.equal(failedDeliveryState.successNotice, '');
  assert.equal(failedDeliveryState.cooldown, 0);
});

test('apiClient: refreshAuthSession deduplicates concurrent refresh requests under StrictMode', async () => {
  const originalPost = apiClient.post;
  let postCallCount = 0;

  apiClient.post = async (url) => {
    assert.equal(url, '/auth/refresh');
    postCallCount += 1;
    await new Promise((resolve) => setTimeout(resolve, 20));
    return { data: { access_token: 'rotated-token', expires_in: 900 } };
  };

  try {
    const [res1, res2] = await Promise.all([refreshAuthSession(), refreshAuthSession()]);
    assert.equal(postCallCount, 1);
    assert.equal(res1.data.access_token, 'rotated-token');
    assert.equal(res2.data.access_token, 'rotated-token');
  } finally {
    apiClient.post = originalPost;
  }
});

// ---------------------------------------------------------------------------
// Stage 3 F-06 Regression Tests: Endpoint Exclusion & Shared Single-Flight Refresh
// ---------------------------------------------------------------------------

function createDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

test('F-06 Test 1: /auth/google 401 does not trigger /auth/refresh and preserves original Google error', async () => {
  const originalAdapter = apiClient.defaults.adapter;
  const calledUrls = [];
  let logoutCalls = 0;

  setupApiClientAuth({
    getAccessToken: () => null,
    onTokenRefreshed: () => {},
    onLogout: () => {
      logoutCalls += 1;
    },
  });

  apiClient.defaults.adapter = async (config) => {
    calledUrls.push(config.url);
    const err = new Error('Request failed with status code 401');
    err.isAxiosError = true;
    err.config = config;
    err.response = {
      status: 401,
      statusText: 'Unauthorized',
      headers: {},
      config,
      data: { detail: 'Google authentication failed: Token expired.' },
    };
    throw err;
  };

  try {
    await assert.rejects(
      () => apiClient.post('/auth/google', { id_token: 'expired-google-id-token' }),
      (err) => {
        assert.equal(err.response?.status, 401);
        assert.equal(extractErrorMessage(err), 'Google authentication failed: Token expired.');
        return true;
      }
    );
    assert.deepEqual(calledUrls, ['/auth/google']);
    assert.equal(logoutCalls, 0);
  } finally {
    apiClient.defaults.adapter = originalAdapter;
  }
});

test('F-06 Test 2: registered auth/OTP/reset/logout endpoints are excluded across URL forms while /auth/me remains refreshable', async () => {
  const excludedPaths = [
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
    '/api/auth/google',
    '/api/auth/verify-email?code=123456',
    'auth/reset-password/',
    'https://api.datalens.example.com/api/auth/google',
  ];
  for (const p of excludedPaths) {
    assert.equal(isNonRefreshableAuthEndpoint(p), true, `Expected ${p} to be excluded from auto-refresh`);
  }

  // Protected Bearer endpoints (including /auth/me) must NOT be excluded
  for (const protectedPath of ['/auth/me', '/api/auth/me', '/datasets', '/api/reports', '/settings/profile']) {
    assert.equal(isNonRefreshableAuthEndpoint(protectedPath), false, `Expected ${protectedPath} to remain refreshable`);
  }

  // End-to-end adapter check across OTP/reset/logout routes returning 401
  const originalAdapter = apiClient.defaults.adapter;
  const calledUrls = [];
  apiClient.defaults.adapter = async (config) => {
    calledUrls.push(config.url);
    const err = new Error('Unauthorized');
    err.isAxiosError = true;
    err.config = config;
    err.response = { status: 401, data: { detail: `401 from ${config.url}` }, headers: {}, config };
    throw err;
  };

  try {
    const authEndpoints = [
      '/auth/verify-email',
      '/auth/resend-verification',
      '/auth/forgot-password',
      '/auth/reset-password',
      '/auth/logout-all',
    ];
    for (const ep of authEndpoints) {
      await assert.rejects(
        () => apiClient.post(ep, {}),
        (err) => extractErrorMessage(err) === `401 from ${ep}`
      );
    }
    assert.equal(calledUrls.includes('/auth/refresh'), false);
    assert.deepEqual(calledUrls, authEndpoints);
  } finally {
    apiClient.defaults.adapter = originalAdapter;
  }
});

test('F-06 Test 3: protected 401 shares in-flight boot refreshAuthSession() promise (single POST /auth/refresh)', async () => {
  const originalAdapter = apiClient.defaults.adapter;
  const refreshDeferred = createDeferred();
  let refreshCount = 0;
  let datasetsCalls = 0;
  let tokenRefreshedCalls = 0;
  let activeToken = 'stale-token';

  setupApiClientAuth({
    getAccessToken: () => activeToken,
    onTokenRefreshed: (newTok) => {
      tokenRefreshedCalls += 1;
      activeToken = newTok;
    },
    onLogout: () => {
      assert.fail('onLogout should not be called when shared refresh succeeds');
    },
  });

  apiClient.defaults.adapter = async (config) => {
    if (config.url === '/auth/refresh') {
      refreshCount += 1;
      return refreshDeferred.promise.then((data) => ({
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
        data,
      }));
    }
    if (config.url === '/datasets') {
      datasetsCalls += 1;
      if (config.headers?.Authorization === 'Bearer fresh-shared-token') {
        return { status: 200, statusText: 'OK', headers: {}, config, data: { datasets: ['ds-1'] } };
      }
      const err = new Error('Unauthorized');
      err.isAxiosError = true;
      err.config = config;
      err.response = { status: 401, data: { detail: 'Access token has expired.' }, headers: {}, config };
      throw err;
    }
    throw new Error(`Unexpected URL: ${config.url}`);
  };

  try {
    // 1. Start boot restoration refresh (stays pending)
    const bootRefresh = refreshAuthSession();
    // 2. While boot refresh is in flight, trigger a protected API request that returns 401
    const protectedReq = apiClient.get('/datasets');
    // Allow microtasks for /datasets 401 to hit the response interceptor
    await Promise.resolve();
    await Promise.resolve();

    // 3. Resolve the single shared refresh
    refreshDeferred.resolve({ access_token: 'fresh-shared-token', user: { id: 'u1' }, expires_in: 900 });

    const [bootRes, datasetsRes] = await Promise.all([bootRefresh, protectedReq]);
    assert.equal(refreshCount, 1, 'Expected exactly one POST /auth/refresh shared between boot and 401 interceptor');
    assert.equal(datasetsCalls, 2, 'Protected request should run once and retry once');
    assert.equal(tokenRefreshedCalls, 1);
    assert.equal(bootRes.data.access_token, 'fresh-shared-token');
    assert.deepEqual(datasetsRes.data, { datasets: ['ds-1'] });
  } finally {
    apiClient.defaults.adapter = originalAdapter;
  }
});

test('F-06 Test 4: multiple concurrent protected 401s share one refresh and retry each request at most once', async () => {
  const originalAdapter = apiClient.defaults.adapter;
  const refreshDeferred = createDeferred();
  let refreshCount = 0;
  let tokenRefreshedCalls = 0;
  const callCounts = { '/datasets': 0, '/reports': 0, '/always-401': 0 };

  setupApiClientAuth({
    getAccessToken: () => 'expired-jwt',
    onTokenRefreshed: () => {
      tokenRefreshedCalls += 1;
    },
    onLogout: () => {},
  });

  apiClient.defaults.adapter = async (config) => {
    if (config.url === '/auth/refresh') {
      refreshCount += 1;
      return refreshDeferred.promise.then((data) => ({
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
        data,
      }));
    }
    callCounts[config.url] = (callCounts[config.url] || 0) + 1;
    if (config.url !== '/always-401' && config.headers?.Authorization === 'Bearer rotated-jwt-2') {
      return { status: 200, statusText: 'OK', headers: {}, config, data: { ok: config.url } };
    }
    const err = new Error('Unauthorized');
    err.isAxiosError = true;
    err.config = config;
    err.response = { status: 401, data: { detail: 'Unauthorized' }, headers: {}, config };
    throw err;
  };

  try {
    const p1 = apiClient.get('/datasets');
    const p2 = apiClient.get('/reports');
    const p3 = apiClient.get('/always-401').catch((e) => ({ rejectedStatus: e.response?.status }));

    await Promise.resolve();
    await Promise.resolve();
    refreshDeferred.resolve({ access_token: 'rotated-jwt-2', user: { id: 'u1' }, expires_in: 900 });

    const [r1, r2, r3] = await Promise.all([p1, p2, p3]);
    assert.equal(refreshCount, 1, 'All concurrent 401s must share exactly one refresh');
    assert.equal(tokenRefreshedCalls, 1, 'onTokenRefreshed must fire once for the shared refresh');
    assert.deepEqual(r1.data, { ok: '/datasets' });
    assert.deepEqual(r2.data, { ok: '/reports' });
    assert.equal(r3.rejectedStatus, 401, 'A request still returning 401 after 1 retry must reject without looping');
    assert.equal(callCounts['/datasets'], 2);
    assert.equal(callCounts['/reports'], 2);
    assert.equal(callCounts['/always-401'], 2, 'Retry cap must be strictly at most once');
  } finally {
    apiClient.defaults.adapter = originalAdapter;
  }
});

test('F-06 Test 5: failed shared refresh fires onLogout once, avoids recursion, and preserves auth errors', async () => {
  const originalAdapter = apiClient.defaults.adapter;
  const refreshDeferred = createDeferred();
  let refreshCount = 0;
  let logoutCalls = 0;

  setupApiClientAuth({
    getAccessToken: () => 'expired-jwt',
    onTokenRefreshed: () => {
      assert.fail('onTokenRefreshed must not run when refresh fails');
    },
    onLogout: () => {
      logoutCalls += 1;
    },
  });

  apiClient.defaults.adapter = async (config) => {
    if (config.url === '/auth/refresh') {
      refreshCount += 1;
      await refreshDeferred.promise;
      const err = new Error('Refresh expired');
      err.isAxiosError = true;
      err.config = config;
      err.response = { status: 401, data: { detail: 'Refresh session has expired.' }, headers: {}, config };
      throw err;
    }
    const err = new Error('Unauthorized');
    err.isAxiosError = true;
    err.config = config;
    err.response = { status: 401, data: { detail: `401 for ${config.url}` }, headers: {}, config };
    throw err;
  };

  try {
    const p1 = apiClient.get('/datasets').catch((e) => e);
    const p2 = apiClient.get('/reports').catch((e) => e);
    const pGoogle = apiClient.post('/auth/google', { id_token: 'bad' }).catch((e) => e);

    await Promise.resolve();
    await Promise.resolve();
    refreshDeferred.resolve();

    const [e1, e2, eGoogle] = await Promise.all([p1, p2, pGoogle]);
    assert.equal(refreshCount, 1, 'Failed refresh must not recurse or duplicate');
    assert.equal(logoutCalls, 1, 'Concurrent failed protected requests must invoke onLogout exactly once');
    assert.equal(extractErrorMessage(e1), 'Refresh session has expired.');
    assert.equal(extractErrorMessage(e2), 'Refresh session has expired.');
    assert.equal(extractErrorMessage(eGoogle), '401 for /auth/google');
  } finally {
    apiClient.defaults.adapter = originalAdapter;
  }
});



