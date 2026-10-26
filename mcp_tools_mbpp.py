import sys
import json
import subprocess


def run_tests(code: str, test_list: list) -> dict:
    full_code = code + "\n" + "\n".join(test_list)
    try:
        result = subprocess.run(
            [sys.executable, "-c", full_code],
            capture_output=True,
            text=True,
            timeout=10
        )
        if result.returncode == 0:
            return {"success": True, "output": result.stdout}
        else:
            return {"success": False, "output": result.stderr}
    except subprocess.TimeoutExpired:
        return {"success": False, "output": "Tests timed out."}
    except Exception as e:
        return {"success": False, "output": f"Error executing tests: {str(e)}"}


def mcp_mbpp():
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
                            "name": "mbpp-tools",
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
                        "tools": [{
                            "name": "run_tests",
                            "description": "Run a candidate solution against the given tests. Arguments required: 'code' and 'test_list'."
                        }]
                    }
                }
                print(json.dumps(response), flush=True)
            elif method == "tools/call":
                params = request.get("params", {})
                args = params.get("arguments", {})
                test_result = run_tests(
                    code=args.get("code", ""),
                    test_list=args.get("test_list", [])
                )
                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": json.dumps(test_result)
                }
                print(json.dumps(response), flush=True)
        except Exception as e:
            print(json.dumps({"error": str(e)}), flush=True)


if __name__ == "__main__":
    mcp_mbpp()
