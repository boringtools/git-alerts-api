# Git Alerts API

Django REST API backend for automated security scanning of GitHub repositories using TruffleHog to detect exposed secrets.

## Features

- Multiple scan types: organization repositories, organization users, and GitHub search (code, commits, issues, repos, users)
- Automated secret detection using TruffleHog
- Smart filtering: ignore findings by type or email domain
- Duplicate scan prevention with configurable caching window
- Asynchronous task processing with Celery and Redis
- RESTful API with interactive Swagger documentation

## Prerequisites

- Python 3.12+
- PostgreSQL
- Redis
- TruffleHog CLI

## Installation

1. **Set up PostgreSQL database:**
```bash
# Create database using psql
psql -U postgres
CREATE DATABASE git_alerts_db;
```

2. **Install TruffleHog:**
```bash
# macOS
brew install trufflehog

# Linux (using Go)
go install github.com/trufflesecurity/trufflehog/v3/cmd/trufflehog@latest

# Or download from: https://github.com/trufflesecurity/trufflehog/releases
```

Verify installation:
```bash
trufflehog --version
```

3. **Install Python dependencies:**
```bash
uv sync
```

Activate the virtual environment:
```bash
source .venv/bin/activate  # On macOS/Linux
# or on Windows:
# .venv\Scripts\activate
```

4. **Configure environment variables:**
```bash
cp .env.example .env
# Edit .env with your configuration
```

Generate encryption key:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Add the output to .env as ENCRYPTION_KEY
```

5. **Set up Redis:**
```bash
# macOS
brew install redis
brew services start redis

# Linux
sudo apt-get install redis-server
sudo systemctl start redis
```

6. **Run database migrations:**
```bash
python manage.py migrate
python manage.py createsuperuser
```

## Usage

### Development

Start Redis, Celery worker, and Django server:

```bash
# Terminal 1: Start Redis
redis-server

# Terminal 2: Start Celery worker
celery -A api worker --loglevel=info

# Terminal 3: Start Django server
python manage.py runserver
```

The API will be available at `http://localhost:8000`

### Production

```bash
gunicorn api.wsgi:application --bind 0.0.0.0:8000
```

## API Documentation

### Interactive API Documentation

Explore and test all API endpoints interactively using Swagger UI:

- **Swagger UI**: http://localhost:8000/api/docs/
- **OpenAPI Schema**: http://localhost:8000/api/schema/

### Example API Usage

```bash
# Obtain JWT token
curl -X POST http://localhost:8000/api/token/ \
  -H "Content-Type: application/json" \
  -d '{
    "username": "your_username",
    "password": "your_password"
  }'

# Create a scan
curl -X POST http://localhost:8000/scans/ \
  -H "Authorization: Bearer YOUR_JWT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"type": "org_repos", "value": "your-org-name"}'

# Check scan status
curl http://localhost:8000/scans/1/ \
  -H "Authorization: Bearer YOUR_JWT_TOKEN"
```

## Scan Types

| Type | Description | Value Example |
|------|-------------|---------------|
| `org_repos` | All repos in an organization | `my-org` |
| `org_users` | All repos from org members | `my-org` |
| `search_code` | Repos from code search | `"api_key" language:python` |
| `search_commits` | Repos from commit search | `"password" committer:user` |
| `search_issues` | Repos from issue search | `"credentials" is:issue` |
| `search_repos` | Repos from repo search | `security stars:>100` |
| `search_users` | Repos from user search | `location:San Francisco` |
| `js_bundles` | Page, scripts and source maps a website serves | `app.example.com` |
| `js_domain` | The same, for a domain and every sub-domain found | `example.com` |
| `gitlab_group` | Public projects of a GitLab group and its subgroups | `my-group/subgroup` |
| `gitlab_instance` | Every public project of a self-hosted GitLab | `gitlab.example.com` |
| `gitlab_search_projects` | Public gitlab.com projects matching a term | `deploy-scripts` or `topic:ansible` |
| `domain_hosts` | A domain's sub-domains, each probed and saved as an asset | `example.com` |
| `domain_exposures` | nuclei over the saved hosts of a domain | `example.com` |
| `postman_search` | Public Postman workspaces matching a term | `acme` |
| `postman_workspace` | One public Postman workspace | `https://go.postman.co/workspace/<id>` |

