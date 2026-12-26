import argparse
import json
import sys
from src.validation import MBPPTaskInput
from src.sandbox import MCPClient
from src.agent import agent


def agent_mbpp() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-file", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--model-name", default="qwen/qwen3.8-27b")
    # https://api.groq.com/openai/v1  https://openrouter.ai/api/v1
    parser.add_argument("--provider-url", default="https://api.groq.com/openai/v1")
    args = parser.parse_args()
    with open(args.task_file, "r") as file:
        data = json.load(file)
        task = MBPPTaskInput(**data)
    system_prompt = (
        "You are an expert Python algorithmic agent. Your task is to write working Python code.\n"
        "You CANNOT use XML, JSON, or <tool_call> tags. Your only way to interact is by writing Python code inside ```python ``` blocks.\n\n"
        "AVAILABLE FUNCTIONS IN YOUR ENVIRONMENT:\n"
        "1. `run_tests(code: str, test_list: list)`: Executes your code against the tests.\n"
        "2. `final_answer(answer_string: str)`: Submits your final passing code.\n\n"
        "EXAMPLE RESPONSE:\n"
        "```python\n"
        "def my_func(x):\n"
        "    return x\n"
        "\n"
        "# Test the code first\n"
        "res = run_tests(code='def my_func(x): return x', test_list=['assert my_func(1) == 1'])\n"
        "print(res)\n"
        "if res.get('success'):\n"
        "    final_answer('def my_func(x): return x')\n"
        "```\n"
    )
    user_prompt = (
        f"Task Description: {task.task_definition}\n"
        f"Function Signature: {task.function_definition}\n"
        f"Tests: {task.test_list}\n\n"
    )
    with MCPClient([sys.executable, "mcp_tools_mbpp.py"]) as mcp_client:
        solution = agent(
            model_name=args.model_name,
            user_prompt=user_prompt,
            system_prompt=system_prompt,
            iteration=10,
            provider_url=args.provider_url,
            mcp_client=mcp_client,
            task_id=task.task_id,
            benchmark="mbpp",
            max_tokens=900
        )
    with open(args.output, "w") as file:
        file.write(solution.model_dump_json(indent=4))
    print(solution)


if __name__ == "__main__":
    agent_mbpp()
