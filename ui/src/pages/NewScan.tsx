import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { scansApi } from '@/services/api';
import { SCAN_TYPES, SCAN_TYPE_GROUPS } from '@/lib/scan-types';
import type { ScanType } from '@/types';
import type { AxiosError } from 'axios';

// What the API sends back on a rejected scan: a plain message or per-field errors.
type ApiErrorBody =
  | string
  | { non_field_errors?: string[]; detail?: string; [field: string]: string | string[] | undefined };


export const NewScan: React.FC = () => {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [scanType, setScanType] = useState<ScanType>('org_repos');
  const [query, setQuery] = useState('');

  const createScanMutation = useMutation({
    mutationFn: scansApi.create,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['scans'] });
      navigate('/scans');
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    createScanMutation.mutate({ type: scanType, value: query });
  };

  const selectedType = SCAN_TYPES.find((t) => t.value === scanType);

  return (
    <div className="max-w-2xl mx-auto space-y-6">
      <div>
        <h1 className="text-3xl font-bold text-foreground">Create New Scan</h1>
        <p className="text-muted-foreground mt-2">
          Scan GitHub repositories, GitLab projects, Postman workspaces or a website for secrets, or list the hosts of a domain
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Scan Type Selection */}
        <div className="bg-card border border-border rounded-lg p-6 space-y-4">
          <div>
            <label htmlFor="scan-type" className="block text-sm font-medium text-foreground mb-2">
              Scan Type
            </label>
            <select
              id="scan-type"
              value={scanType}
              onChange={(e) => setScanType(e.target.value as ScanType)}
              className="w-full px-3 py-2 bg-background border border-input rounded-md text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              required
            >
              {SCAN_TYPE_GROUPS.map((group) => (
                <optgroup key={group} label={group}>
                  {SCAN_TYPES.filter((type) => type.group === group).map((type) => (
                    <option key={type.value} value={type.value}>
                      {type.label}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
            {selectedType && (
              <p className="text-sm text-muted-foreground mt-2">
                {selectedType.description}
              </p>
            )}
          </div>

          {/* Query Input */}
          <div>
            <label className="block text-sm font-medium text-foreground mb-2">
              {getQueryLabel(scanType)}
            </label>
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={getQueryPlaceholder(scanType)}
              className="w-full px-3 py-2 bg-background border border-input rounded-md text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              required
            />
            <p className="text-sm text-muted-foreground mt-2">
              {getQueryHelp(scanType)}
            </p>
          </div>
        </div>

        {/* Error Display */}
        {createScanMutation.isError && (
          <div className="p-4 bg-destructive/10 border border-destructive rounded-lg">
            <p className="text-sm font-semibold text-destructive mb-1">
              Failed to create scan
            </p>
            <p className="text-sm text-destructive">
              {(() => {
                const error = createScanMutation.error as AxiosError<ApiErrorBody> | null;
                if (error?.response?.data) {
                  // Handle validation errors
                  const data = error.response.data;
                  if (typeof data === 'string') return data;
                  if (data.non_field_errors) return data.non_field_errors[0];
                  if (data.detail) return data.detail;
                  // Return first error message from any field
                  const firstError = Object.values(data)[0];
                  if (Array.isArray(firstError)) return firstError[0];
                  if (typeof firstError === 'string') return firstError;
                }
                return 'Please check your input and try again.';
              })()}
            </p>
          </div>
        )}

        {/* Actions */}
        <div className="flex gap-3">
          <button
            type="submit"
            disabled={createScanMutation.isPending}
            className="px-6 py-2 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 transition-opacity disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {createScanMutation.isPending ? 'Creating...' : 'Create Scan'}
          </button>
          <button
            type="button"
            onClick={() => navigate('/scans')}
            className="px-6 py-2 border border-border rounded-lg font-medium hover:bg-accent transition-colors"
          >
            Cancel
          </button>
        </div>
      </form>
    </div>
  );
};

function getQueryPlaceholder(scanType: ScanType): string {
  switch (scanType) {
    case 'org_repos':
    case 'org_users':
      return 'e.g., microsoft';
    case 'search_code':
      return 'e.g., AWS_SECRET_KEY';
    case 'search_commits':
      return 'e.g., password OR secret';
    case 'search_issues':
      return 'e.g., exposed credentials';
    case 'search_repos':
      return 'e.g., security scanner';
    case 'search_users':
      return 'e.g., john-doe';
    case 'js_bundles':
      return 'e.g., app.example.com';
    case 'js_domain':
    case 'domain_hosts':
    case 'domain_exposures':
      return 'e.g., example.com';
    case 'gitlab_group':
      return 'e.g., my-group/subgroup';
    case 'gitlab_instance':
      return 'e.g., gitlab.example.com';
    case 'gitlab_search_projects':
      return 'e.g., deploy-scripts or topic:ansible';
    case 'postman_search':
      return 'e.g., acme';
    case 'postman_workspace':
      return 'e.g., https://go.postman.co/workspace/<workspace id>';
    default:
      return '';
  }
}

function getQueryLabel(scanType: ScanType): string {
  switch (scanType) {
    case 'js_bundles':
    case 'gitlab_instance':
      return 'Hostname';
    case 'js_domain':
    case 'domain_hosts':
    case 'domain_exposures':
      return 'Domain';
    case 'gitlab_group':
      return 'Group';
    case 'postman_search':
      return 'Search Term';
    case 'postman_workspace':
      return 'Workspace';
    default:
      return 'Query';
  }
}

function getQueryHelp(scanType: ScanType): string {
  switch (scanType) {
    case 'org_repos':
      return 'Enter the GitHub organization name';
    case 'org_users':
      return 'Enter the GitHub organization name to scan all member repositories';
    case 'search_code':
      return 'Enter code search query (searches GitHub code)';
    case 'search_commits':
      return 'Enter commit search query (searches GitHub commits)';
    case 'search_issues':
      return 'Enter issue/PR search query (searches GitHub issues and pull requests)';
    case 'search_repos':
      return 'Enter repository search query (searches GitHub repositories)';
    case 'search_users':
      return 'Enter user search query (searches GitHub users)';
    case 'js_bundles':
      return 'Enter a hostname only, without https://, a port or a path. Scripts on its subdomains are included; other domains are not fetched.';
    case 'js_domain':
      return 'Enter a domain only, without https://, a port or a path. Sub-domains are found from public sources, then each one is scanned.';
    case 'domain_hosts':
      return 'Enter a domain only, without https://, a port or a path. Sub-domains are found from public sources, then each one gets a single HTTPS request.';
    case 'domain_exposures':
      return 'Enter a domain that already has hosts under Assets. Live hosts get the HTTP checks; hosts that are an alias (CNAME) get the DNS takeover checks. Results appear under Findings with kind Exposure.';
    case 'gitlab_group':
      return 'Enter a group path on gitlab.com, or the https URL of a group on a self-hosted GitLab (https://gitlab.example.com/my-group). Only public projects are scanned.';
    case 'gitlab_instance':
      return 'Enter the hostname of a self-hosted GitLab, without https://, a port or a path. gitlab.com itself is too large; use a GitLab group scan for it.';
    case 'gitlab_search_projects':
      return 'Enter a term of 3 to 100 characters. It is matched against project names, paths and descriptions, not file contents. Use topic:<name> to list projects by topic.';
    case 'postman_search':
      return 'Enter a company or product name of 2 to 100 characters. Public workspaces of other teams that match it are scanned, best match first. Postman hides many detected secrets in public workspaces itself, so expect few results.';
    case 'postman_workspace':
      return 'Enter the workspace id, or a link that contains it (https://go.postman.co/workspace/<id>). A link with only the workspace name does not work; the id is under Workspace Settings in Postman.';
    default:
      return '';
  }
}