`js_bundles` needs no GitHub integration. The value is a bare public hostname (no scheme, port or path).
The scanner fetches `https://<hostname>/`, then the scripts that page names on the same host or its
subdomains, and each script's source map. Scripts on other domains are skipped. Requests go over HTTPS
on port 443 only, and a hostname that resolves to a private, loopback or link-local address is refused.
For this scan type the scan counters mean: total = page plus scripts found, ignored = scripts not
fetched, scanned = page and scripts downloaded. Findings carry the script URL in `file` and have no
committer email or commit. Only scan sites you own or are allowed to test.

`js_domain` first lists the domain's sub-domains with [subfinder](https://github.com/projectdiscovery/subfinder)
(`brew install subfinder`), which only asks public sources and sends nothing to the domain. It then runs
the `js_bundles` steps for the domain and each sub-domain, up to 200 hosts. The whole domain is treated as
first-party, so a sub-domain may redirect to a sibling. A secret seen on several hosts is saved once.
Counters: total = hosts found, scanned = hosts with a page that was scanned, ignored = hosts with no
public address, no website, the same page as an earlier host, or over the limit. The scan fails if
subfinder is not installed.

`domain_hosts` builds the asset inventory. It lists the domain's sub-domains with subfinder, sends one
`GET https://<host>/` to each, and saves every host as an asset (`GET /assets/`, filters `domain`,
`state`, `http_status`, `scan`, and `search`; `GET /assets/domains/` gives one row per domain with the
number of hosts in each state, and `DELETE /assets/domains/<domain>/` removes a domain's assets and keeps
its scans). It scans no secrets and creates no findings. An asset's
`state` is `live` (answered, with any status code), `unreachable` (resolves to a public address but
HTTPS failed; `error` says why), `unresolved` (no address), `internal` (resolves to a non-public address
and is not contacted) or `unprobed` (over the limit of 3,000 probes per scan). A redirect is recorded in
`redirect_to` and not followed, so no request goes to another host. The same rules as `js_bundles` apply
to each request: HTTPS on port 443, public IPv4 only, certificate verified, so a host with an expired or
mismatched certificate is `unreachable`. A host is stored once per user and updated by later scans
(`first_seen`, `last_seen`); deleting a scan keeps its assets. `cname` holds the names the host is an
alias for, in order, joined by `, `. It is read for every host, also one that no longer resolves, which
is what a sub-domain takeover check starts from. `title`, `server`, `redirect_to` and `cname` are text
from the host's own response or DNS and are untrusted. Counters: total = hosts found, scanned = live
hosts, ignored = hosts that did not answer or were not probed. Only scan domains you own or are allowed
to test.

`domain_exposures` runs [nuclei](https://github.com/projectdiscovery/nuclei) (`brew install nuclei`, then
`nuclei -update-templates`) over the hosts already saved for the domain, so a `domain_hosts` scan has to
run first; the scan is refused with a 400 when the user has no assets for the domain. It is an active
scan: nuclei sends many requests to every live host. Before nuclei, a DNS-only check of our own saves a
`dangling-cname` finding for every unresolved host that is an alias for a name with no address: `medium`
when the target name does not exist, `low` when it exists without an address (a removed CloudFront
distribution, which nuclei does not report). Then two nuclei passes are made. Live hosts get the
`http/takeovers`, `http/exposures` and `http/misconfiguration` templates at severity low and above. Hosts
with a CNAME, also ones that no longer resolve, get three DNS takeover templates. Up to 200 hosts go into
each pass. Templates tagged `intrusive`, `dos` or `fuzz` are excluded, out-of-band (interactsh) templates
are off, connections to private and local addresses are blocked, and the run is capped at 150 requests a
second and 120 minutes. A match is saved as a finding with `kind` `exposure` and the template's
`severity`: `type` is the template id, `repository` is `https://<host>`, `file` is the matched URL, and
`email` and `commit_hash` are empty. The same template, host and value is saved once per user, so a
rescan adds only what is new. The ignore-types list applies to template ids. Findings from the secret
scanners have `kind` `secret` and an empty `severity`; `GET /findings/` filters on both. Counters: total
= the domain's hosts, scanned = hosts given to nuclei, ignored = the rest. The scan fails if nuclei is
not installed or exits with an error. Only scan domains you own or are allowed to test.

