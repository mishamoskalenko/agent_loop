## Demo

![Agent Loop Terminal Demo — SWE-bench Verified (pydata__xarray-4629)](docs/demo.gif)

*Real 7-step autonomous trace (`benchmark/solution_1_qwen3.8-27b.json`) solving `pydata__xarray-4629` via custom MCP Docker tools and AST sandbox. Full 5-model benchmark & prompt-ablation study: [`BENCHMARK_REPORT.md`](BENCHMARK_REPORT.md).*

## Description

**Agent Loop** is a custom agentic framework that autonomously solves coding tasks.

The agent formulates programmatic hypotheses, writes executable Python code, runs it inside a secure, resource-constrained execution sandbox, interacts with environments via the Model Context Protocol (MCP), and iteratively refines its solution until all tests pass.

The framework supports two distinct operational benchmarks:

* **MBPP:** Algorithmic problem-solving tested against isolated assertion suites.
* **SWE:** Real-world bug fixing in complex open-source codebases running inside isolated Docker containers.

## Instructions

### Installation

Clone the repository and sync dependencies:

```
uv sync
```

Or via Makefile:

```
make install
```

### Environment Setup

Create a `.env` file in the root directory containing your API keys:

```env
GROQ_API_KEY=your_groq_api_key_1,your_groq_api_key_2
OPENROUTER_API_KEY=your_openrouter_api_key_1,your_openrouter_api_key_2
```

*Note: Multiple comma-separated keys per provider enable automatic rotation on rate limits.*

### Execution Modes

#### 1. Interactive Sandbox REPL

Launch the standalone interactive sandbox:

```
uv run sandbox
```

Launch with custom configuration and MCP server over stdio:

```bash
uv run sandbox --mcp-stdio "python mcp_tools_swebench.py" sandbox_template.json
```

#### 2. Running the MBPP Agent

Execute the agent on an MBPP task file:

```
uv run python -m agent_mbpp \
  --task-file cache/mbpp_task.json \
  --output cache/mbpp_solution.json \
  --model-name "qwen/qwen3.8-27b" \
  --provider-url "https://api.groq.com/openai/v1"
```

#### 3. Running the SWE-bench Agent

Execute the agent on a SWE-bench task file:

```
uv run python -m agent_swebench \
  --task-file cache/swebench_task.json \
  --output cache/swebench_solution.json \
  --model-name "qwen/qwen3.8-27b" \
  --provider-url "https://api.groq.com/openai/v1"
```

#### 4. Code Quality

Run static analysis:

```
make lint
```

## Resources

