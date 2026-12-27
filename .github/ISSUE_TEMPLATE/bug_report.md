---
name: Bug report
about: Something broke or behaves differently than expected
title: ""
labels: bug
assignees: ""
---

**Security vulnerability in GitAlerts itself?** Do not file it here. Use the
"Report a vulnerability" link on the issue chooser page.

## What happened

<!-- The actual behaviour, plus the error text or traceback if there is one. -->

## Expected behaviour

<!-- What you expected instead. -->

## Version / commit

- Commit or version: <!-- `git rev-parse --short HEAD` -->
- Component: <!-- api / ui / mcp-server / docker compose -->

## Scan

<!-- Skip this section if the bug is not about a scan. -->

- Scan type: <!-- for example org_repos, js_domain, domain_exposures, postman_search -->
- Scan ID and status:

## How it was run

- [ ] `docker compose up`
- [ ] Manual: `python manage.py runserver`, `npm run dev`, or `python main.py`
- [ ] Other:

Environment: OS, Python or Node version, and the Postgres, Redis, TruffleHog, nuclei
or subfinder version if relevant.

## Steps to reproduce

1.
2.
3.

## Logs

<!-- `docker compose logs api`, `api/logs/application.log`, or the traceback.
Redact GitHub, GitLab and Postman tokens, SECRET_KEY, ENCRYPTION_KEY, and any real
scan findings or secret values. -->
