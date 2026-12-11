#!/usr/bin/env bash
# run.sh - Ask every question in each setup once. Re-run with a new rep number for repeats.
#
#   bash benchmark/run.sh <rep> [setups]      e.g.  bash benchmark/run.sh 1 ABEF
#
# A plain agent · B engines only · C engines + skill (left to load itself)
# D engines + skill, started with /ultimafy-graph (runs in C/)
# E standalone skill, no engines (left to load itself)
# F standalone skill, no engines, started with /ultimafy-graph (runs in E/)
# Transcripts: $BENCH_WORK/transcripts/<setup>_<question>_r<rep>.jsonl (finished runs are skipped).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK="${BENCH_WORK:-$HERE/work}"
OUT="$WORK/transcripts"
MODEL="${BENCH_MODEL:-claude-sonnet-5-5}"
REP="${1:?usage: run.sh <rep> [setups]}"
SETUPS="${2:-ABCDEF}"
SUFFIX=" Cite source locations as path:line or path:Lstart-Lend."
mkdir -p "$OUT"

run_one() {  # setup qid prompt
    local s="$1" qid="$2" prompt="$3" dir mcp
    local f="$OUT/${s}_${qid}_r${REP}.jsonl"
    case "$s" in B|C|D) [ -d "$WORK/C" ] || { echo "setup $s not built (needs codegraph + graphify)" >&2; return 1; } ;; esac
    [ -s "$f" ] && grep -q '"type":"result"' "$f" && return 0
    case "$s" in
        A) dir="$WORK/A"; mcp='{"mcpServers":{}}' ;;
        B) dir="$WORK/B"; mcp="$WORK/B/.mcp.json" ;;
        C) dir="$WORK/C"; mcp="$WORK/C/.mcp.json" ;;
        D) dir="$WORK/C"; mcp="$WORK/C/.mcp.json"; prompt="/ultimafy-graph $prompt" ;;
        E) dir="$WORK/E"; mcp='{"mcpServers":{}}' ;;
        F) dir="$WORK/E"; mcp='{"mcpServers":{}}'; prompt="/ultimafy-graph $prompt" ;;
        *) echo "unknown setup: $s" >&2; return 1 ;;
    esac
    # --setting-sources project: no user-level skills, hooks or CLAUDE.md leak into any setup.
    # No subagents, so every tool call is visible; read-only tools; $3 cap per run.
    ( cd "$dir" && claude -p "${prompt}${SUFFIX}" \
        --model "$MODEL" \
        --setting-sources project \
        --strict-mcp-config --mcp-config "$mcp" \
        --allowedTools "Read,Grep,Glob,Bash,Skill,mcp__codegraph__*" \
        --disallowedTools "Edit,Write,NotebookEdit,WebFetch,WebSearch,Agent,Task" \
        --max-budget-usd 3 \
        --no-session-persistence \
        --output-format stream-json --verbose \
        < /dev/null > "$f" 2> "$f.err" )
}

python3 -I -c 'import json,sys;[print(q["id"]+"\t"+q["prompt"]) for q in json.load(open(sys.argv[1]))]' "$HERE/questions.json" |
while IFS=$'\t' read -r qid prompt; do
    for s in $(echo "$SETUPS" | fold -w1); do run_one "$s" "$qid" "$prompt" & done
    wait
    echo "$(date +%H:%M:%S) rep $REP $qid done"
done
