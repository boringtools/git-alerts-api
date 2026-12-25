import React, { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { assetsApi } from '@/services/api';
import { Pagination } from '@/components/Pagination';
import { pageFromParams, withPage } from '@/lib/pagination';
import type { AssetState } from '@/types';

const STATE_LABELS: Record<AssetState, string> = {
  live: 'Live',
  unreachable: 'Unreachable',
  unresolved: 'Unresolved',
  internal: 'Internal address',
  unprobed: 'Not probed',
};

const STATE_STYLES: Record<AssetState, string> = {
  live: 'bg-green-500/10 text-green-600 dark:text-green-400',
  unreachable: 'bg-yellow-500/10 text-yellow-600 dark:text-yellow-400',
  unresolved: 'bg-red-500/10 text-red-600 dark:text-red-400',
  internal: 'bg-blue-500/10 text-blue-600 dark:text-blue-400',
  unprobed: 'bg-muted text-muted-foreground',
};

const FILTER_KEYS = ['domain', 'state', 'search', 'scan'] as const;

const inputClass =
  'w-full px-3 py-2 bg-background border border-input rounded-md text-foreground ' +
  'placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring';

const headerClass =
  'px-6 py-3 text-left text-xs font-medium text-muted-foreground uppercase tracking-wider';

export const Assets: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();

  const [filterForm, setFilterForm] = useState({
    domain: searchParams.get('domain') || '',
    state: searchParams.get('state') || '',
    search: searchParams.get('search') || '',
  });

  const scanParam = Number(searchParams.get('scan'));
  const filters = {
    domain: searchParams.get('domain') || undefined,
    state: searchParams.get('state') || undefined,
    search: searchParams.get('search') || undefined,
    scan: Number.isInteger(scanParam) && scanParam > 0 ? scanParam : undefined,
  };
  const hasFilters = FILTER_KEYS.some((key) => searchParams.get(key));

  const page = pageFromParams(searchParams);

  const { data, isLoading, error } = useQuery({
    queryKey: ['assets', filters, page],
    queryFn: () => assetsApi.list({ ...filters, page }),
  });

  const assets = data?.results ?? [];
  const totalAssets = data?.count ?? 0;

  const handleApplyFilters = (event: React.FormEvent) => {
    event.preventDefault();
    const newParams = new URLSearchParams();
    Object.entries(filterForm).forEach(([key, value]) => {
      if (value.trim()) {
        newParams.set(key, value.trim());
      }
    });
    // The scan filter comes from a link on a scan, so it is kept.
    if (filters.scan) {
      newParams.set('scan', filters.scan.toString());
    }
    setSearchParams(newParams);
  };

  const handleClearFilters = () => {
    setFilterForm({ domain: '', state: '', search: '' });
    setSearchParams(new URLSearchParams());
  };

  return (
    <div className="space-y-6">
      <div>
        <div className="flex items-center gap-3">
          <Link to="/assets" className="text-muted-foreground hover:text-foreground">
            ← Domains
          </Link>
          <h1 className="text-3xl font-bold text-foreground">
            {filters.domain ? filters.domain : 'All Hosts'}
          </h1>
        </div>
        <p className="text-sm text-muted-foreground mt-1">
          Hosts found by Host Discovery scans, with what the last probe saw
          {filters.scan ? ` (scan #${filters.scan})` : ''}
        </p>
      </div>

      <form
        onSubmit={handleApplyFilters}
        className="bg-card border border-border rounded-lg p-6"
      >
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label htmlFor="asset-domain" className="block text-sm font-medium text-foreground mb-2">
              Domain
            </label>
            <input
              id="asset-domain"
              type="text"
              value={filterForm.domain}
              onChange={(e) => setFilterForm({ ...filterForm, domain: e.target.value })}
              placeholder="e.g., example.com"
              className={inputClass}
            />
          </div>
          <div>
            <label htmlFor="asset-state" className="block text-sm font-medium text-foreground mb-2">
              State
            </label>
            <select
              id="asset-state"
              value={filterForm.state}
              onChange={(e) => setFilterForm({ ...filterForm, state: e.target.value })}
              className={inputClass}
            >
              <option value="">All States</option>
              {Object.entries(STATE_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="asset-search" className="block text-sm font-medium text-foreground mb-2">
              Search
            </label>
            <input
              id="asset-search"
              type="text"
              value={filterForm.search}
              onChange={(e) => setFilterForm({ ...filterForm, search: e.target.value })}
              placeholder="Host, title, server or CNAME"
              className={inputClass}
            />
          </div>
        </div>
        <div className="flex gap-3 mt-6">
          <button
            type="submit"
            className="px-6 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 transition-opacity"
          >
            Apply Filters
          </button>
          {hasFilters && (
            <button
              type="button"
              onClick={handleClearFilters}
              className="px-6 py-2 border border-border rounded-lg font-medium hover:bg-accent transition-colors"
            >
              Clear All
            </button>
          )}
        </div>
      </form>

      {isLoading ? (
        <div className="bg-card border border-border rounded-lg p-8 text-center">
          <p className="text-muted-foreground">Loading assets...</p>
        </div>
      ) : error ? (
        <div className="bg-card border border-border rounded-lg p-8 text-center">
          <p className="text-destructive">Failed to load assets</p>
        </div>
      ) : assets.length === 0 ? (
        <div className="bg-card border border-border rounded-lg p-8 text-center">
          <p className="text-muted-foreground">
            {hasFilters ? 'No assets match these filters' : 'No assets yet'}
          </p>
          {!hasFilters && (
            <p className="text-sm text-muted-foreground mt-2">
              Run a Host Discovery scan to fill this list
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
                    <th className={headerClass}>Host</th>
                    <th className={headerClass}>State</th>
                    <th className={headerClass}>Status</th>
                    <th className={headerClass}>Title</th>
                    <th className={headerClass}>Server</th>
                    <th className={headerClass}>CNAME</th>
                    <th className={headerClass}>IP</th>
                    <th className={headerClass}>Last Seen</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {assets.map((asset) => (
                    <tr key={asset.id} className="hover:bg-muted/50">
                      <td className="px-6 py-4 whitespace-nowrap">
                        <a
                          href={`https://${asset.host}/`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-sm font-medium text-primary hover:underline"
                        >
                          {asset.host}
                        </a>
                        <div className="text-xs text-muted-foreground">{asset.domain}</div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <span
                          className={`px-2 py-1 rounded-full text-xs font-medium ${
                            STATE_STYLES[asset.state] ?? 'bg-muted text-muted-foreground'
                          }`}
                        >
                          {STATE_LABELS[asset.state] ?? asset.state}
                        </span>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-foreground">
                        {asset.http_status ?? '-'}
                      </td>
                      {/* Title, server, redirect and error are text from the host: shown, never linked. */}
                      <td className="px-6 py-4 text-sm text-foreground max-w-xs">
                        <div className="truncate" title={asset.title}>
                          {asset.title || '-'}
                        </div>
                        {asset.redirect_to && (
                          <div
                            className="text-xs text-muted-foreground truncate"
                            title={asset.redirect_to}
                          >
                            Redirects to {asset.redirect_to}
                          </div>
                        )}
                        {asset.error && (
                          <div className="text-xs text-muted-foreground truncate" title={asset.error}>
                            {asset.error}
                          </div>
                        )}
                      </td>
                      <td className="px-6 py-4 text-sm text-foreground max-w-[12rem]">
                        <div className="truncate" title={asset.server}>
                          {asset.server || '-'}
                        </div>
                      </td>
                      <td className="px-6 py-4 text-sm text-foreground font-mono max-w-[16rem]">
                        <div className="truncate" title={asset.cname}>
                          {asset.cname || '-'}
                        </div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-foreground font-mono">
                        {asset.ip ?? '-'}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-muted-foreground">
                        {new Date(asset.last_seen).toLocaleDateString()}
                        <div className="text-xs">
                          First seen {new Date(asset.first_seen).toLocaleDateString()}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <Pagination
            page={page}
            count={totalAssets}
            onPageChange={(nextPage) => setSearchParams(withPage(searchParams, nextPage))}
          />
        </>
      )}
    </div>
  );
};
