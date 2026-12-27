## Summary

<!-- One or two sentences: what changed and why. -->

## Type of change

- [ ] Bug fix
- [ ] New feature
- [ ] Breaking change
- [ ] Refactor / chore
- [ ] Docs only

## Linked issue

<!-- `Closes #123` closes the issue on merge. `Refs #123` leaves it open. Or write None. -->

## Test evidence

CI runs the API, MCP server and UI checks on every pull request. Run the ones for
the part you changed before you push, and paste the result.

API (`api/`). The tests need PostgreSQL, and `api/pytest.ini` selects `api.settings_test`:

```bash
uv sync && uv run pytest --cov --cov-report=term-missing --cov-fail-under=95
uv run python manage.py makemigrations --check --dry-run
```

MCP server (`mcp-server/`):

```bash
uv sync && uv run pytest --cov --cov-report=term-missing --cov-fail-under=95
```

UI (`ui/`):

```bash
npm ci && npm run lint && npm run build && npm run test:coverage
```

Result:

New code needs tests. Coverage must stay at or above 95%.

## Migrations and breaking changes

- [ ] Migrations included, if models changed (`api/*/migrations/`)
- [ ] Breaking change: API response shape, env var, database, or deploy step changed
- [ ] Neither

Deployment or migration notes:

## UI changes

- [ ] Screenshot or short recording attached (light and dark, if the layout differs)
- [ ] No UI change

## Checklist

- [ ] READMEs updated if behaviour, config, or setup changed
- [ ] `.env.example` updated for any new environment variable
- [ ] No secrets, tokens, or real scan findings in the diff
