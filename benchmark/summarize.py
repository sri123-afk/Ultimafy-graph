"""Print result tables as Markdown.

    python3 -I benchmark/summarize.py [work-dir]    (default: benchmark/work)
"""
import collections, json, os, statistics as st, sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'work')
runs = [r for r in json.load(open(os.path.join(WORK, 'runs.json'))) if 'answer' in r]
grades = {(g['setup'], g['q'], g['rep']): g for g in json.load(open(os.path.join(WORK, 'grades.json')))}
NAMES = {'A': 'A plain agent', 'B': 'B engines only', 'C': 'C engines + skill (auto)', 'D': 'D engines + skill (invoked)',
         'E': 'E standalone skill (auto)', 'F': 'F standalone skill (invoked)'}
mean = lambda xs: st.mean(xs) if xs else float('nan')

for r in runs:
    g = grades.get((r['setup'], r['q'], r['rep']))
    r['pct'] = 100 * g['score'] / g['max'] if g else None


def stats(rs):
    ok = sum(r['cites_ok'] for r in rs); bad = sum(len(r['cites_bad']) for r in rs)
    return {'n': len(rs), 'score': mean([r['pct'] for r in rs if r['pct'] is not None]),
            'calls': mean([r['tool_calls'] for r in rs]), 'engine': mean([r['engine_calls'] for r in rs]),
            'cost': mean([r['cost_usd'] for r in rs]), 'secs': mean([r['duration_s'] for r in rs]),
            'tin': mean([r['tokens_in'] for r in rs]), 'tout': mean([r['tokens_out'] for r in rs]),
            'cites': f'{100 * ok / (ok + bad):.0f}% ({ok}/{ok + bad})' if ok + bad else '-',
            'skill': sum(r['skill_loaded'] for r in rs)}


by = collections.defaultdict(list)
for r in runs:
    by[r['setup']].append(r)
setups = [s for s in 'ABCDEF' if s in by]

print('| Setup | Runs | Score | Tool calls | Index calls | Input tokens | Output tokens | Cost/run | Time/run | Citations valid | Skill loaded |')
print('|---|---|---|---|---|---|---|---|---|---|---|')
for s in setups:
    b = stats(by[s])
    print(f"| {NAMES[s]} | {b['n']} | {b['score']:.0f}% | {b['calls']:.1f} | {b['engine']:.1f} | {b['tin'] / 1000:.0f}k "
          f"| {b['tout'] / 1000:.1f}k | ${b['cost']:.2f} | {b['secs']:.0f}s | {b['cites']} | {b['skill']}/{b['n']} |")

print('\n| Question | ' + ' | '.join(NAMES[s] for s in setups) + ' |')
print('|---|' + '---|' * len(setups))
for q in sorted({r['q'] for r in runs}):
    cells = []
    for s in setups:
        b = stats([r for r in by[s] if r['q'] == q])
        cells.append(f"{b['score']:.0f}% · {b['calls']:.1f} calls · ${b['cost']:.2f}")
    print(f'| {q} | ' + ' | '.join(cells) + ' |')

print('\nCitations that did not resolve:')
for r in runs:
    for x in r['cites_bad']:
        print(f"  {r['setup']} {r['q']} r{r['rep']}: {x}")
print('\nGrader notes (below full marks):')
for k, g in sorted(grades.items()):
    if g['score'] < g['max']:
        print(f"  {k[0]} {k[1]} r{k[2]} {g['score']}/{g['max']}: {g['notes']}")
print(f"\nTotal agent spend: ${sum(r['cost_usd'] for r in runs):.2f} (grading not included)")
