"""Turn transcripts into per-run metrics.

    python3 -I benchmark/analyze.py [work-dir]      (default: benchmark/work)

Writes <work-dir>/runs.json: tool calls, engine calls, tokens, cost, time, whether the
skill was loaded, and a citation check of the final answer against the pinned repo.
"""
import collections, glob, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'work')
TDIR, REPO, OUT = os.path.join(WORK, 'transcripts'), os.path.join(WORK, 'base'), os.path.join(WORK, 'runs.json')

# path:12, path:12-20, path:L12, path:L12-L20 (path needs a file extension)
CITE = re.compile(r'([A-Za-z0-9_@./\-\[\]]+\.[A-Za-z0-9]+):L?(\d+)(?:\s*[-–]\s*L?(\d+))?')
PROTOCOL_MARKERS = re.compile(r'\b(EXTRACTED|INFERRED|AMBIGUOUS)\b|Rungs? L\d')
_lines = {}


def nlines(rel):
    if rel not in _lines:
        p = os.path.normpath(os.path.join(REPO, rel))
        if not p.startswith(os.path.normpath(REPO) + os.sep) or not os.path.isfile(p):
            _lines[rel] = None
        else:
            with open(p, 'rb') as f:
                _lines[rel] = f.read().count(b'\n') + 1
    return _lines[rel]


def check_citations(text):
    """Count citations whose file exists and whose lines are in range. Shortened paths
    (e.g. node.ts:38) count as valid only if exactly one file in the repo matches."""
    seen, ok, bad = set(), 0, []
    for m in CITE.finditer(text or ''):
        path, a, b = m.group(1).lstrip('./'), int(m.group(2)), int(m.group(3) or m.group(2))
        if nlines(path) is None:
            hits = [h for h in glob.glob(os.path.join(REPO, '**', path), recursive=True) if '/node_modules/' not in h]
            if len(hits) != 1:
                if (path, a, b) not in seen:
                    seen.add((path, a, b)); bad.append(f'{path}:{a}-{b} ({"ambiguous" if hits else "no such file"})')
                continue
            path = os.path.relpath(hits[0], REPO)
        if (path, a, b) in seen:
            continue
        seen.add((path, a, b))
        n = nlines(path)
        if 1 <= a <= b <= n:
            ok += 1
        else:
            bad.append(f'{path}:{a}-{b} (out of range, {n} lines)')
    return ok, bad


rows = []
for f in sorted(glob.glob(os.path.join(TDIR, '*.jsonl'))):
    setup, rest = os.path.basename(f).split('_', 1)
    qid, rep = rest.rsplit('_r', 1)
    rep = rep.split('.')[0]
    tools, skills, bash_cmds, res = collections.Counter(), [], [], None
    for line in open(f):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get('type') == 'assistant':
            for blk in e['message'].get('content', []):
                if blk.get('type') != 'tool_use':
                    continue
                tools[blk['name']] += 1
                if blk['name'] == 'Skill':
                    skills.append(str(blk['input'].get('skill') or blk['input'].get('command')))
                if blk['name'] == 'Bash':
                    bash_cmds.append(blk['input'].get('command', ''))
        elif e.get('type') == 'result':
            res = e
    if not res:
        rows.append({'setup': setup, 'q': qid, 'rep': rep, 'error': 'no result'})
        continue
    u, text = res.get('usage', {}), res.get('result') or ''
    ok, bad = check_citations(text)
    rows.append({
        'setup': setup, 'q': qid, 'rep': rep, 'subtype': res.get('subtype'),
        'tool_calls': sum(tools.values()), 'tools': dict(tools),
        # Index lookups: CodeGraph MCP/CLI, Graphify CLI, or the skill's own ug.py.
        'engine_calls': sum(v for k, v in tools.items() if k.startswith('mcp__codegraph'))
                        + sum(1 for c in bash_cmds if re.search(r'\b(codegraph|graphify|ug\.py)\b', c)),
        'ug_calls': sum(1 for c in bash_cmds if re.search(r'\bug\.py\b', c)),
        # D and F invoke the skill with a slash command, which does not show up as a Skill tool call.
        'skill_loaded': setup in ('D', 'F') or any('ultimafy-graph' in s for s in skills),
        'protocol_markers': bool(PROTOCOL_MARKERS.search(text)),
        'cost_usd': res.get('total_cost_usd'), 'duration_s': round((res.get('duration_ms') or 0) / 1000, 1),
        'tokens_in': u.get('input_tokens', 0) + u.get('cache_read_input_tokens', 0) + u.get('cache_creation_input_tokens', 0),
        'tokens_out': u.get('output_tokens', 0),
        'cites_ok': ok, 'cites_bad': bad, 'answer': text,
    })

json.dump(rows, open(OUT, 'w'), indent=1)
print(f'{len(rows)} runs -> {OUT}')
