"""
Zero-dependency, 100% local, read-only stdio MCP server for SilentWatch Sentinel.
Implements the 4 read-only tools specified in docs/SILENTWATCH_MCP_SPEC.md.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import __version__

SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "get_system_health",
        "description": (
            "Returns a live snapshot of CPU, RAM, disk, GPU thermals/VRAM, "
            "and top resource-consuming processes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Get System Health",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "check_hardware_warnings",
        "description": (
            "Evaluates SilentWatch's deterministic thresholds and 5-sensor predictive "
            "hardware failure watchdogs (S.M.A.R.T./NVMe, WHEA bus errors, virtual "
            "memory commit exhaustion, thermal soak, and battery/charger health)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Check Hardware Warnings",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_recent_incidents",
        "description": (
            "Reads the local SilentWatch flight recorder (incidents.jsonl) for "
            "recent threshold breaches and hardware alerts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 5,
                    "description": "Maximum number of recent incidents to return.",
                }
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Get Recent Incidents",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "check_ollama_readiness",
        "description": (
            "Checks whether local Ollama is installed, running, and has models loaded, "
            "alongside GPU temperature and free VRAM headroom to determine if it is "
            "safe to run a local LLM workload."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "min_free_vram_mb": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 2048,
                    "description": "Minimum free GPU VRAM (MB) required for safe local LLM execution.",
                }
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Check Ollama Readiness",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
]


def resolve_silentwatch_command() -> List[str]:
    """
    Resolves the command prefix to invoke SilentWatch CLI:
    1. SILENTWATCH_BIN env var
    2. `silentwatch` or `SilentWatch.exe` on PATH (MSIX AppExecutionAlias)
    3. %LOCALAPPDATA%\\Microsoft\\WindowsApps\\silentwatch.exe
    4. Dev/repo fallback: SILENTWATCH_REPO_DIR/main.py or ../../main.py
    """
    env_bin = os.environ.get("SILENTWATCH_BIN", "").strip()
    if env_bin:
        return [env_bin]

    for candidate in ("silentwatch", "SilentWatch.exe"):
        found = shutil.which(candidate)
        if found:
            return [found]

    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        alias_path = Path(local_app) / "Microsoft" / "WindowsApps" / "silentwatch.exe"
        if alias_path.exists():
            return [str(alias_path)]

    repo_dir_env = os.environ.get("SILENTWATCH_REPO_DIR", "").strip()
    if repo_dir_env:
        main_py = Path(repo_dir_env) / "main.py"
        if main_py.exists():
            return [sys.executable, str(main_py)]

    dev_main = Path(__file__).resolve().parents[2] / "main.py"
    if dev_main.exists():
        return [sys.executable, str(dev_main)]

    raise FileNotFoundError(
        "SilentWatch Sentinel executable not found. Install SilentWatch Sentinel from "
        "the Microsoft Store (9ND76H3DQHDB) or https://cenotesoftworks.com/silentwatch/, "
        "or set SILENTWATCH_BIN."
    )


def run_silentwatch_json(extra_args: List[str], timeout: float = 20.0) -> Any:
    """Executes SilentWatch CLI with extra_args and parses JSON stdout."""
    cmd = resolve_silentwatch_command() + extra_args
    kwargs: Dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "timeout": timeout,
    }
    if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    proc = subprocess.run(cmd, **kwargs)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"SilentWatch exited with code {proc.returncode}: {err}")

    raw = (proc.stdout or "").strip()
    if not raw:
        raise RuntimeError("SilentWatch returned empty output.")
    return json.loads(raw)


def _validate_no_args(arguments: Any) -> None:
    if arguments is None:
        return
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be a JSON object.")
    if arguments:
        raise ValueError(f"Unexpected argument(s): {', '.join(sorted(arguments.keys()))}")


def _validate_int_arg(
    arguments: Any,
    key: str,
    default: int,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
) -> int:
    if arguments is None:
        return default
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be a JSON object.")
    extra = set(arguments.keys()) - {key}
    if extra:
        raise ValueError(f"Unexpected argument(s): {', '.join(sorted(extra))}")
    if key not in arguments:
        return default
    val = arguments[key]
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"Argument '{key}' must be an integer.")
    if minimum is not None and val < minimum:
        raise ValueError(f"Argument '{key}' must be >= {minimum}.")
    if maximum is not None and val > maximum:
        raise ValueError(f"Argument '{key}' must be <= {maximum}.")
    return val


def tool_get_system_health(arguments: Any, runner: Callable[[List[str]], Any] = run_silentwatch_json) -> Dict[str, Any]:
    _validate_no_args(arguments)
    data = runner(["--status", "--json"])
    return {
        "status": data.get("status"),
        "timestamp_iso": data.get("timestamp_iso"),
        "system": data.get("system", {}),
        "thermals_and_gpu": data.get("thermals_and_gpu", {}),
        "top_processes": data.get("top_processes", []),
    }


def tool_check_hardware_warnings(arguments: Any, runner: Callable[[List[str]], Any] = run_silentwatch_json) -> Dict[str, Any]:
    _validate_no_args(arguments)
    data = runner(["--status", "--json"])
    return {
        "status": data.get("status"),
        "warnings": data.get("warnings", []),
        "predictive_health": data.get("predictive_health", {}),
    }


def tool_get_recent_incidents(arguments: Any, runner: Callable[[List[str]], Any] = run_silentwatch_json) -> List[Any]:
    limit = _validate_int_arg(arguments, "limit", default=5, minimum=1, maximum=50)
    data = runner(["--history", "--json", "--limit", str(limit)])
    if not isinstance(data, list):
        return []
    return data[:limit]


def tool_check_ollama_readiness(arguments: Any, runner: Callable[[List[str]], Any] = run_silentwatch_json) -> Dict[str, Any]:
    min_free_vram_mb = _validate_int_arg(arguments, "min_free_vram_mb", default=2048, minimum=0)
    data = runner(["--status", "--json"])

    ollama = data.get("ollama", {})
    gpu = data.get("thermals_and_gpu", {})
    gpu_temp_c = gpu.get("gpu_temp_c")
    vram_total = gpu.get("gpu_vram_total_mb")
    vram_used = gpu.get("gpu_vram_used_mb")

    gpu_vram_free_mb: Optional[float] = None
    if isinstance(vram_total, (int, float)) and isinstance(vram_used, (int, float)):
        gpu_vram_free_mb = round(max(0.0, float(vram_total) - float(vram_used)), 1)

    ollama_ready = bool(ollama.get("ready"))
    vram_ok = gpu_vram_free_mb is None or gpu_vram_free_mb >= min_free_vram_mb
    temp_ok = gpu_temp_c is None or float(gpu_temp_c) < 85.0
    safe_for_local_llm = ollama_ready and vram_ok and temp_ok

    if not ollama_ready:
        if not ollama.get("installed"):
            reason = "Ollama is not installed."
        elif not ollama.get("running"):
            reason = "Ollama is installed but not running."
        else:
            reason = "Ollama is running but has no models installed."
    elif not temp_ok:
        reason = f"GPU temperature is {gpu_temp_c}°C (above 85.0°C safety limit)."
    elif not vram_ok:
        reason = (
            f"Only {gpu_vram_free_mb} MB free VRAM available "
            f"(requires >= {min_free_vram_mb} MB)."
        )
    else:
        model_count = len(ollama.get("installed_models") or [])
        vram_note = f"{gpu_vram_free_mb} MB free VRAM" if gpu_vram_free_mb is not None else "no discrete GPU VRAM limit"
        reason = f"Ollama is running with {model_count} model(s) and {vram_note}."

    return {
        "ollama": ollama,
        "gpu_temp_c": gpu_temp_c,
        "gpu_vram_free_mb": gpu_vram_free_mb,
        "safe_for_local_llm": safe_for_local_llm,
        "reason": reason,
    }


TOOL_HANDLERS = {
    "get_system_health": tool_get_system_health,
    "check_hardware_warnings": tool_check_hardware_warnings,
    "get_recent_incidents": tool_get_recent_incidents,
    "check_ollama_readiness": tool_check_ollama_readiness,
}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def _jsonrpc_result(req_id: Any, result: Any) -> Dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "result": result,
    }


def handle_request(
    request: Dict[str, Any],
    runner: Callable[[List[str]], Any] = run_silentwatch_json,
) -> Optional[Dict[str, Any]]:
    """Handles a single JSON-RPC 2.0 request. Returns None for notifications."""
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return _jsonrpc_error(request.get("id") if isinstance(request, dict) else None, -32600, "Invalid Request")

    method = request.get("method")
    req_id = request.get("id")
    params = request.get("params") or {}

    if not isinstance(method, str):
        return _jsonrpc_error(req_id, -32600, "Invalid Request: missing method")

    # Notifications have no id and expect no response
    if req_id is None:
        return None

    if method == "initialize":
        requested_ver = params.get("protocolVersion") if isinstance(params, dict) else None
        protocol_version = requested_ver if requested_ver in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        return _jsonrpc_result(
            req_id,
            {
                "protocolVersion": protocol_version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "silentwatch-mcp", "version": __version__},
            },
        )

    if method == "ping":
        return _jsonrpc_result(req_id, {})

    if method == "tools/list":
        return _jsonrpc_result(req_id, {"tools": TOOL_DEFINITIONS})

    if method == "tools/call":
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return _jsonrpc_error(req_id, -32602, "Invalid params: missing tool name")
        tool_name = params["name"]
        handler = TOOL_HANDLERS.get(tool_name)
        if handler is None:
            return _jsonrpc_error(req_id, -32601, f"Unknown tool: {tool_name}")

        try:
            payload = handler(params.get("arguments"), runner=runner)
        except ValueError as exc:
            return _jsonrpc_error(req_id, -32602, str(exc))
        except Exception as exc:
            return _jsonrpc_result(
                req_id,
                {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            )

        return _jsonrpc_result(
            req_id,
            {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
                "isError": False,
            },
        )

    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")


def serve_stdio(stdin=None, stdout=None, runner: Callable[[List[str]], Any] = run_silentwatch_json) -> None:
    """Reads newline-delimited JSON-RPC 2.0 requests from stdin and writes responses to stdout."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout

    for line in in_stream:
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError as exc:
            resp = _jsonrpc_error(None, -32700, f"Parse error: {exc}")
        else:
            resp = handle_request(req, runner=runner)

        if resp is not None:
            out_stream.write(json.dumps(resp) + "\n")
            out_stream.flush()


def main() -> None:
    serve_stdio()
