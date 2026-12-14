import { describe, expect, it } from 'vitest';
import { THEME_STORAGE_KEY, getStoredTheme } from '@/lib/theme';

describe('test setup', () => {
  it('runs in a browser-like environment with the @ alias', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'dark');

    expect(getStoredTheme()).toBe('dark');
  });
});
