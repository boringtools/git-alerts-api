# Security policy

## Reporting a vulnerability

Report it privately. Do not open a public issue or pull request.

Use [Report a vulnerability](https://github.com/boringtools/git-alerts-api/security/advisories/new)
on the Security tab. Only the maintainers can see the report.

Please include:

- What is affected: API, UI or MCP server, and the commit or version.
- What an attacker can do, and what they need first (an account, network access, a crafted scan target).
- Steps to reproduce, or a proof of concept.
- Any fix you have in mind.

Do not put real tokens, secrets or scan findings in the report. Redact them.

Reports are handled on a best-effort basis. You will get an acknowledgement, and the fix is
published with a credit to you unless you ask not to be named.

## Supported versions

Only the latest commit on `main` is supported. Fixes are not backported.

## Scope

In scope:

- The API, the UI and the MCP server in this repository.
- Authentication and token handling, including the stored GitHub, GitLab and Postman tokens.
- The server-side fetching done by the JavaScript and domain scans, such as requests to
  internal addresses or redirects around the safety checks.
- Handling of scanned content that could lead to code execution, file access or data leaks.

Out of scope:

- Secrets or vulnerabilities that GitAlerts finds in other people's repositories, websites or
  workspaces. Report those to their owner.
- Bugs in TruffleHog, nuclei or subfinder. Report those to their projects.
- Findings that need a deployment this project does not recommend, such as the API, Postgres or
  Redis exposed to the internet without a proxy and authentication.
- Denial of service from scanning very large targets.

## Running it safely

GitAlerts is meant for a trusted host or network.

- Do not expose the API, Postgres or Redis to the internet. Redis is the Celery broker and has
  no password by default.
- Keep `SECRET_KEY` and `ENCRYPTION_KEY` private. `ENCRYPTION_KEY` protects the stored
  integration tokens.
- Treat the database and `api/logs/application.log` as sensitive. The database holds findings,
  including secret values, and the log holds scan targets.
- Only scan targets you are allowed to scan.
