import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AssetDomains } from '@/pages/AssetDomains';
import { Assets } from '@/pages/Assets';
import { Dashboard } from '@/pages/Dashboard';
import { Findings } from '@/pages/Findings';
import { FindingSources } from '@/pages/FindingSources';
import { Scans } from '@/pages/Scans';
import type { Asset, AssetDomain, Finding, FindingSourceRow, PaginatedResponse, Scan } from '@/types';

/**
 * Scans and findings arrive one page at a time. These tests cover what the
 * pages do with that: which page they ask for, and where totals come from.
 */

const api = vi.hoisted(() => ({
  scans: { list: vi.fn(), delete: vi.fn() },
  findings: { list: vi.fn(), listSources: vi.fn(), delete: vi.fn(), update: vi.fn() },
  assets: { list: vi.fn(), listDomains: vi.fn(), deleteDomain: vi.fn() },
}));

vi.mock('@/services/api', () => ({
  scansApi: api.scans,
  findingsApi: api.findings,
  assetsApi: api.assets,
}));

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
    kind: 'secret',
    severity: '',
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

describe('Scans page links', () => {
  it('opens the details of a scan from its target and from the Details action', async () => {
    api.scans.list.mockResolvedValue(pageOf([scan(7)], 1));
    renderAt('/scans', <Scans />);

    const target = await screen.findByRole('link', { name: 'org-7' });
    expect(target.getAttribute('href')).toBe('/scans/7');
    const details = screen.getByRole('link', { name: 'Details of scan 7' });
    expect(details.getAttribute('href')).toBe('/scans/7');
    expect(screen.getByRole('link', { name: 'View Findings' }).getAttribute('href')).toBe(
      '/findings/list?scan=7',
    );
    // The type is plain text now: it is the same for many rows.
    expect(screen.getByText('GitHub: Organization Repositories').closest('a')).toBeNull();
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
  const text = (id: string) => screen.getByTestId(id).textContent;

  it('takes its totals from the API count, not from the size of a page', async () => {
    api.scans.list.mockImplementation(async (params: { status?: string }) => {
      if (params.status === 'queued') return pageOf([scan(1)], 2);
      if (params.status === 'in_progress') return pageOf([scan(2)], 3);
      if (params.status === 'failed') return pageOf([scan(3)], 4);
      return pageOf([scan(1), scan(2)], 140);
    });
    api.findings.list.mockImplementation(
      async (params: { validated?: boolean; kind?: string }) => {
        if (params.validated === false) return pageOf([finding(1)], 61);
        if (params.kind === 'exposure') return pageOf([finding(1)], 12);
        return pageOf([finding(1)], 987);
      },
    );
    api.assets.list.mockResolvedValue(pageOf([], 24));
    api.assets.listDomains.mockResolvedValue(pageOf([], 1));

    renderAt('/dashboard', <Dashboard />);

    await waitFor(() => expect(text('stat-scans')).toBe('140'));
    await waitFor(() => expect(text('stat-active-scans')).toBe('5')); // 2 queued + 3 in progress
    await waitFor(() => expect(text('stat-failed-scans')).toBe('4'));
    await waitFor(() => expect(text('stat-findings')).toBe('987'));
    await waitFor(() => expect(text('stat-unvalidated')).toBe('61'));
    await waitFor(() => expect(text('stat-exposures')).toBe('12'));
    await waitFor(() => expect(text('stat-live-hosts')).toBe('24'));
    await waitFor(() => expect(text('stat-domains')).toBe('1'));
    expect(screen.getByText(/domain in Assets/)).toBeTruthy();
  });

  it('asks only for the few rows it displays', async () => {
    api.scans.list.mockResolvedValue(pageOf([], 0));
    api.findings.list.mockResolvedValue(pageOf([], 0));
    api.assets.list.mockResolvedValue(pageOf([], 0));
    api.assets.listDomains.mockResolvedValue(pageOf([], 0));

    renderAt('/dashboard', <Dashboard />);

    await waitFor(() => expect(api.assets.list).toHaveBeenCalled());
    expect(api.scans.list).toHaveBeenCalledWith({ page_size: 5 });
    expect(api.findings.list).toHaveBeenCalledWith({ page_size: 5 });
    expect(api.scans.list).toHaveBeenCalledWith({ status: 'queued', page_size: 1 });
    expect(api.scans.list).toHaveBeenCalledWith({ status: 'in_progress', page_size: 1 });
    expect(api.scans.list).toHaveBeenCalledWith({ status: 'failed', page_size: 1 });
    expect(api.findings.list).toHaveBeenCalledWith({ validated: false, page_size: 1 });
    expect(api.findings.list).toHaveBeenCalledWith({ kind: 'exposure', page_size: 1 });
    expect(api.assets.list).toHaveBeenCalledWith({ state: 'live', page_size: 1 });
    expect(screen.getByText(/domains in Assets/)).toBeTruthy();
  });

  it('names where each recent finding came from', async () => {
    api.scans.list.mockResolvedValue(pageOf([], 0));
    api.assets.list.mockResolvedValue(pageOf([], 0));
    api.assets.listDomains.mockResolvedValue(pageOf([], 0));
    api.findings.list.mockResolvedValue(
      pageOf(
        [
          finding(1),
          {
            ...finding(2),
            scan: 9,
            scan_type: 'js_domain',
            repository: 'https://app.example.com',
            email: '',
            commit_hash: '',
          } as Finding,
        ],
        2,
      ),
    );

    renderAt('/dashboard', <Dashboard />);

    const site = (await screen.findByText('https://app.example.com')).closest('a');
    expect(site?.getAttribute('href')).toBe('/findings/list?scan=9');
    expect(site?.textContent).toContain('Website');
    expect(site?.textContent).toContain('Site');
    const repo = screen.getByText('https://github.com/acme/repo-1').closest('a');
    expect(repo?.textContent).toContain('GitHub');
    expect(repo?.textContent).toContain('Dev <dev@acme.test>');
  });
});

describe('Findings page sources', () => {
  const website = {
    ...finding(2),
    scan_type: 'js_domain',
    repository: 'https://app.example.com',
    file: 'https://app.example.com/main.js',
    line: null,
    email: '',
    commit_hash: '',
    commit_url: null,
  } as Finding;
  const exposure = {
    ...website,
    id: 3,
    scan_type: 'domain_exposures',
    kind: 'exposure',
    severity: 'medium',
    type: 'dangling-cname',
    repository: 'old.example.com',
    file: 'old.example.com',
  } as Finding;

  it('names the source of each row and shows a committer only for commits', async () => {
    api.findings.list.mockResolvedValue(pageOf([finding(1), website, exposure], 3));
    renderAt('/findings', <Findings />);
    await screen.findByText('https://app.example.com');

    const rows = screen.getAllByRole('row').slice(1);
    expect(rows[0].textContent).toContain('GitHub');
    expect(rows[0].textContent).toContain('Committer');
    expect(rows[0].textContent).toContain('Dev <dev@acme.test>');
    expect(rows[1].textContent).toContain('Website');
    expect(rows[1].textContent).toContain('Served from');
    expect(rows[1].textContent).toContain('https://app.example.com/main.js');
    expect(rows[2].textContent).toContain('Host');
    expect(rows[2].textContent).toContain('Matched at');
    // A bare host name is shown as text; no link is guessed for it.
    expect(screen.getAllByText('old.example.com')[0].closest('a')).toBeNull();
  });

  it('uses the words of the source in the details of a website finding', async () => {
    api.findings.list.mockResolvedValue(pageOf([website], 1));
    renderAt('/findings', <Findings />);
    await screen.findByText('https://app.example.com');

    fireEvent.click(screen.getByRole('button', { name: 'View Details' }));

    expect(screen.getByRole('heading', { name: /^Site/ })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Served from' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'Commit' })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Email' })).toBeNull();
    expect(screen.getByRole('heading', { name: 'Secret Value' })).toBeTruthy();
    const link = screen.getByRole('link', { name: 'https://app.example.com/main.js' });
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');
  });

  it('shows the details of an exposure and of a commit finding', async () => {
    api.findings.list.mockResolvedValue(pageOf([exposure, finding(1)], 2));
    renderAt('/findings', <Findings />);
    await screen.findByText('dangling-cname');

    fireEvent.click(screen.getAllByRole('button', { name: 'View Details' })[0]);
    expect(screen.getByRole('heading', { name: 'Matched Value' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: /^Host/ })).toBeTruthy();
    expect(screen.queryByText(/sensitive information/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));

    fireEvent.click(screen.getAllByRole('button', { name: 'View Details' })[1]);
    expect(screen.getByRole('heading', { name: /^Repository/ })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Commit' })).toBeTruthy();
    expect(screen.getByText(/sensitive information/)).toBeTruthy();
  });

  it('says so when the filters match nothing and offers to clear them', async () => {
    api.findings.list.mockResolvedValue(pageOf([], 0));
    renderAt('/findings?kind=exposure', <Findings />);

    fireEvent.click(await screen.findByRole('button', { name: 'Clear filters' }));

    await waitFor(() => expect(screen.getByText('No findings yet')).toBeTruthy());
  });
});

describe('Findings by source', () => {
  const row = (extra: Partial<FindingSourceRow> = {}): FindingSourceRow => ({
    repository: 'https://github.com/acme/app',
    scan_type: 'org_repos',
    total: 3,
    unvalidated: 2,
    secrets: 3,
    exposures: 0,
    last_found: '2026-12-01T10:00:00Z',
    ...extra,
  });

  it('lists each source with its counts and opens its findings', async () => {
    api.findings.listSources.mockResolvedValue(
      pageOf(
        [
          row(),
          row({
            repository: 'old.example.com',
            scan_type: 'domain_exposures',
            total: 1,
            unvalidated: 0,
            secrets: 0,
            exposures: 1,
          }),
          row({
            repository: 'app.example.com',
            scan_type: 'made_up' as FindingSourceRow['scan_type'],
            secrets: 0,
            exposures: 2,
          }),
        ],
        3,
      ),
    );
    renderAt('/findings', <FindingSources />);

    const repo = await screen.findByRole('link', { name: 'https://github.com/acme/app' });
    expect(repo.getAttribute('href')).toBe(
      '/findings/list?repository=https%3A%2F%2Fgithub.com%2Facme%2Fapp',
    );
    const rows = screen.getAllByRole('row').slice(1);
    expect(rows[0].textContent).toContain('GitHub');
    expect(rows[1].textContent).toContain('Host');
    // An unknown scan type with only exposures is still named a host.
    expect(rows[2].textContent).toContain('Host');
    expect(
      screen.getAllByRole('link', { name: '2' })[0].getAttribute('href'),
    ).toBe('/findings/list?repository=https%3A%2F%2Fgithub.com%2Facme%2Fapp&validated=false');
    expect(screen.getAllByRole('link', { name: '3' })[0].getAttribute('href')).toContain('kind=secret');
    expect(screen.getAllByRole('link', { name: '1' })[0].getAttribute('href')).toContain('kind=exposure');
    expect(screen.getByRole('link', { name: 'All Findings' }).getAttribute('href')).toBe('/findings/list');
    expect(api.findings.listSources).toHaveBeenCalledWith({ search: undefined, page: 1 });
  });

  it('searches, clears the search and pages', async () => {
    api.findings.listSources.mockResolvedValue(pageOf([row()], 80));
    renderAt('/findings?page=2', <FindingSources />);
    await screen.findByText('https://github.com/acme/app');
    expect(api.findings.listSources).toHaveBeenLastCalledWith({ search: undefined, page: 2 });

    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() =>
      expect(api.findings.listSources).toHaveBeenLastCalledWith({ search: undefined, page: 3 }),
    );

    fireEvent.change(screen.getByLabelText('Search sources'), { target: { value: ' acme ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() =>
      expect(api.findings.listSources).toHaveBeenLastCalledWith({ search: 'acme', page: 1 }),
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Clear' }));
    await waitFor(() =>
      expect(api.findings.listSources).toHaveBeenLastCalledWith({ search: undefined, page: 1 }),
    );

    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
  });

  it('says when there is nothing, with and without a search', async () => {
    api.findings.listSources.mockResolvedValue(pageOf([], 0));
    renderAt('/findings', <FindingSources />);
    expect(await screen.findByText('No findings yet')).toBeTruthy();
  });

  it('says when a search matches nothing', async () => {
    api.findings.listSources.mockResolvedValue(pageOf([], 0));
    renderAt('/findings?search=zzz', <FindingSources />);
    expect(await screen.findByText('No sources match this search')).toBeTruthy();
  });

  it('says when the list could not be loaded', async () => {
    api.findings.listSources.mockRejectedValue(new Error('boom'));
    renderAt('/findings', <FindingSources />);
    expect(await screen.findByText('Failed to load findings')).toBeTruthy();
  });

  it('names the source on the findings list it opens', async () => {
    api.findings.list.mockResolvedValue(pageOf([finding(1)], 1));
    renderAt('/findings/list?repository=https%3A%2F%2Fgithub.com%2Facme%2Frepo-1', <Findings />);

    expect(await screen.findByRole('heading', { name: 'Findings of a Source' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'By Source' }).getAttribute('href')).toBe('/findings');
  });
});

describe('Assets page', () => {
  const asset = (id: number, extra: Partial<Asset> = {}): Asset => ({
    id,
    scan: 7,
    domain: 'example.com',
    host: `h${id}.example.com`,
    state: 'live',
    ip: '93.184.216.34',
    cname: '',
    http_status: 200,
    title: `Title ${id}`,
    server: 'nginx',
    redirect_to: '',
    error: '',
    first_seen: '2026-12-01T10:00:00Z',
    last_seen: '2026-12-02T10:00:00Z',
    last_probed_at: '2026-12-02T10:00:00Z',
    ...extra,
  });

  it('asks for the page and filters in the URL', async () => {
    api.assets.list.mockResolvedValue(pageOf([asset(1)], 60));

    renderAt('/assets?scan=7&state=live&page=2', <Assets />);

    await screen.findByText('h1.example.com');
    expect(api.assets.list).toHaveBeenCalledWith({
      domain: undefined,
      state: 'live',
      search: undefined,
      scan: 7,
      page: 2,
    });
    expect(screen.getByText('Showing 26-50 of 60')).toBeTruthy();
  });

  it('links the host over https and shows a redirect target as text only', async () => {
    api.assets.list.mockResolvedValue(
      pageOf([asset(1, { http_status: 302, redirect_to: 'javascript:alert(1)' })], 1),
    );

    renderAt('/assets', <Assets />);

    const hostLink = await screen.findByRole('link', { name: 'h1.example.com' });
    expect(hostLink.getAttribute('href')).toBe('https://h1.example.com/');
    expect(hostLink.getAttribute('rel')).toBe('noopener noreferrer');
    expect(screen.getByText('Redirects to javascript:alert(1)')).toBeTruthy();
    // The only other link is the way back to the domain list.
    expect(screen.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([
      '/assets',
      'https://h1.example.com/',
    ]);
  });

  it('ignores a scan filter that is not a number', async () => {
    api.assets.list.mockResolvedValue(pageOf([], 0));

    renderAt('/assets?scan=abc', <Assets />);

    await waitFor(() => expect(api.assets.list).toHaveBeenCalled());
    expect(api.assets.list.mock.calls[0][0].scan).toBeUndefined();
  });
});

describe('Asset domains page', () => {
  const domain = (name: string, extra: Partial<AssetDomain> = {}): AssetDomain => ({
    domain: name,
    total: 10,
    live: 4,
    unreachable: 0,
    unresolved: 6,
    internal: 0,
    unprobed: 0,
    last_seen: '2026-12-02T10:00:00Z',
    ...extra,
  });

  it('asks for the page and search in the URL', async () => {
    api.assets.listDomains.mockResolvedValue(pageOf([domain('example.com')], 60));

    renderAt('/assets?search=exam&page=2', <AssetDomains />);

    await screen.findByText('example.com');
    expect(api.assets.listDomains).toHaveBeenCalledWith({ search: 'exam', page: 2 });
    expect(screen.getByText('Showing 26-50 of 60')).toBeTruthy();
  });

  it('links a domain and its non-zero counts to the filtered hosts', async () => {
    api.assets.listDomains.mockResolvedValue(pageOf([domain('example.com')], 1));

    renderAt('/assets', <AssetDomains />);

    const domainLink = await screen.findByRole('link', { name: 'example.com' });
    expect(domainLink.getAttribute('href')).toBe('/assets/hosts?domain=example.com');
    expect(screen.getByRole('link', { name: '4' }).getAttribute('href')).toBe(
      '/assets/hosts?domain=example.com&state=live',
    );
    expect(screen.getByRole('link', { name: '6' }).getAttribute('href')).toBe(
      '/assets/hosts?domain=example.com&state=unresolved',
    );
    // Zero counts are not links.
    expect(screen.queryByRole('link', { name: '0' })).toBeNull();
  });

  it('deletes a domain only after the user confirms', async () => {
    api.assets.listDomains.mockResolvedValue(pageOf([domain('example.com')], 1));
    api.assets.deleteDomain.mockResolvedValue(undefined);
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);

    renderAt('/assets', <AssetDomains />);
    const button = await screen.findByRole('button', { name: 'Delete example.com' });

    fireEvent.click(button);
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('example.com and its 10 hosts'));
    expect(api.assets.deleteDomain).not.toHaveBeenCalled();

    confirm.mockReturnValue(true);
    fireEvent.click(button);
    await waitFor(() => expect(api.assets.deleteDomain).toHaveBeenCalledWith('example.com'));
    // The list is read again after the delete.
    await waitFor(() => expect(api.assets.listDomains).toHaveBeenCalledTimes(2));

    confirm.mockRestore();
  });
});
