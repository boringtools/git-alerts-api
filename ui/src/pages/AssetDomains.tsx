import React, { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { assetsApi } from '@/services/api';
import { Pagination } from '@/components/Pagination';
import { pageFromParams, withPage } from '@/lib/pagination';

const headerClass =
  'px-6 py-3 text-left text-xs font-medium text-muted-foreground uppercase tracking-wider';

const hostsLink = (domain: string, state?: string) => {
  const params = new URLSearchParams({ domain });
  if (state) {
    params.set('state', state);
  }
  return `/assets/hosts?${params.toString()}`;
};

/** A count that opens the hosts in that state. A zero is plain text. */
const StateCount: React.FC<{ domain: string; state: string; count: number; className: string }> = ({
  domain,
  state,
  count,
  className,
}) =>
  count > 0 ? (
    <Link to={hostsLink(domain, state)} className={`font-medium hover:underline ${className}`}>
      {count}
    </Link>
  ) : (
    <span className="text-muted-foreground">0</span>
  );

export const AssetDomains: React.FC = () => {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const [searchText, setSearchText] = useState(searchParams.get('search') || '');

  const search = searchParams.get('search') || undefined;
  const page = pageFromParams(searchParams);

  const { data, isLoading, error } = useQuery({
    queryKey: ['asset-domains', search, page],
    queryFn: () => assetsApi.listDomains({ search, page }),
  });

  const domains = data?.results ?? [];
  const totalDomains = data?.count ?? 0;

  const deleteMutation = useMutation({
    mutationFn: (domain: string) => assetsApi.deleteDomain(domain),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['asset-domains'] });
      queryClient.invalidateQueries({ queryKey: ['assets'] });
      // Deleting the only row of the last page would leave an empty page behind.
      if (domains.length <= 1 && page > 1) {
        setSearchParams(withPage(searchParams, page - 1));
      }
    },
  });

  const handleDelete = (domain: string, total: number) => {
    const hosts = `${total} host${total === 1 ? '' : 's'}`;
    if (
      window.confirm(
        `Delete ${domain} and its ${hosts} from Assets? Scans are kept. This action cannot be undone.`
      )
    ) {
      deleteMutation.mutate(domain);
    }
  };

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
          <h1 className="text-3xl font-bold text-foreground">Assets</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Domains covered by Host Discovery scans. Open one to see its hosts.
          </p>
        </div>
        <Link
          to="/assets/hosts"
          className="px-4 py-2 border border-border rounded-lg font-medium hover:bg-accent transition-colors"
        >
          All Hosts
        </Link>
      </div>

      <form onSubmit={handleSearch} className="flex gap-3">
        <label htmlFor="domain-search" className="sr-only">
          Search domains
        </label>
        <input
          id="domain-search"
          type="text"
          value={searchText}
          onChange={(e) => setSearchText(e.target.value)}
          placeholder="Search domains"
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

      {deleteMutation.isError && (
        <div className="p-4 bg-destructive/10 border border-destructive rounded-lg" role="alert">
          <p className="text-sm text-destructive">Failed to delete the domain. Try again.</p>
        </div>
      )}

      {isLoading ? (
        <div className="bg-card border border-border rounded-lg p-8 text-center">
          <p className="text-muted-foreground">Loading domains...</p>
        </div>
      ) : error ? (
        <div className="bg-card border border-border rounded-lg p-8 text-center">
          <p className="text-destructive">Failed to load domains</p>
        </div>
      ) : domains.length === 0 ? (
        <div className="bg-card border border-border rounded-lg p-8 text-center">
          <p className="text-muted-foreground">
            {search ? 'No domains match this search' : 'No assets yet'}
          </p>
          {!search && (
            <>
              <p className="text-sm text-muted-foreground mt-2">
                Run a Host Discovery scan to fill this list
              </p>
              <Link
                to="/scans/new"
                className="inline-block mt-4 px-4 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 transition-opacity"
              >
                Create Scan
              </Link>
            </>
          )}
        </div>
      ) : (
        <>
          <div className="bg-card border border-border rounded-lg overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead className="bg-muted">
                  <tr>
                    <th className={headerClass}>Domain</th>
                    <th className={headerClass}>Hosts</th>
                    <th className={headerClass}>Live</th>
                    <th className={headerClass}>Unreachable</th>
                    <th className={headerClass}>Unresolved</th>
                    <th className={headerClass}>Internal</th>
                    <th className={headerClass}>Not Probed</th>
                    <th className={headerClass}>Last Seen</th>
                    <th className={headerClass}>Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {domains.map((row) => (
                    <tr key={row.domain} className="hover:bg-muted/50">
                      <td className="px-6 py-4 whitespace-nowrap">
                        <Link
                          to={hostsLink(row.domain)}
                          className="text-sm font-medium text-primary hover:underline"
                        >
                          {row.domain}
                        </Link>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-foreground">
                        {row.total}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm">
                        <StateCount
                          domain={row.domain}
                          state="live"
                          count={row.live}
                          className="text-green-600 dark:text-green-400"
                        />
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm">
                        <StateCount
                          domain={row.domain}
                          state="unreachable"
                          count={row.unreachable}
                          className="text-yellow-600 dark:text-yellow-400"
                        />
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm">
                        <StateCount
                          domain={row.domain}
                          state="unresolved"
                          count={row.unresolved}
                          className="text-red-600 dark:text-red-400"
                        />
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm">
                        <StateCount
                          domain={row.domain}
                          state="internal"
                          count={row.internal}
                          className="text-blue-600 dark:text-blue-400"
                        />
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm">
                        <StateCount
                          domain={row.domain}
                          state="unprobed"
                          count={row.unprobed}
                          className="text-foreground"
                        />
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-muted-foreground">
                        {new Date(row.last_seen).toLocaleDateString()}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm">
                        <button
                          type="button"
                          onClick={() => handleDelete(row.domain, row.total)}
                          disabled={deleteMutation.isPending}
                          aria-label={`Delete ${row.domain}`}
                          className="text-destructive hover:underline font-medium disabled:opacity-50"
                        >
                          Delete
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <Pagination
            page={page}
            count={totalDomains}
            onPageChange={(nextPage) => setSearchParams(withPage(searchParams, nextPage))}
          />
        </>
      )}
    </div>
  );
};
