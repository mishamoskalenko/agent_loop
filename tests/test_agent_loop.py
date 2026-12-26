import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from src.agent import agent
from src.extraction import extract_code
from src.llm import LLMClient
from src.sandbox import MCPClient, check_import, sandbox
from src.validation import SandboxConfig


class TestExtraction(unittest.TestCase):
    def test_python_code_fences(self) -> None:
        text = "Thought\n```python\nx = 1\n```\nMore\n```python\nprint(x)\n```"
        self.assertEqual(extract_code(text), "x = 1\n\nprint(x)")

    def test_tool_call_python(self) -> None:
        text = "<tool_call>python\nprint(42)\n</tool_call>"
        self.assertEqual(extract_code(text), "print(42)")

    def test_json_tool_call(self) -> None:
        text = '<tool_call>{"name": "search_code", "arguments": {"pattern": "merge_attrs"}}</tool_call>'
        self.assertEqual(
            extract_code(text),
            "result = search_code(pattern='merge_attrs')\nprint(result)",
        )

    def test_react_fallback(self) -> None:
        text = 'Thought: check\nAction: read_file\nAction Input: {"filepath": "a.py", "start_line": 1}'
        self.assertEqual(
            extract_code(text),
            "result = read_file(filepath='a.py', start_line=1)\nprint(result)",
        )

    def test_xml_invoke_fallback(self) -> None:
        text = '<invoke name="get_patch"><parameter name="x">1</parameter></invoke>'
        self.assertEqual(
            extract_code(text),
            "result = get_patch(x='1')\nprint(result)",
        )

    def test_empty_and_plain_text_returns_error(self) -> None:
        self.assertEqual(extract_code(""), "Error")
        self.assertEqual(extract_code("No code here."), "Error")


class TestCheckImport(unittest.TestCase):
    def test_allowlist_matching(self) -> None:
        auth = SandboxConfig().authorized_imports
        self.assertTrue(check_import("json", auth))
        self.assertTrue(check_import("math.sin", auth))
        self.assertTrue(check_import("collections.abc", auth))
        self.assertFalse(check_import("os", auth))
        self.assertFalse(check_import("subprocess", auth))
        self.assertFalse(check_import("mathematics", auth))


