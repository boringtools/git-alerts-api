import { describe, expect, it, vi } from 'vitest';
import {
  THEME_STORAGE_KEY,
  applyTheme,
  getStoredTheme,
  getSystemTheme,
  prefersDark,
  resolveTheme,
} from '@/lib/theme';
import { cn } from '@/lib/utils';

const systemPrefers = (scheme: 'light' | 'dark') => {
  vi.stubGlobal(
    'matchMedia',
    vi.fn().mockReturnValue({
      matches: scheme === 'dark',
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }),
  );
};

describe('getStoredTheme', () => {
  it.each(['light', 'dark', 'system'] as const)('returns a stored %s preference', (theme) => {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);

    expect(getStoredTheme()).toBe(theme);
  });

  it('follows the system when nothing is stored', () => {
    expect(getStoredTheme()).toBe('system');
  });

  it('ignores a value it does not know', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'solarized');

    expect(getStoredTheme()).toBe('system');
  });

  it('falls back to system when storage is unavailable', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('storage disabled');
    });

    expect(getStoredTheme()).toBe('system');
  });
});

describe('resolveTheme', () => {
  it('keeps an explicit choice', () => {
    systemPrefers('dark');

    expect(resolveTheme('light')).toBe('light');
    expect(resolveTheme('dark')).toBe('dark');
  });

  it.each(['light', 'dark'] as const)('follows a %s system preference', (scheme) => {
    systemPrefers(scheme);

    expect(resolveTheme('system')).toBe(scheme);
    expect(getSystemTheme()).toBe(scheme);
  });
});

describe('applyTheme', () => {
  it('adds the dark class and color scheme', () => {
    expect(applyTheme('dark')).toBe('dark');

    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(document.documentElement.style.colorScheme).toBe('dark');
  });

  it('removes the dark class when switching to light', () => {
    applyTheme('dark');

    expect(applyTheme('light')).toBe('light');

    expect(document.documentElement.classList.contains('dark')).toBe(false);
    expect(document.documentElement.style.colorScheme).toBe('light');
  });

  it('applies the system preference for the system theme', () => {
    systemPrefers('dark');

    expect(applyTheme('system')).toBe('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
  });
});

describe('prefersDark', () => {
  it('reads the system preference', () => {
    systemPrefers('dark');
    expect(prefersDark()).toBe(true);

    systemPrefers('light');
    expect(prefersDark()).toBe(false);
  });

  it('is false when matchMedia is not available', () => {
    vi.stubGlobal('matchMedia', undefined);

    expect(prefersDark()).toBe(false);
  });
});

describe('cn', () => {
  it('joins class names and lets the later Tailwind class win', () => {
    const hidden = false;

    expect(cn('px-2', hidden && 'hidden', 'px-4')).toBe('px-4');
  });
});
