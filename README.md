# Ultimafy-Graph

**A code index and a set of safety rules for AI coding agents. Nothing to install.**

Ultimafy-Graph is an open-source skill for AI coding agents (Claude Code, Google Antigravity, Cursor, OpenCode, Codex). It ships its own code index, `scripts/ug.py`: one Python file, standard library only. One command tells the agent where something is defined and who calls it. It also lists the tests to run, shows whether the code is public API, and rates how risky a change is. Every answer comes with a file and line number you can check.

No servers, no MCP setup, no packages, no API keys. The index is a SQLite file in your repo (`.ultimafy/index.db`, git-ignored automatically). It refreshes itself on every run, and your code never leaves the machine.

---

## Why

Left alone, a coding agent greps, reads file after file, and still gets the important questions wrong. In our own benchmark the plain agent:

- **called public API "unused".** It missed a `package.json` wildcard export (`"./utils/*"`), and one run said `package.json` didn't export the function at all.
- **missed tests that reach a file indirectly.** "Which tests should I run?" was the weakest question for every setup we tried (64–86%).
- **couldn't rank risky files** with evidence a manager could act on.

`ug.py` answers exactly those questions in one call, and `SKILL.md` adds the rules that stop the rest: two checks before calling anything unused, no invented line numbers, approval before destructive actions.

---

## What one call returns

