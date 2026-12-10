"""Grade every answer blind against its rubric with a separate model call.

    python3 -I benchmark/grade.py [work-dir]        (default: benchmark/work)

The grader sees the question, the rubric and the answer, never the setup. Each rubric
item scores 1 or 0. Results go to <work-dir>/grades.json; already-graded runs are kept.
"""
import concurrent.futures as cf, json, os, random, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'work')
GRADER = os.environ.get('BENCH_GRADER_MODEL', 'claude-opus-5-5')
runs = json.load(open(os.path.join(WORK, 'runs.json')))
rubrics = json.load(open(os.path.join(HERE, 'rubrics.json')))
questions = {q['id']: q['prompt'] for q in json.load(open(os.path.join(HERE, 'questions.json')))}
OUT = os.path.join(WORK, 'grades.json')
try:
    done = {(g['setup'], g['q'], g['rep']): g for g in json.load(open(OUT))}
except (OSError, ValueError):
    done = {}

PROMPT = """You are grading an answer about the Hono web framework source code. You do not know who wrote it.
Score each rubric item 1 (clearly and correctly covered) or 0 (missing, wrong, or only vaguely implied).
Ignore style, length and formatting labels; judge facts only. Approximate line numbers within ~5 lines are fine.

QUESTION:
{q}

RUBRIC (ground truth, verified against the source):
{items}

ANSWER TO GRADE:
<<<
{a}
>>>

Reply with JSON only: {{"scores": [0 or 1 per item, in order], "notes": "one short sentence on the biggest miss or error"}}"""


def grade(r, cwd):
    rb = rubrics[r['q']]
    items = '\n'.join(f'{i + 1}. {t}' for i, t in enumerate(rb['items']))
    out = subprocess.run(
        ['claude', '-p', PROMPT.format(q=questions[r['q']], items=items, a=r['answer']),
         '--model', GRADER, '--setting-sources', 'project', '--strict-mcp-config',
         '--mcp-config', '{"mcpServers":{}}', '--tools', '', '--no-session-persistence', '--output-format', 'json'],
        capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=cwd, check=True)
    txt = json.loads(out.stdout)['result']
    j, _ = json.JSONDecoder().raw_decode(txt[txt.index('{'):])
    s = j['scores'][:len(rb['items'])]
    return {'setup': r['setup'], 'q': r['q'], 'rep': r['rep'], 'score': sum(s), 'max': rb['max'],
            'scores': s, 'notes': j.get('notes', '')}


todo = [r for r in runs if 'answer' in r and (r['setup'], r['q'], r['rep']) not in done]
random.shuffle(todo)
with tempfile.TemporaryDirectory() as cwd, cf.ThreadPoolExecutor(4) as ex:
    for g in ex.map(lambda r: grade(r, cwd), todo):
        done[(g['setup'], g['q'], g['rep'])] = g
        json.dump(list(done.values()), open(OUT, 'w'), indent=1)
print(f'graded {len(todo)} new, {len(done)} total -> {OUT}')
