import { describe, expect, it } from 'vitest';
import { findingSource, locationUrl, sourceUrl } from '@/lib/finding-source';
import type { Finding } from '@/types';

const of = (fields: Partial<Finding>) =>
  findingSource({
    scan_type: undefined,
    kind: 'secret',
    repository: 'https://github.com/acme/app',
    commit_hash: 'abc',
    ...fields,
  } as Finding);

describe('finding source', () => {
  it.each([
    ['org_repos', 'GitHub', 'Repository'],
    ['search_code', 'GitHub', 'Repository'],
    ['gitlab_group', 'GitLab', 'Project'],
    ['postman_search', 'Postman', 'Workspace'],
    ['js_domain', 'Website', 'Site'],
    ['domain_exposures', 'Host', 'Host'],
  ])('names the source of a %s finding', (scanType, name, noun) => {
    const source = of({ scan_type: scanType as Finding['scan_type'] });

    expect(source.name).toBe(name);
    expect(source.noun).toBe(noun);
  });

  it('knows which sources have a committer', () => {
    expect(of({ scan_type: 'org_repos' }).hasCommit).toBe(true);
    expect(of({ scan_type: 'js_bundles' }).hasCommit).toBe(false);
    expect(of({ scan_type: 'postman_workspace' }).hasCommit).toBe(false);
  });

  it('falls back to the shape of the finding when the scan type is missing', () => {
    expect(of({ kind: 'exposure', repository: 'app.example.com' }).name).toBe('Host');
    expect(of({ repository: 'https://go.postman.co/workspace/x' }).name).toBe('Postman');
    expect(of({ repository: 'acme/app' }).name).toBe('GitHub');
    expect(of({ repository: 'https://github.com/acme/app' }).name).toBe('GitHub');
    expect(of({ repository: 'https://gitlab.com/acme/app' }).name).toBe('GitLab');
    expect(of({ repository: 'https://app.example.com', commit_hash: '' }).name).toBe('Website');
    expect(of({ scan_type: 'made_up' as Finding['scan_type'], repository: 'acme/app' }).name).toBe('GitHub');
  });
});

describe('links', () => {
  it('links a web address as it is and an owner/repo to GitHub', () => {
    expect(sourceUrl('https://app.example.com')).toBe('https://app.example.com');
    expect(sourceUrl('http://app.example.com')).toBe('http://app.example.com');
    expect(sourceUrl('acme/app')).toBe('https://github.com/acme/app');
  });

  it('guesses no link for anything else', () => {
    expect(sourceUrl('app.example.com')).toBeNull();
    expect(sourceUrl('javascript:alert(1)')).toBeNull();
    expect(sourceUrl('acme/app/../../x y')).toBeNull();
  });

  it('links a location only when it is a web address', () => {
    expect(locationUrl('https://app.example.com/main.js')).toBe('https://app.example.com/main.js');
    expect(locationUrl('config/settings.py')).toBeNull();
    expect(locationUrl('javascript:alert(1)')).toBeNull();
  });
});
