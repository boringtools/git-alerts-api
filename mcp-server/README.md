# GitAlerts MCP Server

Model Context Protocol (MCP) server for GitAlerts API - provides AI/LLM integration tools for managing scans, findings, integrations, and settings.

## Prerequisites

- Python 3.14+
- [uv](https://docs.astral.sh/uv/) package manager
- GitAlerts API running and accessible
- MCP-compatible client (Claude Desktop, Cursor, etc.)

## Installation

```bash
uv sync
source .venv/bin/activate
```

## Configuration

Copy the example environment file and update with your GitAlerts API credentials:

```bash
cp .env.example .env
```

## Usage

Run the MCP server:

```bash
python main.py
```

## Available Tools

The server provides tools for:

- **Scans**: List, create, fetch details, delete scans, and get scan findings
- **Findings**: List, list by source (repository, site, workspace or host) with counts, get details, update, and delete findings
- **Assets**: List the scanned domains with host counts, list the hosts found by host discovery scans, and delete a domain's assets
- **Ignore Rules**: Manage ignored finding types and email domains
- **Settings**: Get and update system settings
- **Integrations**: List and validate integrations (GitHub, Slack)
- **Server**: Health check

## MCP Client Configuration

Configure the MCP server in your MCP client (e.g., Claude Desktop, Cursor):

```json
{
  "mcpServers": {
    "gitalerts": {
      "command": "python",
      "args": ["/path/to/mcp-server/main.py"]
    }
  }
}
```

## Testing

The tests need no running GitAlerts API. All HTTP calls are faked.

```bash
uv sync
uv run pytest            # run everything
uv run pytest --cov      # with a coverage report
```

Things to know before you open a pull request:

- CI fails below 95% coverage.
- `tests/test_tools.py` holds one row per tool with the API route and body it must send. Add a row when you add a tool.
- `tests/test_registration.py` freezes the tool names and argument names. Renaming or removing one breaks existing MCP clients, so update that list only when the break is intended.
