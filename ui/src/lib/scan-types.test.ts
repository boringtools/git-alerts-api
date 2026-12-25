import { describe, expect, it } from 'vitest';
import { SCAN_TYPES, SCAN_TYPE_GROUPS, scanTypeLabel, scanUnit } from '@/lib/scan-types';

describe('scan types', () => {
  it('names every type as "<group>: <label>"', () => {
    expect(scanTypeLabel('org_repos')).toBe('GitHub: Organization Repositories');
    expect(scanTypeLabel('gitlab_group')).toBe('GitLab: Group');
    expect(scanTypeLabel('js_domain')).toBe('Website JavaScript: Domain and Sub-domains');
    expect(scanTypeLabel('domain_hosts')).toBe('Assets: Host Discovery');
    expect(scanTypeLabel('domain_exposures')).toBe('Assets: Exposure Scan');
    expect(scanTypeLabel('postman_search')).toBe('Postman: Workspace Search');
    expect(scanTypeLabel('postman_workspace')).toBe('Postman: Workspace');
  });

  it('shows a value it does not know as it is', () => {
    expect(scanTypeLabel('search_gists')).toBe('search_gists');
    expect(scanTypeLabel('')).toBe('');
  });

  it('lists each value once, with a group, label and description', () => {
    const values = SCAN_TYPES.map((type) => type.value);

    expect(new Set(values).size).toBe(values.length);
    for (const type of SCAN_TYPES) {
      expect(type.group).not.toBe('');
      expect(type.label).not.toBe('');
      expect(type.description).not.toBe('');
    }
  });

  it('lists the groups once each, in the order they are offered', () => {
    expect(SCAN_TYPE_GROUPS).toEqual(['GitHub', 'GitLab', 'Postman', 'Website JavaScript', 'Assets']);
  });
});

describe('scan units', () => {
  it.each([
    ['org_repos', 'Repositories', 'Scanned'],
    ['gitlab_group', 'Projects', 'Scanned'],
    ['postman_search', 'Workspaces', 'Scanned'],
    ['js_bundles', 'Files', 'Scanned'],
    ['js_domain', 'Hosts', 'Scanned'],
    ['domain_hosts', 'Hosts', 'Live'],
    ['domain_exposures', 'Hosts', 'Scanned'],
    ['made_up', 'Repositories', 'Scanned'],
  ])('names what a %s scan counts', (type, plural, doneLabel) => {
    expect(scanUnit(type)).toEqual({ plural, doneLabel });
  });
});
