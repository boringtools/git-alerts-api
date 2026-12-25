import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  assetsApi,
  authApi,
  findingsApi,
  ignoreRulesApi,
  integrationsApi,
  scansApi,
  settingsApi,
} from '@/services/api';

/**
 * The route and body of every API call the UI makes. This mirrors the contract
 * table in mcp-server/tests/test_tools.py and the OpenAPI snapshot in the API
 * tests: if a route changes on the server, all three must change together.
 */

const http = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  delete: vi.fn(),
}));

vi.mock('@/lib/api-client', () => ({ default: http, apiClient: http }));

const DATA = { marker: 'response-body' };

beforeEach(() => {
  for (const method of Object.values(http)) {
    method.mockReset();
    method.mockResolvedValue({ data: DATA });
  }
});

describe('authApi', () => {
  it('login posts the credentials', async () => {
    const result = await authApi.login({ username: 'alice', password: 'pw' });

    expect(http.post).toHaveBeenCalledWith('/api/token/', { username: 'alice', password: 'pw' });
    expect(result).toBe(DATA);
  });

  it('refreshToken posts the refresh token', async () => {
    await authApi.refreshToken('refresh-1');

    expect(http.post).toHaveBeenCalledWith('/api/token/refresh/', { refresh: 'refresh-1' });
  });
});

describe('scansApi', () => {
  it('list calls /scans/ with no filters by default', async () => {
    const result = await scansApi.list();

    expect(http.get).toHaveBeenCalledWith('/scans/?');
    expect(result).toBe(DATA);
  });

  it('list sends only the filters that are set', async () => {
    await scansApi.list({ status: 'completed', type: 'org_repos', value: '' });

    expect(http.get).toHaveBeenCalledWith('/scans/?type=org_repos&status=completed');
  });

  it('list encodes filter values', async () => {
    await scansApi.list({ value: 'org:acme password&x=1' });

    expect(http.get).toHaveBeenCalledWith('/scans/?value=org%3Aacme+password%26x%3D1');
  });

  it('list asks for a page and a page size', async () => {
    await scansApi.list({ status: 'queued', page: 3, page_size: 5 });

    expect(http.get).toHaveBeenCalledWith('/scans/?status=queued&page=3&page_size=5');
  });

  it('get, create and delete use the scan routes', async () => {
    await scansApi.get(7);
    await scansApi.create({ type: 'org_repos', value: 'acme' });
    await scansApi.delete(7);

    expect(http.get).toHaveBeenCalledWith('/scans/7/');
    expect(http.post).toHaveBeenCalledWith('/scans/', { type: 'org_repos', value: 'acme' });
    expect(http.delete).toHaveBeenCalledWith('/scans/7/');
  });

  it('getFindings asks for a page of the scan findings', async () => {
    await scansApi.getFindings(7);
    await scansApi.getFindings(7, 3);

    expect(http.get).toHaveBeenNthCalledWith(1, '/scans/7/findings/?page=1');
    expect(http.get).toHaveBeenNthCalledWith(2, '/scans/7/findings/?page=3');
  });
});

describe('findingsApi', () => {
  it('list sends only the filters that are set', async () => {
    await findingsApi.list({ type: 'AWS', scan: 7, repository: '' });

    expect(http.get).toHaveBeenCalledWith('/findings/?type=AWS&scan=7');
  });

  it('list sends validated=false instead of dropping it', async () => {
    await findingsApi.list({ validated: false });

    expect(http.get).toHaveBeenCalledWith('/findings/?validated=false');
  });

  it('list supports every filter', async () => {
    await findingsApi.list({
      type: 'AWS',
      value: 'AKIA',
      email: 'dev@acme.test',
      repository: 'acme/app',
      scan: 7,
      validated: true,
      created_at: '2026-01-01',
    });

    expect(http.get).toHaveBeenCalledWith(
      '/findings/?type=AWS&value=AKIA&email=dev%40acme.test&repository=acme%2Fapp' +
        '&scan=7&validated=true&created_at=2026-01-01',
    );
  });

  it('list asks for a page and a page size', async () => {
    await findingsApi.list({ scan: 7, page: 2, page_size: 5 });

    expect(http.get).toHaveBeenCalledWith('/findings/?scan=7&page=2&page_size=5');
  });

  it('get, update and delete use the finding routes', async () => {
    await findingsApi.get(3);
    await findingsApi.update(3, { validated: true });
    await findingsApi.delete(3);

    expect(http.get).toHaveBeenCalledWith('/findings/3/');
    expect(http.patch).toHaveBeenCalledWith('/findings/3/', { validated: true });
    expect(http.delete).toHaveBeenCalledWith('/findings/3/');
  });
});

