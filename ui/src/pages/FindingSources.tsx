import React, { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { findingsApi } from '@/services/api';
import { Pagination } from '@/components/Pagination';
import { findingSource } from '@/lib/finding-source';
import { pageFromParams, withPage } from '@/lib/pagination';
import type { FindingKind } from '@/types';

const headerClass =
  'px-6 py-3 text-left text-xs font-medium text-muted-foreground uppercase tracking-wider';

const findingsLink = (repository: string, extra?: Record<string, string>) =>
  `/findings/list?${new URLSearchParams({ repository, ...extra }).toString()}`;

/** A count that opens those findings. A zero is plain text. */
const CountLink: React.FC<{ to: string; count: number; className: string }> = ({
  to,
  count,
  className,
}) =>
  count > 0 ? (
    <Link to={to} className={`font-medium hover:underline ${className}`}>
      {count}
    </Link>
  ) : (
    <span className="text-muted-foreground">0</span>
  );

export const FindingSources: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const [searchText, setSearchText] = useState(searchParams.get('search') || '');

  const search = searchParams.get('search') || undefined;
  const page = pageFromParams(searchParams);

  const { data, isLoading, error } = useQuery({
    queryKey: ['finding-sources', search, page],
    queryFn: () => findingsApi.listSources({ search, page }),
  });

  const sources = data?.results ?? [];
  const totalSources = data?.count ?? 0;

  const handleSearch = (event: React.FormEvent) => {
    event.preventDefault();
    const newParams = new URLSearchParams();
    if (searchText.trim()) {
      newParams.set('search', searchText.trim());
    }
    setSearchParams(newParams);
  };

  const handleClear = () => {
    setSearchText('');
    setSearchParams(new URLSearchParams());
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold text-foreground">Findings</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Where findings were found: repositories, sites, workspaces and hosts. Open one to see
            its findings.
          </p>
        </div>
        <Link
          to="/findings/list"
          className="px-4 py-2 border border-border rounded-lg font-medium hover:bg-accent transition-colors"
        >
          All Findings
        </Link>
      </div>

      <form onSubmit={handleSearch} className="flex gap-3">
        <label htmlFor="source-search" className="sr-only">
          Search sources
        </label>
        <input
          id="source-search"
          type="text"
          value={searchText}
          onChange={(e) => setSearchText(e.target.value)}
          placeholder="Search by repository, site, workspace or host"
          className="flex-1 max-w-md px-3 py-2 bg-background border border-input rounded-md text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring"
        />
        <button
          type="submit"
          className="px-6 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 transition-opacity"
        >
          Search
        </button>
        {search && (
          <button
            type="button"
            onClick={handleClear}
            className="px-6 py-2 border border-border rounded-lg font-medium hover:bg-accent transition-colors"
          >
            Clear
          </button>
        )}
      </form>

      {isLoading ? (
        <div className="bg-card border border-border rounded-lg p-8 text-center">
          <p className="text-muted-foreground">Loading findings...</p>
        </div>
      ) : error ? (
        <div className="bg-card border border-border rounded-lg p-8 text-center">
          <p className="text-destructive">Failed to load findings</p>
        </div>
      ) : sources.length === 0 ? (
        <div className="bg-card border border-border rounded-lg p-8 text-center">
          <p className="text-muted-foreground">
            {search ? 'No sources match this search' : 'No findings yet'}
          </p>
          {!search && (
            <p className="text-sm text-muted-foreground mt-2">
              Run a scan to discover security findings
            </p>
          )}
        </div>
      ) : (
        <>
          <div className="bg-card border border-border rounded-lg overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead className="bg-muted">
                  <tr>
                    <th className={headerClass}>Source</th>
                    <th className={headerClass}>Findings</th>
                    <th className={headerClass}>To Review</th>
                    <th className={headerClass}>Secrets</th>
                    <th className={headerClass}>Exposures</th>
                    <th className={headerClass}>Last Found</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {sources.map((row) => {
                    const source = findingSource({
                      scan_type: row.scan_type,
                      // Only used when the scan type is not known to this UI.
                      kind: (row.secrets === 0 && row.exposures > 0 ? 'exposure' : 'secret') as FindingKind,
                      repository: row.repository,
                      commit_hash: '',
                    });
                    return (
                      <tr key={row.repository} className="hover:bg-muted/50">
                        <td className="px-6 py-4 max-w-md">
                          <span
                            className="px-2 py-0.5 rounded-full text-xs font-medium bg-primary/10 text-primary"
                            title={source.noun}
                          >
                            {source.name}
                          </span>
                          <Link
                            to={findingsLink(row.repository)}
                            className="block truncate text-sm font-medium text-primary hover:underline mt-1"
                            title={row.repository}
                          >
                            {row.repository}
                          </Link>
                        </td>
                        <td className="px-6 py-4 whitespace-nowrap text-sm text-foreground">
                          {row.total}
                        </td>
                        <td className="px-6 py-4 whitespace-nowrap text-sm">
                          <CountLink
                            to={findingsLink(row.repository, { validated: 'false' })}
                            count={row.unvalidated}
                            className="text-yellow-600 dark:text-yellow-400"
                          />
                        </td>
                        <td className="px-6 py-4 whitespace-nowrap text-sm">
                          <CountLink
                            to={findingsLink(row.repository, { kind: 'secret' })}
                            count={row.secrets}
                            className="text-red-600 dark:text-red-400"
                          />
                        </td>
                        <td className="px-6 py-4 whitespace-nowrap text-sm">
                          <CountLink
                            to={findingsLink(row.repository, { kind: 'exposure' })}
                            count={row.exposures}
                            className="text-blue-600 dark:text-blue-400"
                          />
                        </td>
                        <td className="px-6 py-4 whitespace-nowrap text-sm text-muted-foreground">
                          {new Date(row.last_found).toLocaleDateString()}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
          <Pagination
            page={page}
            count={totalSources}
            onPageChange={(nextPage) => setSearchParams(withPage(searchParams, nextPage))}
          />
        </>
      )}
    </div>
  );
};
