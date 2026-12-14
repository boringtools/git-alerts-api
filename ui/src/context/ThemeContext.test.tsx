import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ThemeToggle } from '@/components/ThemeToggle';
import { ThemeProvider, useTheme } from '@/context/ThemeContext';
import { THEME_STORAGE_KEY } from '@/lib/theme';

const wrapper = ({ children }: { children: ReactNode }) => (
  <ThemeProvider>{children}</ThemeProvider>
);

/** A controllable stand-in for the OS colour scheme. */
const system = { dark: false, listeners: new Set<() => void>() };

const setSystem = (dark: boolean) => {
  system.dark = dark;
  system.listeners.forEach((listener) => listener());
};

beforeEach(() => {
  system.dark = false;
  system.listeners.clear();
  vi.stubGlobal('matchMedia', () => ({
    get matches() {
      return system.dark;
    },
    addEventListener: (_: string, listener: () => void) => system.listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) => system.listeners.delete(listener),
  }));
});

const isDark = () => document.documentElement.classList.contains('dark');

describe('ThemeProvider', () => {
  it('follows the system by default', () => {
    system.dark = true;

    const { result } = renderHook(() => useTheme(), { wrapper });

    expect(result.current.theme).toBe('system');
    expect(result.current.resolvedTheme).toBe('dark');
    expect(isDark()).toBe(true);
  });

  it('starts from the stored preference', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'dark');

    const { result } = renderHook(() => useTheme(), { wrapper });

    expect(result.current.theme).toBe('dark');
    expect(isDark()).toBe(true);
  });

  it('setTheme applies and stores the choice', () => {
    const { result } = renderHook(() => useTheme(), { wrapper });

    act(() => result.current.setTheme('dark'));

    expect(result.current.resolvedTheme).toBe('dark');
    expect(isDark()).toBe(true);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
  });

  it('toggleTheme flips the visible theme and pins it', () => {
    system.dark = true;
    const { result } = renderHook(() => useTheme(), { wrapper });

    act(() => result.current.toggleTheme());

    expect(result.current.theme).toBe('light');
    expect(isDark()).toBe(false);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('light');
  });

  it('reacts to the system changing while following it', () => {
    const { result } = renderHook(() => useTheme(), { wrapper });

    act(() => setSystem(true));

    expect(result.current.resolvedTheme).toBe('dark');
    expect(isDark()).toBe(true);
  });

  it('ignores the system once a theme is pinned', () => {
    const { result } = renderHook(() => useTheme(), { wrapper });
    act(() => result.current.setTheme('light'));

    act(() => setSystem(true));

    expect(result.current.resolvedTheme).toBe('light');
    expect(isDark()).toBe(false);
  });

  it('still applies the theme when storage is unavailable', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('storage disabled');
    });
    const { result } = renderHook(() => useTheme(), { wrapper });

    act(() => result.current.setTheme('dark'));

    expect(isDark()).toBe(true);
  });

  it('stops listening to the system when unmounted', () => {
    const { unmount } = renderHook(() => useTheme(), { wrapper });
    expect(system.listeners.size).toBe(1);

    unmount();

    expect(system.listeners.size).toBe(0);
  });

  it('useTheme throws outside a ThemeProvider', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});

    expect(() => renderHook(() => useTheme())).toThrow(
      'useTheme must be used within a ThemeProvider',
    );
  });
});

describe('ThemeToggle', () => {
  it('names the mode it switches to and flips on click', () => {
    render(
      <ThemeProvider>
        <ThemeToggle />
      </ThemeProvider>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Switch to dark mode' }));

    expect(isDark()).toBe(true);
    expect(screen.getByRole('button', { name: 'Switch to light mode' })).toBeTruthy();
  });
});
