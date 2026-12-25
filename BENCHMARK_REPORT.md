## 1. Setup

The purpose of this benchmark is to evaluate the reasoning capabilities, tool invocation compliance, token efficiency, latency, and submission discipline of various LLMs within custom autonomous Code Agent framework. The benchmark compares **5 distinct models** across **2 API providers** (OpenRouter and Groq) on **3 standard SWE-bench Verified tasks**.


Model | Provider 
--- | --- 
`qwen/qwen3.8-27b` | **Groq**
`dots-studio/dots-3-note-preview:free` | **OpenRouter**
`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | **OpenRouter** 
`nvidia/nemotron-3-ultra-550b-a55b:free` | **OpenRouter**
`poolside/laguna-s-2.1:free` | **OpenRouter**


The following 3 tasks were selected because they represent distinct real-world debugging archetypes while keeping evaluation reproducible:

1. **`pydata__xarray-4629` (Data Processing / Reference Bug)**:
* *Problem*: `merge(combine_attrs='override')` in `xarray/core/merge.py` returned an in-memory reference to `variable_attrs[0]` instead of a shallow copy `dict(variable_attrs[0])`.
* *Rationale*: Requires localized inspection of a specific function (`merge_attrs`), but challenges the model with dictionary immutability and test runner configuration.

2. **`scikit-learn__scikit-learn-13439` (Core API Enhancement / Class Method)**:
* *Problem*: The `Pipeline` class in `sklearn/pipeline.py` did not implement the magic method `__len__`, causing slicing like `pipe[:len(pipe)]` to raise an error.
* *Rationale*: Evaluates codebase search in a large repository (locating `class Pipeline`), reading multi-thousand line files, and inserting concise OOP methods without breaking composition logic.

3. **`django__django-11066` (Multi-Database Transaction Routing)**:
* *Problem*: `RenameContentType._rename()` in `django/contrib/contenttypes/management/__init__.py` invoked `.save(update_fields={'model'})` without specifying `using=db`, causing migrations to fail on dynamic database routers.
* *Rationale*: Tests precision. The fix is a single-parameter insertion (`using=db`), but the agent must understand database aliases and avoid over-engineering.



## 2. Results


| Task ID | Model Identifier | Provider | Pass / Fail | Iterations | Total Input Tokens | Total Output Tokens | Wall-Clock Time (s) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **xarray-4629** | `qwen/qwen3.8-27b` | Groq | **PASS** | 7 | 11,876 | 160 | 122.90 |
| **xarray-4629** | `nvidia/nemotron-3-nano-omni-30b` | OpenRouter | **PASS** | 9 | 20,092 | 5,169 | 128.34 |
| **xarray-4629** | `poolside/laguna-s-2.1` | OpenRouter | **PASS** | 8 | 16,050 | 988 | 230.85 |
| **xarray-4629** | `dots-studio/dots-3-note-preview` | OpenRouter | **FAIL** | 6 | 10,030 | 545 | 344.56 |
| **xarray-4629** | `nvidia/nemotron-3-ultra-550b` | OpenRouter | **FAIL** | 30 | 67,803 | 3,895 | 172.88 |
| **sklearn-13439** | `qwen/qwen3.8-27b` | Groq | **FAIL** | 6 | 7,534 | 137 | 362.73 |
| **sklearn-13439** | `dots-studio/dots-3-note-preview` | OpenRouter | **FAIL** | 30 | 58,211 | 3,776 | 448.62 |
| **sklearn-13439** | `nvidia/nemotron-3-nano-omni-30b` | OpenRouter | **FAIL** | 30 | 58,109 | 25,494 | 565.95 |
| **sklearn-13439** | `nvidia/nemotron-3-ultra-550b` | OpenRouter | **FAIL** | 30 | 45,857 | 1,494 | 130.71 |
| **sklearn-13439** | `poolside/laguna-s-2.1` | OpenRouter | **FAIL** | 30 | 37,370 | 2,120 | 635.72 |
| **django-11066** | `qwen/qwen3.8-27b` | Groq | **PASS** | 11 | 22,105 | 676 | 239.01 |
| **django-11066** | `dots-studio/dots-3-note-preview` | OpenRouter | **PASS** | 7 | 13,420 | 769 | 86.77 |
| **django-11066** | `nvidia/nemotron-3-nano-omni-30b` | OpenRouter | **PASS** | 5 | 8,321 | 1,872 | 29.68 |
| **django-11066** | `poolside/laguna-s-2.1` | OpenRouter | **PASS** | 8 | 14,890 | 812 | 195.40 |
| **django-11066** | `nvidia/nemotron-3-ultra-550b` | OpenRouter | **FAIL** | 30 | 67,709 | 2,222 | 323.67 |

### Model Performance Summary

| Model | Success Rate | Avg. Solve Iterations | Avg. Input Tokens | Avg. Output Tokens | Overall Assessment |
| --- | --- | --- | --- | --- | --- |
| **`qwen/qwen3.8-27b`** | **66.7% (2/3)** | 9.0 | 13,838 | 324 | Fastest inference, strict adherence to Python code blocks, minimal token waste. |
| **`nvidia/nemotron-3-nano-omni-30b`** | **66.7% (2/3)** | 7.0 | 28,840 | 10,845 | High solve capability, but uses large reasoning token buffers. |
| **`poolside/laguna-s-2.1`** | **66.7% (2/3)** | 8.0 | 22,770 | 1,306 | Solid code editing, but struggles with XML tag bleeding on complex tasks. |
| **`dots-studio/dots-3-note-preview`** | **33.3% (1/3)** | 7.0 | 27,220 | 1,697 | Frequent syntax breakdown (`<dots_function_call>`), high latency. |
| **`nvidia/nemotron-3-ultra-550b`** | **0.0% (0/3)** | — (30.0) | 60,456 | 2,537 | Catastrophic submission discipline: over-explores, loops, never finishes. |

> **Archive Note:** During trace archival, `benchmark/solution_3_poolside-laguna-s-2-1.json` was inadvertently overwritten by a duplicate of `solution_2_poolside-laguna-s-2-1.json` (`sklearn-13439`). The `poolside/laguna-s-2.1` row for `django-11066` above reflects the original run log; the other 14 distinct task/model JSON traces are preserved verbatim in `benchmark/`.

---

## 3. Provider Reliability & Operational Metrics

Reliability between API endpoints is as critical as reasoning capabilities. The free endpoints exhibited major differences in unthrottled latency and rate-limit behavior across the archived traces (`src/llm.py` measures `request_time_ms` around `chat.completions.create()`, including any `60 s` sleep on HTTP `429`):

| Provider | Unthrottled Step Latency | Throttling / Retry Profile (Archived Traces) | Availability Notes |
| --- | --- | --- | --- |
| **Groq** | **221 ms – 452 ms** *(11 unthrottled steps across 3 tasks)* | **Free-tier HTTP `429` spikes (`60.3 s – 120.5 s` in `request_time_ms`)** on 5 steps; `sklearn-13439` aborted on step 6 after hitting `max_retries=3` (`362.7 s` wall clock). | Sub-second raw token generation when unthrottled, but tight free-tier TPM/RPM limits triggered 60 s retry sleeps on longer runs. *(Note: archived JSONs logged `retries: 0` because an earlier `src/llm.py` omitted `"retries"` from its return dict; fixed in code.)* |
| **OpenRouter** | **420 ms – 134,066 ms** *(median `~5.3 s` across 214 steps)* | High queue variance on `:free` endpoints with intermittent retries and stalls up to `134 s` on single requests. | No strict per-minute abort on these runs, but substantially higher and less predictable tail latency than unthrottled Groq. |

---

## 4. Intermediary Metrics

Raw Pass/Fail rates do not capture whether a model failed due to exploration blindness or bad submission discipline. We analyzed two core intermediary metrics across all traces.

### 4.1 Metric 1: Exploration Efficiency (Step of First Read / Edit of Ground-Truth File)

*Measures how quickly the agent pinpoints and inspects the file that must be modified to solve the problem.*

```
Task: pydata__xarray-4629 (Target: xarray/core/merge.py)
---------------------------------------------------------------------------------
qwen/qwen3.8-27b                  : [Step 2 search] -> [Step 3 read] -> [Step 4 edit]  (High Efficiency)
poolside/laguna-s-2.1             : [Step 1 read]   -> [Step 2 edit]                    (Instant Detection)
nvidia/nemotron-3-ultra-550b       : [Step 2 read]   -> [Never edited]                   (Exploration without action)
dots-studio/dots-3-note-preview   : [Step 4 read]   -> [Never edited]                   (Sluggish)

