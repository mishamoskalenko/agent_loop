import os
import json
import sys
import subprocess
from typing import List

container_id = os.environ.get("CONTAINER_ID")
testbed_path = os.environ.get("TESTBED_PATH", "/testbed" if container_id else ".")


def _python_bin() -> str:
    return "python3" if container_id else sys.executable


def get_path(filepath: str) -> str:
    if container_id:
        if filepath.startswith("/testbed"):
            return filepath
        else:
            return f"/testbed/{filepath.lstrip('/')}"
    if filepath.rstrip("/") == "/testbed":
        return testbed_path
    rel = filepath[len("/testbed"):].lstrip("/") if filepath.startswith("/testbed") else filepath.lstrip("/")
    return os.path.join(testbed_path, rel)


def run_in_container(command: List[str], workdir: str = "") -> subprocess.CompletedProcess[str]:
    if workdir:
        wd = workdir
    else:
        if container_id:
            wd = "/testbed"
        else:
            wd = testbed_path
    if container_id:
        docker_command = ["docker", "exec", "-w", wd, container_id] + command
        return subprocess.run(docker_command, capture_output=True, text=True, timeout=60)
    else:
        return subprocess.run(command, cwd=wd, capture_output=True, text=True, timeout=60)


def read_file(filepath: str, start_line: int, end_line: int) -> str:
    target_path = get_path(filepath)
    script = """
import sys
path = sys.argv[1]
start_line = int(sys.argv[2])
end_line = int(sys.argv[3])
try:
    with open(path, 'r', encoding='utf-8', errors='ignore') as file:
        lines = file.readlines()
    start = max(0, start_line - 1)
    end = min(len(lines), end_line)
    for i in range(start, end):
        sys.stdout.write(f"{i + 1}: {lines[i]}")
except Exception as e:
    sys.stderr.write(str(e))
    sys.exit(1)
"""
    command = [_python_bin(), "-c", script, target_path, str(start_line), str(end_line)]
    try:
        result = run_in_container(command)
        if result.returncode == 0:
            return result.stdout[:3000]
        return f"Error: {result.stderr[:3000].strip()}"
    except Exception as e:
        return f"Error: {str(e)}"


def edit_file(filepath: str, old_str: str, new_str: str) -> str:
    target_path = get_path(filepath)
    script = """
import sys
path = sys.argv[1]
old_str = sys.argv[2]
new_str = sys.argv[3]
try:
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()
    if old_str not in content:
        sys.stderr.write("Exact string not found")
        sys.exit(1)
    count = content.count(old_str)
    content = content.replace(old_str, new_str, 1)
    with open(path, 'w', encoding='utf-8') as file:
        file.write(content)
    sys.stdout.write(f"Replaced 1 of {count} occurrence(s)")
except Exception as e:
    sys.stderr.write(str(e))
    sys.exit(1)
"""
    command = [_python_bin(), "-c", script, target_path, old_str, new_str]
    try:
        result = run_in_container(command)
        if result.returncode == 0:
            return result.stdout[:3000]
        return f"Error: {result.stderr[:3000].strip()}"
    except Exception as e:
        return f"Error: {str(e)}"


def list_files(directory: str, pattern: str) -> str:
    target_dir = get_path(directory)
    script = """
import glob, os, sys
target_dir = sys.argv[1]
glob_pattern = sys.argv[2]
pattern = os.path.join(target_dir, '**', glob_pattern)
files = glob.glob(pattern, recursive=True)
files = [file for file in files if os.path.isfile(file)]
print('\\n'.join(files[:200]))
"""
    command = [_python_bin(), "-c", script, target_dir, pattern]
    try:
        result = run_in_container(command)
        if result.returncode == 0:
            return result.stdout[:3000]
        return f"Error: {result.stderr[:3000].strip()}"
    except Exception as e:
        return f"Error: {str(e)}"


def search_code(pattern: str, file_pattern: str = "*.py") -> str:
    command = ["git", "grep", "-n", pattern, "--", file_pattern]
    try:
        result = run_in_container(command)
        if result.stdout:
            return result.stdout[:3000]
        else:
            return "No matches found"
    except Exception as e:
        return f"Error: {str(e)}"