`gitlab_group` and `gitlab_instance` list public projects through the GitLab API and scan each one the
same way as a GitHub repository (same skip window, ignore lists and findings). They need no integration.
For `gitlab_group` the value is a group path on gitlab.com (`my-group/subgroup`) or the group's https URL
on a self-hosted GitLab (`https://gitlab.example.com/my-group`); projects only shared with the group are
left out, and a scan covers up to 5,000 projects. For `gitlab_instance` the value is the bare hostname of
a self-hosted GitLab; a scan covers its first 2,000 public projects, oldest first, and `gitlab.com` itself
is refused. A GitLab integration (provider `gitlab`, a personal access token with `read_api`) is optional:
it raises the gitlab.com rate limit and is sent to gitlab.com only, never to a self-hosted host. A
self-hosted host is reached over HTTPS on port 443 only, must resolve to a public address, and a project
is scanned only when its URL is a plain https URL on that same host.

`gitlab_search_projects` runs on gitlab.com only. The value is a term of 3 to 100 characters matched
against project names, paths and descriptions (GitLab has no anonymous search of file contents), or
`topic:<name>` to list projects by topic. The newest 500 matching public projects are scanned.

`postman_search` and `postman_workspace` scan public Postman workspaces: collections, environments and
saved responses, read by TruffleHog's Postman source. Both need a Postman integration (provider
`postman`, a Postman API key) and no GitHub integration. A Postman key cannot be limited to reading, so
use the key of an account that holds no work of your own. The key is sent to `api.postman.com` and is
given to TruffleHog in its environment, never on the command line. For `postman_search` the value is a
term of 2 to 100 characters; the first 50 matching public workspaces of other teams are scanned. For
`postman_workspace` the value is a workspace id or a link that contains it. A finding has the workspace
link as its `repository`, the link of the item as its `file`, and no committer or commit. A workspace
that cannot be read is counted in `ignored_repositories`; the scan fails if none could be read. Postman
replaces many detected secrets in public workspaces with placeholders, so expect few findings.

## Configuration

See `.env.example` for all available environment variables. Key variables include:

- `SECRET_KEY` - Django secret key
- `ENCRYPTION_KEY` - Fernet encryption key for token storage
- `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` - Database configuration
- `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` - Redis configuration

## Testing

The tests need a running PostgreSQL (the suite creates and drops its own `test_` database) and nothing else. No Redis, no TruffleHog binary and no environment file: `api/settings_test.py` supplies safe defaults, and all GitHub, Slack and TruffleHog calls are faked.

```bash
uv sync
uv run pytest            # run everything
uv run pytest --cov      # with a coverage report
```

Things to know before you open a pull request:

- CI runs the same command and fails below 95% coverage. New code needs tests.
- `api/tests/test_auth_required.py` checks that every route rejects requests without credentials. A new view needs `permission_classes = [IsAuthenticated]`, or an entry in `PUBLIC_ROUTES` if it is meant to be public.
- `api/tests/test_openapi_snapshot.py` compares the API schema to a committed snapshot. If you changed a route or a field on purpose, regenerate it and commit the result:

  ```bash
  UPDATE_SNAPSHOTS=1 uv run pytest api/tests/test_openapi_snapshot.py
  ```

- Tests marked `xfail` describe known bugs (their reason starts with an ID such as `B2`). When you fix one, remove the mark in the same pull request. The suite fails if an `xfail` test starts passing.
