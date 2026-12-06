# Research Paper Selection — Semester Week 14 (A level)

## Title

Do LLM Agents Execute the Plans They Declare? From Planning-Mode Declaration to Pattern-Specific Execution

## Authors

Subba Reddy Oota, Francisco Herrera, Jordi Cabot Sagrera, Marcos López de Prado, Shadab Khan

## Original Public Release Date

29 September 2026 (arXiv 2609.38108, version 1)

## Paper Link

https://arxiv.org/abs/2609.38108

## Relevance and Technical Contribution

**Problem.** Many agents first write a plan and then act (Plan+ReAct). The paper asks whether agents actually follow the plan they declare, and whether different tasks need different kinds of planning.

**Previous approaches.** Flat ReAct acts step by step from observations with no explicit plan. Plan+ReAct adds a written plan, but the plan is only text given to a generic executor and nothing enforces it.

**Method: Planning-as-Routing.** The LLM declares one of four planning modes: Predefined (full plan first, no replanning), Sequential (one step at a time, the rest of the plan is revised after each observation), Hierarchical (an orchestrator splits the task into subgoals for workers) or Search (several plans are run and a judge picks the best). A deterministic router then sends the task to an executor built for that mode, and a verifier checks that the declared structure was preserved.

**Experiments.** Four benchmarks (ALFWorld 134 tasks, Mind2Web 1,341, WebArena 204, SWE-bench Verified 500) and three open models (DeepSeek-V4-Flash, Qwen3.6-35B-A3B, Gemma-4-26B-A4B-it).

**Results.**
- With Plan+ReAct, the agent keeps the declared plan structure in only about 22–45% of trajectories (the "Plan Declaration-Execution Gap"), and longer plans are kept even less.
- Executors built for a specific pattern raise success strongly: on ALFWorld with DeepSeek-V4 from 0.48 (Plan+ReAct) to 0.92 (Search executor); on SWE-bench Verified from 0.36 to 0.44.
- The best mode depends on the benchmark and the model, and current LLMs do not reliably choose it themselves (Routing@1 is below the best fixed pattern; few-shot examples help only in some cases).
- Plan quality correlates only weakly with task success (|r| ≤ 0.181 on ALFWorld).

**Limitations.** Only four planning patterns; the mode is chosen once per task and cannot change during execution; fixed execution budgets; structural fidelity is not yet evaluated together with cost and recovery.

**Why it matters for my project.** My A-level agent (`src/goal_agent.py`) follows the same idea: the LLM only understands the goal, and the plan (search → estimate → rank → verify) is executed and checked by deterministic code, with explicit state, replanning and stopping conditions. The paper gives experimental evidence that a plan written as text is often not followed, and that enforcing the plan in code makes agents more reliable. My plan is a "Sequential" pattern: the remaining plan is revised after an observation (0 results → budget +10% or a neighbouring district).

## Figure, Algorithm, or Experiment to Explain

**Figure 1 together with Table 5.** Figure 1 shows the three execution conditions: (a) Flat ReAct without a plan, (b) Plan+ReAct where the plan is only a hint to a generic executor, (c) Planning-as-Routing where a router sends the task to a matching executor and a verifier checks the structure. Table 5 compares them end to end. Example row, ALFWorld task success with DeepSeek-V4: Flat ReAct 0.440, Plan+ReAct 0.480, best fixed pattern 0.918 (Search), Routing@1 0.721, Oracle 0.953. I will explain why writing a plan alone adds almost nothing (0.44 → 0.48), why enforcing the right pattern nearly doubles success, and why the gap between Routing@1 and Oracle shows that choosing the mode is still an open problem.