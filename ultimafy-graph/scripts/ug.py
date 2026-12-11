#!/usr/bin/env python3
"""ug.py - Ultimafy-Graph's own code index. Python 3.9+, standard library only.

  python3 ug.py                     repo overview: size, areas, public entry points, riskiest files
  python3 ug.py <symbol> [...]      definition, callers, references, tests, public exports, risk
  python3 ug.py <file|dir> [...]    dependents, tests to run, public exports, risk
  python3 ug.py Class.method        a member of a named class

Several targets in one call are cheaper than several calls. Paths are relative to the
current directory or the repo root.

Options:
  --root DIR   repo to index (default: git top-level of the current directory)
  --rebuild    throw the index away and build it again

The index lives in <root>/.ultimafy/index.db and refreshes changed files on every run,
so it is never stale and needs no hooks. Nothing leaves the machine.
Exit codes: 0 ok, 1 a target was not found, 2 usage error.
"""

from __future__ import annotations

import bisect
import fnmatch
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from collections import Counter, defaultdict, deque

SCHEMA_VERSION = "1"


def _parser_id() -> str:
    """Index is rebuilt whenever this script changes, so upgrades never serve stale parses."""
    try:
        with open(os.path.abspath(__file__), "rb") as f:
            return SCHEMA_VERSION + ":" + hashlib.sha1(f.read()).hexdigest()[:12]
    except OSError:
        return SCHEMA_VERSION
MAX_BYTES = 1_000_000
LIST_CAP = 25

# --------------------------------------------------------------------------- files

LANG_BY_EXT = {
    ".ts": "js", ".tsx": "js", ".mts": "js", ".cts": "js", ".js": "js", ".jsx": "js",
    ".mjs": "js", ".cjs": "js", ".vue": "js", ".svelte": "js", ".astro": "js",
    ".py": "py", ".pyi": "py",
    ".go": "go",
    ".rs": "rs",
    ".java": "jvm", ".kt": "jvm", ".kts": "jvm", ".scala": "jvm", ".groovy": "jvm",
    ".cs": "cs",
    ".php": "php",
    ".swift": "swift",
    ".rb": "rb",
    ".c": "c", ".h": "c", ".cc": "c", ".cpp": "c", ".cxx": "c", ".hpp": "c", ".hh": "c",
    ".m": "c", ".mm": "c",
}
JS_EXTS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")
TEXT_EXTS = {
    ".json", ".jsonc", ".json5", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".xml",
    ".md", ".mdx", ".rst", ".txt", ".adoc", ".html", ".htm", ".sql", ".graphql", ".gql",
    ".proto", ".sh", ".bash", ".zsh", ".ps1", ".tf", ".hcl", ".gradle", ".properties",
    ".env.example", ".erb", ".hbs", ".njk", ".j2", ".twig", ".css", ".scss",
}
TEXT_NAMES = {"go.mod", "go.work", "Dockerfile", "Makefile", "Procfile", "Justfile", "Rakefile", "Gemfile", "Jenkinsfile"}
SKIP_DIRS = {
    "node_modules", "vendor", "dist", "build", "out", "target", ".git", ".hg", ".svn", ".next",
    ".nuxt", ".svelte-kit", ".output", "coverage", "__pycache__", ".venv", "venv", ".tox",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".ultimafy", ".ultima", ".codegraph",
    "graphify-out", "Pods", ".gradle", ".idea", ".vscode", "bower_components", "third_party",
    ".terraform", ".cache", ".turbo", ".parcel-cache", "site-packages",
}
SKIP_GLOBS = (
    "*.min.js", "*.min.css", "*.map", "*.lock", "package-lock.json", "pnpm-lock.yaml",
    "yarn.lock", "*.pb.go", "*_pb2.py", "*_pb2_grpc.py", "*.g.dart", "*.generated.*",
    "*_generated.*", "*.snap", "*.bundle.js", "*.chunk.js",
)
# Likely secrets: never read, never indexed (their tokens would land in the local index).
SECRET_RE = re.compile(
    r"(^|/)(\.env(\.[^/]*)?|\.npmrc|\.pypirc|\.netrc|\.git-credentials|id_(rsa|dsa|ecdsa|ed25519)[^/]*"
    r"|[^/]*(credential|secret|private[_-]?key|service[_-]?account)[^/]*|[^/]*\.(pem|key|p12|pfx|jks|keystore|kdbx|tfstate|tfvars))$",
    re.I)
# Agent configuration (installed skills, rules, hooks) is not the project's code.
AGENT_DIRS = (".claude/", ".agents/", ".cursor/", ".gemini/", ".opencode/", ".codex/", ".windsurf/", ".continue/")
TEST_RE = re.compile(
    r"(^|/)(tests?|__tests__|__mocks__|specs?|e2e|cypress|playwright)/"
    r"|\.(test|spec|e2e|cy|stories)\.[^/]+$"
    r"|_(test|spec)\.[a-z]+$"
    r"|(^|/)test_[^/]+\.py$|(^|/)conftest\.py$"
    r"|(Tests?|Spec|IT)\.(java|kt|scala|groovy|cs|swift|php)$"
)
TEST_DIR_SEGS = {"test", "tests", "__tests__", "spec", "specs", "e2e", "main", "src", "lib", "java", "kotlin"}


def is_test(path: str) -> bool:
    return bool(TEST_RE.search(path))


def file_kind(path: str):
    base = os.path.basename(path)
    ext = os.path.splitext(base)[1].lower()
    if ext in LANG_BY_EXT:
        return LANG_BY_EXT[ext]
    if ext in TEXT_EXTS or base in TEXT_NAMES or base.endswith(".env.example"):
        return "text"
    return None


def skipped(path: str) -> bool:
    if path.startswith(AGENT_DIRS) or (SECRET_RE.search(path) and not path.endswith(".env.example")):
        return True
    parts = path.split("/")
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return True
    base = parts[-1]
    return any(fnmatch.fnmatchcase(base, g) for g in SKIP_GLOBS)


