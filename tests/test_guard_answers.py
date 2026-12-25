"""The guards of the liaison, a spec executor and a critic (hooks/*_guard.py, hooks/answer.py) end every call with an
answer: their settings and their exit codes. As Claude Code runs them: the settings' own command line."""
import tests  # noqa: F401 — hide the machine's settings
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import platforms
from core import criticscope, specmode
from hosts import common

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KINDS = ("liaison", "spec", "critic")
PASSES = {"liaison": ("Bash", {"command": "hub bus contact ls"})}


class Guards(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="guards-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        specmode.write_projection(self.tmp, "maps-1", {"task": "d7", "path": "specs/d7/spec.md", "boss": "maps",
                                                       "open": True})
        self.passes = {**PASSES, "spec": ("Write", {"file_path": specmode.abs_path(self.tmp, "specs/d7/spec.md")}),
                       "critic": ("Read", {"file_path": os.path.join(self.tmp, "a.py")})}

    def hook(self, kind, repo=None, python=None):
        """The guard's entry of the settings of this kind of session; repo — a copy of the code it is run from."""
        path = common.write_hook_settings(os.path.join(self.tmp, "s.json"), python=python, **{kind: True})
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if repo:
            text = text.replace(json.dumps(ROOT)[1:-1], json.dumps(repo)[1:-1])
        return json.loads(text)["hooks"]["PreToolUse"][0]["hooks"][0]

    def run_hook(self, hook, given, own=False):
        argv = [hook["command"], *hook["args"]] if "args" in hook else ["/bin/sh", "-c", hook["command"]]
        if own:   # the guard's own exit code, as in the exec form: without the ending of the shell's line
            argv = argv[:2] + [line.removesuffix(common.ENDS) for line in argv[2:]]
        env = {**os.environ, "HUB_STATE_DIR": self.tmp, "HUB_SESSION": "maps-1",
               criticscope.READ_ENV: json.dumps([self.tmp])}
        given = given if isinstance(given, bytes) else json.dumps(given).encode()
        return subprocess.run(argv, input=given, capture_output=True, env=env, timeout=60)

    def copy(self):
        """The code the guards load, in a folder of its own: a test breaks a file there."""
        repo = os.path.join(self.tmp, "code")
        for d in ("hooks", "core", "platforms", "i18n"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(repo, d), dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        return repo

    def call(self, kind):
        tool, given = self.passes[kind]
        return {"tool_name": tool, "tool_input": given, "cwd": self.tmp}

    def test_their_work_goes_on(self):
        for kind in KINDS:
            r = self.run_hook(self.hook(kind), self.call(kind))
            said = json.loads(r.stdout or b"{}").get("hookSpecificOutput", {}).get("permissionDecision")
            self.assertEqual((r.returncode, said, r.stderr), (0, "allow" if kind == "critic" else None, b""), kind)
            r = self.run_hook(self.hook(kind), {"tool_name": "Write", "tool_input": {"file_path": "/home/x/a"}})
            self.assertEqual((r.returncode, json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"]), (0, "deny"))

    def test_the_time_and_the_ending_of_the_settings(self):
        from hooks import answer
        for kind in KINDS:
            hook = self.hook(kind)
            self.assertGreater(hook["timeout"], 10 * answer.LIMIT, kind)   # the guard's own limit comes first
            self.assertLess(hook["timeout"] * 1000, 2 ** 31, kind)   # a longer timer of Node fires at once
            if "args" not in hook:
                self.assertTrue(hook["command"].endswith(common.ENDS), kind)

    def test_an_input_that_is_no_call(self):
        deep = b'{"tool_name": "Read", "tool_input": ' + b"[" * 200000 + b"]" * 200000 + b"}"
        for kind in KINDS:
            for given in (b"", b"\xff\x00{", b"null", b"[]", b'"x"', b"{}", b'{"tool_name": ["Write"]}', deep,
                          {"tool_name": self.passes[kind][0], "tool_input": "x"}):
                r = self.run_hook(self.hook(kind), given, own=True)
                self.assertEqual((r.returncode, r.stdout), (2, b""), (kind, given[:40] if isinstance(given, bytes) else given))
                self.assertIn(b"was not run", r.stderr, kind)

    def test_code_that_does_not_load(self):
        repo = self.copy()
        for kind, module in (("liaison", "liaison.py"), ("spec", "specmode.py"), ("critic", "critic.py")):
            with open(os.path.join(repo, "core", module), "w", encoding="utf-8") as f:
                f.write("from core import gone\n")
            r = self.run_hook(self.hook(kind, repo), self.call(kind), own=True)
            self.assertEqual(r.returncode, 2, kind)
            self.assertIn(b"ImportError", r.stderr, kind)
        os.remove(os.path.join(repo, "hooks", "answer.py"))
        for kind in KINDS:
            self.assertEqual(self.run_hook(self.hook(kind, repo), self.call(kind), own=True).returncode, 2, kind)
            os.remove(os.path.join(repo, "hooks", kind + "_guard.py"))
            self.assertEqual(self.run_hook(self.hook(kind, repo), self.call(kind), own=True).returncode, 2, kind)

    def test_a_guard_past_its_own_limit(self):
        repo = self.copy()
        with open(os.path.join(repo, "hooks", "answer.py"), encoding="utf-8") as f:
            text = f.read()
        with open(os.path.join(repo, "hooks", "answer.py"), "w", encoding="utf-8") as f:
            f.write(text.replace("LIMIT = 120 ", "LIMIT = 0.5 "))
        for kind, module in (("liaison", "liaison.py"), ("spec", "specmode.py"), ("critic", "critic.py")):
            with open(os.path.join(repo, "core", module), "a", encoding="utf-8") as f:
                f.write("\nimport time\ntime.sleep(30)\n")
            r = self.run_hook(self.hook(kind, repo), self.call(kind), own=True)
            self.assertEqual(r.returncode, 2, kind)
            self.assertIn(b"0.5 s", r.stderr, kind)

    @unittest.skipIf("args" in platforms.current.hook_command("p", "h"), "the settings run the guard without a shell here")
    def test_a_guard_that_was_ended_or_has_no_python(self):
        repo = self.copy()
        for kind, module in (("liaison", "liaison.py"), ("spec", "specmode.py"), ("critic", "critic.py")):
            with open(os.path.join(repo, "core", module), "w", encoding="utf-8") as f:
                f.write("import os\nos.kill(os.getpid(), 9)\n")
            self.assertEqual(self.run_hook(self.hook(kind, repo), self.call(kind)).returncode, 2, kind)
            gone = self.hook(kind, python=os.path.join(self.tmp, "no-python"))
            self.assertEqual(self.run_hook(gone, self.call(kind)).returncode, 2, kind)

    def test_the_line_of_codex_ends_as_theirs(self):
        from hosts import codex_rules
        hook, why = codex_rules._hook()
        if "args" in platforms.current.hook_command("p", "h"):
            return   # there an exit code does not count for Codex: the hook's own deny does (hooks/deny_hint.run)
        self.assertIsNone(why)
        for ended in ("/bin/sh -c 'kill -9 $$' 2>/dev/null", os.path.join(self.tmp, "no-python") + " 2>/dev/null", "exit 1"):
            r = self.run_hook({**hook, "command": hook["command"].replace(hook["command"].removesuffix(common.ENDS),
                                                                          f"({ended})")}, self.call("liaison"))
            self.assertEqual(r.returncode, 2, ended)
            self.assertIn(b"was not run", r.stderr, ended)   # the word Codex asks for

    def test_the_hook_of_codex_past_its_limit(self):
        repo = self.copy()
        path = os.path.join(repo, "hooks", "deny_hint.py")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace("LIMIT = 120 ", "LIMIT = 0.5 "))
        with open(os.path.join(repo, "platforms", "__init__.py"), "a", encoding="utf-8") as f:
            f.write("\nimport time\ntime.sleep(30)\n")
        r = subprocess.run([sys.executable, path], input=json.dumps(self.call("liaison")).encode(), capture_output=True,
                           env={**os.environ, "HUB_ON_CODEX": "1", "HUB_STATE_DIR": self.tmp, "HUB_SESSION": "maps-1"},
                           timeout=60)
        said = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual((r.returncode, said["permissionDecision"]), (0, "deny"), r.stderr)
        self.assertIn("0.5 s", said["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()
