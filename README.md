# Ultimafy-Graph

**Helps AI coding agents understand your codebase faster and cheaper, with answers you can check.**

Ultimafy-Graph is an open-source skill for AI coding agents (Claude Code, Google Antigravity, Cursor, OpenCode, Codex). It teaches the agent to look things up in a code index instead of reading file after file, to back every claim with a file and line number you can check, and to explain technical risk in terms a manager can act on.

> **How it works:** Ultimafy-Graph is a set of instructions and helper scripts. It does not index code itself. It works best with two optional open-source tools: [CodeGraph](https://github.com/colbymchenry/codegraph) answers precise questions ("who calls this function? which tests cover it?"), and [Graphify](https://github.com/Graphify-Labs/graphify) shows the big picture (how code and docs fit together, and which parts everything else depends on). If neither tool is installed, the skill still works with careful text search, just more slowly. This is called **Degraded Mode**.

---

## Why Ultimafy-Graph?

Left alone, a coding agent spends much of its time and tokens searching and re-reading files. It sometimes cites line numbers that don't exist, and it describes problems in jargon that non-engineers can't weigh.

Ultimafy-Graph tackles this in four ways:

1. **Spend less:** The agent tries the cheapest way to get an answer first: what it already knows, then the code index, then reading only the lines it needs. Costly AI processing of docs runs only with your consent. An optional log records what each task cost.
2. **Answers you can check:** `verify_citations.py` confirms that every file and line the agent cites exists in your repo and contains the code it quotes. To call something "unused", the agent needs two separate pieces of evidence.
3. **Safe by default:** Read-only work runs freely. Edits stay reversible on a branch. Merges, deploys, deletions and anything touching secrets wait for your approval.
4. **Risk in plain English:** Findings such as "everything depends on this one file" or "this code changes often and has wide reach" become release risk, testing scope and effort ranges. Dollar figures appear only when you supply the rates.

---

## Worked example: "Is this function safe to delete?"

A real run on [Hono](https://github.com/honojs/hono) (commit `4768f66`), with CodeGraph and Graphify indexed and the skill invoked. The model was Claude Sonnet 5.5.

> **Question:** Is `getFilePath` in `src/utils/filepath.ts` used anywhere? Is it safe to delete it?

**What the agent did (2 tool calls, ~11 s):**
1. `rg -n -w getFilePath`: a word-boundary search of the whole repo.
2. `graphify query "who uses getFilePath in src/utils/filepath.ts"`, plus a search for `filepath` in config files.

**Its answer (trimmed):**

> **No, don't delete it. Nothing in the app imports `getFilePath`, but it is part of the package's public API.**
>
> **Usage in the repo** (`rg -w` and CodeGraph agree; both are `EXTRACTED`):
> - **Internal callers:** none. The only non-test reference is its own definition at `src/utils/filepath.ts:12-30`.
> - **Tests:** the `describe('getFilePath')` block at `src/utils/filepath.test.ts:60-72` exercises it.
>
> **Public exposure** (why deleting is unsafe):
> - `jsr.json:84` publishes `"./utils/filepath"`, so external consumers can import it directly.
> - `package.json:276` has a `./utils/*` export wildcard, which also exposes it. This line came from the graphify query. I didn't read the file myself.
>
> **Confidence:** high that nothing internal uses it. Whether external users depend on it is unknown, because that would be outside this repo, so I'd treat it as `AMBIGUOUS`.

This shows the skill's main rules at work:
- **Two independent checks** before calling anything unused: the index, and a word-boundary search that also covers configs.
- **Confidence labels** on each claim.
- **`file:line` citations** you can open. Every one above matches the source at that commit.

The catch that matters is the `package.json` wildcard export. A plain agent without the indexes missed it in both of our test runs, and one run said `package.json` doesn't export the function at all. With the indexes installed, the agent found it with or without this skill.

---

## What to expect (and how to measure it)

Ultimafy-Graph is a protocol, so its savings come from the engines it routes to and from the discipline it enforces (no re-reads, range reads, batched queries, no indexing tiny repos).

| Lever | Effect |
|---|---|
| `codegraph_explore` instead of grep→read loops | One call returns verbatim source plus callers. CodeGraph publishes its own with/without-MCP benchmarks in its README |
| `GRAPH_REPORT.md` / `graphify query --budget` | Architecture answers from a cached graph instead of reading dozens of files |
| Proportionate output and gates | No mandatory footers, ledger calls, or verifier runs on trivial answers |
| Code-only graph refresh (the skill's `scripts/update.sh`) | Keeps indexes fresh with zero LLM tokens |

**Measure it on your own repo:** run the same questions with and without the skill, and compare tool calls and tokens (`graphify benchmark`, or the skill's `scripts/cost_ledger.py` for per-task logs). Don't trust any number you haven't reproduced, including ours.

**Our numbers:** the [benchmark](https://github.com/sri123-afk/Ultimafy-graph/tree/main/benchmark) asks six code questions on Hono in four setups (a plain agent, CodeGraph + Graphify alone, and both with this skill, left to load itself or invoked) and grades every answer blind. The engines raised accuracy from 82% to 91%. On those short questions the skill added no accuracy and cost about 35% more per question when invoked. Its rules target longer investigations and written deliverables, which the benchmark doesn't cover yet. The method, full results and the scripts to rerun it are all in that folder.

---

## Autonomy Tiers & Gates

| Tier | Scope | Gate |
|---|---|---|
| **T0** | Read-only answers, navigation, audits | Citations sound; `verify_citations.py` for written deliverables |
| **T1** | Reversible edits on a branch | Build + type-check + affected tests green |
| **T2** | Merge, deploy, migration, deletions, secrets | **Explicit human approval** |

The agent **asks before editing** (it never refuses to analyze) when a change touches a god node, has a high blast radius, crosses a tier/language boundary, has no covering tests, or rests on `AMBIGUOUS` evidence. Thresholds live in one table in `SKILL.md` §5.

---

## Installation

### For Claude Code
```bash
# Global installation (recommended)
mkdir -p ~/.claude/skills
curl -fsSL https://github.com/sri123-afk/Ultimafy-graph/releases/download/v1.0/ultimafy-graph.tar.gz | tar -xz -C ~/.claude/skills/

# Or per-project installation
mkdir -p .claude/skills
curl -fsSL https://github.com/sri123-afk/Ultimafy-graph/releases/download/v1.0/ultimafy-graph.tar.gz | tar -xz -C .claude/skills/
```

### For Google Antigravity
```bash
# Global installation
mkdir -p ~/.gemini/antigravity/skills
curl -fsSL https://github.com/sri123-afk/Ultimafy-graph/releases/download/v1.0/ultimafy-graph.tar.gz | tar -xz -C ~/.gemini/antigravity/skills/

# Or per-project installation
mkdir -p .agents/skills
curl -fsSL https://github.com/sri123-afk/Ultimafy-graph/releases/download/v1.0/ultimafy-graph.tar.gz | tar -xz -C .agents/skills/
```

### For OpenCode
```bash
mkdir -p ~/.opencode/skills
curl -fsSL https://github.com/sri123-afk/Ultimafy-graph/releases/download/v1.0/ultimafy-graph.tar.gz | tar -xz -C ~/.opencode/skills/
```

### For Cursor
Add a reference to the skill in your project's `.cursor/rules/ultimafy-graph.mdc` or `.cursorrules`:
```markdown
Always follow the Ultimafy-Graph protocol located at .agents/skills/ultimafy-graph/SKILL.md
for code exploration, blast radius analysis, and citation verification.
```

### For Codex & Universal Agent CLIs
Include the skill directory under `.agents/skills/ultimafy-graph` and reference `ultimafy-graph/SKILL.md` in your repository's root `AGENTS.md`.

---

## Single-Command Install with Checksum Verification

To download and verify the release archive before extracting:

```bash
mkdir -p .agents/skills
curl -fsSL -o /tmp/ultimafy-graph.tar.gz https://github.com/sri123-afk/Ultimafy-graph/releases/download/v1.0/ultimafy-graph.tar.gz

# Optional: verify SHA-256 checksum (run in /tmp, where the archive was saved)
curl -fsSL https://github.com/sri123-afk/Ultimafy-graph/releases/download/v1.0/checksums.sha256 | (cd /tmp && shasum -a 256 --check --ignore-missing)

tar -xzf /tmp/ultimafy-graph.tar.gz -C .agents/skills/
rm /tmp/ultimafy-graph.tar.gz
```

---

## Degraded Mode (Standalone / Zero-Dependency Mode)

When neither engine is installed, Ultimafy-Graph runs in **Degraded Mode**: precise `rg -w` searches, range reads around hits (whole files only when small), lexical evidence tagged `INFERRED`, and one-line install guidance:

```bash
npm i -g @colbymchenry/codegraph && codegraph install -y -t auto   # CodeGraph + MCP wiring
uv tool install graphifyy                                          # Graphify (PyPI name has two y's)
bash ~/.claude/skills/ultimafy-graph/scripts/update.sh --init      # build both indexes locally, no LLM (use your install path)
```

---

## Directory Structure

```
ultimafy-graph/
├── SKILL.md                               # Master protocol and progressive disclosure router (<500 lines)
├── README.md                              # Public documentation and setup guide
├── LICENSE                                # MIT License
├── NOTICE                                 # Upstream notices
├── ATTRIBUTION.md                         # Detailed upstream references and credits
├── references/
│   ├── mode-router.md                     # Intent routing matrix and 14 worked scenarios
│   ├── tactical-playbook.md               # CodeGraph: verified CLI/MCP, impact, affected tests
│   ├── strategic-playbook.md              # Graphify: verified CLI/MCP, cost split, clustering, exports
│   ├── cost-governor.md                   # 7-rung cost ladder, budgets, stop rules, and ledger
│   ├── logic-protocol.md                  # Evidence chains, confidence tags, and falsification
│   ├── business-lens.md                   # Technical-to-business metric translation
│   ├── workflows.md                       # 18 procedures (update, onboarding … bug root-cause, hotspots, upgrades, security flow)
│   ├── output-templates.md                # Standardized response schemas with fill-in fields
│   ├── tool-detection-and-fallbacks.md    # Engine setup, MCP configs, and graceful degradation
│   └── evals.md                           # Verification prompts, pass criteria, and test runs
├── scripts/
│   ├── update.sh                          # "ultimafy-graph update": refresh stale indexes, no LLM tokens
│   ├── detect_tools.sh                    # Engine, version, freshness & feature detector (JSON)
│   ├── cost_ledger.py                     # Session cost, token, and hash-chained ledger (Python stdlib)
│   ├── verify_citations.py                # Deterministic ground-truth citation verifier (Python stdlib)
│   ├── preflight_estimate.py              # Ingestion volume and safety threshold checker (Python stdlib)
│   └── package.sh                         # Package distribution bundles and generate checksums
└── assets/
    ├── exec-brief.template.md             # One-page executive summary template
    ├── risk-register.template.md          # Architectural risk register template
    └── pr-triage.template.md              # Pull request triage report template
```

---

## Tooling & Verification Commands

The helper scripts live in the skill's `scripts/` folder, not in your project. Run them from your project's root and point `SKILL_DIR` at wherever you installed the skill:

```bash
SKILL_DIR=~/.claude/skills/ultimafy-graph   # or .agents/skills/ultimafy-graph, ~/.opencode/skills/ultimafy-graph, ...
```

### 1. Detect Engines & Update Indexes
```bash
bash "$SKILL_DIR/scripts/detect_tools.sh" .        # JSON: binaries, versions, freshness, stale files
bash "$SKILL_DIR/scripts/update.sh" --check        # dry run (exit 10 = stale)
bash "$SKILL_DIR/scripts/update.sh"                # refresh only stale engines (codegraph sync + graphify update)
bash "$SKILL_DIR/scripts/update.sh" --init         # first-time local index build
python3 "$SKILL_DIR/scripts/preflight_estimate.py" .   # code vs LLM-bound cost split, sensitive files
```

### 2. Verify Citations (Ground Truth Gate)
```bash
# Validate citations from markdown response
python3 "$SKILL_DIR/scripts/verify_citations.py" --input-file response.md

# Run canary integrity checks
python3 "$SKILL_DIR/scripts/verify_citations.py" --canary
```

### 3. Track Session Tokens and Audit Ledger
```bash
# View session token savings report
python3 "$SKILL_DIR/scripts/cost_ledger.py" report

# Verify cryptographic hash-chain integrity
python3 "$SKILL_DIR/scripts/cost_ledger.py" verify
```

### 4. Build Release Packages (maintainers)
From a clone of this repository:
```bash
bash ultimafy-graph/scripts/package.sh   # writes dist/ and fails if macOS ._ junk gets into an archive
```

---

## Attribution and Upstream References

Ultimafy-Graph is inspired by and references foundational architectures from:

* **CodeGraph** by Colby McHenry ([github.com/colbymchenry/codegraph](https://github.com/colbymchenry/codegraph)): Deterministic AST code intelligence, Tree-sitter kernel, SQLite WAL/FTS5 indexing, identifier sub-tokenization, and transitive test mapping.
* **Graphify** by Safi Shamsi / Graphify Labs ([github.com/Graphify-Labs/graphify](https://github.com/Graphify-Labs/graphify)): Multimodal knowledge graph construction, Leiden community clustering, god-node centrality detection, cohesion scoring, and GraphRAG topological queries.

See [ATTRIBUTION.md](ATTRIBUTION.md) and [NOTICE](NOTICE) for full citations and architectural details.

---

## License

This project is licensed under the [MIT License](LICENSE).
