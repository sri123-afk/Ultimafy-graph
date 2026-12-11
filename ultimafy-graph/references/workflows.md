# Workflows

Load for multi-step tasks. `UG` = `python3 <skill>/scripts/ug.py`. `T#` = template in [output-templates.md](output-templates.md). Batch every target into one `UG` call.

---

## W1 Onboarding ("map this repo", "give me a tour")
1. `UG` with no arguments: areas, public entry points, hubs, churn.
2. Find how the program starts: manifests (`package.json` scripts/bin, `pyproject` scripts, `main.go`, `Dockerfile` CMD, route registries). Run `UG` on the 3–5 entry points and core models in one call.
3. List data stores and external services from config and `.env.example` files.

**Output:** T6. **Stop when:** entry points, core modules, data stores, externals and "where to start" are covered.

## W2 Call-flow trace ("how does a request reach X")
1. Name the source (route, UI event, CLI) and the sink (DB write, external call).
2. `UG <entry> <suspected middle> <sink>`. Read each `DEF` range, and follow the callees you see in the code.
3. Missing hop → probably a queue, event bus or DI. Search the topic or event string, read the consumer, and tag the hop INFERRED.

**Output:** T2. **Stop when:** the path is unbroken and cited, or the exact gap is named.

## W3 Impact before a change ("what breaks if I change X")
1. `UG X` (or `UG path/to/file`). Qualify overloaded names: `UG Class.method`.
2. Report prod callers with their enclosing functions, `STRINGS`/`MENTIONS` hits (string-based references the import graph misses), `PUBLIC`, and `RISK`.
3. Tests: `TESTS run first`, then `TESTS also`. HIGH plus "4+ hops" means recommend the full suite.

**Output:** T3.

## W4 Refactor plan
1. W3 on every public symbol of the zone. Collect the callers outside the zone.
2. Import cycles: run `UG` on the zone's files. A file in the zone that appears among its own dependents is in a cycle, and breaking it is Step 0.
3. Design one seam (adapter, facade, interface) so outside callers change once. Sequence the steps leaf-first, each one green and revertible.

**Output:** T7, plus a decision record ([logic-protocol.md](logic-protocol.md) §10).

## W5 Dead-code sweep ("is X unused", "what can we delete")
1. `UG <file>` lists its exported definitions (`DEFINES`). Pass them all in one `UG` call.
2. Per symbol, apply both witnesses (SKILL rule 1): `USAGE no references` + `PUBLIC not found`, then the dynamic-wiring check by reading near the definition.
3. Verdicts: delete (both witnesses clean) · keep/deprecate (`STRINGS`, `MENTIONS`, dynamic hint: AMBIGUOUS) · breaking change (`PUBLIC`).
4. Deleting files is a T2 action: propose the change, don't do it unasked.

**Output:** T8.

## W6 Tests for a change ("which tests should I run")
1. `UG $(git diff --name-only <base>...HEAD) $(git ls-files -o --exclude-standard)`.
2. Use the `== combined` block: `TESTS run first` + `TESTS also`, grouped by runner, as one runnable command (`npx vitest run …`, `pytest …`, `go test ./pkg/...`).
3. Changed routes or pages: also search the E2E specs for the URL path.
4. Changed source with `TESTS run first: none found` is a coverage gap. Say so.

**Output:** T4.

## W7 PR triage
1. Files: `git diff --name-only <base>...<head>`, without lockfiles and generated files. Run `UG` on all of them in one call.
2. Changed symbols: map `git diff -U0` hunks to `DEFINES` lines, then `UG` the changed public ones.
3. Flag: `PUBLIC` changed, hub touched, `RISK HIGH`, schema/migration, auth/payment/PII path, deleted tests, new imports across areas.
4. Tests: W6.

**Output:** `assets/pr-triage.template.md`. Reviewer focus: at most 5 hunks, each with a reason.

## W8 Docs vs code drift
1. Scope: the docs the user named, else `README*` and `docs/**/*.md`.
2. Pull out checkable claims: CLI flags, env vars, endpoints, function signatures, config keys, versions, install commands.
3. Verify each one: `UG <name>` for symbols, search for flags and env vars, manifests for versions.
4. Classify each claim: match / drift / missing in code / undocumented.

**Output:** T9.

## W9 Architecture audit and hotspots ("riskiest files", "what are we afraid to touch")
1. `UG`: the `HUBS` (importers / dependents / tests / commits) and `CHURN` lines.
2. Hotspot = high importers ∩ high churn. Centrality alone is not risk.
3. Ownership for the top 5: `git shortlog -sn --since=12.months -- <file>`. One author with over 70% of commits is key-person risk (INFERRED).
4. Shallow clone → churn is unavailable. Say so instead of guessing.
5. `UG` the top 3 for exact dependents, public exposure and test coverage.

**Output:** T5, plus `assets/risk-register.template.md` when asked.

## W10 Bug root-cause (stack trace, error text)
1. Search the exact message (`grep -rnF "<message>"`). Read the top stack frame ±15 lines.
2. `UG <throwing function> <caller from trace>`. Walk the callers upward until you reach the bad value's origin.
3. Form one hypothesis, state what would falsify it, and check it.
4. Recent change: `git log -L <start>,<end>:<file> -n 3`.
5. Fix, add a regression test, and run `TESTS run first` for the changed file.

**Output:** cause (cited), fix, test, and other call sites with the same pattern.

## W11 Dependency upgrade impact
1. Usage sites: `UG <wrapper symbols>` if the code wraps the library, else search the import strings.
2. List the breaking changes from the changelog (ask before fetching anything over the network).
3. Per breaking API: number of call sites and whether a local wrapper absorbs it.

**Output:** table (API, sites, wrapped?, effort range) and a test plan via W6.

## W12 Security / data-flow trace
1. Sources (handlers, webhooks, form input) and sinks (DB, logs, outbound HTTP, files): `UG` both and follow the callers between them.
2. Authz: list the route registrations, and check each path for its guard or middleware.
3. Report unguarded or unsanitized paths as INFERRED or AMBIGUOUS. Static analysis can't prove middleware order at runtime, so say so.

## W13 Exec brief / client estimate
1. Do W3 or W9 first.
2. Fill `assets/exec-brief.template.md` or T11 using [business-lens.md](business-lens.md): bottom line, at most 3 risks in user-journey terms, effort ranges with their basis, and the spike that would narrow each range.
3. Money only from rates the user gives.
4. Run `verify_citations.py --input-file` on the result before handing it over.
