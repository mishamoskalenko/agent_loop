import argparse
import json
import os
import signal
import subprocess
import sys
from typing import Optional
from src.validation import SWEBenchTaskInput
from src.sandbox import MCPClient
from src.agent import agent


container_to_cleanup: Optional[str] = None


def start_docker_container(raw_image: str) -> str:
    global container_to_cleanup
    image = raw_image.strip()
    if not image.startswith("docker.io/"):
        image = f"docker.io/{image}"
    if subprocess.run(["docker", "image", "inspect", image], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
        print(f"Pulling {image} from Docker Hub", file=sys.stderr)
        subprocess.run(["docker", "pull", image], check=True)
    result = subprocess.run(
        ["docker", "run", "-d", "--workdir", "/testbed", image, "tail", "-f", "/dev/null"],
        capture_output=True, text=True, check=True
    )
    container_to_cleanup = result.stdout.strip().splitlines()[-1].strip()
    print("Container running", file=sys.stderr)
    return container_to_cleanup


def cleanup_container() -> None:
    global container_to_cleanup
    if container_to_cleanup:
        print("\nCleaning up container", file=sys.stderr)
        subprocess.run(["docker", "rm", "-f", container_to_cleanup], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        container_to_cleanup = None


def signal_handler(signum: int, frame: object) -> None:
    cleanup_container()
    sys.exit(1)


def agent_swebench() -> None:
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-file", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--model-name", default="qwen/qwen3.8-27b")
    parser.add_argument("--provider-url", default="https://api.groq.com/openai/v1")
    args = parser.parse_args()
    with open(args.task_file, "r") as file:
        data = json.load(file)
        task = SWEBenchTaskInput(**data)
    container_id = start_docker_container(task.docker_image)
    try:
        subprocess.run([
            "docker", "exec", "-i", container_id,
            "bash", "-c", "cat > /testbed/eval.sh && chmod +x /testbed/eval.sh"
        ], input=task.eval_script, text=True, check=True)
        mcp_env = {**os.environ, "CONTAINER_ID": container_id}
        with MCPClient([sys.executable, "mcp_tools_swebench.py"], env=mcp_env) as mcp_client:
            tools = mcp_client.list_tools()
            tools_docs = ""
            for i, t in enumerate(tools, start=1):
                tools_docs += f"{i}. `{t['name']}`: {t['description']}\n"
            system_prompt = (
                "You are an expert autonomous software engineer fixing a bug in a repository at `/testbed`.\n"
                "You CANNOT use XML, JSON, or <tool_call> tags. "
                "Your only way to interact is by writing Python code inside ```python ``` blocks.\n\n"
                "AVAILABLE FUNCTIONS IN YOUR ENVIRONMENT:\n"
                f"{tools_docs}"
                "10. `final_answer(patch_str)`: Call this with the git diff string when the bug is verified and resolved.\n\n"
                "EXAMPLE RESPONSE:\n"
                "```python\n"
                "# Always print tool outputs to inspect the results\n"
                "result = search_code(pattern='def my_func')\n"
                "print(result)\n"
                "```\n\n"
                "RULES:\n"
                "1. Output exactly ONE ```python ``` code block per turn.\n"
                "2. Always use KEYWORD arguments (e.g. read_file(filepath='/testbed/sympy/core.py', start_line=1, end_line=50)).\n"
                "3. Do NOT search outside `/testbed`. The codebase is located directly at `/testbed`.\n"
                "4. ALWAYS print tool calls (e.g. `print(read_file(...))` or `res = search_code(...); print(res)`), "
                "otherwise the observation will be completely empty.\n"
                "5. Do NOT create custom test scripts or write inline files via bash "
                "(avoid `cat << EOF`, `printf`, or nested quotes in `run_command`).\n"
                "6. Once the fix is applied with `edit_file`, check the diff with `p = get_patch()`. "
                "If tests pass OR if test dependencies are missing, do not waste iterations: "
                "verify the diff and call `final_answer(p)` immediately.\n"
                "7. ACTION OVER ANALYSIS: If you understand the bug, call `edit_file` immediately. "
                "Do NOT read the same file more than twice without making an edit.\n"
                "8. SUBMISSION OVER TESTING: Once `get_patch()` shows the desired fix: "
                "if `run_tests()` succeeds OR if tests fail due to missing environment/command not found, "
                "DO NOT explore further. Call `final_answer(p)` IMMEDIATELY."
            )
            user_prompt = (
                f"Repository: {task.repo}\n"
                f"Instance ID: {task.instance_id}\n"
                f"Problem Statement:\n{task.problem_statement}\n"
                f"Hints: {task.hints_text or 'None'}"
            )
            solution = agent(
                model_name=args.model_name,
                user_prompt=user_prompt,
                system_prompt=system_prompt,
                iteration=30,
                provider_url=args.provider_url,
                mcp_client=mcp_client,
                task_id=task.instance_id,
                benchmark="swebench",
                max_tokens=500
            )
        with open(args.output, "w") as file:
            file.write(solution.model_dump_json(indent=4))

    finally:
        cleanup_container()


if __name__ == "__main__":
    agent_swebench()
