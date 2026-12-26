# Agent Loop

A custom CodeAct autonomous coding agent built from scratch in Python with custom JSON-RPC 2.0 Model Context Protocol (MCP) servers, a per-turn subprocess execution sandbox, and a multi-LLM SWE-bench Verified evaluation harness.

## Demo

![Agent Loop Terminal Demo — SWE-bench Verified (pydata__xarray-4629)](docs/demo.gif)

*Real 7-step autonomous trace (`benchmark/solution_1_qwen3.8-27b.json`) solving `pydata__xarray-4629` via custom JSON-RPC 2.0 MCP Docker tools inside the isolated Python execution sandbox. Full 5-model pilot benchmark & prompt-ablation study: [`BENCHMARK_REPORT.md`](BENCHMARK_REPORT.md).*

## Overview

**Agent Loop** coordinates an iterative hypothesis-and-execution loop: on each turn, an LLM emits executable Python code that runs inside an isolated child subprocess, invokes external repository/testing tools over custom JSON-RPC 2.0 MCP servers, observes stdout/stderr feedback, and refines its fix until calling `final_answer(...)`.

Two evaluation workflows are implemented:

- **MBPP (`agent_mbpp.py`):** Algorithmic Python problem solving verified against assertion suites (up to 10 iterations, `max_tokens=900`).
- **SWE-bench Verified (`agent_swebench.py`):** End-to-end bug fixing inside task-specific Docker containers (`/testbed`), producing unified `git diff` patches with automatic container lifecycle cleanup on exit, `SIGINT`, and `SIGTERM` (up to 30 iterations, `max_tokens=500`).

## System Architecture

```text
┌──────────────────────────────────────────────────────────────────────────┐
│                  Agent Orchestrator (src/agent.py, src/llm.py)           │
│  - OpenAI-compatible client (Groq, OpenRouter) with rate-limit retries   │
│  - Sliding-window history trimming & 2,500-char observation cap          │
│  - Pydantic per-step & run telemetry (StepMetrics, SolutionOutput)       │
└────────────────────────────────────┬─────────────────────────────────────┘
                                     │ Raw LLM Output
                                     ▼
┌──────────────────────────────────────────────────────────────────────────┐
│                   Code Extraction Layer (src/extraction.py)              │
│  - 5-stage regex fallback cascade: ```python```, <tool_call>python,      │
│    JSON <tool_call>, ReAct (Action/Action Input), XML (<invoke>)         │
└────────────────────────────────────┬─────────────────────────────────────┘
                                     │ Executable Python
                                     ▼
┌──────────────────────────────────────────────────────────────────────────┐
│            Execution Sandbox Boundary (src/sandbox.py, validation.py)    │
│  - Fresh per-turn Python subprocess via subprocess.Popen                 │
│  - Runtime safe_import hook enforcing a 20-entry stdlib allowlist        │
│  - Restricted builtins (eval/exec deleted) & stripped host modules       │
│  - POSIX RLIMIT_AS memory cap (512 MB) & 30s select() timeout watchdog   │
│  - <MCP_CALL> stdio IPC bridge + injected get_manual() / final_answer()  │
└────────────────────────────────────┬─────────────────────────────────────┘
                                     │ JSON-RPC 2.0 (2025-03-26)
                                     ▼
┌──────────────────────────────────────────────────────────────────────────┐
│           Custom MCP Client & Tool Servers (mcp_tools_*.py)              │
│  - Dual transport client: stdio pipes & Streamable HTTP / SSE            │
│  - Dynamic tool discovery via tools/list                                 │
│  - mcp_tools_mbpp.py (1 tool: assertion runner)                          │
│  - mcp_tools_swebench.py (9 Docker-bridged Git/search/edit/test tools)   │
└──────────────────────────────────────────────────────────────────────────┘
```

## Execution Loop & Telemetry

The core loop in `src/agent.py` manages each turn as follows:

1. **Tool Discovery & Prompt Construction:** `MCPClient.list_tools()` queries the connected MCP server (`initialize` → `notifications/initialized` → `tools/list`) so tool wrappers are dynamically exposed as callable Python functions inside the sandbox (`agent_swebench.py` also injects those discovered tool signatures into its system prompt, while `agent_mbpp.py` uses a focused single-tool prompt).
2. **Generation & Retry Handling (`src/llm.py`):** `LLMClient` calls Groq or OpenRouter via the OpenAI-compatible API with automatic retries and backoff on HTTP `429` rate limits (`max_retries=3`).
3. **Multi-Format Code Extraction (`src/extraction.py`):** Extracts ```` ```python ``` ```` blocks first, falling back sequentially to `<tool_call>python`, JSON `<tool_call>`, ReAct `Action`/`Action Input`, and XML `<invoke><parameter>` payloads translated into Python calls.
4. **Sandboxed Execution & Tool IPC (`src/sandbox.py`):** Runs extracted code in a fresh child subprocess. Generated tool wrapper functions emit `<MCP_CALL>:{...}` markers on `stdout`; the parent `select.select` loop intercepts each call, forwards it via `MCPClient.call_tool()`, and returns the JSON result on child `stdin`.
5. **Context Bounding & Structured Logging:** Observations are truncated to `2,500` characters, and conversation history uses sliding-window trimming (`messages[:2] + messages[-4:]` once exceeding 6 messages) to retain the system/task prompts plus the latest two interaction turns. Every turn is recorded with Pydantic (`StepMetrics`) and serialized into `SolutionOutput`.
6. **Termination:** Calling `final_answer(...)` prints `<Answer>...</Answer>`, stopping the loop and writing the final code or `git diff` patch to JSON.

## Sandbox Isolation Design

Untrusted LLM-generated Python is executed in a constrained per-turn child process using Python's standard library (`src/sandbox.py`, `src/validation.py`):

- **Per-Turn Subprocess Boundary:** Each turn launches a fresh `subprocess.Popen([sys.executable, "-u", "-c", ...])` process rather than running `exec()` in the host interpreter.
- **Runtime Import Allowlist (`safe_import`):** Replaces `builtins.__import__` with a runtime allowlist hook permitting only **20 entries** defined in `SandboxConfig.authorized_imports` (`math`, `math.*`, `collections`, `collections.*`, `itertools`, `re`, `json`, `typing`, `typing.*`, `functools`, `operator`, `heapq`, `bisect`, `copy`, `string`, `random`, `datetime`, `datetime.*`, `array`, `cmath`). All other imports (such as `os`, `sys`, `subprocess`, or `socket`) raise `ImportError`.
- **Restricted Builtins & Namespace Stripping:** Removes `eval` and `exec` from `builtins`, overrides `builtins.open` with directory-scoped `safe_open`, binds original hooks inside function closures rather than child globals, and deletes `os`, `sys`, `resource`, and `builtins` from the child global namespace before running model code so repository interactions go through explicit MCP tool calls rather than direct host filesystem calls.
- **Memory Cap:** Enforces a virtual memory limit via POSIX `resource.setrlimit(resource.RLIMIT_AS, ...)` defaulting to **512 MB** (`max_memory_mb=512`).
- **Timeout Watchdog:** Supervises child `stdout` in a non-blocking `select.select` loop and terminates the process if execution exceeds **30 seconds** (`max_execution_time_seconds=30`).

*Note: `resource.setrlimit` and `select.select` on subprocess pipes target POSIX environments (Linux/macOS).*

## Custom MCP Client & Tool Servers

`MCPClient` (`src/sandbox.py`) implements JSON-RPC 2.0 (`protocolVersion: "2025-03-26"`) from scratch over both **`stdio`** (`--mcp-stdio`) and **Streamable HTTP / SSE** (`--mcp-server`, handling `mcp-session-id` headers and `data:` SSE frames).

### MBPP Server (`mcp_tools_mbpp.py` — 1 Tool)

- `run_tests(code: str, test_list: list) -> dict`: Runs the candidate function and assertion suite in an isolated Python subprocess (10s timeout) and returns pass/fail status with captured stdout/stderr.

### SWE-bench Server (`mcp_tools_swebench.py` — 9 Docker-Bridged Tools)

Bridges calls into the running SWE-bench container via `docker exec -w <workdir> <CONTAINER_ID>` (60s per-command timeout, or local `TESTBED_PATH` when running outside Docker):

- **File Operations:**
  - `read_file(filepath, start_line=1, end_line=200)`: Reads numbered line slices (output capped at 3,000 chars).
  - `edit_file(filepath, old_str, new_str)`: Performs exact first-occurrence substring replacement via `sys.argv`.
  - `list_files(directory=".", pattern="*")`: Recursively globs files (capped at 200 entries / 3,000 chars).