describe('findingsApi kind and severity', () => {
  it('list sends the kind and severity filters', async () => {
    await findingsApi.list({ kind: 'exposure', severity: 'high' });

    expect(http.get).toHaveBeenCalledWith('/findings/?kind=exposure&severity=high');
  });
});

describe('assetsApi', () => {
  it('list calls /assets/ with no filters by default', async () => {
    const result = await assetsApi.list();

    expect(http.get).toHaveBeenCalledWith('/assets/?');
    expect(result).toBe(DATA);
  });

  it('list supports every filter and paging', async () => {
    await assetsApi.list({
      domain: 'example.com',
      state: 'live',
      search: 'admin panel',
      scan: 7,
      page: 2,
      page_size: 50,
    });

    expect(http.get).toHaveBeenCalledWith(
      '/assets/?domain=example.com&state=live&search=admin+panel&scan=7&page=2&page_size=50'
    );
  });

  it('list sends only the filters that are set', async () => {
    await assetsApi.list({ domain: '', state: 'unresolved' });

    expect(http.get).toHaveBeenCalledWith('/assets/?state=unresolved');
  });

  it('findings listSources calls /findings/sources/ with the search and page', async () => {
    const result = await findingsApi.listSources();
    await findingsApi.listSources({ search: 'acme', page: 2 });

    expect(http.get).toHaveBeenNthCalledWith(1, '/findings/sources/?');
    expect(http.get).toHaveBeenNthCalledWith(2, '/findings/sources/?search=acme&page=2');
    expect(result).toBe(DATA);
  });

  it('listDomains calls /assets/domains/ with the search and page', async () => {
    const result = await assetsApi.listDomains();
    await assetsApi.listDomains({ search: 'exam', page: 3 });

    expect(http.get).toHaveBeenNthCalledWith(1, '/assets/domains/?');
    expect(http.get).toHaveBeenNthCalledWith(2, '/assets/domains/?search=exam&page=3');
    expect(result).toBe(DATA);
  });

  it('deleteDomain calls the domain route', async () => {
    await assetsApi.deleteDomain('example.com');

    expect(http.delete).toHaveBeenCalledWith('/assets/domains/example.com/');
  });

  it('deleteDomain encodes a value that could change the route', async () => {
    await assetsApi.deleteDomain('example.com/../../scans/7?x=1');

    expect(http.delete).toHaveBeenCalledWith(
      '/assets/domains/example.com%2F..%2F..%2Fscans%2F7%3Fx%3D1/'
    );
  });
});

describe('ignoreRulesApi', () => {
  it('uses the type routes, with no trailing slash on the detail route', async () => {
    await ignoreRulesApi.listTypes();
    await ignoreRulesApi.createType({ type: 'AWS' });
    await ignoreRulesApi.deleteType(1);

    expect(http.get).toHaveBeenCalledWith('/finding-ignores/types/');
    expect(http.post).toHaveBeenCalledWith('/finding-ignores/types/', { type: 'AWS' });
    expect(http.delete).toHaveBeenCalledWith('/finding-ignores/types/1');
  });

  it('uses the domain routes, with no trailing slash on the detail route', async () => {
    await ignoreRulesApi.listDomains();
    await ignoreRulesApi.createDomain({ domain: 'acme.test' });
    await ignoreRulesApi.deleteDomain(2);

    expect(http.get).toHaveBeenCalledWith('/finding-ignores/domains/');
    expect(http.post).toHaveBeenCalledWith('/finding-ignores/domains/', { domain: 'acme.test' });
    expect(http.delete).toHaveBeenCalledWith('/finding-ignores/domains/2');
  });
});

describe('integrationsApi', () => {
  it('uses the integration routes', async () => {
    await integrationsApi.list();
    await integrationsApi.create({ provider: 'github', token: 'ghp_exampletoken' });
    await integrationsApi.validate(4);

    expect(http.get).toHaveBeenCalledWith('/integrations/');
    expect(http.post).toHaveBeenCalledWith('/integrations/', {
      provider: 'github',
      token: 'ghp_exampletoken',
    });
    expect(http.post).toHaveBeenCalledWith('/integrations/4/validate/');
  });
});

describe('settingsApi', () => {
  it('reads and patches /settings/', async () => {
    await settingsApi.get();
    await settingsApi.update({ skip_recent_days: 30 });

    expect(http.get).toHaveBeenCalledWith('/settings/');
    expect(http.patch).toHaveBeenCalledWith('/settings/', { skip_recent_days: 30 });
  });
});

describe('errors', () => {
  it('lets a failed request reach the caller', async () => {
    http.get.mockRejectedValue(new Error('Network Error'));

    await expect(scansApi.get(7)).rejects.toThrow('Network Error');
  });
});