* **SWE-bench:** (https://www.swebench.com/)
* **Model Context Protocol (MCP):** https://modelcontextprotocol.io/

### AI Usage
AI was used as an assistive tool to design regular expressions for output extraction, refine agent system prompts, draft container shell commands for the MCP server and to draft the README.


## System Architecture

The architecture separates the agent reasoning loop, the sandboxed execution boundary, and external tool execution into independent security and operational layers.

```
┌────────────────────────────────────────────────────────────────────────┐
│                        Agent Orchestrator                              │
│  - Multi-Provider API Client (Groq, OpenRouter) with Key Rotation      │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ LLM Response
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│                         Code Extraction Layer                          │
│  - Regex extraction of ```python``` blocks                             │
│  - Fallback parser: XML (<invoke>), Hermes JSON (<tool_call>), ReAct   │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ Executable Code
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│                       Execution Sandbox Boundary                       │
│  - AST Static Import Allowlist Verification                            │
│  - Restricted Builtins & Sandboxed safe_open() Path Traversal Guard    │
│  - POSIX Resource Envelopes (RLIMIT_AS Memory Limit, Timeout Watchdog) │
│  - Injected Control Functions: final_answer(), get_manual()            │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ Stdio / IPC Tool Requests
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│                        MCP Client & MCP Servers                        │
│  - Dynamic Tool Discovery via tools/list                               │
│  - mcp_tools_mbpp.py (Assertion test runner)                           │
│  - mcp_tools_swebench.py (Docker bridge, Git, Code Search, File Edit)  │
└────────────────────────────────────────────────────────────────────────┘
```

## Agent Loop Explanation

The central loop in `src/agent.py` coordinates the autonomous reasoning cycle:

1. **Prompt Construction & Manual Injection:**
The agent is initialized with a structured system prompt that incorporates the **Sandbox Manual** dynamically generated from the connected MCP server's `tools/list` schema.
2. **Generation:**
The orchestrator sends the conversation history to the configured LLM endpoint via `LLMClient`. Token usage, latency, and retries are recorded per step.
3. **Code Extraction:**
`extract_code()` parses the model output.
4. **Execution in Sandbox:**
The extracted code is passed into `sandbox()`. Tool invocations emit `<MCP_CALL>` markers captured over standard I/O, forwarded to the MCP server, and returned back into the sandboxed process namespace.
5. **Observation Feedback & Context Trimming:**
The stdout, stderr, or tool feedback is returned to the model as an `Observation`. To respect strict cumulative input token limits without losing grounding, the agent maintains the original prompt instructions while applying a sliding window across intermediate steps.
6. **Termination via `final_answer`:**
When the task is verified, the agent executes `final_answer(...)`, passing either the Python function code (MBPP) or the git diff patch (SWE-bench). The sandbox intercepts this call, terminates execution cleanly, and serializes the complete run metadata into `solution.json`.


## Sandbox Design

Running untrusted LLM-generated code requires strict isolation boundaries. The sandbox enforces security using standard Python libraries without third-party frameworks:

* **Import Allowlist:** Code is parsed via `ast.parse` prior to execution.
* **Restricted Builtins:** Dangerous built-in primitives (`eval`, `exec`, `__import__`) are removed from the child namespace to prevent runtime privilege escalation.
* **Filesystem Isolation:** `builtins.open` is overridden with `safe_open()`. Paths are normalized to absolute canonical representations
* **Memory:** Bound using POSIX `resource.setrlimit(resource.RLIMIT_AS, ...)` configured by default to 512 MB.
* **Timeout:** Code execution is supervised by a `select.select` non-blocking loop on process pipes. Exceeding `max_execution_time_seconds` triggers immediate process termination.


## Tool Implementation Details

All tools are implemented as external Model Context Protocol (MCP) servers and exposed to the sandbox as callable Python functions.

### MBPP Tools (`mcp_tools_mbpp.py`)

* `run_tests(code: str, test_list: list) -> dict`: Evaluates candidate algorithmic solutions against assertion lists inside an isolated subprocess, returning execution status and tracebacks.

### SWE-bench Tools (`mcp_tools_swebench.py`)

Tools bridge directly into the running Docker testbed using `docker exec` (or localized repository paths via `TESTBED_PATH`):

* **File System Operations:**
* `read_file(filepath, start_line, end_line)`: Reads specified line intervals formatted with numbered lines.
* `edit_file(filepath, old_str, new_str)`: Performs exact substring replacements.
* `list_files(directory, pattern)`: Recursively lists matching files up to a configured threshold.

* **Code Search Tools:**
* `search_code(pattern, file_pattern)`: Performs grep searches across the repository.
* `search_function_or_class_definition_in_code(name)`: Locates class and function definitions using AST-like regular expressions.
* `find_references(name, filepath, line)`: Finds all symbol usages across the codebase.

* **Execution & Patch Tools:**
* `run_command(command, workdir)`: Executes shell commands in the target directory, returning exit code, stdout, and stderr.
* `run_tests()`: Executes the repository evaluation script (`eval.sh`) inside the container.
* `get_patch()`: Retrieves the current unified git diff (`git -c core.fileMode=false diff`).


## Benchmark Results and Analysis

A comprehensive evaluation comparing **5 models** across **2 providers** on **3 SWE-bench Verified tasks** (`pydata__xarray-4629`, `scikit-learn__scikit-learn-13439`, `django__django-11066`) is documented in `BENCHMARK_REPORT.md`.

### Summary Performance

| Model | Provider | Solved Tasks | Avg Iterations | Avg Input Tokens | Avg Output Tokens |
| --- | --- | --- | --- | --- | --- |
| `qwen/qwen3.8-27b` | Groq | **2 / 3 (66.7%)** | 9.0 | 13,838 | 324 |
| `nvidia/nemotron-3-nano-omni-30b` | OpenRouter | **2 / 3 (66.7%)** | 7.0 | 28,840 | 10,845 |
| `poolside/laguna-s-2.1` | OpenRouter | **2 / 3 (66.7%)** | 8.0 | 22,770 | 1,306 |
| `dots-studio/dots-3-note-preview` | OpenRouter | **1 / 3 (33.3%)** | 7.0 | 27,220 | 1,697 |
| `nvidia/nemotron-3-ultra-550b` | OpenRouter | **0 / 3 (0.0%)** | 30.0 (Exhausted) | 60,456 | 2,537 |
