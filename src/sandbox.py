import sys
import os
import subprocess
import json
import select
import time
import argparse
import requests
from src.validation import SandboxConfig


def check_import(module_name: str, authorized_imports: list) -> bool:
    for auth in authorized_imports:
        if auth.endswith(".*"):
            prefix = auth[:-2]
            if module_name == prefix or module_name.startswith(prefix + "."):
                return True
        elif module_name == auth:
            return True
    return False


class MCPClient:
    def __init__(self, command: str = None, url: str = None) -> None:
        self.command = command
        self.url = url
        self.request_id = 1
        self.process = None
        self.session_id = None
        if command:
            self.process = subprocess.Popen(
                command, shell=True,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
            )
            init_request = {
                "jsonrpc": "2.0",
                "id": self.request_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {
                        "name": "agent",
                        "version": "1.0.0"
                    }
                }
            }
            self.request_id += 1
            try:
                self.process.stdin.write(json.dumps(init_request) + "\n")
                self.process.stdin.flush()
                self.process.stdout.readline()
                self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
                self.process.stdin.flush()
            except Exception:
                pass
        elif url:
            headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
            init_request = {
                "jsonrpc": "2.0",
                "id": self.request_id,
                "method": "initialize",
                "params": {
                            "protocolVersion": "2025-03-26",
                            "capabilities": {},
                            "clientInfo": {
                               "name": "agent",
                               "version": "1.0"
                            }
                        }
                }
            self.request_id += 1
            try:
                res = requests.post(self.url, json=init_request, headers=headers, timeout=5)
                self.session_id = res.headers.get("mcp-session-id")
                if self.session_id:
                    headers["mcp-session-id"] = self.session_id
                requests.post(self.url, json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=headers, timeout=5)
            except Exception:
                pass

    def list_tools(self) -> list:
        request = {"jsonrpc": "2.0", "id": self.request_id, "method": "tools/list"}
        self.request_id += 1
        if self.process:
            try:
                self.process.stdin.write(json.dumps(request) + "\n")
                self.process.stdin.flush()
                line = self.process.stdout.readline()
                return json.loads(line).get("result", {}).get("tools", []) if line else []
            except Exception:
                return []
        if self.url:
            try:
                headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
                if self.session_id:
                    headers["mcp-session-id"] = self.session_id
                res = requests.post(self.url, json=request, headers=headers, timeout=10)
                text = res.text.strip()
                for line in text.splitlines():
                    if line.startswith("data:"):
                        text = line[5:].strip()
                        break
                return json.loads(text).get("result", {}).get("tools", [])
            except Exception:
                return []
        return []

    def call_tool(self, name: str, args: dict) -> any:
        request = {
            "jsonrpc": "2.0",
            "id": self.request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": args}
        }
        self.request_id += 1
        if self.process:
            try:
                self.process.stdin.write(json.dumps(request) + "\n")
                self.process.stdin.flush()
                line = self.process.stdout.readline()
                response = json.loads(line).get("result", {}) if line else {}
                if isinstance(response, dict) and "content" in response:
                    content = response.get("content", [])
                    if content and isinstance(content, list) and "text" in content[0]:
                        return content[0]["text"]
                return response
            except Exception as e:
                return {"error": str(e)}
        if self.url:
            try:
                headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
                if self.session_id:
                    headers["mcp-session-id"] = self.session_id
                response = requests.post(self.url, json=request, headers=headers, timeout=30)
                text = response.text.strip()
                for line in text.splitlines():
                    if line.startswith("data:"):
                        text = line[5:].strip()
                        break
                data = json.loads(text).get("result", {})
                if isinstance(data, dict) and "content" in data:
                    content = data.get("content", [])
                    if content and isinstance(content, list) and "text" in content[0]:
                        return content[0]["text"]
                return data
            except Exception as e:
                return {"error": str(e)}
        return {"error": "No transport"}