A real run on [Hono](https://github.com/honojs/hono) at commit `4768f66` (512 files indexed in 0.7 s, then about 0.1 s per query):

```text
$ python3 ug.py getFilePath
== getFilePath
DEF src/utils/filepath.ts:12-30 fn getFilePath (exported) | export const getFilePath = (options: FilePathOptions): string | undefined => {
CALLERS 0 (no call sites in non-test code)
TEST REFS 8 in 1 test files: src/utils/filepath.test.ts
PUBLIC jsr.json:84 ./utils/filepath; package.json:276 ./utils/*
USAGE no references outside its definition and tests: 2 code + 0 text files containing the word were checked; files >1MB, generated and ignored files were not
TESTS run first: src/utils/filepath.test.ts
RISK HIGH: public API (jsr.json:84 ./utils/filepath; package.json:276 ./utils/*)
```

Nothing in the repo calls it, **but deleting it would break downstream users**, because the wildcard export makes it public. The agent gets that answer in one call, with both manifest lines cited.

```text
$ python3 ug.py getPattern
== getPattern
DEF src/utils/url.ts:51-78 fn getPattern (exported) | export const getPattern = (label: string, next?: string): Pattern | null => {
CALLERS 3:
  src/helper/route/index.ts:125 in basePath [E]
  src/router/trie-router/node.ts:38 in Node.insert [E]
  src/utils/mount.ts:29 in getPathPrefixLength [E]
...
TESTS run first: src/helper/route/index.test.ts, src/hono.test.ts, src/router/trie-router/node.test.ts, src/utils/mount.test.ts, src/utils/url.test.ts
TESTS also (imports it indirectly): src/middleware/method-not-allowed/index.test.ts, src/middleware/mount/index.test.ts, src/router/trie-router/router.test.ts
RISK HIGH: public API (jsr.json:99 ./utils/url; package.json:276 ./utils/*); 33 files depend on it; dependents span 10 areas
```

### Checked against the benchmark's answer key

We ran `ug.py` on the structural facts in the [benchmark](benchmark/) rubrics. These are facts checked against the Hono source. This was a direct check of the tool's output; the blind-graded agent results are in [Benchmark](#benchmark) below.

| Question | Facts `ug.py` returned |
|---|---|
| Is `getFilePath` safe to delete? | No internal callers; `package.json` `./utils/*` wildcard; `jsr.json` export |
| Callers of `getPattern`, and the tests to run | All 3 callers with their enclosing functions; all 4 expected test groups |
| Tests to run after changing `src/utils/cookie.ts` | All 7 expected test files (plus 12 broader suites listed as indirect, and 2 more counted at 4+ hops) |
| Riskiest files in `src/` | `types.ts`, `context.ts`, `router.ts`, ranked by importers, with counts |
| Entry point and dispatch for a request | `Hono.fetch` (`src/hono-base.ts:415`) → `Hono.#dispatch` (`:341`) |

---

## How the agent uses it

`SKILL.md` keeps the agent in one of three lanes:

1. **Look up:** one `ug.py` call, then a short answer with `file:line`. No ceremony.
2. **Before an edit:** state the callers, the risk and the tests to run. If the risk is HIGH on public API or a hub, ask first. Run the listed tests afterwards.
3. **Audit, delete, write-up:** two independent checks before calling anything unused, citation checks on written reports (`verify_citations.py`), and templates for PR triage, risk registers and executive briefs.

### Safety tiers

| Tier | Scope | Gate |
|---|---|---|
| **T0** | Read-only answers, navigation, audits | Citations you can check; `verify_citations.py` for written deliverables |
| **T1** | Reversible edits on a branch | Run the tests `ug.py` lists |
| **T2** | Merge, deploy, migration, deleting files, secrets | **Explicit human approval every time** |

---

## Installation

Pick your agent's skills folder from the table, then run the block below. It downloads release v2.0.0, checks it against the SHA-256 pinned in this README, and unpacks it only if the hash matches.

| Agent | Global folder | Per-project folder |
|---|---|---|
| Claude Code | `~/.claude/skills` | `.claude/skills` |
| Google Antigravity | `~/.gemini/antigravity/skills` | `.agents/skills` |
| OpenCode | `~/.opencode/skills` | – |
| Codex and other agent CLIs | – | `.agents/skills` |

```bash
DEST=~/.claude/skills   # change to your agent's folder from the table
SHA256=0cf26374e48539c4e1377b0f59a1c7813962e1df3347791f05fefdece04647fc
TMP=$(mktemp -d)
curl -fsSL -o "$TMP/ultimafy-graph.tar.gz" \
  https://github.com/sri123-afk/Ultimafy-graph/releases/download/v2.0.0/ultimafy-graph.tar.gz
echo "$SHA256  $TMP/ultimafy-graph.tar.gz" | shasum -a 256 -c - \
  && mkdir -p "$DEST" && tar -xzf "$TMP/ultimafy-graph.tar.gz" -C "$DEST"
rm -rf "$TMP"
```

If the check prints `FAILED`, nothing was installed. Don't use that download. On Linux without `shasum`, use `sha256sum -c -` instead.

### For Cursor
Install into `.agents/skills` as above, then add a reference to the skill in your project's `.cursor/rules/ultimafy-graph.mdc` or `.cursorrules`:
```markdown
Always follow the Ultimafy-Graph protocol located at .agents/skills/ultimafy-graph/SKILL.md
for code exploration, blast radius analysis, and citation verification.
```

### For Codex & Universal Agent CLIs
Install into `.agents/skills` as above and reference `ultimafy-graph/SKILL.md` in your repository's root `AGENTS.md`.

---

## Using `ug.py` yourself

It's a normal command-line tool, so you can use it without an agent:

```bash
UG=~/.claude/skills/ultimafy-graph/scripts/ug.py    # wherever you installed the skill
python3 $UG                                          # overview: areas, public entry points, hubs, churn
python3 $UG parseConfig Router.match                 # symbols (Class.method for members)
python3 $UG src/auth/ src/db/client.ts               # files or folders: dependents, tests, risk
python3 $UG $(git diff --name-only main...HEAD)      # tests and risk for your branch
python3 $UG --rebuild                                # rebuild the index from scratch
```

| Line | Meaning |
|---|---|
| `DEF` | Where it is defined, its kind, whether it's exported, and the first line of the signature |
| `CALLERS` | Call sites in non-test code, with the enclosing function. `[E]` = resolved through an import or the same file; `[I]` = name match only |
| `REFS` / `IMPORTED AT` | Non-call uses (passed as a value, used as a type) and import lines |
| `STRINGS` | The name appears in quotes: a hint of dynamic use (registries, reflection, config keys) |
| `MENTIONS` | Hits in configs and docs (YAML, JSON, TOML, Markdown, SQL, Dockerfiles...) |
| `PUBLIC` | The manifest line that publishes it: `package.json`/`jsr.json`/`deno.json` exports (wildcards included), barrel re-exports, `pyproject.toml` packages and scripts, exported Go identifiers |
| `TESTS run first` / `also` | Tests that pair with, import or name it; tests 2–3 import hops away |
| `RISK` | HIGH, MEDIUM or LOW, with the reasons (public API, hub, number of dependents, areas spanned, missing tests) |

### Coverage and limits

| | |
|---|---|
| Import graph (callers resolved, dependents, tests) | JavaScript/TypeScript (incl. `tsconfig` path aliases and workspace packages), Python, Go, Java/Kotlin |
| Definitions only | Rust, C#, PHP, Swift, Ruby, C/C++ |
| Word search | Every indexed text file, including configs and docs |
| Speed | About 1 s per 2,000 files to build; changed files only after that. Queries usually take 0.1–0.2 s |
| Needs | Python 3.9+ (tested on 3.9 and 3.15). Git is optional (used to respect `.gitignore` and to read churn) |

It parses with patterns rather than a compiler, so it is static and approximate. Reflection, DI containers, string dispatch and calls through untyped receivers are invisible or show up as `[I]`. That's why the skill makes the agent check the `STRINGS` and `MENTIONS` lines and read the code before any "unused" verdict. If you already run [CodeGraph](https://github.com/colbymchenry/codegraph) or [Graphify](https://github.com/Graphify-Labs/graphify), the skill can use their tools too, but it doesn't need them.

---

## Benchmark

The [benchmark](benchmark/) asks six code questions about Hono and grades every answer blind against facts checked in the source. The first results (2026-12-10) were for **v1.0.1, when this skill was a wrapper around CodeGraph and Graphify**: the indexes raised accuracy from 82% to 91%, and the wrapper added no accuracy for about 35% more cost per question, mostly from loading its long instructions. That result is why the skill now ships its own index.

The standalone version was run on 2026-12-11 in two new setups, with no CodeGraph or Graphify, alongside fresh runs of the plain agent and the engines:

| Setup | Score | Cost/run | Tool calls | Citations valid |
|---|---|---|---|---|
| Plain agent | 85% | $0.064 | 4.2 | 95% |
| CodeGraph + Graphify | 90% | $0.093 | 3.0 | 98% |
| **This skill, left to load itself** | **95%** | $0.065 | 2.8 | 100% |
| **This skill, invoked** | **96%** | $0.066 | 2.4 | 100% |

Most of the gain is on "is it safe to delete?" (the others missed the `package.json` wildcard export every time; the skill never did) and "riskiest files". The skill now loads by itself in 8 of 12 runs, up from 0 of 12. It's one repo, one model and 12 runs per setup, so treat it as a promising early result, not proof. Details and limits are in the benchmark README. Don't trust any number you haven't reproduced, including ours.

---

## Directory structure

```
ultimafy-graph/
├── SKILL.md                      # Lanes, rules, risk thresholds (what the agent loads)
├── README.md
├── LICENSE · NOTICE · ATTRIBUTION.md
├── scripts/
│   ├── ug.py                     # The code index (Python stdlib, single file)
│   ├── verify_citations.py       # Checks every file:line in a report against the disk
│   └── package.sh                # Builds release bundles (maintainers)
├── references/                   # Loaded only when needed
│   ├── workflows.md              # 13 step-by-step procedures (onboarding ... PR triage ... exec brief)
│   ├── logic-protocol.md         # Evidence, confidence labels, negative claims, autonomy tiers
│   ├── output-templates.md       # Response shapes for each kind of question
│   ├── business-lens.md          # Turning findings into risk, effort ranges and plain language
│   └── evals.md                  # Scenarios and pass criteria
└── assets/                       # Exec brief, risk register and PR triage templates
```

## Maintainers

```bash
python3 -m unittest discover -s tests                              # ug.py tests (JS/TS, Python, Go fixtures)
python3 ultimafy-graph/scripts/verify_citations.py --canary        # verifier self-test
bash ultimafy-graph/scripts/package.sh                             # runs both, then builds dist/ + checksums
```

---

## Attribution

`ug.py` is an independent implementation and contains no code from other projects. Its design draws on ideas from [CodeGraph](https://github.com/colbymchenry/codegraph) (local SQLite index, impact and affected tests), [Graphify](https://github.com/Graphify-Labs/graphify) (hubs, confidence tiers) and Aider's repo map (ranking files by references). See [ATTRIBUTION.md](ATTRIBUTION.md) and [NOTICE](NOTICE).

## License

[MIT](LICENSE).