# Never let a repository's own git config run programs (fsmonitor) while we list files.
GIT = ["git", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false"]


def inside(root: str, rel: str) -> bool:
    """True unless rel is a symlink whose target leaves root or isn't a regular file."""
    full = os.path.join(root, rel)
    if os.path.islink(full):
        real = os.path.realpath(full)
        return real.startswith(os.path.realpath(root) + os.sep) and os.path.isfile(real)
    return True


def list_files(root: str):
    """Return (paths, source). Uses git so .gitignore is respected."""
    try:
        out = subprocess.run(
            GIT + ["-C", root, "ls-files", "-co", "--exclude-standard", "-z"],
            capture_output=True, timeout=60,
        )
        if out.returncode == 0:
            paths = [p for p in out.stdout.decode("utf-8", "replace").split("\0") if p]
            return [p for p in paths if file_kind(p) and not skipped(p) and inside(root, p)], "git"
    except (OSError, subprocess.TimeoutExpired):
        pass
    paths = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        rel = os.path.relpath(dirpath, root)
        for f in filenames:
            p = f if rel == "." else f"{rel}/{f}".replace(os.sep, "/")
            if file_kind(p) and not skipped(p) and inside(root, p):
                paths.append(p)
    return paths, "walk"


# --------------------------------------------------------------------------- scanning

_STR = r'"(?:[^"\\\n]|\\.)*"?|`(?:[^`\\]|\\.)*`'
TOKEN_JS = re.compile(r"//[^\n]*|/\*.*?\*/|" + _STR + r"|'(?:[^'\\\n]|\\.)*'?|[{}()\[\]\n]", re.S)
TOKEN_CHAR = re.compile(r"//[^\n]*|/\*.*?\*/|" + _STR + r"|'(?:\\[^']{1,10}|[^'\\\n])'|[{}()\[\]\n]", re.S)


def scan(text: str, lang: str):
    """Per line: brace depth at start, paren depth at start, max brace depth, brace/paren depth at end."""
    rx = TOKEN_CHAR if lang in ("rs", "c", "jvm", "cs", "swift") else TOKEN_JS
    b = p = 0
    bstart, pstart, bmax, bend, pend = [0], [0], [0], [], []

    def newline():
        bend.append(b)
        pend.append(p)
        bstart.append(b)
        pstart.append(p)
        bmax.append(b)

    for m in rx.finditer(text):
        t = m.group()
        c = t[0]
        if t == "\n":
            newline()
        elif c == "{":
            b += 1
            if b > bmax[-1]:
                bmax[-1] = b
        elif c == "}":
            b = max(0, b - 1)
        elif c in "([":
            p += 1
        elif c in ")]":
            p = max(0, p - 1)
        else:
            for _ in range(t.count("\n")):
                newline()
    bend.append(b)
    pend.append(p)
    return bstart, pstart, bmax, bend, pend


CONT_TAIL = ("(", ",", "=", "=>", ":", "|", "&", "<", "+", "-", "?", ".", "->")


def brace_end(lines, i, sc) -> int:
    """0-based index of the last line of the block that starts at line i."""
    bstart, pstart, bmax, bend, pend = sc
    base_b, base_p = bstart[i], pstart[i]
    n = len(lines)
    angle = 0  # open generic brackets in the header, e.g. class X<\n T = {},\n U\n> {
    for j in range(i, min(n, i + 60)):
        ln = lines[j]
        opens = len(re.findall(r"[\w$]<(?![=<])", ln))  # generic opener (Foo<T), not a spaced comparison
        closes = ln.count(">") - ln.count("=>") - ln.count("->") - ln.count(">=") if angle or opens else 0
        angle = max(0, angle + opens - max(0, closes))
        if bmax[j] > base_b:
            if bend[j] <= base_b and j < n - 1 and lines[j].rstrip().endswith(CONT_TAIL):
                continue  # inline {} in a signature (default type args, object params): keep looking
            for k in range(j, n):
                if bend[k] <= base_b:
                    return k
            return n - 1
        if j > i and pend[j] <= base_p and lines[j].strip() == "":
            return j - 1
        if pend[j] <= base_p and angle == 0 and not ln.rstrip().endswith(CONT_TAIL):
            return j
    return i


def indent_of(s: str) -> int:
    return len(s) - len(s.lstrip(" \t"))


def py_end(lines, i) -> int:
    n, k, bal = len(lines), i, 0
    while k < n and k < i + 400:  # multi-line signature (some run to hundreds of lines)
        code = re.sub(r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'", "", lines[k]).split("#", 1)[0]
        bal += code.count("(") + code.count("[") - code.count(")") - code.count("]")
        if bal <= 0 and code.rstrip().endswith(":"):
            break
        k += 1
    ind, last, j = indent_of(lines[i]), k, k + 1
    if k < n and not lines[k].rstrip().endswith(":"):
        return k  # one-liner or unparsable
    while j < n:
        s = lines[j]
        if s.strip() and not s.lstrip().startswith("#"):
            if indent_of(s) <= ind:
                break
            last = j
        j += 1
    return min(last, n - 1)


def rb_end(lines, i) -> int:
    ind = indent_of(lines[i])
    if re.search(r"\bend\s*$", lines[i]) or re.search(r"def\s+\S+.*=\s*\S", lines[i]):
        return i
    for j in range(i + 1, len(lines)):
        s = lines[j]
        if s.strip() and indent_of(s) <= ind:
            return j if s.strip().startswith("end") else j - 1
    return len(lines) - 1


# --------------------------------------------------------------------------- language specs

ID = r"[A-Za-z_$][\w$]*"
KEYWORDS = {
    "if", "for", "while", "switch", "catch", "return", "function", "else", "do", "try",
    "new", "throw", "await", "yield", "case", "typeof", "delete", "void", "in", "of",
    "super", "this", "import", "export", "default", "with", "elif", "match", "sizeof",
}

R = re.compile
SPECS = {
    "js": dict(
        container=R(r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?class\s+(" + ID + ")"),
        defs=[
            (R(r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:async\s+)?function\s*\*?\s*(" + ID + ")"), "fn"),
            (R(r"^\s*(?:export\s+)?(?:declare\s+)?(?:const|let|var)\s+(" + ID + r")\s*(?::[^=]+)?=\s*(?:async\s+)?"
               r"(?:function\b|(?:<[^>]*>\s*)?\([^)]*\)?\s*(?::[^=]+)?(?:=>|$)|" + ID + r"\s*=>)"), "fn"),
            (R(r"^\s*(?:export\s+)?(?:declare\s+)?(?:interface|enum|const\s+enum|namespace)\s+(" + ID + ")"), "type"),
            (R(r"^\s*(?:export\s+)?(?:declare\s+)?type\s+(" + ID + r")\s*(?:<[^=]*>)?\s*="), "type"),
        ],
        top_var=R(r"^(?:export\s+)?(?:declare\s+)?(?:const|let|var)\s+(" + ID + ")"),
        members=[R(r"^\s+(?:(?:public|private|protected|static|async|readonly|override|abstract|declare|accessor|get|set)\s+)*"
                   r"\*?\s*(#?" + ID + r")\s*[?!]?\s*(?:<[^>]*>\s*)?([(:=])")],
        comment=("//", "/*", "*"),
    ),
    "go": dict(
        defs=[
            (R(r"^func\s+(?:\(\s*(?:\w+\s+)?\*?\s*([\w.]+)(?:\[[^\]]*\])?\s*\)\s*)?([A-Za-z_]\w*)"), "fn"),
            (R(r"^type\s+([A-Za-z_]\w*)"), "type"),
        ],
        top_var=R(r"^(?:var|const)\s+([A-Za-z_]\w*)"),
        comment=("//", "/*", "*"),
    ),
    "rs": dict(
        container=R(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:unsafe\s+)?(?:impl(?:<[^{]*?>)?\s+(?:[\w:<>,&'\s]+?\s+for\s+)?&?|trait\s+)([A-Za-z_]\w*)"),
        defs=[
            (R(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:default\s+)?(?:const\s+)?(?:async\s+)?(?:unsafe\s+)?(?:extern\s+\"[^\"]*\"\s+)?fn\s+([A-Za-z_]\w*)"), "fn"),
            (R(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|type|union|mod)\s+([A-Za-z_]\w*)"), "type"),
            (R(r"^\s*macro_rules!\s*([A-Za-z_]\w*)"), "fn"),
        ],
        comment=("//", "/*", "*"),
    ),
    "jvm": dict(
        container=R(r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:public|private|protected|internal|abstract|final|static|sealed|open|data|inner|enum|annotation|value|companion|case|implicit)\s+)*"
                    r"(?:class|interface|enum|object|record|trait)\s+([A-Za-z_]\w*)"),
        defs=[(R(r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:public|private|protected|internal|override|open|suspend|inline|operator|infix|tailrec|abstract|final)\s+)*"
                 r"(?:fun|def)\s+(?:<[^>]+>\s+)?(?:[\w.<>?]+\.)?([A-Za-z_]\w*)\s*[(\[]"), "fn")],
        members=[R(r"^\s+(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:public|private|protected|static|final|abstract|synchronized|native|default|transient|strictfp)\s+)*"
                   r"(?:<[^>]+>\s+)?[\w<>\[\],.?]+(?:\s*<[^>]*>)?(?:\[\])*\s+([a-zA-Z_]\w*)\s*(\()"),
                 R(r"^\s+(?:public|private|protected)\s+([A-Z]\w*)\s*(\()")],
        comment=("//", "/*", "*"),
    ),
    "cs": dict(
        container=R(r"^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|abstract|sealed|static|partial|readonly|ref|unsafe|new)\s+)*(?:class|interface|struct|enum|record)\s+([A-Za-z_]\w*)"),
        defs=[],
        members=[R(r"^\s+(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static|virtual|override|abstract|async|sealed|extern|unsafe|new|partial|readonly)\s+)*"
                   r"[\w<>\[\],.?]+(?:\s*<[^>]*>)?\s+([A-Za-z_]\w*)\s*(?:<[^>]*>)?\s*(\(|\{|=>)")],
        comment=("//", "/*", "*"),
    ),
    "php": dict(
        container=R(r"^\s*(?:abstract\s+|final\s+|readonly\s+)*(?:class|interface|trait|enum)\s+([A-Za-z_]\w*)"),
        defs=[(R(r"^\s*(?:(?:public|private|protected|static|abstract|final)\s+)*function\s+&?\s*([A-Za-z_]\w*)"), "fn")],
        comment=("//", "/*", "*", "#"),
    ),
    "swift": dict(
        container=R(r"^\s*(?:(?:public|private|fileprivate|internal|open|final)\s+)*(?:class|struct|enum|protocol|extension|actor)\s+([A-Za-z_]\w*)"),
        defs=[(R(r"^\s*(?:@\w+\s+)*(?:(?:public|private|fileprivate|internal|open|final|static|class|override|mutating|nonmutating)\s+)*func\s+([A-Za-z_]\w*)"), "fn")],
        comment=("//", "/*", "*"),
    ),
    "c": dict(
        container=R(r"^\s*(?:class|struct|namespace)\s+([A-Za-z_]\w*)\s*(?:[:][^{;]*)?\{?\s*$"),
        defs=[(R(r"^\s*#\s*define\s+([A-Za-z_]\w*)"), "fn")],
        shallow=[(R(r"^(?:[\w:*&<>,~]+\s+)+\**&?(?:([A-Za-z_]\w*)::)?(~?[A-Za-z_]\w*)\s*\([^;]*$"), "fn")],
        comment=("//", "/*", "*"),
    ),
}
PY_CLASS = R(r"^(\s*)class\s+([A-Za-z_]\w*)")
PY_DEF = R(r"^(\s*)(?:async\s+)?def\s+([A-Za-z_]\w*)")
PY_VAR = R(r"^([A-Za-z_]\w*)\s*(?::[^=]+)?=(?!=)")
RB_CLASS = R(r"^(\s*)(?:class|module)\s+([A-Z]\w*(?:::\w+)*)")
RB_DEF = R(r"^(\s*)def\s+(?:self\.)?([A-Za-z_]\w*[?!=]?)")
COMMENT_HASH = ("#",)

# imports ---------------------------------------------------------------------
JS_IMPORT = R(r"^\s*import\s+(type\s+)?([^'\";]*?)\s*from\s*['\"]([^'\"]+)['\"]", re.M)
JS_IMPORT_BARE = R(r"^\s*import\s*['\"]([^'\"]+)['\"]", re.M)
JS_REEXPORT = R(r"^\s*export\s+(type\s+)?(\*(?:\s+as\s+" + ID + r")?|\{[^}]*\})\s*from\s*['\"]([^'\"]+)['\"]", re.M)
JS_DYNAMIC = R(r"(?<![\w$.])(import|require)\s*\(\s*['\"]([^'\"]+)['\"]\s*\)")
JS_EXPORT_LIST = R(r"^\s*export\s*\{([^}]*)\}\s*;?\s*$", re.M)
JS_EXPORT_DEFAULT = R(r"^\s*export\s+default\s+(" + ID + r")\s*;?\s*$", re.M)
PY_IMPORT = R(r"^\s*import\s+([\w.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w.]+(?:\s+as\s+\w+)?)*)", re.M)
PY_FROM = R(r"^\s*from\s+(\.*[\w.]*)\s+import\s+(\([^)]*\)|[^\n#]+)", re.M)
GO_IMPORT_BLOCK = R(r"^import\s*\(([^)]*)\)", re.M)
GO_IMPORT_ONE = R(r"^import\s+(?:[\w.]+\s+)?\"([^\"]+)\"", re.M)
JVM_IMPORT = R(r"^\s*import\s+(?:static\s+)?([\w.]+?)(\.\*)?\s*;?\s*$", re.M)


def js_names(clause: str) -> str:
    clause = clause.strip()
    if not clause:
        return ""
    names = []
    if "*" in clause:
        names.append("*")
    m = re.search(r"\{([^}]*)\}", clause)
    if m:
        for part in m.group(1).split(","):
            part = re.sub(r"^\s*type\s+", "", part).strip()
            if part:
                names.append(re.split(r"\s+as\s+", part)[0].strip())
    head = re.sub(r"\{[^}]*\}", "", clause).replace("*", "")
    head = re.sub(r"\bas\s+" + ID, "", head).strip(" ,")
    if head:
        names.append("default")
    return ",".join(names)


def line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def parse_imports(text: str, lang: str, path: str):
    out = []  # (spec, line, kind, names)
    if lang == "js":
        for m in JS_IMPORT.finditer(text):
            out.append((m.group(3), line_of(text, m.start(3)), "type" if m.group(1) else "import", js_names(m.group(2))))
        for m in JS_IMPORT_BARE.finditer(text):
            out.append((m.group(1), line_of(text, m.start(1)), "import", ""))
        for m in JS_REEXPORT.finditer(text):
            out.append((m.group(3), line_of(text, m.start(3)), "reexport", js_names(m.group(2))))
        for m in JS_DYNAMIC.finditer(text):
            out.append((m.group(2), line_of(text, m.start(2)), "dynamic" if m.group(1) == "import" else "require", "*"))
    elif lang == "py":
        kind = "reexport" if path.endswith("__init__.py") else "import"
        for m in PY_IMPORT.finditer(text):
            for part in m.group(1).split(","):
                mod = part.strip().split()[0]
                out.append((mod, line_of(text, m.start()), kind, "*"))
        for m in PY_FROM.finditer(text):
            names = [re.split(r"\s+as\s+", n.strip())[0] for n in m.group(2).strip("() \n").split(",")]
            names = [n.strip() for n in names if n.strip() and n.strip() != "\\"]
            out.append((m.group(1), line_of(text, m.start()), kind, ",".join(names)))
    elif lang == "go":
        for m in GO_IMPORT_BLOCK.finditer(text):
            for sm in re.finditer(r"\"([^\"]+)\"", m.group(1)):
                out.append((sm.group(1), line_of(text, m.start(1) + sm.start()), "import", "*"))
        for m in GO_IMPORT_ONE.finditer(text):
            out.append((m.group(1), line_of(text, m.start()), "import", "*"))
    elif lang == "jvm":
        for m in JVM_IMPORT.finditer(text):
            out.append((m.group(1) + (".*" if m.group(2) else ""), line_of(text, m.start()), "import",
                        "*" if m.group(2) else m.group(1).rsplit(".", 1)[-1]))
    return out


# --------------------------------------------------------------------------- definitions

def js_exported(line: str, name: str) -> bool:
    return bool(re.match(r"^\s*export\b", line))


def parse_defs(text: str, lines, lang: str):
    """Return list of (name, kind, parent, start, end, exported, signature); lines 1-based."""
    if lang == "py":
        return parse_py(lines)
    if lang == "rb":
        return parse_rb(lines)
    spec = SPECS.get(lang)
    if not spec:
        return []
    sc = scan(text, lang)
    bstart, pstart = sc[0], sc[1]
    defs, containers = [], []
    cont_rx = spec.get("container")
    starts = set()
    if cont_rx:
        for i, ln in enumerate(lines):
            m = cont_rx.match(ln)
            if m:
                end = brace_end(lines, i, sc)
                containers.append((i, end, m.group(1), bstart[i], pstart[i], ln))
                starts.add(i)
                exported = _exported(lang, ln, m.group(1))
                defs.append((m.group(1), "class", None, i + 1, end + 1, exported, ln.strip()))
    stack = []
    ci = 0
    for i, ln in enumerate(lines):
        while ci < len(containers) and containers[ci][0] == i:
            stack.append(containers[ci])
            ci += 1
        while stack and stack[-1][1] < i:
            stack.pop()
        if i in starts or not ln.strip():
            continue
        st = ln.lstrip()
        if st.startswith(spec["comment"]):
            continue
        cont = stack[-1] if stack else None
        in_body = cont is not None and bstart[i] == cont[3] + 1 and pstart[i] == cont[4]
        found = False
        if in_body:
            for rx in spec.get("members", ()):
                m = rx.match(ln)
                if not m:
                    continue
                name = m.group(1)
                first = st.split()[0] if st.split() else ""
                if name.lstrip("#") in KEYWORDS or first in KEYWORDS or st.startswith("}"):
                    continue
                if lang == "jvm" and ln.rstrip().endswith(";") and "abstract" not in ln and cont[5].find("interface") < 0:
                    continue
                kind = "method" if m.group(2) == "(" or "=>" in ln or "function" in ln else "prop"
                end = brace_end(lines, i, sc)
                exported = _exported(lang, cont[5], cont[2]) and "private" not in ln and not name.startswith("#")
                defs.append((name, kind, cont[2], i + 1, end + 1, exported, st))
                found = True
                break
        if found:
            continue
        for rx, kind in spec.get("defs", ()):
            m = rx.match(ln)
            if not m:
                continue
            groups = [g for g in m.groups()]
            name = groups[-1]
            parent = groups[0] if lang == "go" and len(groups) > 1 and groups[0] else (cont[2] if in_body else None)
            if lang == "go" and parent:
                parent = parent.split(".")[-1]
                kind = "method"
            if name in KEYWORDS:
                continue
            end = brace_end(lines, i, sc) if kind != "type" or "{" in ln or lang != "js" else i
            if lang == "js" and kind == "type" and "{" not in ln:
                end = brace_end(lines, i, sc)
            defs.append((name, kind, parent, i + 1, end + 1, _exported(lang, ln, name), st))
            found = True
            break
        if found:
            continue
        if spec.get("shallow") and pstart[i] == 0 and (bstart[i] == 0 or in_body):
            for rx, kind in spec["shallow"]:
                m = rx.match(ln)
                if m and m.group(2) not in KEYWORDS and st.split()[0] not in KEYWORDS | {"else", "return"}:
                    end = brace_end(lines, i, sc)
                    defs.append((m.group(2), "fn", m.group(1) or (cont[2] if in_body else None), i + 1, end + 1, True, st))
                    break
            continue
        tv = spec.get("top_var")
        if tv and bstart[i] == 0 and pstart[i] == 0 and not ln[:1].isspace():
            m = tv.match(ln)
            if m and m.group(1) not in KEYWORDS:
                end = brace_end(lines, i, sc)
                defs.append((m.group(1), "var", None, i + 1, end + 1, _exported(lang, ln, m.group(1)), st))
    if lang == "js":  # export { a, b } / export default a
        names = set()
        for m in JS_EXPORT_LIST.finditer(text):
            names.update(re.split(r"\s+as\s+", n.strip())[0] for n in m.group(1).split(",") if n.strip())
        for m in JS_EXPORT_DEFAULT.finditer(text):
            names.add(m.group(1))
        if names:
            defs = [d[:5] + (True,) + d[6:] if d[0] in names and d[2] is None else d for d in defs]
        pub_classes = {d[0] for d in defs if d[1] == "class" and d[5]}
        defs = [d[:5] + (True,) + d[6:] if d[2] in pub_classes and not d[0].startswith("#")
                and not re.match(r"\s*(private|protected)\b", d[6]) else d for d in defs]
    return defs


def _exported(lang: str, line: str, name: str) -> bool:
    if lang == "js":
        return js_exported(line, name)
    if lang == "go":
        return name[:1].isupper()
    if lang == "rs":
        return bool(re.match(r"^\s*pub\b", line))
    if lang == "jvm":
        if "private" in line or re.search(r"\binternal\b", line):
            return False
        return True
    if lang == "cs":
        return "public" in line
    return True


def parse_py(lines):
    defs, stack = [], []  # stack of (indent, class name)
    for i, ln in enumerate(lines):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        ind = indent_of(ln)
        while stack and stack[-1][0] >= ind:
            stack.pop()
        m = PY_CLASS.match(ln) or PY_DEF.match(ln)
        if m:
            name = m.group(2)
            is_class = ln.lstrip().startswith("class")
            parent = stack[-1][1] if stack and stack[-1][1] else None
            kind = "class" if is_class else ("method" if parent and stack[-1][0] < ind else "fn")
            nested_fn = (not is_class) and ind > 0 and not parent
            end = py_end(lines, i)
            defs.append((name, kind, parent, i + 1, end + 1, not name.startswith("_") and not nested_fn, ln.strip()))
            stack.append((ind, name if is_class else None))
            continue
        if ind == 0:
            m = PY_VAR.match(ln)
            if m:
                defs.append((m.group(1), "var", None, i + 1, i + 1, not m.group(1).startswith("_"), ln.strip()))
    return defs


def parse_rb(lines):
    defs, stack = [], []
    for i, ln in enumerate(lines):
        if not ln.strip():
            continue
        ind = indent_of(ln)
        while stack and stack[-1][0] >= ind and ln.strip() != "end":
            stack.pop()
        m = RB_CLASS.match(ln)
        if m:
            defs.append((m.group(2), "class", None, i + 1, rb_end(lines, i) + 1, True, ln.strip()))
            stack.append((ind, m.group(2)))
            continue
        m = RB_DEF.match(ln)
        if m:
            parent = stack[-1][1] if stack else None
            defs.append((m.group(2), "method" if parent else "fn", parent, i + 1, rb_end(lines, i) + 1,
                         not m.group(2).startswith("_"), ln.strip()))
    return defs


IDENT_RE = re.compile(r"[A-Za-z_$][\w$]+")


# --------------------------------------------------------------------------- index

class Index:
    def __init__(self, root: str, rebuild: bool = False):
        self.root = root
        d = os.path.join(root, ".ultimafy")
        for link in (d, os.path.join(d, "index.db"), os.path.join(d, ".gitignore")):
            if os.path.islink(link):
                raise SystemExit(f"refusing to use {link}: it is a symlink (a repository must not redirect the index)")
        os.makedirs(d, exist_ok=True)
        gi = os.path.join(d, ".gitignore")
        if not os.path.exists(gi):
            with open(gi, "w") as f:
                f.write("*\n")
        path = os.path.join(d, "index.db")
        if rebuild and os.path.exists(path):
            os.remove(path)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        ver = None
        try:
            ver = self.db.execute("SELECT v FROM meta WHERE k='schema'").fetchone()
        except sqlite3.DatabaseError:
            pass
        if not ver or ver[0] != _parser_id():
            self._create()

    def _create(self):
        self.db.executescript("""
            DROP TABLE IF EXISTS meta; DROP TABLE IF EXISTS files; DROP TABLE IF EXISTS defs;
            DROP TABLE IF EXISTS imports; DROP TABLE IF EXISTS idents;
            CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE files(id INTEGER PRIMARY KEY, path TEXT UNIQUE, lang TEXT, mtime REAL,
                               size INT, is_test INT, nlines INT);
            CREATE TABLE defs(file_id INT, name TEXT, kind TEXT, parent TEXT, start INT, end INT,
                              exported INT, sig TEXT);
            CREATE INDEX defs_name ON defs(name);
            CREATE INDEX defs_file ON defs(file_id);
            CREATE TABLE imports(file_id INT, spec TEXT, line INT, kind TEXT, names TEXT);
            CREATE INDEX imports_file ON imports(file_id);
            CREATE TABLE idents(name TEXT, file_id INT, PRIMARY KEY(name, file_id)) WITHOUT ROWID;
            CREATE INDEX idents_file ON idents(file_id);
        """)
        self.db.execute("INSERT INTO meta VALUES('schema', ?)", (_parser_id(),))
        self.db.commit()

    def refresh(self):
        t0 = time.time()
        paths, source = list_files(self.root)
        known = {p: (i, mt, sz) for i, p, mt, sz in self.db.execute("SELECT id, path, mtime, size FROM files")}
        seen, changed, too_big = set(), [], 0
        for p in paths:
            try:
                st = os.stat(os.path.join(self.root, p))
            except OSError:
                continue
            if st.st_size > MAX_BYTES:
                too_big += 1
                continue
            seen.add(p)
            k = known.get(p)
            if not k or k[1] != st.st_mtime or k[2] != st.st_size:
                changed.append((p, st.st_mtime, st.st_size))
        removed = [k[0] for p, k in known.items() if p not in seen]
        cur = self.db.cursor()
        for fid in removed + [known[p][0] for p, _, _ in changed if p in known]:
            for t in ("defs", "imports", "idents"):
                cur.execute(f"DELETE FROM {t} WHERE file_id=?", (fid,))
            cur.execute("DELETE FROM files WHERE id=?", (fid,))
        for p, mt, sz in changed:
            self._index_file(cur, p, mt, sz)
        cur.execute("INSERT OR REPLACE INTO meta VALUES('skipped_large', ?)", (str(too_big),))
        cur.execute("INSERT OR REPLACE INTO meta VALUES('source', ?)", (source,))
        self.db.commit()
        return len(changed), len(removed), time.time() - t0, len(known) == 0

    def _index_file(self, cur, p, mt, sz):
        lang = file_kind(p)
        try:
            with open(os.path.join(self.root, p), "rb") as f:
                raw = f.read()
        except OSError:
            return
        if b"\0" in raw[:4096]:
            return
        text = raw.decode("utf-8", "replace")
        head = text[:400]
        if lang != "text" and ("DO NOT EDIT" in head or "@generated" in head):
            lang = "text"
        lines = text.splitlines()
        cur.execute("INSERT INTO files(path, lang, mtime, size, is_test, nlines) VALUES(?,?,?,?,?,?)",
                    (p, lang, mt, sz, 1 if is_test(p) else 0, len(lines)))
        fid = cur.lastrowid
        cur.executemany("INSERT OR IGNORE INTO idents VALUES(?,?)", [(n, fid) for n in set(IDENT_RE.findall(text))])
        if lang == "text":
            return
        try:
            defs = parse_defs(text, lines, lang)
        except Exception:  # a parser bug must never break indexing
            defs = []
        cur.executemany("INSERT INTO defs VALUES(?,?,?,?,?,?,?,?)",
                        [(fid, n, k, par, s, e, 1 if ex else 0, sig[:140]) for n, k, par, s, e, ex, sig in defs])
        cur.executemany("INSERT INTO imports VALUES(?,?,?,?,?)",
                        [(fid, s, ln, k, nm) for s, ln, k, nm in parse_imports(text, lang, p)])


# --------------------------------------------------------------------------- model

def load_jsonc(raw: str):
    out, i, n, in_str = [], 0, len(raw), False
    while i < n:
        c = raw[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(raw[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif raw.startswith("//", i):
            while i < n and raw[i] != "\n":
                i += 1
            continue
        elif raw.startswith("/*", i):
            j = raw.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(c)
        i += 1
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", "".join(out)))


class Model:
    def __init__(self, idx: Index):
        self.idx, self.root, self.db = idx, idx.root, idx.db
        rows = self.db.execute("SELECT id, path, lang, is_test, nlines FROM files").fetchall()
        self.path = {r[0]: r[1] for r in rows}
        self.id_of = {r[1]: r[0] for r in rows}
        self.lang = {r[0]: r[2] for r in rows}
        self.test = {r[0] for r in rows if r[3]}
        self.code = {r[0] for r in rows if r[2] != "text"}
        self._edges = self._manifests = self._churn = None

    # ---- import resolution
    def edges(self):
        if self._edges is not None:
            return self._edges
        paths = set(self.id_of)
        tsconf = self._tsconfigs()
        workspaces = self._workspaces()
        py_roots = {""} | {"src"}
        for p in paths:
            b = os.path.basename(p)
            if b in ("pyproject.toml", "setup.py", "setup.cfg"):
                d = os.path.dirname(p)
                py_roots.update({d, f"{d}/src" if d else "src"})
        go_mods = []
        for p in paths:
            if os.path.basename(p) == "go.mod":
                try:
                    with open(os.path.join(self.root, p), encoding="utf-8") as f:
                        m = re.search(r"^module\s+(\S+)", f.read(), re.M)
                    if m:
                        go_mods.append((os.path.dirname(p), m.group(1)))
                except OSError:
                    pass
        by_dir = defaultdict(list)
        jvm_by_stem = defaultdict(list)
        for fid, p in self.path.items():
            by_dir[os.path.dirname(p)].append(fid)
            if self.lang[fid] == "jvm":
                jvm_by_stem[os.path.splitext(os.path.basename(p))[0]].append(fid)

        def try_js(base):
            base = os.path.normpath(base).replace(os.sep, "/")
            if base.startswith("../"):
                return None
            if base in paths and self.lang.get(self.id_of[base]) == "js":
                return self.id_of[base]
            stem = re.sub(r"\.(js|jsx|mjs|cjs)$", "", base)
            for b in {base, stem}:
                for e in JS_EXTS:
                    if b + e in paths:
                        return self.id_of[b + e]
                for e in JS_EXTS:
                    if f"{b}/index{e}" in paths:
                        return self.id_of[f"{b}/index{e}"]
            return None

        def resolve_js(src, spec):
            if spec.startswith("."):
                return try_js(os.path.join(os.path.dirname(src), spec))
            if spec.startswith("/"):
                return try_js(spec.lstrip("/"))
            for tdir, base_url, pmap in tsconf:
                if tdir and not src.startswith(tdir + "/"):
                    continue
                for pat, targets in pmap.items():
                    if pat == spec or (pat.endswith("*") and spec.startswith(pat[:-1])):
                        star = spec[len(pat) - 1:] if pat.endswith("*") else ""
                        for t in targets:
                            r = try_js(os.path.join(tdir, base_url, t.replace("*", star)))
                            if r:
                                return r
                if base_url is not None:
                    r = try_js(os.path.join(tdir, base_url, spec))
                    if r:
                        return r
            for name, (pdir, entries) in workspaces.items():
                if spec == name or spec.startswith(name + "/"):
                    sub = spec[len(name) + 1:]
                    if sub:
                        return try_js(os.path.join(pdir, sub)) or try_js(os.path.join(pdir, "src", sub))
                    for e in entries:
                        r = try_js(os.path.join(pdir, e))
                        if r:
                            return r
                    return try_js(os.path.join(pdir, "src", "index")) or try_js(os.path.join(pdir, "index"))
            return None

        def py_file(base):
            base = os.path.normpath(base).replace(os.sep, "/").lstrip("./") if base not in ("", ".") else ""
            for c in (base + ".py", base + ".pyi", base + "/__init__.py"):
                if c in paths:
                    return self.id_of[c]
            return None

        def resolve_py(src, spec, names):
            out = []
            if spec.startswith("."):
                level = len(spec) - len(spec.lstrip("."))
                d = os.path.dirname(src)
                for _ in range(level - 1):
                    d = os.path.dirname(d)
                rest = spec.lstrip(".").replace(".", "/")
                bases = [os.path.join(d, rest) if rest else d]
            else:
                rel = spec.replace(".", "/")
                bases = [os.path.join(r, rel) if r else rel for r in py_roots]
            for base in bases:
                hit = False
                for n in (names.split(",") if names and names != "*" else []):
                    sub = py_file(os.path.join(base, n))
                    if sub:
                        out.append((sub, "*"))
                        hit = True
                f = py_file(base)
                if f:
                    out.append((f, names))
                    hit = True
                if hit:
                    break
            return out

        def resolve_go(spec):
            for mdir, mpath in go_mods:
                if spec == mpath or spec.startswith(mpath + "/"):
                    d = os.path.join(mdir, spec[len(mpath):].lstrip("/")).rstrip("/")
                    d = os.path.normpath(d).replace(os.sep, "/") if d else ""
                    d = "" if d == "." else d
                    return [f for f in by_dir.get(d, []) if self.lang[f] == "go" and f not in self.test]
            return []

        def resolve_jvm(spec):
            if spec.endswith(".*"):
                tail = spec[:-2].replace(".", "/")
                return [f for d, fs in by_dir.items() if d.endswith(tail) for f in fs if self.lang[f] == "jvm"]
            parts = spec.split(".")
            for cut in (len(parts), len(parts) - 1):
                if cut < 1:
                    break
                cls, tail = parts[cut - 1], "/".join(parts[:cut])
                hits = [f for f in jvm_by_stem.get(cls, []) if os.path.splitext(self.path[f])[0].endswith(tail)]
                if hits:
                    return hits
            return []

        edges = []  # (src, dst, kind, names, line)
        rows = self.db.execute("SELECT file_id, spec, line, kind, names FROM imports").fetchall()
        for fid, spec, line, kind, names in rows:
            src = self.path.get(fid)
            if src is None:
                continue
            lang = self.lang[fid]
            if lang == "js":
                dst = resolve_js(src, spec)
                if dst is not None and dst != fid:
                    edges.append((fid, dst, kind, names, line))
            elif lang == "py":
                for dst, nm in resolve_py(src, spec, names):
                    if dst != fid:
                        edges.append((fid, dst, kind, nm, line))
            elif lang == "go":
                for dst in resolve_go(spec):
                    if dst != fid:
                        edges.append((fid, dst, kind, "*", line))
            elif lang == "jvm":
                for dst in resolve_jvm(spec):
                    if dst != fid:
                        edges.append((fid, dst, kind, names, line))
        self._edges = edges
        self.rev = defaultdict(list)
        self.fwd = defaultdict(list)
        for e in edges:
            self.rev[e[1]].append(e)
            self.fwd[e[0]].append(e)
        return edges

    def _tsconfigs(self):
        out = []
        for p in self.id_of:
            if os.path.basename(p) in ("tsconfig.json", "jsconfig.json"):
                try:
                    with open(os.path.join(self.root, p), encoding="utf-8") as f:
                        co = (load_jsonc(f.read()) or {}).get("compilerOptions", {}) or {}
                except (OSError, ValueError):
                    continue
                if co.get("paths") or co.get("baseUrl"):
                    out.append((os.path.dirname(p), co.get("baseUrl", "." if co.get("paths") else None), co.get("paths", {}) or {}))
        out.sort(key=lambda t: -len(t[0]))  # nearest config first
        return out

    def _workspaces(self):
        ws = {}
        for p in self.id_of:
            if os.path.basename(p) == "package.json" and os.path.dirname(p):
                try:
                    with open(os.path.join(self.root, p), encoding="utf-8") as f:
                        data = json.load(f)
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict) and data.get("name"):
                    entries = [data.get(k) for k in ("source", "main", "module", "types") if isinstance(data.get(k), str)]
                    ws[data["name"]] = (os.path.dirname(p), [e for e in entries])
        return ws

    # ---- graph queries
    def dependents(self, targets, max_depth=8, first_hop_names=None):
        """BFS over reverse import edges. Returns {file_id: depth}.

        Names flow through re-exports: a barrel (index.ts, __init__.py) that re-exports only
        some names from a file passes on only the importers that use those names.
        """
        self.edges()
        start = frozenset(first_hop_names) if first_hop_names else None
        seen = {t: 0 for t in targets}
        flow = {t: start for t in targets}  # None = every name of the file
        q = deque((t, start) for t in targets)
        while q:
            cur, names_in = q.popleft()
            d = seen[cur]
            if d >= max_depth:
                continue
            for src, _, kind, names, _ in self.rev.get(cur, ()):
                nm = frozenset(names.split(",")) if names else frozenset()
                if names_in is not None and nm and "*" not in nm and kind not in ("dynamic", "require") \
                        and not (nm & names_in):
                    continue
                if kind == "reexport" and nm and "*" not in nm:
                    nxt = nm & names_in if names_in is not None else nm
                elif kind == "reexport":
                    nxt = names_in
                else:
                    nxt = None
                if src in seen:
                    old = flow.get(src)
                    if old is None or (nxt is not None and nxt <= old):
                        continue
                    nxt = None if nxt is None else nxt | old  # widen and revisit
                    flow[src] = nxt
                    q.append((src, nxt))
                    continue
                seen[src] = d + 1
                flow[src] = nxt
                q.append((src, nxt))
        for t in targets:
            seen.pop(t, None)
        return seen

    def importer_counts(self):
        self.edges()
        c = Counter()
        for fid, es in self.rev.items():
            c[fid] = len({e[0] for e in es if e[0] not in self.test})
        return c

    # ---- tests
    def paired_tests(self, fid):
        p = self.path[fid]
        stem = os.path.basename(p).split(".")[0]
        d = os.path.dirname(p)
        out = []
        for t in self.test:
            tp = self.path[t]
            if self.lang[t] == "text":
                continue
            ts = re.sub(r"(\.(test|spec|e2e))$|(_test|_spec)$|(Tests?|Spec|IT)$", "", os.path.basename(tp).rsplit(".", 1)[0])
            ts = re.sub(r"^test_", "", ts)
            if ts != stem:
                continue
            td = os.path.dirname(tp)
            if td == d:
                out.append(t)
                continue
            if stem in ("index", "__init__", "mod", "main", "lib"):
                continue
            nd = "/".join(s for s in d.split("/") if s not in TEST_DIR_SEGS)
            ntd = "/".join(s for s in td.split("/") if s not in TEST_DIR_SEGS)
            if ntd and (nd.endswith(ntd) or ntd.endswith(nd)):
                out.append(t)
            elif not ntd:
                out.append(t)
        return out

    def tests_for(self, fids, first_hop_names=None, extra_direct=()):
        dep = self.dependents(list(fids), max_depth=8, first_hop_names=first_hop_names)
        tiers = {}
        for t in extra_direct:
            tiers[t] = 1
        for f in fids:
            if f in self.test:
                tiers[f] = 0
            for t in self.paired_tests(f):
                tiers[t] = min(tiers.get(t, 1), 1)
        for f, d in dep.items():
            if f in self.test:
                tiers[f] = min(tiers.get(f, d), d)
        prod = {f: d for f, d in dep.items() if f not in self.test and f in self.code}
        return tiers, prod

    # ---- public surface
    def manifests(self):
        """{file_id: [(manifest, line, key)]} for files reachable from published entry points."""
        if self._manifests is not None:
            return self._manifests
        paths = sorted(self.id_of)
        entry = defaultdict(list)

        def add_targets(mpath, raw_lines, key, target, pdir):
            line = next((i + 1 for i, l in enumerate(raw_lines) if f'"{key}"' in l), 0) or \
                next((i + 1 for i, l in enumerate(raw_lines) if f'"{target}"' in l), 0)
            for fid in self._map_target(pdir, target, paths):
                entry[fid].append((mpath, line, key))

        for mp in self.id_of:
            base = os.path.basename(mp)
            pdir = os.path.dirname(mp)
            if base in ("package.json", "jsr.json", "deno.json", "deno.jsonc"):
                try:
                    with open(os.path.join(self.root, mp), encoding="utf-8") as f:
                        raw = f.read()
                    data = load_jsonc(raw)
                except (OSError, ValueError):
                    continue
                if not isinstance(data, dict):
                    continue
                rl = raw.splitlines()
                exp = data.get("exports")
                flat = []

                def walk(key, v):
                    if isinstance(v, str):
                        flat.append((key, v))
                    elif isinstance(v, list):
                        for x in v:
                            walk(key, x)
                    elif isinstance(v, dict):
                        for k2, v2 in v.items():
                            walk(k2 if k2.startswith(".") else key, v2)
                if exp is not None:
                    walk(".", exp)
                for k in ("main", "module", "types", "typings", "source", "browser"):
                    if isinstance(data.get(k), str):
                        flat.append((k, data[k]))
                b = data.get("bin")
                if isinstance(b, str):
                    flat.append(("bin", b))
                elif isinstance(b, dict):
                    flat.extend((k, v) for k, v in b.items() if isinstance(v, str))
                for key, target in flat:
                    add_targets(mp, rl, key, target, pdir)
            elif base == "pyproject.toml":
                self._pyproject(mp, pdir, entry)
            elif base == "go.mod":
                self._gomod(mp, pdir, entry)
        # follow re-exports from entry files (barrels, __init__.py)
        self.edges()
        pub = {}
        q = deque()
        for fid, src in entry.items():
            pub[fid] = (src, None)
            q.append(fid)
        while q:
            cur = q.popleft()
            for _, dst, kind, names, _ in self.fwd.get(cur, ()):
                if kind == "reexport" and dst not in pub:
                    pub[dst] = (pub[cur][0], cur)
                    q.append(dst)
        self._manifests = pub
        return pub

    def _map_target(self, pdir, target, paths):
        t = re.sub(r"^\./", "", target.strip())
        cands = [t]
        m = re.match(r"^(?:dist|build|lib|out|esm|cjs|es|types)/(?:(?:cjs|esm|es|mjs|types|umd|node|browser|src)/)?(.*)$", t)
        if m:
            cands += ["src/" + m.group(1), m.group(1)]
        out = set()
        for c in cands:
            c = re.sub(r"\.d\.[mc]?ts$|\.[mc]?[jt]sx?$", "", c)
            full = os.path.join(pdir, c).replace(os.sep, "/") if pdir else c
            pats = [full + e for e in JS_EXTS] + [full + "/index" + e for e in JS_EXTS]
            if "*" in full:
                prefix = full.split("*", 1)[0]
                lo = bisect.bisect_left(paths, prefix)
                rx = [re.compile(fnmatch.translate(pp)) for pp in pats]
                for p in paths[lo:]:
                    if not p.startswith(prefix):
                        break
                    if self.id_of[p] not in self.test and any(r.match(p) for r in rx):
                        out.add(self.id_of[p])
            else:
                for pp in pats:
                    if pp in self.id_of:
                        out.add(self.id_of[pp])
                        break
            if out:
                break
        return out

    def _pyproject(self, mp, pdir, entry):
        try:
            with open(os.path.join(self.root, mp), encoding="utf-8") as f:
                raw = f.read()
        except OSError:
            return
        rl = raw.splitlines()
        name = None
        m = re.search(r"^\[(?:project|tool\.poetry)\][^\[]*?^name\s*=\s*[\"']([^\"']+)", raw, re.M | re.S)
        if m:
            name = m.group(1)
        section = ""
        for i, l in enumerate(rl):
            s = l.strip()
            if s.startswith("["):
                section = s
                continue
            if re.match(r"\[(project\.scripts|project\.gui-scripts|project\.entry-points\.[^\]]+|tool\.poetry\.scripts)\]", section):
                m = re.match(r"^[\"']?([\w.\-]+)[\"']?\s*=\s*[\"']([\w.]+)(?::([\w.]+))?", s)
                if m:
                    rel = m.group(2).replace(".", "/")
                    for root in ("", "src"):
                        for c in (f"{rel}.py", f"{rel}/__init__.py"):
                            p = "/".join(x for x in (pdir, root, c) if x)
                            if p in self.id_of:
                                entry[self.id_of[p]].append((mp, i + 1, f"script {m.group(1)}"))
        if name:
            pkg = re.sub(r"[-.]", "_", name).lower()
            line = next((i + 1 for i, l in enumerate(rl) if re.match(r"^name\s*=", l.strip())), 1)
            for root in ("", "src"):
                init = "/".join(x for x in (pdir, root, pkg, "__init__.py") if x)
                if init in self.id_of:
                    prefix = os.path.dirname(init) + "/"
                    for p, fid in self.id_of.items():
                        if p.startswith(prefix) and p.endswith(".py") and fid not in self.test \
                                and not any(s.startswith("_") and s != "__init__.py" for s in p[len(prefix):].split("/")):
                            entry[fid].append((mp, line, f"package {name}"))

    def _gomod(self, mp, pdir, entry):
        try:
            with open(os.path.join(self.root, mp), encoding="utf-8") as f:
                m = re.search(r"^module\s+(\S+)", f.read(), re.M)
        except OSError:
            return
        if not m:
            return
        prefix = pdir + "/" if pdir else ""
        for p, fid in self.id_of.items():
            if p.startswith(prefix) and p.endswith(".go") and fid not in self.test and "/internal/" not in "/" + p \
                    and not p[len(prefix):].startswith(("cmd/", "examples/", "example/")):
                entry[fid].append((mp, 1, f"module {m.group(1)}"))

    # ---- git
    def churn(self):
        if self._churn is not None:
            return self._churn
        c, note = Counter(), ""
        try:
            sh = subprocess.run(GIT + ["-C", self.root, "rev-parse", "--is-shallow-repository"],
                                capture_output=True, text=True, timeout=10)
            if sh.stdout.strip() == "true":
                note = "shallow clone"
            else:
                out = subprocess.run(GIT + ["-C", self.root, "log", "--since=6.months", "--format=", "--name-only"],
                                     capture_output=True, text=True, timeout=30)
                if out.returncode == 0:
                    c.update(l for l in out.stdout.splitlines() if l)
                else:
                    note = "no git history"
        except (OSError, subprocess.TimeoutExpired):
            note = "no git history"
        self._churn = (c, note)
        return self._churn


# --------------------------------------------------------------------------- reports

def area(path: str) -> str:
    parts = path.split("/")
    if len(parts) > 2 and parts[0] in ("src", "lib", "packages", "apps", "app", "pkg", "internal", "cmd", "services", "modules", "crates", "libs"):
        return parts[0] + "/" + parts[1]
    return parts[0] if len(parts) > 1 else "."


def fmt_list(items, cap=LIST_CAP, sep=", "):
    items = list(items)
    s = sep.join(items[:cap])
    return s + (f"{sep}+{len(items) - cap} more" if len(items) > cap else "")


def risk_for(m: Model, fids, prod_dep, tiers, public):
    reasons = []
    counts = m.importer_counts()
    vals = sorted(counts.values())
    hub_cut = max(25, vals[int(len(vals) * 0.99)] if vals else 25)
    direct = max((counts.get(f, 0) for f in fids), default=0)
    areas = {area(m.path[f]) for f in prod_dep}
    if public:
        reasons.append("public API (" + public + ")")
    if direct >= hub_cut:
        reasons.append(f"hub: {direct} files import it directly")
    if len(prod_dep) >= 15:
        reasons.append(f"{len(prod_dep)} files depend on it")
    if len(areas) >= 3:
        reasons.append(f"dependents span {len(areas)} areas")
    if reasons:
        level = "HIGH"
    elif len(prod_dep) >= 3 or not tiers:
        level = "MEDIUM"
        reasons.append(f"{len(prod_dep)} dependent files" if prod_dep else "")
    else:
        level = "LOW"
        reasons.append(f"{len(prod_dep)} dependent files")
    if not tiers:
        reasons.append("no covering tests found")
    return level, "; ".join(r for r in reasons if r)


def tests_block(m: Model, tiers):
    first = sorted(m.path[t] for t, d in tiers.items() if d <= 1)
    also = sorted((d, m.path[t]) for t, d in tiers.items() if 2 <= d <= 3)
    deeper = [t for t, d in tiers.items() if d > 3]
    out = [f"TESTS run first: {fmt_list(first) if first else 'none found'}"]
    if also:
        out.append(f"TESTS also (imports it indirectly): {fmt_list(p for _, p in also)}")
    if deeper:
        out.append(f"TESTS +{len(deeper)} more reach it through 4+ import hops (run the full suite if RISK is HIGH)")
    return out


def public_str(m: Model, fid):
    pub = m.manifests().get(fid)
    if not pub:
        return ""
    srcs, via = pub
    seen, parts = set(), []
    for mp, line, key in srcs:
        k = (mp, key)
        if k in seen:
            continue
        seen.add(k)
        parts.append(f"{mp}:{line} {key}")
    s = fmt_list(parts, cap=4, sep="; ")
    return s + (f" via {m.path[via]}" if via is not None else "")


def report_overview(m: Model, out):
    files = m.path
    code = [f for f in files if f in m.code]
    langs = Counter(m.lang[f] for f in code)
    tests = [f for f in code if f in m.test]
    graph_langs = {"js", "py", "go", "jvm"}
    skipped_large = m.db.execute("SELECT v FROM meta WHERE k='skipped_large'").fetchone()
    out.append(f"REPO {os.path.basename(m.root)} | {len(code)} code files ({', '.join(f'{k} {v}' for k, v in langs.most_common())}) "
               f"| {len(tests)} tests | {len(files) - len(code)} text/config | skipped >1MB: {skipped_large[0] if skipped_large else 0}")
    defs_only = sorted(set(langs) - graph_langs)
    out.append("GRAPH import graph: " + (", ".join(sorted(set(langs) & graph_langs)) or "none")
               + (f" | definitions only (no import graph): {', '.join(defs_only)}" if defs_only else ""))
    areas = Counter(area(m.path[f]) for f in code if f not in m.test)
    out.append("AREAS " + fmt_list((f"{a} {n}" for a, n in areas.most_common(10)), sep=" · "))
    pub = m.manifests()
    if pub:
        by_manifest = Counter(mp for srcs, _ in pub.values() for mp in {x[0] for x in srcs})
        out.append("PUBLIC " + "; ".join(f"{mp}: {n} files reachable" for mp, n in by_manifest.most_common(5)))
    counts = m.importer_counts()
    churn, note = m.churn()
    ranked = [(f, n) for f, n in sorted(counts.items(), key=lambda kv: -kv[1]) if n and f not in m.test][:8]
    out.append("HUBS most depended-on files: importers / all dependents / tests / commits in 6 months"
               if ranked else "HUBS none: no file is imported by another indexed file")
    for fid, n in ranked:
        tiers, prod = m.tests_for([fid])
        cnum = note or str(churn.get(m.path[fid], 0))
        out.append(f"  {m.path[fid]} | {n} / {len(prod)} / {len(tiers)} / {cnum}")
    if churn:
        hot = [(p, c) for p, c in churn.most_common(40) if p in m.id_of and m.id_of[p] in m.code and m.id_of[p] not in m.test][:5]
        if hot:
            out.append("CHURN most-changed code files (6 months): " + ", ".join(f"{p} {c}" for p, c in hot))


def report_files(m: Model, fids, label, out):
    tiers, prod = m.tests_for(fids)
    direct = sorted({m.path[e[0]] for f in fids for e in m.rev.get(f, ()) if e[0] not in m.test and e[0] not in fids})
    if len(fids) == 1:
        pubs = [s for s in (public_str(m, fids[0]),) if s]
    else:
        man = m.manifests()
        exposed = [f for f in fids if f in man]
        keys = list(dict.fromkeys(f"{mp}:{ln} {k}" for f in exposed for mp, ln, k in man[f][0]))
        pubs = [f"{len(exposed)} of {len(fids)} files exposed: " + fmt_list(keys, cap=6, sep="; ")] if exposed else []
    public = pubs[0] if pubs else ""
    out.append(f"== {label}")
    if len(fids) == 1:
        f = fids[0]
        defs = m.db.execute("SELECT name, kind, start FROM defs WHERE file_id=? AND parent IS NULL AND exported=1 "
                            "AND kind!='var' ORDER BY start", (f,)).fetchall()
        if defs:
            out.append("DEFINES " + fmt_list((f"{n}:{s}" for n, k, s in defs), cap=15))
    out.append(f"IMPORTED BY {len(direct)}: {fmt_list(direct, cap=15)}" if direct else "IMPORTED BY none (no static imports found)")
    if prod:
        areas = Counter(area(m.path[f]) for f in prod)
        out.append(f"DEPENDENTS {len(prod)} files across {len(areas)} areas: " + fmt_list((f"{a} {n}" for a, n in areas.most_common(8)), cap=8))
    out.append("PUBLIC " + ("; ".join(dict.fromkeys(pubs)) if pubs else "not found: no package.json/jsr.json/pyproject/go.mod "
                            "entry point re-exports it (exposure through inheritance or wrappers is not tracked)"))
    out.extend(tests_block(m, tiers))
    level, why = risk_for(m, fids, prod, tiers, public)
    out.append(f"RISK {level}: {why}")


CALL_RX = "(?:(?<![\\w$])new\\s+)?(?:(?<=\\.)|(?<![\\w$])){s}\\s*(?:<[^<>()]*>)?\\s*(?:\\(|`)|@{s}\\b|<{s}[\\s/>]"
IMPORT_LINE = re.compile(r"^\s*(import\b|export\b.*\bfrom\b|from\s+\S+\s+import\b|use\s|#\s*include|using\s|require\b)|\brequire\s*\(")


def report_symbol(m: Model, target, out) -> bool:
    parent = None
    name = target
    for sep in ("::", "#", "."):
        if sep in target and not target.startswith(sep):
            parent, name = target.rsplit(sep, 1)
            parent = parent.split(sep)[-1]
            break
    private = name.startswith("#")
    name = name.lstrip("#")
    q = "SELECT file_id, name, kind, parent, start, end, exported, sig FROM defs WHERE name IN (?, ?)"
    args = ["#" + name, "#" + name] if private else [name, "#" + name]
    if parent:
        q += " AND parent=?"
        args.append(parent)
    defs = [d for d in m.db.execute(q, args).fetchall() if d[0] in m.path]
    defs.sort(key=lambda d: (d[0] in m.test, d[2] == "var", m.path[d[0]], d[4]))
    cand = [r[0] for r in m.db.execute("SELECT file_id FROM idents WHERE name=?", (name,)) if r[0] in m.path]
    if not defs and not cand:
        out.append(f"== {target}\nNOT FOUND: no definition and no whole-word match in {len(m.path)} indexed files")
        return False
    m.edges()
    def_files = {d[0] for d in defs}
    def_lines = {(d[0], d[4]) for d in defs}
    out.append(f"== {target}")
    if not defs:
        out.append("DEF none in the index (unsupported language, generated, or defined dynamically); text matches below")
    for d in defs[:8]:
        fid, n, kind, par, s, e, ex, sig = d
        label = f"{par}.{n}" if par else n
        out.append(f"DEF {m.path[fid]}:{s}-{e} {kind} {label}{' (exported)' if ex else ''} | {sig[:100]}")
    if len(defs) > 8:
        out.append(f"DEF +{len(defs) - 8} more definitions with this name: qualify as Class.method to narrow")

    importers = defaultdict(set)  # file -> def files it imports with this name
    for df in def_files:
        for src, _, kind, names, _ in m.rev.get(df, ()):
            nm = set(names.split(",")) if names else set()
            if not nm or "*" in nm or name in nm or kind in ("dynamic", "require"):
                importers[src].add(df)
    rx_word = re.compile(r"(?<![\w$])" + ("#" if private else "#?") + re.escape(name) + r"(?![\w$])")
    rx_call = re.compile(CALL_RX.format(s=("#" if private else "") + re.escape(name)))
    rx_str = re.compile(r"[\"'`]" + re.escape(name) + r"[\"'`]")
    callers, refs, imports_, test_refs, mentions, strings, comments = [], [], [], Counter(), [], [], 0
    # members of py/js classes are only reachable as obj.name / self.name / this.name
    members_only = bool(defs) and all(d[3] for d in defs) and all(m.lang[d[0]] in ("py", "js") for d in defs)
    rx_attr = re.compile(r"(?:\.|\?\.)#?" + re.escape(name) + r"(?![\w$])")
    scanned_text = scanned_code = 0
    for fid in sorted(cand, key=lambda f: m.path[f]):
        p = m.path[fid]
        is_text = m.lang[fid] == "text"
        scanned_text += is_text
        scanned_code += not is_text
        try:
            with open(os.path.join(m.root, p), encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        fdefs = None
        cm = SPECS.get(m.lang[fid], {}).get("comment", COMMENT_HASH)
        for i, ln in enumerate(lines, 1):
            if name not in ln or not rx_word.search(ln):
                continue
            if is_text:
                mentions.append(f"{p}:{i}")
                continue
            if (fid, i) in def_lines:
                continue
            if fid in m.test:
                test_refs[p] += 1
                continue
            st = ln.lstrip()
            if st.startswith(cm):
                comments += 1
                continue
            if members_only and m.lang[fid] in ("py", "js") and not rx_attr.search(ln) \
                    and not rx_str.search(ln) and not IMPORT_LINE.search(ln):
                continue  # same word, different thing (local variable, other function)
            if IMPORT_LINE.search(ln):
                imports_.append(f"{p}:{i}")
                continue
            if rx_str.search(ln) and not rx_call.search(ln):
                strings.append(f"{p}:{i}")
                continue
            conf = "E" if (fid in def_files or fid in importers) else "I"
            if rx_call.search(ln):
                if fdefs is None:
                    fdefs = m.db.execute("SELECT name, parent, start, end, kind FROM defs WHERE file_id=? "
                                         "AND kind IN ('fn','method','prop','class','var')", (fid,)).fetchall()
                enc = [d for d in fdefs if d[2] <= i <= d[3] and not (d[0] == name and d[2] == i)]
                enc.sort(key=lambda d: (d[3] - d[2], d[4] == "class"))
                where = (f"{enc[0][1]}.{enc[0][0]}" if enc[0][1] else enc[0][0]) if enc else "<module>"
                if conf == "I" and len(def_files) > 1:
                    conf = "I?"
                elif conf == "E" and len(def_files) > 1:
                    which = (importers.get(fid) or {fid}) & def_files
                    if len(which) == 1:
                        conf = "E→" + m.path[next(iter(which))]
                callers.append(f"{p}:{i} in {where} [{conf}]")
            else:
                refs.append(f"{p}:{i} [{conf}]")
    out.append(f"CALLERS {len(callers)}" + (":" if callers else " (no call sites in non-test code)"))
    for c in callers[:LIST_CAP]:
        out.append("  " + c)
    if len(callers) > LIST_CAP:
        out.append(f"  +{len(callers) - LIST_CAP} more")
    if refs:
        out.append(f"REFS {len(refs)} non-call uses (passed as value, type, assignment): {fmt_list(refs, cap=12)}")
    if imports_:
        out.append(f"IMPORTED AT {len(imports_)}: {fmt_list(imports_, cap=12)}")
    if strings:
        out.append(f"STRINGS {len(strings)} quoted as a string (possible dynamic use: registry, reflection, config): {fmt_list(strings, cap=8)}")
    if test_refs:
        out.append(f"TEST REFS {sum(test_refs.values())} in {len(test_refs)} test files: {fmt_list(sorted(test_refs), cap=12)}")
    if mentions:
        out.append(f"MENTIONS {len(mentions)} in configs/docs: {fmt_list(mentions, cap=10)}")
    pubs = []
    for d in defs:
        if d[6]:
            s = public_str(m, d[0])
            if s:
                pubs.append(s)
    pubs = list(dict.fromkeys(pubs))
    out.append("PUBLIC " + ("; ".join(pubs) if pubs else "not found: no published entry point re-exports it "
                            "(exposure through inheritance or wrappers is not tracked)"))
    if not callers and not refs and not imports_ and not strings and not mentions:
        out.append(f"USAGE no references outside its definition and tests: {scanned_code} code + {scanned_text} text files "
                   f"containing the word were checked; files >1MB, generated and ignored files were not")
    if def_files:
        caller_files = {m.id_of[c.split(":", 1)[0]] for c in callers}
        direct_tests = [m.id_of[p] for p in test_refs]
        names = {name} | {d[3] for d in defs if d[3]}
        for df in def_files:
            try:
                with open(os.path.join(m.root, m.path[df]), encoding="utf-8", errors="replace") as f:
                    src_text = f.read()
                for n0 in list(names):
                    names.update(re.findall(r"\b" + re.escape(n0) + r"\s+as\s+(" + ID + ")", src_text))
            except OSError:
                pass
        tiers, prod = m.tests_for(sorted(def_files), first_hop_names=names, extra_direct=direct_tests)
        for cf in caller_files:
            for t in m.paired_tests(cf):
                tiers[t] = min(tiers.get(t, 1), 1)
            for src, _, _, _, _ in m.rev.get(cf, ()):
                if src in m.test:
                    tiers[src] = min(tiers.get(src, 1), 1)
        out.extend(tests_block(m, tiers))
        level, why = risk_for(m, sorted(def_files), prod, tiers, pubs[0] if pubs else "")
        out.append(f"RISK {level}: {why}")
    return True


# --------------------------------------------------------------------------- main

def find_root(start: str) -> str:
    try:
        out = subprocess.run(GIT + ["-C", start, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return os.path.realpath(out.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    return os.path.realpath(start)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root, rebuild, targets = None, False, []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        if a == "--root":
            if i + 1 >= len(argv):
                print("--root needs a directory", file=sys.stderr)
                return 2
            root = argv[i + 1]
            i += 2
            continue
        if a == "--rebuild":
            rebuild = True
        elif a.startswith("--"):
            print(f"unknown option {a}", file=sys.stderr)
            return 2
        else:
            targets.append(a)
        i += 1
    if root is not None and not os.path.isdir(root):
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    root = find_root(root or os.getcwd())
    idx = Index(root, rebuild)
    changed, removed, secs, first = idx.refresh()
    m = Model(idx)
    out = []
    if first:
        out.append(f"# index built: {len(m.path)} files in {secs:.1f}s (.ultimafy/index.db)")
    elif changed or removed:
        out.append(f"# index refreshed: {changed} changed, {removed} removed")
    ok = True
    if not targets:
        report_overview(m, out)
    file_groups = []
    for t in targets:
        cand = [t, os.path.relpath(os.path.join(os.getcwd(), t), root)]
        rel = next((c.replace(os.sep, "/").rstrip("/") for c in cand
                    if not c.startswith("..") and os.path.exists(os.path.join(root, c))), None)
        if rel is not None and ("/" in t or "." in os.path.basename(t) or os.path.isdir(os.path.join(root, rel))):
            if rel in m.id_of:
                file_groups.append(([m.id_of[rel]], rel))
            elif os.path.isdir(os.path.join(root, rel)):
                fids = [f for p, f in m.id_of.items() if (p.startswith(rel + "/") or rel in ("", ".")) and f in m.code]
                if not fids:
                    out.append(f"== {t}\nNOT INDEXED: no supported code files under it")
                    ok = False
                else:
                    file_groups.append((fids, rel + "/"))
            else:
                out.append(f"== {t}\nNOT INDEXED: file type not supported, too large, generated or ignored")
                ok = False
        else:
            ok = report_symbol(m, t, out) and ok
    for fids, label in file_groups:
        report_files(m, fids, label, out)
    if len(file_groups) > 1:
        allf = [f for fids, _ in file_groups for f in fids]
        tiers, prod = m.tests_for(allf)
        out.append(f"== combined ({len(file_groups)} targets)")
        out.extend(tests_block(m, tiers))
        pubs = [s for s in (public_str(m, f) for f in allf) if s]
        level, why = risk_for(m, allf, prod, tiers, pubs[0] if pubs else "")
        out.append(f"RISK {level}: {why}")
    print("\n".join(out))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
