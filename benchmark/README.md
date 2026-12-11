# Benchmark: does Ultimafy-Graph help?

This harness asks the same code questions in up to six setups, then grades every answer blind against facts checked in the source. It measures accuracy, tool calls, tokens, cost and time.

| Setup | What the agent has |
|---|---|
| **A** plain agent | The repo and standard tools. No indexes, no skill. |
| **B** engines only | CodeGraph and Graphify, set up the way their own installers do it: CodeGraph MCP server and prompt hook, Graphify's `CLAUDE.md` section and hooks. |
| **C** engines + skill (auto) | B plus this skill in `.claude/skills/`, left to load itself. |
| **D** engines + skill (invoked) | Same as C, but every question starts with `/ultimafy-graph`. |
| **E** standalone skill (auto) | The repo plus this skill only, left to load itself. No CodeGraph, no Graphify; the skill's own index (`ug.py`) is pre-built, as B's indexes are. |
| **F** standalone skill (invoked) | Same as E, but every question starts with `/ultimafy-graph`. |

Comparing B with C and D isolates what the skill adds beyond the engines. Comparing A and B with E and F tests whether the skill can stand on its own: the target is B's accuracy at A's cost or less.

## Method

- **Repo:** [Hono](https://github.com/honojs/hono) at commit `4768f66`, a TypeScript web framework with 246 source files and 152 test files.
- **Questions** ([questions.json](questions.json)): six common tasks.
  1. Trace a request through the code.
  2. Find callers of a function and the tests to run after changing it.
  3. Is a function safe to delete?
  4. Which tests should I run after a change?
  5. Where is an error thrown, and why?
  6. Which files are riskiest to change? (written for a manager)
- **Grading** ([rubrics.json](rubrics.json)): each question has 4–8 facts verified against the source. A separate model scores each fact 1 or 0 without seeing which setup produced the answer.
- **Isolation:**
  - `--setting-sources project`, so no user-level skills, hooks or `CLAUDE.md` reach any setup.
  - An explicit MCP config for each setup.
  - Read-only tools only.
  - No subagents, so every tool call is counted.
  - A $3 cap per run.
- **Citations:** every `path:line` in each answer is checked: the file must exist and the lines must be in range.

## Results (2026-12-11, standalone skill)

Agent model: Claude Sonnet 5.5. Grader: Claude Opus 5.5. 2 runs per question per setup, 12 runs per setup. A and B were re-run the same day, so all four setups share conditions.

| Setup | Score | Tool calls | Input tokens | Cost/run | Time/run | Citations valid | Skill loaded |
|---|---|---|---|---|---|---|---|
| A plain agent | 85% | 4.2 | 101k | $0.064 | 13s | 95% (97/102) | – |
| B engines only | 90% | 3.0 | 117k | $0.093 | 15s | 98% (125/128) | – |
| E standalone skill (auto) | 95% | 2.8 | 102k | $0.065 | 11s | 100% (98/98) | 8/12 |
| F standalone skill (invoked) | 96% | 2.4 | 91k | $0.066 | 11s | 100% (120/120) | 12/12 |

| Question | A plain agent | B engines only | E standalone (auto) | F standalone (invoked) |
|---|---|---|---|---|
| 1 trace | 100% | 100% | 100% | 100% |
| 2 callers + tests | 100% | 100% | 100% | 100% |
| 3 safe to delete? | 75% | 75% | 100% | 100% |
| 4 tests to run | 86% | 100% | 100% | 100% |
| 5 error | 80% | 80% | 80% | 90% |
| 6 riskiest files | 67% | 83% | 92% | 83% |

**Findings**
- **The standalone skill scored highest without the engines:** 95–96%, against 90% for CodeGraph + Graphify and 85% for the plain agent. That's at about the plain agent's cost ($0.065 vs $0.064 per run) and about 30% below the engines ($0.093). Invoked, it used the fewest input tokens (91k) and tool calls (2.4).
- **The gain comes from two questions.** "Is it safe to delete?": A and B missed the `package.json` `./utils/*` wildcard export in all 4 of their runs (75%); E and F reported it in all 4 (100%). "Riskiest files": 67% (A) and 83% (B), against 92% (E) and 83% (F). The other four questions were tied or within one rubric item.
- **It now loads by itself.** 8 of 12 runs, against 0 of 12 for v1.0.1. The 4 misses were the trace and error questions, where the agent went straight to search and reads.
- **Every citation resolved** in E and F (218 of 218).
- **Weak spots:** question 5 (all setups mostly forgot to state the fix), and question 6, where E/F twice ranked `src/utils/html.ts` (most transitive dependents) above `src/types.ts` (most direct importers).

**Answer-key correction.** Question 6's rubric said `src/types.ts` and `src/context.ts` had ~59 and ~50 importers. A path resolver written separately from `ug.py` counts 49 and 39 non-test files in `src/`; the old numbers came from a text search that also matched same-named files elsewhere (`src/jsx/context.ts`, `src/client/types.ts`). The rubric was corrected and question 6 re-graded for every setup. Before the correction the overall scores were A 83%, B 90%, E 95%, F 96% (only A changed). The v1.0.1 results below were graded with the old counts.

**Limits:** one repo, one model, two runs per question, short single questions. One rubric item moves a question's score by 12–25%, so the E/F lead over B rests mainly on questions 3 and 6. Agent spend for this round was $3.46, plus one grader call per run.

## Results (2026-12-10, skill v1.0.1)

These results predate setups E and F. They measure v1.0.1, when the skill was a protocol wrapper around CodeGraph and Graphify; setups C and D now use the current standalone skill.

Agent model: Claude Sonnet 5.5. Grader: Claude Opus 5.5. 2 runs per question per setup, 12 runs per setup. Setup C used the skill's original description.

| Setup | Score | Tool calls | Input tokens | Cost/run | Time/run | Skill loaded |
|---|---|---|---|---|---|---|
| A plain agent | 82% | 4.2 | 112k | $0.07 | 13s | – |
| B engines only | 91% | 3.2 | 122k | $0.08 | 14s | – |
| C engines + skill (auto) | 93% | 3.8 | 135k | $0.09 | 16s | 0/12 |
| D engines + skill (invoked) | 93% | 2.9 | 143k | $0.11 | 18s | 12/12 |

**Findings**
- **The engines help.** Most of the gain came on "which files are riskiest?" (50% → 92%), where `graphify query` surfaced the most-depended-on files. "Is it safe to delete?" also improved (75% → 100%). Without indexes the agent missed the `package.json` `./utils/*` export that makes the function public API.
- **The skill did not load by itself.** With the original description it loaded 0 times in 12, so C is effectively B.
- **When invoked, the skill changed how answers look, not how accurate they are.** D added confidence labels, the two-check rule and fewer tool calls, but scored about the same as B (93% vs 91%, within noise) and cost about 35% more per question, mostly from loading the skill's instructions.
- **Citations were already accurate in every setup.** Almost every unresolved citation was a shortened path such as `node.ts:38`, which two files could match. There was one real typo in 48 answers.
- **Every setup was weakest at finding tests reached indirectly** (question 4, 64–86%).

**Getting the skill to load** (setup C, 12 runs each):

| Skill description | Loaded |
|---|---|
| Original (abstract summary) | 0/12 |
| Rewritten around concrete triggers (now shipped) | 3/12 |
| Same, plus "load it first, before searching" | 2/12 |
| Rewritten, plus one line in the project's `CLAUDE.md` (`setup.sh --claude-md-pointer`) | 7/12 |

The engines' hooks are the main competition. CodeGraph pastes related source into the conversation before the agent starts, and Graphify's hook says "MANDATORY: run graphify query" before any search. In the 7 runs where the skill loaded, the score was 90% at $0.111 per run. The same questions in setup B scored 98% at $0.085.

**Limits:** one repo, one model, two runs per question, and short single questions. A difference of one rubric item moves a question's score by 12–25%. The skill's main claims are about long investigations and written deliverables (PR triage, risk briefs, audits), which these questions do not cover.

## Run it yourself

Needs `git`, `claude` (Claude Code) and Python 3. Setups B, C and D also need `codegraph` and `graphify` on your PATH; without them `setup.sh` builds only A and E.

```bash
bash benchmark/setup.sh                  # clone Hono at the pinned commit; build setups A, B, C, E (add --claude-md-pointer to test that variant)
bash benchmark/run.sh 1 ABEF             # round 1: plain, engines, standalone skill auto + invoked (24 runs)
bash benchmark/run.sh 2 ABEF             # round 2
bash benchmark/run.sh 1 CD               # optional: the skill on top of the engines
python3 -I benchmark/analyze.py          # per-run metrics -> benchmark/work/runs.json
python3 -I benchmark/grade.py            # blind grading   -> benchmark/work/grades.json
python3 -I benchmark/summarize.py        # Markdown tables
```

- **Shell access:** the agent gets no general shell. `run.sh` allows only read-only commands: `ug.py` at the setup's own path, `graphify query/path/explain`, `codegraph explore`, `git log/show/diff/ls-files/blame`, and `grep`, `head`, `tail`, `wc`, `sort`, `uniq`, `cut`, `ls`, `cat`, `echo`, `sed -n`. Everything else is refused, including redirects to files, `sort -o`, `uniq in out`, `python3 -c` and shell loops. File edits, web access and subagents are off as well. The results published above (2026-12-11) were recorded before this change, with unrestricted Bash, in a throwaway clone of Hono. In those runs the agents made 46 shell calls. Under the new rules, 10 of them would be refused, because they use a `for` loop or `$(...)`. All 10 were in setups A and B on q6, and none were in E or F.
- **Where things go:** everything is written to `benchmark/work/`, which is gitignored. Set `BENCH_WORK` to use another folder.
- **Changing models:** `BENCH_MODEL` sets the agent model and `BENCH_GRADER_MODEL` sets the grader.
- **Cost:** in our run each agent run cost about $0.07–$0.13, so two rounds of four setups (48 runs) cost about $4. Grading is extra, at one grader call per run.
- **Testing a change to the skill:** `setup.sh` copies the skill from this repo's `ultimafy-graph/` folder, so rerun it after editing.
- **Index calls** in the tables count CodeGraph MCP/CLI, Graphify CLI and `ug.py` calls; `runs.json` also has `ug_calls` on its own.
- **`cost_ledger.py`:** an optional per-task cost logger with a hash-chained log (`record`, `report`, `verify`). It used to ship inside the skill; it lives here now because it's a measuring tool.
