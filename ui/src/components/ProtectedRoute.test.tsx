import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Layout } from '@/components/Layout';
import { ProtectedRoute } from '@/components/ProtectedRoute';

const auth = vi.hoisted(() => ({
  state: {
    user: null as { id: number; username: string; email: string } | null,
    isAuthenticated: false,
    isLoading: false,
    login: vi.fn(),
    logout: vi.fn(),
  },
}));

vi.mock('@/context/AuthContext', () => ({ useAuth: () => auth.state }));
vi.mock('@/components/ThemeToggle', () => ({ ThemeToggle: () => null }));

const signedIn = () => {
  auth.state.user = { id: 7, username: 'alice', email: '' };
  auth.state.isAuthenticated = true;
  auth.state.isLoading = false;
};

beforeEach(() => {
  auth.state.user = null;
  auth.state.isAuthenticated = false;
  auth.state.isLoading = false;
  auth.state.logout.mockReset();
});

const renderProtected = () =>
  render(
    <MemoryRouter initialEntries={['/findings']}>
      <Routes>
        <Route path="/login" element={<p>Login page</p>} />
        <Route
          path="/findings"
          element={
            <ProtectedRoute>
              <p>Secret findings</p>
            </ProtectedRoute>
          }
        />
      </Routes>
    </MemoryRouter>,
  );

describe('ProtectedRoute', () => {
  it('sends a signed-out visitor to the login page without rendering the content', () => {
    renderProtected();

    expect(screen.getByText('Login page')).toBeTruthy();
    expect(screen.queryByText('Secret findings')).toBeNull();
  });

  it('renders the content for a signed-in user', () => {
    signedIn();

    renderProtected();

    expect(screen.getByText('Secret findings')).toBeTruthy();
    expect(screen.queryByText('Login page')).toBeNull();
  });

  it('shows a loading state, and not the content, while the session is being restored', () => {
    auth.state.isLoading = true;

    renderProtected();

    expect(screen.getByText('Loading...')).toBeTruthy();
    expect(screen.queryByText('Secret findings')).toBeNull();
    expect(screen.queryByText('Login page')).toBeNull();
  });
});

describe('Layout', () => {
  const renderLayout = () =>
    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <Routes>
          <Route path="/login" element={<p>Login page</p>} />
          <Route element={<Layout />}>
            <Route path="/dashboard" element={<p>Dashboard content</p>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );

  it('shows the page and the signed-in username', () => {
    signedIn();

    renderLayout();

    expect(screen.getByText('Dashboard content')).toBeTruthy();
    expect(screen.getByText('alice')).toBeTruthy();
  });

  it('logs out and goes to the login page', () => {
    signedIn();
    renderLayout();

    fireEvent.click(screen.getByText('Logout'));

    expect(auth.state.logout).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Login page')).toBeTruthy();
  });

  it('hides the logout control when nobody is signed in', () => {
    renderLayout();

    expect(screen.queryByText('Logout')).toBeNull();
  });
});
