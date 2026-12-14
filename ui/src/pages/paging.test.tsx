import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Dashboard } from '@/pages/Dashboard';
import { Findings } from '@/pages/Findings';
import { Scans } from '@/pages/Scans';
import type { Finding, PaginatedResponse, Scan } from '@/types';

/**
 * Scans and findings arrive one page at a time. These tests cover what the
 * pages do with that: which page they ask for, and where totals come from.
 */

const api = vi.hoisted(() => ({
  scans: { list: vi.fn(), delete: vi.fn() },
  findings: { list: vi.fn(), delete: vi.fn(), update: vi.fn() },
}));

vi.mock('@/services/api', () => ({ scansApi: api.scans, findingsApi: api.findings }));

const scan = (id: number): Scan =>
  ({
    id,
    user: 'alice',
    type: 'org_repos',
    value: `org-${id}`,
    status: 'completed',
    total_repositories: 1,
    total_findings: 0,
    ignored_repositories: 0,
    ignored_findings: 0,
    scanned_repositories: 1,
    created_at: '2026-12-01T10:00:00Z',
    updated_at: '2026-12-01T10:00:00Z',
    completed_at: '2026-12-01T10:05:00Z',
  }) as Scan;

const finding = (id: number): Finding =>
  ({
    id,
    scan: 1,
    repository: `https://github.com/acme/repo-${id}`,
    type: 'AWS',
    value: `secret-${id}`,
    description: 'AWS access key',
    file: 'config.py',
    line: 1,
    email: 'Dev <dev@acme.test>',
    commit_hash: 'a'.repeat(40),
    commit_url: 'https://github.com/acme/app/commit/a',
    validated: false,
    created_at: '2026-12-01T10:00:00Z',
    updated_at: '2026-12-01T10:00:00Z',
  }) as Finding;

const pageOf = <T,>(results: T[], count: number): PaginatedResponse<T> => ({
  count,
  next: null,
  previous: null,
  results,
});

const renderAt = (url: string, page: ReactNode) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[url]}>{page}</MemoryRouter>
    </QueryClientProvider>,
  );
};

beforeEach(() => {
  for (const group of Object.values(api)) {
    for (const fn of Object.values(group)) {
      fn.mockReset();
    }
  }
});

describe('Scans page', () => {
  it('loads page 1 and shows the pager when there are more scans than fit', async () => {
    api.scans.list.mockResolvedValue(pageOf([scan(1), scan(2)], 60));

    renderAt('/scans', <Scans />);

    expect(await screen.findByText('org-1')).toBeTruthy();
    expect(api.scans.list).toHaveBeenCalledWith(expect.objectContaining({ page: 1 }));
    expect(screen.getByText('Showing 1-25 of 60')).toBeTruthy();
  });

  it('asks the API for the next page when Next is clicked', async () => {
    api.scans.list.mockImplementation(async ({ page }: { page: number }) =>
      pageOf([scan(page * 100)], 60),
    );
    renderAt('/scans', <Scans />);
    await screen.findByText('org-100');

    fireEvent.click(screen.getByRole('button', { name: 'Next' }));

    expect(await screen.findByText('org-200')).toBeTruthy();
    expect(api.scans.list).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2 }));
    expect(screen.getByText('Page 2 of 3')).toBeTruthy();
  });

  it('opens on the page named in the URL and keeps the filters', async () => {
    api.scans.list.mockResolvedValue(pageOf([scan(7)], 60));

    renderAt('/scans?status=completed&page=3', <Scans />);

    await screen.findByText('org-7');
    expect(api.scans.list).toHaveBeenCalledWith(
      expect.objectContaining({ status: 'completed', page: 3 }),
    );
  });

  it('shows no pager when everything fits on one page', async () => {
    api.scans.list.mockResolvedValue(pageOf([scan(1)], 1));

    renderAt('/scans', <Scans />);

    await screen.findByText('org-1');
    expect(screen.queryByRole('navigation', { name: 'Pagination' })).toBeNull();
  });

  it('shows the empty state for a page with no scans', async () => {
    api.scans.list.mockResolvedValue(pageOf([], 0));

    renderAt('/scans', <Scans />);

    expect(await screen.findByText('No scans yet')).toBeTruthy();
  });
});

describe('Findings page', () => {
  it('loads the page named in the URL and pages forward', async () => {
    api.findings.list.mockImplementation(async ({ page }: { page: number }) =>
      pageOf([finding(page)], 80),
    );
    renderAt('/findings?scan=1&page=2', <Findings />);
    await screen.findByText('https://github.com/acme/repo-2');

    fireEvent.click(screen.getByRole('button', { name: 'Next' }));

    expect(await screen.findByText('https://github.com/acme/repo-3')).toBeTruthy();
    expect(api.findings.list).toHaveBeenLastCalledWith(
      expect.objectContaining({ scan: 1, page: 3 }),
    );
    expect(screen.getByText('Showing 51-75 of 80')).toBeTruthy();
  });
});

describe('Dashboard', () => {
  it('takes its totals from the API count, not from the size of a page', async () => {
    api.scans.list.mockImplementation(async (params: { status?: string }) => {
      if (params.status === 'queued') return pageOf([scan(1)], 2);
      if (params.status === 'in_progress') return pageOf([scan(2)], 3);
      return pageOf([scan(1), scan(2)], 140);
    });
    api.findings.list.mockResolvedValue(pageOf([finding(1)], 987));

    renderAt('/dashboard', <Dashboard />);

    await waitFor(() => expect(screen.getByText('140')).toBeTruthy());
    expect(screen.getByText('987')).toBeTruthy();
    expect(screen.getByText('5')).toBeTruthy(); // 2 queued + 3 in progress
  });

  it('asks only for the few rows it displays', async () => {
    api.scans.list.mockResolvedValue(pageOf([], 0));
    api.findings.list.mockResolvedValue(pageOf([], 0));

    renderAt('/dashboard', <Dashboard />);

    await waitFor(() => expect(api.findings.list).toHaveBeenCalled());
    expect(api.scans.list).toHaveBeenCalledWith({ page_size: 5 });
    expect(api.findings.list).toHaveBeenCalledWith({ page_size: 5 });
    expect(api.scans.list).toHaveBeenCalledWith({ status: 'queued', page_size: 1 });
    expect(api.scans.list).toHaveBeenCalledWith({ status: 'in_progress', page_size: 1 });
  });
});
