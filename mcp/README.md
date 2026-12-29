# Murmur MCP server

Ask Claude about your Murmur data: "what is the narrative on NVDA this week?"

It runs on your machine, talks to the Murmur API over HTTP, and only sends GET requests.

| Tool | What it returns |
|------|-----------------|
| `get_stock_dossier(ticker, days=7)` | Narrative summary, momentum, signals and price, with stories, mentions, calls and filings |
| `top_stories(days=3, limit=10)` | The most important stories across all stocks |
| `search_mentions(query, days=30, limit=20)` | Keyword search over what sources said |
| `insider_activity(ticker, limit=25)` | Insider purchases and sales from Form 4 filings |
| `watchlist_summary()` | Your watchlist, ranked by momentum |

## Setup

Needs Python 3.10 or newer, and its own virtualenv (the MCP SDK conflicts with the backend's pinned versions).

```bash
cd mcp
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

**Claude Code**, from this directory:

```bash
claude mcp add murmur --env MURMUR_API_URL=http://localhost:8000 -- "$PWD/.venv/bin/python" "$PWD/server.py"
```

**Claude Desktop**: add this to `claude_desktop_config.json` (Settings > Developer > Edit Config) with your own absolute paths, then restart the app.

```json
{
  "mcpServers": {
    "murmur": {
      "command": "/path/to/StockNarrativeTracker/mcp/.venv/bin/python",
      "args": ["/path/to/StockNarrativeTracker/mcp/server.py"],
      "env": { "MURMUR_API_URL": "http://localhost:8000" }
    }
  }
}
```

`MURMUR_API_URL` is the backend's address without `/api`. It defaults to `http://localhost:8000`, and the backend must be running.

## What "read-only" covers

No tool can change your watchlist, sources or anything else you manage. One side effect remains: `get_stock_dossier` loads the same profile endpoint as the stock page, and when a stock has new mentions the backend writes and caches a fresh AI summary, which uses your OpenAI key.

## Tests

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
```
