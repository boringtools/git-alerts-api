import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AxiosInstance, InternalAxiosRequestConfig } from 'axios';

/**
 * The API client keeps its refresh state in module variables, so every test
 * loads a fresh copy. HTTP is replaced at the axios adapter, the lowest layer,
 * which leaves the real interceptors in place.
 */

const REFRESH_PATH = '/api/token/refresh/';

interface Call {
  url: string;
  authorization: string | undefined;
  body: unknown;
}

type Handler = (call: Call, attempt: number) => { status: number; data?: unknown };

interface Harness {
  apiClient: AxiosInstance;
  /** Requests made through the app client, in order. */
  apiCalls: Call[];
  /** Calls to the token refresh endpoint. */
  refreshCalls: Call[];
  onApi: (handler: Handler) => void;
  onRefresh: (handler: Handler) => void;
}

const load = async (): Promise<Harness> => {
  vi.resetModules();
  const axios = (await import('axios')).default;
  const { AxiosError } = await import('axios');
  const { apiClient } = await import('@/lib/api-client');

  const apiCalls: Call[] = [];
  const refreshCalls: Call[] = [];
  let apiHandler: Handler = () => ({ status: 200, data: {} });
  let refreshHandler: Handler = () => ({ status: 200, data: { access: 'new-access' } });

  const adapter =
    (calls: Call[], handler: () => Handler) => async (config: InternalAxiosRequestConfig) => {
      const call: Call = {
        url: config.url ?? '',
        authorization: config.headers?.Authorization as string | undefined,
        body: typeof config.data === 'string' ? JSON.parse(config.data) : config.data,
      };
      calls.push(call);
      const { status, data } = handler()(call, calls.length);
      const response = { data, status, statusText: '', headers: {}, config };
      if (status >= 200 && status < 300) {
        return response;
      }
      throw new AxiosError(`Request failed with status code ${status}`, 'ERR', config, null, response);
    };

  apiClient.defaults.adapter = adapter(apiCalls, () => apiHandler);
  // The refresh call deliberately uses the bare axios instance, not apiClient.
  axios.defaults.adapter = adapter(refreshCalls, () => refreshHandler);

  return {
    apiClient,
    apiCalls,
    refreshCalls,
    onApi: (handler) => {
      apiHandler = handler;
    },
    onRefresh: (handler) => {
      refreshHandler = handler;
    },
  };
};

/** Answers 401 until the request carries the refreshed token. */
const needsFreshToken: Handler = (call) =>
  call.authorization === 'Bearer new-access'
    ? { status: 200, data: { ok: true } }
    : { status: 401, data: { detail: 'token expired' } };

const signIn = () => {
  window.localStorage.setItem('access_token', 'old-access');
  window.localStorage.setItem('refresh_token', 'refresh-1');
  window.localStorage.setItem('user', JSON.stringify({ id: 1, username: 'alice', email: '' }));
};

const sessionIsCleared = () =>
  window.localStorage.getItem('access_token') === null &&
  window.localStorage.getItem('refresh_token') === null &&
  window.localStorage.getItem('user') === null;

beforeEach(() => {
  // jsdom cannot navigate; a plain object lets the redirect be observed.
  vi.stubGlobal('location', { href: 'http://localhost/scans' });
});

describe('request interceptor', () => {
  it('sends the stored access token as a Bearer header', async () => {
    signIn();
    const { apiClient, apiCalls } = await load();

    await apiClient.get('/scans/');

    expect(apiCalls[0].authorization).toBe('Bearer old-access');
  });

  it('sends no Authorization header when signed out', async () => {
    const { apiClient, apiCalls } = await load();

    await apiClient.get('/');

    expect(apiCalls[0].authorization).toBeUndefined();
  });
});

