#!/usr/bin/env bash
# setup.sh - Build the four benchmark setups on a pinned Hono checkout.
#
#   bash benchmark/setup.sh [--claude-md-pointer]
#
# Creates $BENCH_WORK (default: benchmark/work, gitignored) with:
#   A/  plain repo, no indexes, no skill
#   B/  CodeGraph + Graphify, wired the way their own installers do it
#       (codegraph MCP server + prompt hook, graphify CLAUDE.md section + hooks)
#   C/  B + the ultimafy-graph skill from this repo in .claude/skills/
#       (setup D reuses C/ and starts each question with /ultimafy-graph)
# --claude-md-pointer  also add a one-line "load the ultimafy-graph skill first" note to C/CLAUDE.md
#
# Needs: git, claude, codegraph, graphify. Writes only inside $BENCH_WORK.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$HERE")"
WORK="${BENCH_WORK:-$HERE/work}"
HONO_URL="https://github.com/honojs/hono.git"
HONO_COMMIT="${HONO_COMMIT:-4768f6665e5f5d3ed9c6dfe6ed80760669305fcc}"
POINTER=false
[ "${1:-}" = "--claude-md-pointer" ] && POINTER=true

for bin in git claude codegraph graphify; do
    command -v "$bin" >/dev/null || { echo "missing: $bin" >&2; exit 2; }
done

mkdir -p "$WORK"
if [ ! -d "$WORK/base/.git" ]; then
    git init -q "$WORK/base"
    git -C "$WORK/base" remote add origin "$HONO_URL"
    git -C "$WORK/base" fetch -q --depth 1 origin "$HONO_COMMIT"
    git -C "$WORK/base" checkout -q FETCH_HEAD
fi
echo "Hono at $(git -C "$WORK/base" rev-parse --short HEAD)"

for s in A B C; do rm -rf "${WORK:?}/$s"; cp -R "$WORK/base" "$WORK/$s"; done

for s in B C; do
    (
        cd "$WORK/$s"
        codegraph init -y >/dev/null
        graphify extract . --code-only >/dev/null 2>&1
        codegraph install -t claude -l local -y >/dev/null    # .mcp.json, .claude/settings.json, .claude/CLAUDE.md
        graphify claude install >/dev/null 2>&1                # CLAUDE.md section + PreToolUse hooks
    )
    echo "$s: indexes built and engines wired"
done

mkdir -p "$WORK/C/.claude/skills"
cp -R "$REPO_ROOT/ultimafy-graph" "$WORK/C/.claude/skills/ultimafy-graph"
if $POINTER; then
    printf '\n## ultimafy-graph\n\nFor any question about how this codebase works or what a change would affect, load the `ultimafy-graph` skill first and follow it.\n' >> "$WORK/C/CLAUDE.md"
    echo "C: skill installed + CLAUDE.md pointer"
else
    echo "C: skill installed"
fi
echo "Ready: $WORK"
