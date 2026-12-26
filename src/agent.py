import time
from typing import Optional, Union
from src.llm import LLMClient
from src.extraction import extract_code
from src.sandbox import MCPClient, sandbox
from src.validation import SandboxConfig, StepMetrics, SolutionOutput


def agent(model_name: str, system_prompt: str, user_prompt: str, provider_url: str,
          iteration: int, mcp_client: Optional[MCPClient], task_id: Union[int, str],
          benchmark: str, max_tokens: int) -> SolutionOutput:
    client = LLMClient(model_name=model_name, provider_url=provider_url)
    config = SandboxConfig()
    step_metrics = []
    messages = [
        {
            "role": "system",
            "content": system_prompt
        },
        {"role": "user", "content": user_prompt}
    ]
    total_in_tokens = 0
    total_out_tokens = 0
    total_requests = 0
    start_time_global = time.time()
    for step in range(1, iteration + 1):
        if len(messages) > 6:
            messages = messages[:2] + messages[-4:]
        response = client.generate(messages, max_tokens)
        total_requests += 1 + response.get("retries", 0)
        if response.get("error"):
            print(f"{response['error']}")
            break
        content = response["content"]
        print(f"Agent: {content}")
        messages.append({"role": "assistant", "content": content})
        code = extract_code(content)
        if code == "Error":
            observation = "Error: No Python code block found. Please provide code inside ```python ```"
        else:
            observation = sandbox(code, config, mcp_client)
        if len(observation) > 2500:
            observation = observation[:2500]
        step_metric = StepMetrics(
            step=step,
            input_tokens=response["input_tokens"],
            output_tokens=response["output_tokens"],
            request_time_ms=response["request_time_ms"],
            api_url=provider_url,
            model_name=model_name,
            llm_output=content,
            sandbox_input=code,
            sandbox_output=observation,
            retries=response.get("retries", 0)
        )
        step_metrics.append(step_metric)
        print(f"Observation: {observation}")
        total_in_tokens += response["input_tokens"]
        total_out_tokens += response["output_tokens"]
        if "<Answer>" in observation:
            print(f"\nTask solved on step {step}")
            answer_value = observation.split("<Answer>")[1].split("</Answer>")[0]
            return SolutionOutput(
                task_id=str(task_id),
                benchmark=benchmark,
                success=True,
                solution=answer_value,
                iterations=len(step_metrics),
                total_requests=total_requests,
                total_input_tokens=total_in_tokens,
                total_output_tokens=total_out_tokens,
                total_time_seconds=time.time() - start_time_global,
                steps=step_metrics,
                system_prompt=messages[0]["content"]
            )
        messages.append({"role": "user", "content": f"Execution result:\n{observation}"})
    return SolutionOutput(
        task_id=str(task_id),
        benchmark=benchmark,
        success=False,
        solution="",
        iterations=len(step_metrics),
        total_requests=total_requests,
        total_input_tokens=total_in_tokens,
        total_output_tokens=total_out_tokens,
        total_time_seconds=time.time() - start_time_global,
        steps=step_metrics,
        system_prompt=messages[0]["content"]
    )