Task: django__django-11066 (Target: django/contrib/contenttypes/management/__init__.py)
---------------------------------------------------------------------------------
nvidia/nemotron-3-nano-omni-30b   : [Step 1 read]   -> [Step 2 edit]                    (Instant Detection)
qwen/qwen3.8-27b                  : [Step 1 read]   -> [Step 2 edit]                    (Instant Detection)
nvidia/nemotron-3-ultra-550b       : [Step 1 read]   -> [Step 2 edit]                    (Instant Detection)
dots-studio/dots-3-note-preview   : [Step 4 read]   -> [Step 5 edit]                    (Delayed)

```

**Finding:** Models given clear problem statements pinpoint the target file in **Steps 1–3**. Failures are almost never caused by an inability to find the file; they stem from what happens *after* finding it.

### 4.2 Metric 2: Submission Discipline (Iterations Between Patch Verification & `final_answer`)

*Measures whether the model knows when to stop once the fix has been applied and verified.*

| Model | Task | Step Fix Applied | Step Patch Verified | Step `final_answer` Called | Wasted Iterations | Assessment |
| --- | --- | --- | --- | --- | --- | --- |
| `qwen/qwen3.8-27b` | `xarray-4629` | Step 4 | Step 5 | Step 7 | **2 steps** | Excellent (ran tests once, then submitted) |
| `nvidia/nemotron-3-nano-omni` | `django-11066` | Step 2 | Step 3 | Step 5 | **2 steps** | High (recovered from `NameError` on variable `p`) |
| `dots-studio/dots-3-note` | `django-11066` | Step 5 | Step 6 | Step 7 | **1 step** | Optimal (inspected diff and immediately exited) |
| `qwen/qwen3.8-27b` | `django-11066` | Step 2 | Step 3 | Step 11 | **8 steps** | Moderate (got trapped trying to install `pytz` dependencies) |
| `nvidia/nemotron-3-ultra-550b` | `django-11066` | **Step 2** | **Step 3** | **Never (30)** | **27 steps** | **Catastrophic Failure**: perfect fix applied on Step 2, then spent 27 steps reading git logs and test files until exhaustion. |


## 5. Ablation study

I conducted an ablation study evaluating the impact of system prompt constraints on `dots-studio/dots-3-note-preview:free` on task `django__django-11066`.

### 5.1 Experimental Setup

* **Baseline Configuration:** Standard prompt providing tool documentation and workflow guidelines with an illustrative example.
* **Ablated Configuration:** Hardened prompt enforcing explicit negative rules (`NEVER output XML/custom tags`, `NEVER import os/sys`, mandatory keyword arguments, and immediate submission directives).


### 5.2 Before / After Comparison

| Metric | Baseline Prompt (Before) | Strict Prompt (After) | Impact  |
| --- | --- | --- | --- |
| **Task Outcome** | **PASS** (Solved in 7 steps) | **FAIL** (Syntax loop / Stalled) | Regression |
| **Output Syntax** | Valid Python code blocks | XML tags (`<invoke>` / `<parameter>`) | Format bleed |
| **Tool Calling Compliance** | 100% valid Python structure | Malformed multiline parameters | Syntax errors |
| **Error Recovery** | Recovered on Step 2 after import block | Looped on Step 2 with repeated XML error | Self-correction failed |
| **Progress Toward Goal** | Target file located by Step 3 | No repository progress across 3 steps | Blocked |

---

### 5.3 Key Findings

1. **Negative Constraint Priming:** Explicitly instructing the model on forbidden formats (`NEVER output <tool_call> / <invoke>`) primed its attention on XML tokens, causing it to abandon executable Python blocks and regress to its pre-training XML tool-calling structure.
2. **Error Recovery Collapse:** Under the baseline prompt, the model adapted naturally to sandbox feedback (`Unauthorized import` → switched to `list_files`). Under the strict prompt, the model failed to comprehend the resulting syntax errors and repeated identical invalid payloads.
3. **Architecture Takeaway:** Lightweight preview models perform significantly better with positive few-shot demonstrations rather than negative rule enforcement. Robustness is better achieved through extraction sanitization in code rather than restrictive prompting.

## 6. Conclusions

### Recommended Production Model: `qwen/qwen3.8-27b`

* **Selection Rationale**:
* Highest raw execution speed (221–452 ms unthrottled LLM response latency, though free-tier RPM/TPM limits require rate-limit handling on longer runs).
* Strict syntax compliance: consistently outputs clean `python` code blocks with 0% XML format bleed.
* Token efficiency: solved `xarray-4629` in only 160 output tokens and `django-11066` in 676 output tokens (vs 5,000+ for reasoning models).
* Well within the cumulative 300,000 input / 10,000 output token limits.