class TestMCPClientStdio(unittest.TestCase):
    def test_mbpp_stdio_server_and_cleanup(self) -> None:
        with MCPClient([sys.executable, "mcp_tools_mbpp.py"]) as client:
            proc = client.process
            self.assertIsNotNone(proc)
            tools = client.list_tools()
            self.assertEqual([t["name"] for t in tools], ["run_tests"])

            ok = client.call_tool(
                "run_tests",
                {
                    "code": "def add(a, b):\n    return a + b",
                    "test_list": ["assert add(2, 3) == 5"],
                },
            )
            self.assertIsInstance(ok, dict)
            self.assertTrue(ok["success"])

            fail = client.call_tool(
                "run_tests",
                {
                    "code": "def add(a, b):\n    return a - b",
                    "test_list": ["assert add(2, 3) == 5"],
                },
            )
            self.assertIsInstance(fail, dict)
            self.assertFalse(fail["success"])

        assert proc is not None
        self.assertIsNotNone(proc.poll())

    def test_swebench_stdio_server_local_testbed(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            subprocess.run(["git", "init"], cwd=tmpdir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmpdir, check=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=tmpdir, check=True)
            sample_path = os.path.join(tmpdir, "sample.py")
            with open(sample_path, "w", encoding="utf-8") as f:
                f.write("def greet(name):\n    return 'hi ' + name\n")
            subprocess.run(["git", "add", "sample.py"], cwd=tmpdir, check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=tmpdir, check=True, stdout=subprocess.DEVNULL)

            env = {**os.environ, "TESTBED_PATH": tmpdir}
            env.pop("CONTAINER_ID", None)
            with MCPClient([sys.executable, "mcp_tools_swebench.py"], env=env) as client:
                tools = client.list_tools()
                self.assertEqual(len(tools), 9)

                listed = client.call_tool("list_files", {"directory": ".", "pattern": "*.py"})
                self.assertIn("sample.py", listed)

                content = client.call_tool("read_file", {"filepath": "/testbed/sample.py", "start_line": 1, "end_line": 5})
                self.assertIn("1: def greet(name):", content)

                found = client.call_tool("search_code", {"pattern": "greet", "file_pattern": "*.py"})
                self.assertIn("sample.py:1:", found)

                defn = client.call_tool("search_function_or_class_definition_in_code", {"name": "greet"})
                self.assertIn("def greet", defn)

                edit_res = client.call_tool(
                    "edit_file",
                    {
                        "filepath": "/testbed/sample.py",
                        "old_str": "return 'hi ' + name",
                        "new_str": "return 'hello ' + name",
                    },
                )
                self.assertIn("Replaced 1", edit_res)

                patch_out = client.call_tool("get_patch", {})
                self.assertIn("-    return 'hi ' + name", patch_out)
                self.assertIn("+    return 'hello ' + name", patch_out)


class TestMCPClientHTTPAndSSE(unittest.TestCase):
    def test_http_sse_handshake_and_tool_call(self) -> None:
        seen_sessions: List[Optional[str]] = []

        class MockMCPHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                seen_sessions.append(self.headers.get("mcp-session-id"))
                method = body.get("method")
                req_id = body.get("id")
                if method == "initialize":
                    payload = {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2025-03-26"}}
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("mcp-session-id", "sess-123")
                    self.end_headers()
                    self.wfile.write(json.dumps(payload).encode("utf-8"))
                elif method == "notifications/initialized":
                    self.send_response(202)
                    self.end_headers()
                elif method == "tools/list":
                    payload = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"tools": [{"name": "ping", "description": "ping tool"}]},
                    }
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.write(f"event: message\ndata: {json.dumps(payload)}\n\n".encode("utf-8"))
                elif method == "tools/call":
                    payload = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": "pong"}]},
                    }
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.write(f"data: {json.dumps(payload)}\n\n".encode("utf-8"))

        server = ThreadingHTTPServer(("127.0.0.1", 0), MockMCPHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/mcp"
            client = MCPClient(url=url)
            self.assertEqual(client.session_id, "sess-123")
            self.assertEqual(client.list_tools(), [{"name": "ping", "description": "ping tool"}])
            self.assertEqual(client.call_tool("ping", {}), "pong")
            self.assertEqual(seen_sessions[1:], ["sess-123", "sess-123", "sess-123"])
        finally:
            server.shutdown()
            server.server_close()


class TestLLMClient(unittest.TestCase):
    def test_missing_api_key_raises(self) -> None:
        with patch.dict(os.environ, {"GROQ_API_KEY": ""}, clear=False):
            with self.assertRaises(ValueError):
                LLMClient("qwen/qwen3.8-27b", "https://api.groq.com/openai/v1")

    def test_rate_limit_rotates_immediately_without_sdk_hidden_retries(self) -> None:
        auth_headers: List[Optional[str]] = []

        class MockOpenAIHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                auth = self.headers.get("Authorization")
                auth_headers.append(auth)
                if auth == "Bearer keyA":
                    self.send_response(429)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps({"error": {"message": "rate limited", "type": "rate_limit_error"}}).encode("utf-8")
                    )
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                resp = {
                    "id": "chatcmpl-1",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "test-model",
                    "choices": [
                        {"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}
                    ],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
                }
                self.wfile.write(json.dumps(resp).encode("utf-8"))

        server = ThreadingHTTPServer(("127.0.0.1", 0), MockOpenAIHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {"GROQ_API_KEY": "keyA,keyB"}, clear=False):
                url = f"http://127.0.0.1:{server.server_port}/groq/v1"
                client = LLMClient("test-model", url, rate_limit_sleep=0.0, error_sleep=0.0)
                result = client.generate([{"role": "user", "content": "hi"}], max_tokens=10)
            self.assertEqual(auth_headers, ["Bearer keyA", "Bearer keyB"])
            self.assertEqual(result["content"], "ok")
            self.assertEqual(result["retries"], 1)
            self.assertEqual(result["input_tokens"], 12)
            self.assertEqual(result["output_tokens"], 3)
            self.assertIsNone(result["error"])
        finally:
            server.shutdown()
            server.server_close()


class TestAgentOrchestration(unittest.TestCase):
    def test_agent_loop_truncation_retries_and_answer(self) -> None:
        responses = [
            {
                "content": "```python\nprint('a' * 3000)\n```",
                "input_tokens": 100,
                "output_tokens": 10,
                "request_time_ms": 50.0,
                "retries": 1,
                "error": None,
            },
            {
                "content": "```python\nfinal_answer('solved')\n```",
                "input_tokens": 120,
                "output_tokens": 12,
                "request_time_ms": 40.0,
                "retries": 0,
                "error": None,
            },
        ]
        sandbox_outputs = ["a" * 3000, "<Answer>solved</Answer>\n"]

        with patch("src.agent.LLMClient") as mock_llm_cls, patch("src.agent.sandbox", side_effect=sandbox_outputs):
            mock_llm_cls.return_value.generate.side_effect = responses
            out = agent(
                model_name="test-model",
                system_prompt="sys",
                user_prompt="usr",
                provider_url="https://api.groq.com/openai/v1",
                iteration=5,
                mcp_client=None,
                task_id="pydata__xarray-4629",
                benchmark="swebench",
                max_tokens=100,
            )

        self.assertTrue(out.success)
        self.assertEqual(out.solution, "solved")
        self.assertEqual(out.task_id, "pydata__xarray-4629")
        self.assertEqual(out.iterations, 2)
        self.assertEqual(out.total_requests, 3)
        self.assertEqual(len(out.steps[0].sandbox_output), 2500)


@unittest.skipIf(os.name == "nt", "POSIX-only sandbox (resource.setrlimit + select on pipes)")
class TestPosixSandbox(unittest.TestCase):
    def test_all_allowlisted_stdlib_modules_import_and_run(self) -> None:
        code = """
import array
import bisect
import cmath
import collections
import copy
import datetime
import functools
import heapq
import itertools
import json
import math
import operator
import random
import re
import string
import typing

a = array.array('i', [3, 1, 2])
bisect.insort(a, 2)
d = copy.deepcopy({'x': [1, 2]})
dt = datetime.datetime.strptime('2026-12-26', '%Y-%m-%d')
h = [3, 1]
heapq.heappush(h, 0)
r = random.Random(42).randint(1, 10)
print(
    json.dumps({
        'a': list(a),
        'd': d['x'],
        'year': dt.year,
        'min_h': heapq.heappop(h),
        'r': r,
        'sqrt': int(math.sqrt(16)),
        'csqrt': cmath.sqrt(4).real,
        'alpha': string.ascii_lowercase[:3],
        'has_list': hasattr(typing, 'List'),
        'add': operator.add(2, 3),
        'match': bool(re.match(r'^ok$', 'ok')),
        'cnt': collections.Counter('aab')['a'],
        'prod': list(itertools.islice(itertools.count(1), 2)),
        'red': functools.reduce(operator.add, [1, 2, 3]),
    })
)
"""
        out = sandbox(code, SandboxConfig(), None)
        self.assertNotIn("Traceback", out)
        parsed = json.loads(out.strip())
        self.assertEqual(parsed["year"], 2026)
        self.assertEqual(parsed["min_h"], 0)
        self.assertEqual(parsed["sqrt"], 4)
        self.assertEqual(parsed["alpha"], "abc")
        self.assertTrue(parsed["has_list"])
        self.assertEqual(parsed["add"], 5)

    def test_blocked_imports_builtins_and_globals(self) -> None:
        cfg = SandboxConfig()
        for mod in ("os", "sys", "subprocess", "socket", "_io", "importlib"):
            out = sandbox(f"import {mod}", cfg, None)
            self.assertIn(f"Import of '{mod}' is blocked by sandbox", out)

        out_eval = sandbox("eval('1+1')", cfg, None)
        self.assertIn("NameError", out_eval)

        out_exec = sandbox("exec('x=1')", cfg, None)
        self.assertIn("NameError", out_exec)

        out_globals = sandbox("print('os' in globals(), 'sys' in globals(), 'builtins' in globals())", cfg, None)
        self.assertIn("False False False", out_globals)

    def test_safe_open_enforces_commonpath_jail(self) -> None:
        with tempfile.TemporaryDirectory() as base:
            allowed_dir = os.path.join(base, "agent")
            sibling_dir = os.path.join(base, "agent_evil")
            os.makedirs(allowed_dir)
            os.makedirs(sibling_dir)
            ok_file = os.path.join(allowed_dir, "ok.txt")
            evil_file = os.path.join(sibling_dir, "secret.txt")
            with open(ok_file, "w", encoding="utf-8") as f:
                f.write("allowed-content")
            with open(evil_file, "w", encoding="utf-8") as f:
                f.write("secret-content")

            cfg = SandboxConfig(allowed_directories=[allowed_dir])
            out_ok = sandbox(f"print(open({ok_file!r}).read())", cfg, None)
            self.assertIn("allowed-content", out_ok)

            out_sibling = sandbox(f"print(open({evil_file!r}).read())", cfg, None)
            self.assertIn("PermissionError", out_sibling)

            out_etc = sandbox("print(open('/etc/passwd').read())", cfg, None)
            self.assertIn("PermissionError", out_etc)

    def test_timeout_watchdog(self) -> None:
        cfg = SandboxConfig(max_execution_time_seconds=1)
        out = sandbox("while True:\n    pass", cfg, None)
        self.assertIn("TimeoutError", out)

    def test_sandbox_e2e_with_mcp_and_slow_tool_timer_pause(self) -> None:
        with MCPClient([sys.executable, "mcp_tools_mbpp.py"]) as client:
            code = (
                "res = run_tests(code='def sq(n): return n*n', test_list=['assert sq(4) == 16'])\n"
                "print(res)\n"
                "if res.get('success'):\n"
                "    final_answer('def sq(n): return n*n')\n"
            )
            out = sandbox(code, SandboxConfig(), client)
            self.assertIn("'success': True", out)
            self.assertIn("<Answer>def sq(n): return n*n</Answer>", out)

        class SlowMCPClient(MCPClient):
            def __init__(self) -> None:
                super().__init__()

            def list_tools(self) -> List[Dict[str, Any]]:
                return [{"name": "slow_tool", "description": "sleeps briefly"}]

            def call_tool(self, name: str, args: Dict[str, Any]) -> Any:
                time.sleep(1.2)
                return "done-after-wait"

        cfg = SandboxConfig(max_execution_time_seconds=1)
        out_slow = sandbox("print(slow_tool())", cfg, SlowMCPClient())
        self.assertIn("done-after-wait", out_slow)
        self.assertNotIn("TimeoutError", out_slow)


class TestCLIEntrypoints(unittest.TestCase):
    def test_help_and_required_args(self) -> None:
        for mod in ("src.sandbox", "agent_mbpp", "agent_swebench"):
            res = subprocess.run(
                [sys.executable, "-m", mod, "--help"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(res.returncode, 0, msg=f"{mod} --help failed: {res.stderr}")

        missing = subprocess.run(
            [sys.executable, "-m", "agent_mbpp"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(missing.returncode, 2)
        self.assertIn("--task-file", missing.stderr)


if __name__ == "__main__":
    unittest.main()
