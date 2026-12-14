import { cleanup } from '@testing-library/react';
import { afterEach, vi } from 'vitest';

// Vitest runs without global test functions here, so React Testing Library
// cannot register its own cleanup. Do it by hand and reset browser state.
afterEach(() => {
  cleanup();
  window.localStorage.clear();
  document.documentElement.className = '';
  document.documentElement.style.colorScheme = '';
  vi.unstubAllGlobals();
});
