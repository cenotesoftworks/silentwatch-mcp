"""Unit and stdio integration tests for silentwatch-mcp."""

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

MCP_ROOT = Path(__file__).resolve().parents[1]
if str(MCP_ROOT) not in sys.path:
    sys.path.insert(0, str(MCP_ROOT))

from silentwatch_mcp import server  # noqa: E402


def _sample_status(**overrides):
    base = {
        "schema_version": "1.0",
        "app": {"name": "SilentWatch Sentinel", "version": "1.3.5", "publisher": "Cenote Softworks"},
        "timestamp_iso": "2026-12-24T20:50:00-06:00",
        "status": "nominal",
        "warnings": [],
        "system": {"cpu_percent": 14.0, "ram_percent": 40.0, "disk_percent": 50.0},
        "thermals_and_gpu": {
            "cpu_temp_c": 51.0,
            "gpu_name": "NVIDIA GeForce RTX 4070",
            "gpu_temp_c": 48.0,
            "gpu_vram_used_mb": 1200.0,
            "gpu_vram_total_mb": 12288.0,
        },
        "predictive_health": {"thermal_soak": False},
        "ollama": {
            "installed": True,
            "running": True,
            "configured_model": "qwen2.5:3b",
            "installed_models": ["qwen2.5:3b"],
            "ready": True,
        },
        "top_processes": [{"name": "python.exe", "cpu_percent": 1.2}],
    }
    base.update(overrides)
    return base


class MCPServerTests(unittest.TestCase):
    def test_initialize_and_ping(self):
        init_resp = server.handle_request({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        })
        self.assertEqual(init_resp["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "silentwatch-mcp")

        ping_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        self.assertEqual(ping_resp["result"], {})

        notif_resp = server.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertIsNone(notif_resp)

    def test_tools_list_exposes_exact_four_tools(self):
        resp = server.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        names = [t["name"] for t in resp["result"]["tools"]]
        self.assertEqual(
            names,
            [
                "get_system_health",
                "check_hardware_warnings",
                "get_recent_incidents",
                "check_ollama_readiness",
            ],
        )

    def test_tools_list_includes_explicit_read_only_annotations(self):
        resp = server.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        tools = resp["result"]["tools"]
        self.assertEqual(len(tools), 4)
        for tool in tools:
            self.assertIsInstance(tool.get("description"), str)
            self.assertTrue(tool["description"].strip())
            annotations = tool.get("annotations")
            self.assertIsInstance(annotations, dict)
            self.assertIsInstance(annotations.get("title"), str)
            self.assertTrue(annotations["title"].strip())
            self.assertIs(annotations.get("readOnlyHint"), True)
            self.assertIs(annotations.get("destructiveHint"), False)
            self.assertIs(annotations.get("idempotentHint"), True)
            self.assertIs(annotations.get("openWorldHint"), False)

    def test_get_system_health_and_check_hardware_warnings(self):
        runner = lambda args: _sample_status()
        health = server.handle_request(
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_system_health", "arguments": {}}},
            runner=runner,
        )
        self.assertFalse(health["result"]["isError"])
        h_data = json.loads(health["result"]["content"][0]["text"])
        self.assertEqual(h_data["status"], "nominal")
        self.assertIn("thermals_and_gpu", h_data)

        warnings = server.handle_request(
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "check_hardware_warnings", "arguments": {}}},
            runner=runner,
        )
        w_data = json.loads(warnings["result"]["content"][0]["text"])
        self.assertEqual(w_data["warnings"], [])
        self.assertIn("predictive_health", w_data)

    def test_get_recent_incidents_passes_limit_and_rejects_invalid(self):
        seen_args = []

        def runner(args):
            seen_args.append(args)
            return [{"id": 1}, {"id": 2}, {"id": 3}]

        resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "get_recent_incidents", "arguments": {"limit": 2}},
            },
            runner=runner,
        )
        self.assertEqual(seen_args[0], ["--history", "--json", "--limit", "2"])
        self.assertEqual(len(json.loads(resp["result"]["content"][0]["text"])), 2)

        bad_bool = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "get_recent_incidents", "arguments": {"limit": True}},
            },
            runner=runner,
        )
        self.assertEqual(bad_bool["error"]["code"], -32602)

        bad_extra = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"name": "get_system_health", "arguments": {"unexpected": 1}},
            },
            runner=runner,
        )
        self.assertEqual(bad_extra["error"]["code"], -32602)

    def test_check_ollama_readiness_edge_cases(self):
        # 1. Nominal ready
        ok = server.tool_check_ollama_readiness({}, runner=lambda _: _sample_status())
        self.assertTrue(ok["safe_for_local_llm"])
        self.assertEqual(ok["gpu_vram_free_mb"], 11088.0)

        # 2. Low VRAM
        low_vram = server.tool_check_ollama_readiness(
            {"min_free_vram_mb": 4096},
            runner=lambda _: _sample_status(
                thermals_and_gpu={"gpu_temp_c": 50.0, "gpu_vram_used_mb": 10000.0, "gpu_vram_total_mb": 12288.0}
            ),
        )
        self.assertFalse(low_vram["safe_for_local_llm"])
        self.assertIn("VRAM", low_vram["reason"])

        # 3. Hot GPU
        hot = server.tool_check_ollama_readiness(
            {},
            runner=lambda _: _sample_status(
                thermals_and_gpu={"gpu_temp_c": 88.0, "gpu_vram_used_mb": 1000.0, "gpu_vram_total_mb": 12288.0}
            ),
        )
        self.assertFalse(hot["safe_for_local_llm"])
        self.assertIn("88.0°C", hot["reason"])

        # 4. Ollama stopped
        stopped = server.tool_check_ollama_readiness(
            {},
            runner=lambda _: _sample_status(
                ollama={"installed": True, "running": False, "installed_models": [], "ready": False}
            ),
        )
        self.assertFalse(stopped["safe_for_local_llm"])
        self.assertIn("not running", stopped["reason"])

        # 5. No discrete GPU (VRAM None)
        no_gpu = server.tool_check_ollama_readiness(
            {},
            runner=lambda _: _sample_status(
                thermals_and_gpu={"gpu_temp_c": None, "gpu_vram_used_mb": None, "gpu_vram_total_mb": None}
            ),
        )
        self.assertTrue(no_gpu["safe_for_local_llm"])
        self.assertIsNone(no_gpu["gpu_vram_free_mb"])

    def test_resolve_silentwatch_command_priority(self):
        with patch.dict(os.environ, {"SILENTWATCH_BIN": "C:\\Custom\\SilentWatch.exe"}, clear=False):
            self.assertEqual(server.resolve_silentwatch_command(), ["C:\\Custom\\SilentWatch.exe"])

        with patch.dict(os.environ, {"SILENTWATCH_BIN": ""}, clear=False), \
             patch("silentwatch_mcp.server.shutil.which", return_value="C:\\WindowsApps\\silentwatch.exe"):
            self.assertEqual(server.resolve_silentwatch_command(), ["C:\\WindowsApps\\silentwatch.exe"])

    def test_live_stdio_subprocess_initialize_and_tools_list(self):
        reqs = (
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            + "\n"
        )
        proc = subprocess.run(
            [sys.executable, "-m", "silentwatch_mcp"],
            cwd=str(MCP_ROOT),
            input=reqs,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["id"], 1)
        self.assertEqual(lines[1]["id"], 2)
        self.assertEqual(len(lines[1]["result"]["tools"]), 4)


if __name__ == "__main__":
    unittest.main()
