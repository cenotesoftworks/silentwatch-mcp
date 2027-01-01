# `silentwatch-mcp`

A **100% local, zero-cloud, strictly read-only** `stdio` Model Context Protocol (MCP) server for Windows hardware health, predictive failure watchdogs, and local Ollama GPU/VRAM readiness.

Powered by [SilentWatch Sentinel](https://cenotesoftworks.com/silentwatch/) ([Microsoft Store `9ND76H3DQHDB`](https://apps.microsoft.com/detail/9ND76H3DQHDB)).

---

## 60-Second Quickstart

1. Install **SilentWatch Sentinel** (`v1.3.5.0+` registers `silentwatch.exe` as a Windows `AppExecutionAlias` on your `PATH`).
2. Add `silentwatch-mcp` to your MCP client (`mcp_config.json` for Claude Desktop, Cursor, or Antigravity):

```json
{
  "mcpServers": {
    "silentwatch": {
      "command": "python",
      "args": ["-m", "silentwatch_mcp"]
    }
  }
}
```

Or install/run directly once published:

```bash
uvx silentwatch-sentinel-mcp
```

Or install with `pip`:

```bash
pip install silentwatch-sentinel-mcp
```

---

## 4 Read-Only Tools

| Tool | Arguments | Purpose |
|---|---|---|
| `get_system_health` | *(none)* | Live CPU, RAM, disk, GPU thermals/VRAM, and top 5 processes. |
| `check_hardware_warnings` | *(none)* | Deterministic threshold breaches + 5-sensor predictive health (S.M.A.R.T./NVMe, WHEA, commit charge, thermal soak, battery/charger). |
| `get_recent_incidents` | `limit` (`1..50`, default `5`) | Reads SilentWatch's local `incidents.jsonl` flight recorder. |
| `check_ollama_readiness` | `min_free_vram_mb` (`>= 0`, default `2048`) | Checks if local Ollama is running with models loaded, GPU temp `< 85°C`, and sufficient free VRAM. |

---

## Zero-Cloud & Safety Guarantees

- **Zero Cloud Calls:** Never calls external APIs, never sends telemetry, and never auto-starts Ollama.
- **Strictly Read-Only:** Never kills processes, never writes to `settings.json`, and never triggers desktop toast notifications.
- **Zero Dependencies:** Pure Python 3.10+ standard library (`stdio` JSON-RPC 2.0).

---

## Want 24/7 Background Monitoring?

`silentwatch-mcp` provides on-demand snapshots for AI agents. For 24/7 background system tray protection, toast alerts, and an offline AI desktop assistant, install **SilentWatch Sentinel** on the [Microsoft Store (`9ND76H3DQHDB`)](https://apps.microsoft.com/detail/9ND76H3DQHDB) or visit [cenotesoftworks.com/silentwatch/](https://cenotesoftworks.com/silentwatch/).