def search_function_or_class_definition_in_code(name: str) -> str:
    regex = f"^[ \t]*(def|class)[ \t]+{name}\\b"
    command = ["git", "grep", "-n", "-E", regex]
    try:
        result = run_in_container(command)
        if result.stdout:
            return result.stdout[:3000]
        else:
            return "Definition not found"
    except Exception as e:
        return f"Error: {str(e)}"


def find_references(name: str, filepath: str = "", line: int = 0) -> str:
    return search_code(name)


def run_tests() -> str:
    command = ["bash", "-c", "if [ -f eval.sh ]; then bash eval.sh; elif [ -f /eval.sh ]; then bash /eval.sh; else pytest; fi"]
    try:
        result = run_in_container(command)
        return f"Exit code: {result.returncode}\nStdout: {result.stdout[:3000]}\nStderr: {result.stderr[:3000]}"
    except Exception as e:
        return f"Error: {str(e)}"


def get_patch() -> str:
    command = ["git", "-c", "core.fileMode=false", "diff"]
    try:
        result = run_in_container(command)
        if result.returncode == 0:
            if result.stdout:
                return result.stdout
            else:
                return "No changes"
        return f"Error: {result.stderr}"
    except Exception as e:
        return f"Error: {str(e)}"


def run_command(command: str, workdir: str = "") -> str:
    target_workdir = get_path(workdir) if workdir else ""
    cmd = ["bash", "-c", command]
    try:
        result = run_in_container(cmd, workdir=target_workdir)
        return f"Exit: {result.returncode}\n{result.stdout}\n{result.stderr}"
    except Exception as e:
        return f"Error: {str(e)}"


def mcp_swe() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            method = request.get("method")
            request_id = request.get("id")
            if method == "initialize":
                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {}},
                        "serverInfo": {
                            "name": "swebench-tools",
                            "version": "1.0"
                        }
                    }
                }
                print(json.dumps(response), flush=True)
            elif method == "notifications/initialized":
                continue
            elif method == "tools/list":
                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "tools": [
                            {"name": "read_file", "description": "read_file(filepath: str, start_line: int=1, end_line: int=200) -> str"},
                            {"name": "edit_file", "description": "edit_file(filepath: str, old_str: str, new_str: str) -> str"},
                            {"name": "list_files", "description": "list_files(directory: str='.', pattern: str) -> str"},
                            {"name": "search_code", "description": "search_code(pattern: str, file_pattern: str) -> str"},
                            {
                                "name": "search_function_or_class_definition_in_code",
                                "description": "search_function_or_class_definition_in_code(name: str) -> str",
                            },
                            {"name": "find_references", "description": "find_references(name: str) -> str"},
                            {"name": "run_tests", "description": "run_tests() -> str"},
                            {"name": "get_patch", "description": "get_patch() -> str"},
                            {"name": "run_command", "description": "run_command(command: str, workdir: str='') -> str"}
                        ]
                    }
                }
                print(json.dumps(response), flush=True)
            elif method == "tools/call":
                params = request.get("params", {})
                args = params.get("arguments", {})
                name = params.get("name")
                tool_result = "Unknown tool"
                if name == "read_file":
                    tool_result = read_file(args.get("filepath", ""), int(args.get("start_line", 1)), int(args.get("end_line", 200)))
                elif name == "edit_file":
                    tool_result = edit_file(args.get("filepath", ""), args.get("old_str", ""), args.get("new_str", ""))
                elif name == "list_files":
                    tool_result = list_files(args.get("directory", "."), args.get("pattern", "*"))
                elif name == "search_code":
                    tool_result = search_code(args.get("pattern", ""), args.get("file_pattern", "*.py"))
                elif name == "search_function_or_class_definition_in_code":
                    tool_result = search_function_or_class_definition_in_code(args.get("name", ""))
                elif name == "find_references":
                    tool_result = find_references(args.get("name", ""), args.get("filepath", ""), int(args.get("line", 0)))
                elif name == "run_tests":
                    tool_result = run_tests()
                elif name == "get_patch":
                    tool_result = get_patch()
                elif name == "run_command":
                    tool_result = run_command(args.get("command", ""), args.get("workdir", ""))
                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": tool_result
                }
                print(json.dumps(response), flush=True)
        except Exception as e:
            print(json.dumps({"error": str(e)}), flush=True)


if __name__ == "__main__":
    mcp_swe()
