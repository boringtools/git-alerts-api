import type { Finding } from '@/types';
import { SCAN_TYPES } from '@/lib/scan-types';

/**
 * Where a finding came from, and the right words for it. A finding's
 * `repository` holds a GitHub repository, a GitLab project, a Postman
 * workspace, a website or a host, depending on the scan that found it.
 */
export interface FindingSource {
  /** Short name shown as a badge, such as "GitHub" or "Website". */
  name: string;
  /** What `repository` is for this finding. */
  noun: string;
  /** What `file` is for this finding. */
  locationLabel: string;
  /** True when the finding came from a commit, so it has a committer. */
  hasCommit: boolean;
}

const SOURCES: Record<string, FindingSource> = {
  GitHub: { name: 'GitHub', noun: 'Repository', locationLabel: 'File', hasCommit: true },
  GitLab: { name: 'GitLab', noun: 'Project', locationLabel: 'File', hasCommit: true },
  Postman: { name: 'Postman', noun: 'Workspace', locationLabel: 'Found in', hasCommit: false },
  'Website JavaScript': {
    name: 'Website',
    noun: 'Site',
    locationLabel: 'Served from',
    hasCommit: false,
  },
  Assets: { name: 'Host', noun: 'Host', locationLabel: 'Matched at', hasCommit: false },
};

type SourceFields = Pick<Finding, 'scan_type' | 'kind' | 'repository' | 'commit_hash'>;

export const findingSource = (finding: SourceFields): FindingSource => {
  const group = SCAN_TYPES.find((type) => type.value === finding.scan_type)?.group;
  if (group && SOURCES[group]) return SOURCES[group];

  // No known scan type (an older API). Fall back to what the finding looks like.
  if (finding.kind === 'exposure') return SOURCES.Assets;
  if (finding.repository.startsWith('https://go.postman.co/')) return SOURCES.Postman;
  if (!finding.repository.startsWith('http') || finding.repository.startsWith('https://github.com/')) {
    return SOURCES.GitHub;
  }
  return finding.commit_hash ? SOURCES.GitLab : SOURCES['Website JavaScript'];
};

/** A link for `repository`. Older GitHub findings hold "owner/repo" only. */
export const sourceUrl = (repository: string): string | null => {
  if (repository.startsWith('https://') || repository.startsWith('http://')) return repository;
  if (/^[\w.-]+\/[\w.-]+$/.test(repository)) return `https://github.com/${repository}`;
  // An exposure on a bare host name, or anything else: no link is guessed.
  return null;
};

/** `file` as a link, only when it is a plain web address. */
export const locationUrl = (file: string): string | null =>
  file.startsWith('https://') || file.startsWith('http://') ? file : null;