describe('token refresh on 401', () => {
  it('refreshes once and retries the request with the new token', async () => {
    signIn();
    const { apiClient, apiCalls, refreshCalls, onApi } = await load();
    onApi(needsFreshToken);

    const response = await apiClient.get('/scans/');

    expect(response.data).toEqual({ ok: true });
    expect(refreshCalls).toHaveLength(1);
    expect(refreshCalls[0].url.endsWith(REFRESH_PATH)).toBe(true);
    expect(refreshCalls[0].body).toEqual({ refresh: 'refresh-1' });
    expect(apiCalls.map((call) => call.authorization)).toEqual([
      'Bearer old-access',
      'Bearer new-access',
    ]);
  });

  it('stores the new access token and keeps the session', async () => {
    signIn();
    const { apiClient, onApi } = await load();
    onApi(needsFreshToken);

    await apiClient.get('/scans/');

    expect(window.localStorage.getItem('access_token')).toBe('new-access');
    expect(window.localStorage.getItem('refresh_token')).toBe('refresh-1');
    expect(window.location.href).toBe('http://localhost/scans');
  });

  it('shares one refresh between requests that fail at the same time', async () => {
    signIn();
    const { apiClient, apiCalls, refreshCalls, onApi } = await load();
    onApi(needsFreshToken);

    const responses = await Promise.all([
      apiClient.get('/scans/'),
      apiClient.get('/findings/'),
      apiClient.get('/settings/'),
    ]);

    expect(responses.map((response) => response.data)).toEqual([
      { ok: true },
      { ok: true },
      { ok: true },
    ]);
    expect(refreshCalls).toHaveLength(1);
    expect(apiCalls).toHaveLength(6); // three failures, three retries
  });

  it('does not loop when the retried request is rejected again', async () => {
    signIn();
    const { apiClient, apiCalls, refreshCalls, onApi } = await load();
    onApi(() => ({ status: 401 }));

    await expect(apiClient.get('/scans/')).rejects.toMatchObject({
      response: { status: 401 },
    });

    expect(refreshCalls).toHaveLength(1);
    expect(apiCalls).toHaveLength(2);
  });

  it('can refresh again later in the same session', async () => {
    signIn();
    const { apiClient, refreshCalls, onApi } = await load();
    onApi(needsFreshToken);
    await apiClient.get('/scans/');

    window.localStorage.setItem('access_token', 'old-access');
    await apiClient.get('/scans/');

    expect(refreshCalls).toHaveLength(2);
  });
});

describe('when the session cannot be refreshed', () => {
  it('signs out and redirects to login when there is no refresh token', async () => {
    window.localStorage.setItem('access_token', 'old-access');
    window.localStorage.setItem('user', '{}');
    const { apiClient, refreshCalls, onApi } = await load();
    onApi(() => ({ status: 401 }));

    await expect(apiClient.get('/scans/')).rejects.toMatchObject({
      response: { status: 401 },
    });

    expect(refreshCalls).toHaveLength(0);
    expect(sessionIsCleared()).toBe(true);
    expect(window.location.href).toBe('/login');
  });

  it('signs out and redirects to login when the refresh token is rejected', async () => {
    signIn();
    const { apiClient, apiCalls, onApi, onRefresh } = await load();
    onApi(() => ({ status: 401 }));
    onRefresh(() => ({ status: 401, data: { detail: 'Token is invalid or expired' } }));

    await expect(apiClient.get('/scans/')).rejects.toMatchObject({
      response: { status: 401, data: { detail: 'Token is invalid or expired' } },
    });

    expect(apiCalls).toHaveLength(1); // the original request is not retried
    expect(sessionIsCleared()).toBe(true);
    expect(window.location.href).toBe('/login');
  });

  it('rejects every waiting request when the refresh fails', async () => {
    signIn();
    const { apiClient, onApi, onRefresh } = await load();
    onApi(() => ({ status: 401 }));
    onRefresh(() => ({ status: 401 }));

    const results = await Promise.allSettled([
      apiClient.get('/scans/'),
      apiClient.get('/findings/'),
    ]);

    expect(results.map((result) => result.status)).toEqual(['rejected', 'rejected']);
  });
});

describe('other errors', () => {
  it.each([400, 404, 500])('passes a %i through without refreshing', async (status) => {
    signIn();
    const { apiClient, refreshCalls, onApi } = await load();
    onApi(() => ({ status }));

    await expect(apiClient.get('/scans/')).rejects.toMatchObject({ response: { status } });

    expect(refreshCalls).toHaveLength(0);
    expect(sessionIsCleared()).toBe(false);
  });

  it('does not refresh on 403', async () => {
    // B15 (pinned): the API currently answers 403, not 401, for an expired
    // access token, so this branch is the one a real expired session takes.
    // See the xfail test_expired_or_invalid_access_token_answers_401 in the API suite.
    signIn();
    const { apiClient, refreshCalls, onApi } = await load();
    onApi(() => ({ status: 403 }));

    await expect(apiClient.get('/scans/')).rejects.toMatchObject({ response: { status: 403 } });

    expect(refreshCalls).toHaveLength(0);
  });
});
