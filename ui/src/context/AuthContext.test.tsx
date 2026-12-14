import { act, render, renderHook, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider, useAuth } from '@/context/AuthContext';

const login = vi.hoisted(() => vi.fn());

vi.mock('@/services/api', () => ({ authApi: { login } }));

const wrapper = ({ children }: { children: ReactNode }) => <AuthProvider>{children}</AuthProvider>;

/** A JWT-shaped string whose payload is the given object. Not signed. */
const tokenWith = (payload: object) => `header.${btoa(JSON.stringify(payload))}.signature`;

const storedSession = () => ({
  access: window.localStorage.getItem('access_token'),
  refresh: window.localStorage.getItem('refresh_token'),
  user: window.localStorage.getItem('user'),
});

beforeEach(() => {
  login.mockReset();
  vi.spyOn(console, 'error').mockImplementation(() => {});
});

describe('on load', () => {
  it('is signed out when nothing is stored', async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.isAuthenticated).toBe(false);
    expect(result.current.user).toBeNull();
  });

  it('restores a stored session', async () => {
    window.localStorage.setItem('access_token', 'access-1');
    window.localStorage.setItem('user', JSON.stringify({ id: 7, username: 'alice', email: '' }));

    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.isAuthenticated).toBe(true));
    expect(result.current.user).toEqual({ id: 7, username: 'alice', email: '' });
  });

  it('stays signed out when a user is stored without a token', async () => {
    window.localStorage.setItem('user', JSON.stringify({ id: 7, username: 'alice', email: '' }));

    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.isAuthenticated).toBe(false);
  });

  it('clears the session when the stored user is corrupt', async () => {
    window.localStorage.setItem('access_token', 'access-1');
    window.localStorage.setItem('refresh_token', 'refresh-1');
    window.localStorage.setItem('user', '{not json');

    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.isAuthenticated).toBe(false);
    expect(storedSession()).toEqual({ access: null, refresh: null, user: null });
  });
});

describe('login', () => {
  it('stores both tokens and the user taken from the token', async () => {
    const access = tokenWith({ user_id: 42, token_type: 'access' });
    login.mockResolvedValue({ access, refresh: 'refresh-1' });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(() => result.current.login({ username: 'alice', password: 'pw' }));

    expect(login).toHaveBeenCalledWith({ username: 'alice', password: 'pw' });
    expect(result.current.isAuthenticated).toBe(true);
    expect(result.current.user).toEqual({ id: 42, username: 'alice', email: '' });
    expect(storedSession()).toEqual({
      access,
      refresh: 'refresh-1',
      user: JSON.stringify({ id: 42, username: 'alice', email: '' }),
    });
  });

  it('never stores the password', async () => {
    login.mockResolvedValue({ access: tokenWith({ user_id: 42 }), refresh: 'refresh-1' });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(() => result.current.login({ username: 'alice', password: 'correct-horse' }));

    expect(JSON.stringify({ ...window.localStorage })).not.toContain('correct-horse');
  });

  it('stays signed out and rethrows when the credentials are rejected', async () => {
    login.mockRejectedValue(new Error('Request failed with status code 401'));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await expect(
      act(() => result.current.login({ username: 'alice', password: 'wrong' })),
    ).rejects.toThrow('401');

    expect(result.current.isAuthenticated).toBe(false);
    expect(storedSession()).toEqual({ access: null, refresh: null, user: null });
  });
});

describe('logout', () => {
  it('clears the session', async () => {
    window.localStorage.setItem('access_token', 'access-1');
    window.localStorage.setItem('refresh_token', 'refresh-1');
    window.localStorage.setItem('user', JSON.stringify({ id: 7, username: 'alice', email: '' }));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isAuthenticated).toBe(true));

    act(() => result.current.logout());

    expect(result.current.isAuthenticated).toBe(false);
    expect(result.current.user).toBeNull();
    expect(storedSession()).toEqual({ access: null, refresh: null, user: null });
  });
});

describe('useAuth', () => {
  it('throws outside an AuthProvider', () => {
    expect(() => renderHook(() => useAuth())).toThrow(
      'useAuth must be used within an AuthProvider',
    );
  });

  it('gives children access to the signed-in user', async () => {
    window.localStorage.setItem('access_token', 'access-1');
    window.localStorage.setItem('user', JSON.stringify({ id: 7, username: 'alice', email: '' }));
    const Greeting = () => <p>Hello {useAuth().user?.username ?? 'stranger'}</p>;

    render(
      <AuthProvider>
        <Greeting />
      </AuthProvider>,
    );

    expect(await screen.findByText('Hello alice')).toBeTruthy();
  });
});
