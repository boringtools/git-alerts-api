import type { ScanType } from '@/types';

/**
 * Every scan type, in the order it is offered. `value` is what the API stores
 * and must not change. `group` says where the scan looks, `label` what it
 * covers there; the full name shown in lists is "<group>: <label>".
 */
export interface ScanTypeInfo {
  value: ScanType;
  group: string;
  label: string;
  description: string;
}

export const SCAN_TYPES: ScanTypeInfo[] = [
  {
    value: 'org_repos',
    group: 'GitHub',
    label: 'Organization Repositories',
    description:
      'Scan all repositories in a GitHub organization',
  },
  {
    value: 'org_users',
    group: 'GitHub',
    label: 'Organization Members',
    description:
      'Scan repositories of all members in an organization',
  },
  {
    value: 'search_code',
    group: 'GitHub',
    label: 'Code Search',
    description:
      'Scan repositories from GitHub code search results',
  },
  {
    value: 'search_commits',
    group: 'GitHub',
    label: 'Commit Search',
    description:
      'Scan repositories from GitHub commit search results',
  },
  {
    value: 'search_issues',
    group: 'GitHub',
    label: 'Issue Search',
    description:
      'Scan repositories from GitHub issue/PR search results',
  },
  {
    value: 'search_repos',
    group: 'GitHub',
    label: 'Repository Search',
    description:
      'Scan repositories from GitHub repository search',
  },
  {
    value: 'search_users',
    group: 'GitHub',
    label: 'User Search',
    description:
      'Scan repositories from GitHub user search results',
  },
  {
    value: 'gitlab_group',
    group: 'GitLab',
    label: 'Group',
    description:
      'Scan the public projects of a GitLab group and its subgroups, on gitlab.com or a self-hosted GitLab. No integration needed.',
  },
  {
    value: 'gitlab_instance',
    group: 'GitLab',
    label: 'Self-Hosted Instance',
    description:
      'Scan every public project of a self-hosted GitLab, up to 2,000 projects. No integration needed.',
  },
  {
    value: 'gitlab_search_projects',
    group: 'GitLab',
    label: 'Project Search',
    description:
      'Scan public gitlab.com projects whose name, path or description matches a term, newest first, up to 500 projects. No integration needed.',
  },
  {
    value: 'postman_search',
    group: 'Postman',
    label: 'Workspace Search',
    description:
      'Find public Postman workspaces that match a term, then scan their collections, environments and saved responses, up to 50 workspaces. Needs the Postman integration.',
  },
  {
    value: 'postman_workspace',
    group: 'Postman',
    label: 'Workspace',
    description:
      'Scan the collections, environments and saved responses of one public Postman workspace. Needs the Postman integration.',
  },
  {
    value: 'js_bundles',
    group: 'Website JavaScript',
    label: 'Single Site',
    description:
      'Scan the page, scripts and source maps a website serves. No GitHub integration needed.',
  },
  {
    value: 'js_domain',
    group: 'Website JavaScript',
    label: 'Domain and Sub-domains',
    description:
      'Find the sub-domains of a domain, then scan the JavaScript each one serves. Needs subfinder installed on the server.',
  },
  {
    value: 'domain_hosts',
    group: 'Assets',
    label: 'Host Discovery',
    description:
      'Find the sub-domains of a domain and check which ones answer. The hosts are saved under Assets; no secrets are scanned. Needs subfinder installed on the server.',
  },
  {
    value: 'domain_exposures',
    group: 'Assets',
    label: 'Exposure Scan',
    description:
      'Run nuclei over the saved hosts of a domain: takeovers, exposed files and misconfigurations. This sends many requests to each live host, so only scan domains you are allowed to test. Run Host Discovery on the domain first. Needs nuclei and its templates installed on the server.',
  },
];

/** Group names in the order they first appear. */
export const SCAN_TYPE_GROUPS: string[] = [...new Set(SCAN_TYPES.map((type) => type.group))];

/** Full display name of a scan type, such as "GitHub: Code Search". An unknown value is shown as it is. */
export const scanTypeLabel = (value: string): string => {
  const info = SCAN_TYPES.find((type) => type.value === value);
  return info ? `${info.group}: ${info.label}` : value;
};

/**
 * What a scan counts. The API calls these counters "repositories" for every
 * scan type; a website scan counts files and a domain scan counts hosts.
 */
export interface ScanUnit {
  /** Capitalised plural, such as "Repositories". */
  plural: string;
  /** Label of the counted-as-done number: "Scanned", or "Live" for host discovery. */
  doneLabel: string;
}

const UNIT_BY_GROUP: Record<string, string> = {
  GitHub: 'Repositories',
  GitLab: 'Projects',
  Postman: 'Workspaces',
  Assets: 'Hosts',
};

export const scanUnit = (value: string): ScanUnit => {
  if (value === 'js_bundles') return { plural: 'Files', doneLabel: 'Scanned' };
  if (value === 'js_domain') return { plural: 'Hosts', doneLabel: 'Scanned' };
  if (value === 'domain_hosts') return { plural: 'Hosts', doneLabel: 'Live' };
  const group = SCAN_TYPES.find((type) => type.value === value)?.group;
  return { plural: (group && UNIT_BY_GROUP[group]) || 'Repositories', doneLabel: 'Scanned' };
};
