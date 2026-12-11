"""Tests for ultimafy-graph/scripts/ug.py. Run: python3 -m unittest discover -s tests"""

import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

UG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ultimafy-graph", "scripts", "ug.py")


def write(root, files):
    for path, body in files.items():
        full = os.path.join(root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(textwrap.dedent(body).lstrip("\n"))


def git_init(root):
    subprocess.run(["git", "init", "-q", root], check=True)


def ug(root, *args):
    r = subprocess.run([sys.executable, "-I", UG, "--root", root, *args], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def section(out, header):
    """Return the lines of one '== target' block."""
    lines, on = [], False
    for ln in out.splitlines():
        if ln.startswith("== "):
            on = ln == f"== {header}"
            continue
        if on:
            lines.append(ln)
    return "\n".join(lines)


TS_REPO = {
    "package.json": """
        {
          "name": "tslib",
          "exports": {
            ".": { "types": "./dist/types/index.d.ts", "import": "./dist/index.js" },
            "./utils/*": { "import": "./dist/utils/*.js" }
          }
        }
    """,
    "tsconfig.json": """
        {
          // comments and trailing commas are allowed here
          "compilerOptions": { "baseUrl": ".", "paths": { "@/*": ["src/*"], }, },
        }
    """,
    "src/index.ts": """
        export * from './core'
        export { Engine } from './engine'
    """,
    "src/core.ts": """
        import { helper } from './internal/helper'

        export function used(x: number): number {
          return helper() + x
        }
    """,
    "src/internal/helper.ts": """
        export const helper = (): number => {
          return 1
        }

        export function dead(): void {}

        export function onlyNamedInConfig(): void {}

        export function viaString(): void {}
    """,
    "src/app.ts": """
        import { helper } from '@/internal/helper'
        import { used } from './core'

        const handlers = { run: 'viaString' }

        export function main() {
          return used(helper())
        }
    """,
    "src/engine.ts": """
        export class Engine<
          T extends object = {},
          U = string
        > {
          #state = 0
          start(input: T): void {
            this.#tick()
          }
          #tick() {
            this.#state++
          }
        }
    """,
    "src/cmp.ts": """
        export const lt = (a: number, b: number) => a < b
        export function after(): void {}
    """,
    "src/utils/fmt.ts": """
        export const fmt = (s: string) => s.trim()
    """,
    "src/core.test.ts": """
        import { used } from './core'
        test('used', () => expect(used(1)).toBe(2))
    """,
    "tests/helper.test.ts": """
        import { helper } from '../src/internal/helper'
        test('helper', () => expect(helper()).toBe(1))
    """,
    "config/jobs.yml": """
        jobs:
          - onlyNamedInConfig
    """,
}

PY_REPO = {
    "pyproject.toml": """
        [build-system]
        requires = ["setuptools"]

        [project]
        name = "mypkg"
        version = "0.1.0"

        [project.scripts]
        mycli = "mypkg.cli:main"
    """,
    "src/mypkg/__init__.py": """
        from .core import run
    """,
    "src/mypkg/core.py": """
        def run(value):
            return Engine().start(value)


        class Engine:
            def start(self, value):
                edges = [value]
                return self._step(edges)

            def _step(
                self,
                edges,
            ):
                return edges


        def _unused_private():
            return None
    """,
    "src/mypkg/cli.py": """
        from mypkg.core import run


        def main():
            return run(1)


        def dispatch(obj):
            return getattr(obj, "start")
    """,
    "tests/test_core.py": """
        from mypkg.core import Engine


        def test_start():
            assert Engine().start(2) == [2]
    """,
}

GO_REPO = {
    "go.mod": "module example.com/m\n\ngo 1.22\n",
    "main.go": """
        package main

        import (
        	"fmt"
        	"example.com/m/pkg/util"
        )

        func main() {
        	fmt.Println(util.Helper())
        }
    """,
    "pkg/util/util.go": """
        package util

        type Box struct{ n int }

        func (b *Box) Size() int {
        	return b.n
        }

        func Helper() int {
        	return (&Box{n: 1}).Size()
        }
    """,
    "pkg/util/util_test.go": """
        package util

        import "testing"

        func TestHelper(t *testing.T) {
        	if Helper() != 1 {
        		t.Fatal("bad")
        	}
        }
    """,
    "internal/x/x.go": """
        package x

        func Hidden() int { return 2 }
    """,
}


class TypeScriptRepo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        write(cls.root, TS_REPO)
        git_init(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_overview(self):
        code, out = ug(self.root)
        self.assertEqual(code, 0, out)
        self.assertIn("GRAPH import graph: js", out)
        self.assertIn("src/internal/helper.ts", out)  # most-imported file is a hub

    def test_unused_symbol(self):
        code, out = ug(self.root, "dead")
        self.assertEqual(code, 0, out)
        block = section(out, "dead")
        self.assertIn("DEF src/internal/helper.ts:5-5 fn dead (exported)", block)
        self.assertIn("CALLERS 0", block)
        self.assertIn("USAGE no references", block)
        self.assertIn("PUBLIC not found", block)

    def test_config_mention_blocks_unused_verdict(self):
        _, out = ug(self.root, "onlyNamedInConfig")
        block = section(out, "onlyNamedInConfig")
        self.assertIn("MENTIONS 1 in configs/docs: config/jobs.yml:2", block)
        self.assertNotIn("USAGE no references", block)

    def test_string_use_is_flagged(self):
        _, out = ug(self.root, "viaString")
        block = section(out, "viaString")
        self.assertIn("STRINGS 1", block)
        self.assertIn("src/app.ts:4", block)
        self.assertNotIn("USAGE no references", block)

    def test_callers_with_alias_resolution(self):
        _, out = ug(self.root, "helper")
        block = section(out, "helper")
        self.assertIn("src/core.ts:4 in used [E]", block)
        self.assertIn("src/app.ts:7 in main [E]", block)  # resolved through tsconfig paths "@/*"
        self.assertIn("tests/helper.test.ts", block)

    def test_wildcard_export_is_public(self):
        _, out = ug(self.root, "fmt")
        block = section(out, "fmt")
        self.assertIn("PUBLIC package.json:", block)
        self.assertIn("./utils/*", block)
        self.assertIn("RISK HIGH", block)

    def test_barrel_reexport_is_public(self):
        _, out = ug(self.root, "used")
        self.assertIn("via src/index.ts", section(out, "used"))

    def test_class_members_and_private_methods(self):
        _, out = ug(self.root, "Engine.start", "#tick")
        start = section(out, "Engine.start")
        self.assertIn("DEF src/engine.ts:6-8 method Engine.start (exported)", start)
        tick = section(out, "#tick")
        self.assertIn("DEF src/engine.ts:9-11 method Engine.#tick", tick)
        self.assertIn("src/engine.ts:7 in Engine.start [E]", tick)

    def test_file_target_tests(self):
        _, out = ug(self.root, "src/internal/helper.ts")
        block = section(out, "src/internal/helper.ts")
        self.assertIn("IMPORTED BY 2: src/app.ts, src/core.ts", block)
        self.assertIn("TESTS run first: tests/helper.test.ts", block)
        self.assertIn("src/core.test.ts", block)  # reaches helper through core.ts

    def test_directory_and_combined(self):
        _, out = ug(self.root, "src/internal", "src/utils/fmt.ts")
        self.assertIn("== src/internal/", out)
        self.assertIn("== combined (2 targets)", out)

    def test_comparison_does_not_extend_definition(self):
        _, out = ug(self.root, "lt", "after")
        self.assertIn("DEF src/cmp.ts:1-1 fn lt", out)
        self.assertIn("DEF src/cmp.ts:2-2 fn after", out)

    def test_not_found_exit_code(self):
        code, out = ug(self.root, "noSuchSymbolAnywhere")
        self.assertEqual(code, 1)
        self.assertIn("NOT FOUND", out)

    def test_bad_option(self):
        code, _ = ug(self.root, "--nope")
        self.assertEqual(code, 2)


class PythonRepo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        write(cls.root, PY_REPO)
        git_init(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_function_callers_and_public(self):
        _, out = ug(self.root, "run")
        block = section(out, "run")
        self.assertIn("DEF src/mypkg/core.py:1-2 fn run (exported)", block)
        self.assertIn("src/mypkg/cli.py:5 in main [E]", block)
        self.assertIn("PUBLIC pyproject.toml:", block)

    def test_method_lookup_ignores_same_named_locals(self):
        _, out = ug(self.root, "Engine.start", "Engine._step")
        start = section(out, "Engine.start")
        self.assertIn("DEF src/mypkg/core.py:6-8 method Engine.start", start)
        self.assertIn("src/mypkg/core.py:2 in run [E]", start)
        self.assertIn("STRINGS 1", start)  # getattr(obj, "start")
        step = section(out, "Engine._step")
        self.assertIn("DEF src/mypkg/core.py:10-14 method Engine._step", step)  # multi-line signature
        self.assertIn("src/mypkg/core.py:8 in Engine.start [E]", step)

    def test_private_unused(self):
        _, out = ug(self.root, "_unused_private")
        block = section(out, "_unused_private")
        self.assertIn("CALLERS 0", block)
        self.assertIn("USAGE no references", block)

    def test_file_tests_and_script_entry(self):
        _, out = ug(self.root, "src/mypkg/core.py", "src/mypkg/cli.py")
        core = section(out, "src/mypkg/core.py")
        self.assertIn("tests/test_core.py", core)
        cli = section(out, "src/mypkg/cli.py")
        self.assertIn("script mycli", cli)


class GoRepo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        write(cls.root, GO_REPO)
        git_init(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_go_callers_tests_public(self):
        _, out = ug(self.root, "Helper", "Box.Size", "Hidden")
        helper = section(out, "Helper")
        self.assertIn("main.go:9 in main [E]", helper)
        self.assertIn("pkg/util/util_test.go", helper)
        self.assertIn("PUBLIC go.mod:1 module example.com/m", helper)
        self.assertIn("DEF pkg/util/util.go:5-7 method Box.Size (exported)", section(out, "Box.Size"))
        self.assertIn("PUBLIC not found", section(out, "Hidden"))  # internal/ is not importable


class Incremental(unittest.TestCase):
    def test_refresh_and_removal(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {"a.py": "def alpha():\n    return 1\n", "b.py": "from a import alpha\n\nalpha()\n"})
            git_init(root)
            code, out = ug(root, "alpha")
            self.assertEqual(code, 0, out)
            self.assertIn("b.py:3 in <module> [E]", out)
            time.sleep(0.05)
            write(root, {"a.py": "def alpha():\n    return 1\n\n\ndef beta():\n    return alpha()\n"})
            os.remove(os.path.join(root, "b.py"))
            _, out = ug(root, "alpha")
            self.assertIn("index refreshed: 1 changed, 1 removed", out)
            self.assertIn("a.py:6 in beta [E]", out)
            self.assertNotIn("b.py", out)

    def test_long_python_signature(self):
        params = "".join(f"    p{i}: int = 0,\n" for i in range(80))
        body = f"def long(\n{params}):\n    return helper()\n\n\ndef helper():\n    return 1\n"
        with tempfile.TemporaryDirectory() as root:
            write(root, {"m.py": body})
            _, out = ug(root, "helper")
            self.assertIn("m.py:83 in long [E]", out)

    def test_works_without_git(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {"lib/x.js": "export function x() {}\n", "node_modules/y/index.js": "export function x() {}\n"})
            code, out = ug(root, "x")
            self.assertEqual(code, 0, out)
            self.assertIn("DEF lib/x.js:1-1 fn x", out)
            self.assertNotIn("node_modules", out)
            self.assertTrue(os.path.exists(os.path.join(root, ".ultimafy", ".gitignore")))

    def test_agent_config_dirs_are_not_indexed(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {"app.py": "def real():\n    return 1\n",
                         ".claude/skills/some-skill/scripts/tool.py": "def real():\n    return 2\n"})
            git_init(root)
            _, out = ug(root, "real")
            self.assertIn("DEF app.py:1-2 fn real", out)
            self.assertNotIn(".claude", out)


class Safety(unittest.TestCase):
    def test_symlink_outside_repo_is_never_read(self):
        with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as root:
            write(outside, {"credentials.yml": "aws_secret_access_key: LEAKME_SECRET_VALUE\n",
                            "notes.yml": "token: LEAKME_SECRET_VALUE\n"})
            write(root, {"app.py": "def run():\n    return 1\n", "inside.py": "def ok():\n    return 2\n"})
            os.symlink(os.path.join(outside, "notes.yml"), os.path.join(root, "config.yml"))
            os.symlink(os.path.join(root, "inside.py"), os.path.join(root, "alias.py"))
            git_init(root)
            code, out = ug(root, "LEAKME_SECRET_VALUE")
            self.assertEqual(code, 1)
            self.assertIn("NOT FOUND", out)
            _, out = ug(root, "ok")
            self.assertIn("DEF inside.py", out)  # symlinks that stay inside the repo still work

    def test_secret_files_are_not_indexed(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {".env": "API_TOKEN_VALUE_X=1\n", "config/credentials.json": '{"API_TOKEN_VALUE_X": 1}\n',
                         "deploy/server.key.json": "{}\n", ".env.example": "API_TOKEN_VALUE_X=\n"})
            git_init(root)
            _, out = ug(root, "API_TOKEN_VALUE_X")
            self.assertIn(".env.example", out)  # templates are fine
            self.assertNotIn("credentials.json", out)
            self.assertNotRegex(out, r"(^|\s)\.env:")

    def test_symlinked_index_dir_is_refused(self):
        with tempfile.TemporaryDirectory() as elsewhere, tempfile.TemporaryDirectory() as root:
            write(root, {"a.py": "def a():\n    return 1\n"})
            os.symlink(elsewhere, os.path.join(root, ".ultimafy"))
            code, out = ug(root, "a")
            self.assertNotEqual(code, 0)
            self.assertIn("refusing", out)
            self.assertEqual(os.listdir(elsewhere), [])


if __name__ == "__main__":
    unittest.main()