- **Code Search:**
  - `search_code(pattern, file_pattern="*.py")`: Runs `git grep -n` across the repository.
  - `search_function_or_class_definition_in_code(name)`: Locates `def`/`class` definitions via `git grep -n -E`.
  - `find_references(name, filepath="", line=0)`: Searches symbol occurrences across the repository via `git grep`.
- **Execution & Diff:**
  - `run_command(command, workdir="")`: Executes a shell command (`bash -c`) inside the container.
  - `run_tests()`: Executes `eval.sh` (`/testbed/eval.sh` or `/eval.sh`), falling back to `pytest`.
  - `get_patch()`: Returns `git -c core.fileMode=false diff`.

## Pilot Benchmark Results (`N = 3` SWE-bench Verified Tasks)

A small reproducible pilot evaluation (**15 runs total**: **5 models** across **2 providers** on **3 SWE-bench Verified tasks** — `pydata__xarray-4629`, `scikit-learn__scikit-learn-13439`, and `django__django-11066`) is documented in [`BENCHMARK_REPORT.md`](BENCHMARK_REPORT.md), along with latency measurements, exploration/submission-discipline metrics, and a prompt-ablation study on negative constraint priming.

| Model | Provider | Solved (N=3) | Avg. Solve Iterations | Avg. Input Tokens | Avg. Output Tokens |
| --- | --- | --- | --- | --- | --- |
| `qwen/qwen3.8-27b` | Groq | **2 / 3 (66.7%)** | 9.0 | 13,838 | 324 |
| `nvidia/nemotron-3-nano-omni-30b` | OpenRouter | **2 / 3 (66.7%)** | 7.0 | 28,840 | 10,845 |
| `poolside/laguna-s-2.1` | OpenRouter | **2 / 3 (66.7%)** | 8.0 | 22,770 | 1,306 |
| `dots-studio/dots-3-note-preview` | OpenRouter | **1 / 3 (33.3%)** | 7.0 | 27,220 | 1,697 |
| `nvidia/nemotron-3-ultra-550b` | OpenRouter | **0 / 3 (0.0%)** | — (30.0 cap) | 60,456 | 2,537 |

*Because this pilot covers `N = 3` tasks, results illustrate qualitative failure modes (reasoning token overhead, XML format bleed, and submission-loop exhaustion) rather than statistically generalizable leaderboard rankings. Note: `benchmark/solution_3_poolside-laguna-s-2-1.json` was overwritten by a duplicate of `solution_2` during trace archival (see `BENCHMARK_REPORT.md`); all other 14 distinct task/model JSON traces are archived verbatim.*

## Getting Started

### Prerequisites

- Python `>= 3.10` and [`uv`](https://docs.astral.sh/uv/)
- POSIX OS (Linux/macOS) for `resource.setrlimit` and `select.select` subprocess pipe monitoring
- Docker (required for SWE-bench Verified runs)

### Installation

```bash
uv sync
# or
make install
```

### Environment Configuration

Copy `.env.example` to `.env` and add API credentials for the provider you plan to use:

```env
GROQ_API_KEY=your_groq_api_key
OPENROUTER_API_KEY=your_openrouter_api_key
```

### Running the Framework

#### 1. Standalone Interactive Sandbox REPL

```bash
# Default sandbox configuration
uv run sandbox

# With a local stdio MCP server (optional JSON config matching SandboxConfig fields)
uv run sandbox --mcp-stdio "python3 mcp_tools_swebench.py"

# With an HTTP/SSE MCP server
uv run sandbox --mcp-server "http://localhost:8000/mcp"
```

#### 2. MBPP Agent

```bash
uv run python -m agent_mbpp \
  --task-file cache/mbpp_task_example.json \
  --output cache/mbpp_solution.json \
  --model-name "qwen/qwen3.8-27b" \
  --provider-url "https://api.groq.com/openai/v1"
```

#### 3. SWE-bench Verified Agent

```bash
uv run python -m agent_swebench \
  --task-file benchmark/task_1.json \
  --output cache/swebench_solution.json \
  --model-name "qwen/qwen3.8-27b" \
  --provider-url "https://api.groq.com/openai/v1"
```

#### 4. Linting, Type Checking & Tests

```bash
make lint
make test
```

## Resources

- **SWE-bench:** https://www.swebench.com/
- **Model Context Protocol (MCP):** https://modelcontextprotocol.io/

### AI Usage

AI tools were used as an assistant during development for drafting regex fallback extraction patterns, iterating on system prompts, drafting Docker shell commands for MCP tools, and drafting documentation.