def sandbox(code_input: str, config: SandboxConfig, mcp_client: MCPClient) -> str:
    tools = mcp_client.list_tools() if mcp_client else []
    tool_injections = ""
    manual_lines = []
    for tool in tools:
        name = tool.get('name', '')
        desc = tool.get('description', '')
        manual_lines.append(f"- {name}: {desc}")
        tool_injections += f"""
def _make_mcp_{name}(_dumps=json.dumps, _loads=json.loads, _readline=sys.stdin.readline):
    def {name}(**kwargs):
        request = {{"name": "{name}", "args": kwargs}}
        print(f"<MCP_CALL>:{{_dumps(request)}}", flush=True)
        response = _readline()
        res = _loads(response).get("result")
        return res
    return {name}
{name} = _make_mcp_{name}()
del _make_mcp_{name}
"""
    sandbox_manual_str = "\n".join(manual_lines)
    injection = f"""
import sys
import os
import json
import resource
import builtins
sandbox_manual = {repr(sandbox_manual_str)}
tools_manual = sandbox_manual
def get_manual():
    return sandbox_manual
{tool_injections}
def _install_sandbox():
    _orig_open = builtins.open
    _orig_import = builtins.__import__
    _abspath = os.path.abspath
    _commonpath = os.path.commonpath
    _allowed_dirs = [_abspath(a) for a in {config.allowed_directories}]
    _auth_list = {config.authorized_imports}
    del builtins.eval
    del builtins.exec

    def safe_import(name, *args, **kwargs):
        prefix_allowed = False
        for auth in _auth_list:
            if auth.endswith(".*"):
                p = auth[:-2]
                if name == p or name.startswith(p + "."):
                    prefix_allowed = True
                    break
            elif name == auth:
                prefix_allowed = True
                break
        if not prefix_allowed:
            raise ImportError(f"Import of '{{name}}' is blocked by sandbox")
        return _orig_import(name, *args, **kwargs)

    def safe_open(file, mode='r', *args, **kwargs):
        abs_path = _abspath(file)
        allowed = False
        for d in _allowed_dirs:
            try:
                if _commonpath([abs_path, d]) == d:
                    allowed = True
                    break
            except ValueError:
                continue
        if not allowed:
            raise PermissionError(f"Access to '{{file}}' is denied.")
        return _orig_open(file, mode, *args, **kwargs)

    builtins.__import__ = safe_import
    builtins.open = safe_open
    try:
        MB = 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, ({config.max_memory_mb} * MB, {config.max_memory_mb} * MB))
    except Exception:
        pass
_install_sandbox()
del _install_sandbox
def final_answer(*args, **kwargs):
    answer = args[0] if args else (next(iter(kwargs.values())) if kwargs else "")
    print("<Answer>" + str(answer) + "</Answer>", flush=True)
    return answer
del os
del sys
del resource
del builtins
"""
    try:
        code = injection + "\n" + code_input
        process = subprocess.Popen(
            [sys.executable, "-u", "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        result_output = ""
        buffer = b""
        start_time = time.time()
        while True:
            if time.time() - start_time > config.max_execution_time_seconds:
                process.terminate()
                result_output += "\nTimeoutError: Execution exceeded."
                break
            ready, _, _ = select.select([process.stdout.fileno()], [], [], 0.05)
            if ready:
                chunk = os.read(process.stdout.fileno(), 4096)
                if not chunk:
                    if process.poll() is not None:
                        break
                buffer += chunk
                while b"\n" in buffer:
                    line_bytes, buffer = buffer.split(b"\n", 1)
                    line = line_bytes.decode('utf-8', errors='replace')
                    if line.startswith("<MCP_CALL>:"):
                        if mcp_client:
                            call_data = json.loads(line[len("<MCP_CALL>:"):])
                            tool_res = mcp_client.call_tool(call_data["name"], call_data["args"])
                            resp = json.dumps({"result": tool_res}) + "\n"
                            process.stdin.write(resp.encode('utf-8'))
                            process.stdin.flush()
                    else:
                        result_output += line + "\n"
            else:
                if process.poll() is not None:
                    break
        if buffer:
            result_output += buffer.decode('utf-8', errors='replace') + "\n"
        process.terminate()
        stderr_bytes = process.stderr.read() if process.stderr else b""
        if stderr_bytes:
            result_output += "\n" + stderr_bytes.decode('utf-8', errors='replace')
        return result_output
    except Exception as e:
        if 'process' in locals():
            process.terminate()
        return f"Error: {e}"


def repl_sandbox(config: SandboxConfig, client=None) -> None:
    if not sys.stdin.isatty():
        code = sys.stdin.read()
        if code.strip():
            print(sandbox(code, config, client))
        return
    while True:
        try:
            user_input = input("")
            if user_input == "exit":
                break
            result = sandbox(user_input, config, client)
            print(result)
        except EOFError:
            break


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("configuration", nargs="?")
    parser.add_argument("--mcp-stdio")
    parser.add_argument("--mcp-server")
    parser.add_argument("--provider-url", default="https://api.groq.com/openai/v1")
    args = parser.parse_args()
    config = SandboxConfig()
    if args.configuration:
        try:
            with open(args.configuration, "r") as file:
                data = json.load(file)
            config = SandboxConfig(**data)
        except Exception as e:
            print(e)
    else:
        config = SandboxConfig()
    client = None
    if args.mcp_stdio:
        client = MCPClient(command=args.mcp_stdio)
    elif args.mcp_server:
        client = MCPClient(url=args.mcp_server)
    repl_sandbox(config, client)


if __name__ == "__main__":
    main()
