"""The text of a `hub` command that cmd.exe cut on its way through hub.cmd (platforms/windows_argv.py): the lines are
those a Windows 11 machine gave for each way to start it; the live class starts them there."""
import contextlib
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import platforms
from platforms import windows

try:
    from platforms import windows_argv
except ImportError:   # the code before it: the live class is red there, not an import error
    windows_argv = None

CMD = "C:\\WINDOWS\\system32\\cmd.exe "
HUB = "C:\\hubs\\st\\bin\\hub.cmd"
OWN = '"C:\\Python312\\python.exe"  "C:\\hubs\\core\\bin\\hub" '


class CutArguments(unittest.TestCase):
    def whole(self, came, own, parent):
        return windows_argv.whole(came, OWN + own, CMD + parent)

    def refused(self, *a):
        got = self.whole(*a)
        self.assertIsInstance(got, str)
        self.assertIn("--file", got)

    def test_a_program_that_starts_the_cmd_gets_its_text_through_whole(self):
        want = ["send", "maps", "one two\nthree", "--fyi"]
        for parent in (f'/c {HUB} send maps "one two\nthree" --fyi',             # Git Bash, Python
                       f'/c ""{HUB}" send maps "one two\nthree" --fyi"'):        # PowerShell, a quoted path
            self.assertEqual(self.whole(["send", "maps", "one two"], 'send maps "one two', parent), want)

    def test_a_shell_string_with_the_text_in_quotes_is_whole_too(self):
        for flags in ("/c", "/d /s /c"):
            self.assertEqual(self.whole(["send", "maps", "one"], 'send maps "one', f'{flags} "hub send maps "one\ntwo" --fyi"'),
                             ["send", "maps", "one\ntwo", "--fyi"])

    def test_the_command_of_a_second_hub_is_ours_too(self):
        cmd = "C:\\hubs\\st\\cmd\\hub-beta.cmd"
        self.assertEqual(self.whole(["send", "maps", "one"], 'send maps "one', f'/c {cmd} send maps "one\ntwo"'),
                         ["send", "maps", "one\ntwo"])
        self.refused(["send", "maps", "one"], "send maps one", f"/c {cmd} send maps one\ntwo")

    def test_a_break_outside_quotes_is_refused_never_glued(self):
        """A text Python gave no quotes, or the next line of a shell string: the same line for both."""
        for parent in (f"/c {HUB} send maps one\ntwo --fyi", f'/c ""{HUB}" send maps one\ntwo --fyi"',
                       "/c hub.cmd send maps one\ntwo", f'/d /s /c "{HUB} send maps one\ntwo"'):
            self.refused(["send", "maps", "one"], "send maps one", parent)
        self.refused(["send", "maps", "fix a"], 'send maps "fix "a', f'/c ""{HUB}" send maps "fix "a\nb"""')   # PowerShell
        for parent in ('/c "hub send maps "one\ntwo"\necho done"', '/c "hub send maps "one\ntwo" > log"',
                       f'/c {HUB} send maps "one\ntwo" & echo done'):
            self.refused(["send", "maps", "one"], 'send maps "one', parent)

    def test_quotes_backslashes_breaks_and_flags_after_the_text(self):
        for came, sent, want in ((['say "a'], '"say \\"a\nb\\" z"', ['say "a\nb" z']),
                                 (["dir\\"], '"dir\\\nend\\\\"', ["dir\\\nend\\"]),
                                 (["a"], '"a\r\nb"', ["a\nb"]),
                                 ([""], '"\na"', ["\na"]),
                                 (["a"], '"a\n" --fyi', ["a\n", "--fyi"]),
                                 (["a & b"], '"a & b\nc & d"', ["a & b\nc & d"])):
            self.assertEqual(self.whole(["send", "maps", *came], "send maps " + sent.splitlines()[0],
                                        f"/c {HUB} send maps {sent}"), ["send", "maps", *want], sent)

    def test_a_proven_cut_that_cannot_be_put_back_is_refused(self):
        self.refused(["send", "maps", "1"], 'send maps "1', f'/c {HUB} send maps "%FOO%\nx"')         # cmd put a value in
        self.refused(["send", "maps", "1"], 'send maps "1', f'/c ""{HUB}" send maps "%FOO%\nx""')
        self.refused(["send", "maps", "one"], 'send maps "one', '/c C:\\x\\tell.cmd "one\ntwo"')      # another .cmd's %*
        self.refused(["send", "maps", "one"], "send maps one", '/c "C:\\my st\\hub.cmd" send maps one\ntwo')  # cmd /c from Python

    def test_a_sign_of_the_text_that_cmd_took_for_its_own_is_refused(self):
        for sign in "&|":
            self.refused(["send", "maps", 'say "a '], 'send maps "say \\"a ', f'/c {HUB} send maps "say \\"a {sign} b\\" z" --fyi')
        self.refused(["send", "maps", 'say "a c" z'], 'send maps "say \\"a c\\" z"', f'/c {HUB} send maps "say \\"a>b c\\" z"')
        for line in (f'{HUB} send maps "say \\"a & b\\" z" 2>&1', 'cd /d C:\\x && hub send maps "say \\"a & b\\" z"'):
            self.refused(["send", "maps", 'say "a '], 'send maps "say \\"a ', f'/c "{line}"')
        self.assertIsNone(self.whole(["send", "maps", 'say "a & b" z'], 'send maps "say \\"a & b\\" z"',
                                     '/c "hub send maps "say \\"a ^^^& b\\" z""'))
        for line in ('send maps "a & b" > log', 'send maps "see C:\\dir\\" & echo done', 'send maps "say \\"a\\" z" | more',
                     'status & echo "say \\"a\\" z"'):   # cmd's own, meant so
            self.assertIsNone(self.whole(["send"], line, f"/c {HUB} {line}"), line)

    def test_what_was_not_cut_goes_on_as_it_came(self):
        for came, own, parent in (
                (["status"], "status", "/c hub status"),
                (["status"], "status", f"/c {HUB} status\n"),
                (["status"], "status", f'/c "{HUB} status\necho done"'),
                (["send", "maps", "a"], 'send maps "a"', f'/c {HUB} send maps "a\n"'),
                (["status"], "status", '/c "hub status\nhub send maps "two words""'),   # a job of several lines
                (["send", "maps", "a b"], 'send maps "a b"', f'/c {HUB} send maps "a b"\n{HUB} list'),
                (["send", "maps", "a b"], 'send maps "a b"', f'/c ""{HUB}" send maps "a b"\necho done"'),
                (["status"], "status", f'/c "{HUB} status > log\necho x"'),
                (["status"], "status", '/c "hub status & echo "a\nb""'),
                (["status"], "status", f'/c "{HUB} status & echo "a\nb""'),
                (["status"], "status", '/c C:\\x\\hub-report.cmd "one\ntwo"'),
                (["status"], "status", '/c C:\\x\\report.cmd "one\ntwo"'),              # its own arguments were cut
                (["send", "maps", '5" pipe'], 'send maps "5\\" pipe', f'/c {HUB} send maps "5\\" pipe'),
                (["send", "maps", "hi"], 'send maps "hi', '/k'),
                (["status"], "status", '/c "C:\\x\\job.bat"')):
            self.assertIsNone(self.whole(came, own, parent), parent)
        self.assertIsNone(windows_argv.whole(["send", "maps", "a"], OWN + 'send maps "a', "bash.exe -c 'a\nb'"))
        self.assertIsNone(windows_argv.whole(["send"], OWN + "send", ""))

    def test_split_reads_a_line_as_a_c_program_does(self):
        words = ["", "a b", 'q"q', "end\\", "a\\\\b", "x\\\\\"y", "tab\tz", "\u03b1\n\u03b2"]
        self.assertEqual(windows_argv.split(subprocess.list2cmdline(["hub", *words]))[0], ["hub", *words])
        self.assertEqual(windows_argv.split('x "a""b" c')[0], ["x", 'a"b', "c"])

    def test_the_flags_of_python_stay_apart_from_the_text_put_back(self):
        """windows.utf8_mode takes the interpreter's flags as orig_argv without the arguments."""
        argv, orig = ["hub", "send", "one"], ["python", "-B", "hub", "send", "one"]
        line = f'/c {HUB} send "one\ntwo" --a --b --c'
        with mock.patch.object(sys, "argv", argv), mock.patch.object(sys, "orig_argv", orig), \
                mock.patch.object(windows_argv, "_line", side_effect=[(OWN + 'send "one', 7), (CMD + line, 8)]):
            windows_argv.restore()
        self.assertEqual(argv, ["hub", "send", "one\ntwo", "--a", "--b", "--c"])
        self.assertEqual(orig[:len(orig) - len(argv)], ["python", "-B"])

    def test_a_line_that_cannot_be_read_never_stops_the_command(self):
        """Every `hub` command of Windows comes through restore(): what it cannot read or understand proves no cut."""
        import ctypes
        for name, raised in (("_line", ctypes.ArgumentError("argument 3")), ("_line", OSError()), ("whole", IndexError())):
            with self.subTest(name=name, raised=raised):
                argv = ["hub", "status"]
                with mock.patch.object(sys, "argv", argv), mock.patch.object(windows_argv, "_line", return_value=("", 0)), \
                        mock.patch.object(windows_argv, name, side_effect=raised):
                    windows_argv.restore()
                self.assertEqual(argv, ["hub", "status"])

    def test_a_claude_cmd_is_not_started_with_a_text_it_would_lose(self):
        """compose() puts the mini-hub's denials after the text: npm's claude.cmd would start without them."""
        deny = ["--disallowedTools", "Bash(git push:*)"]
        with mock.patch.object(windows.subprocess, "call", return_value=0) as call, mock.patch.object(windows.signal, "signal"), \
                contextlib.redirect_stderr(io.StringIO()):
            for argv, code, calls in ((["C:\\npm\\claude.CMD", "-p", "one\ntwo", *deny], 2, 0),
                                      (["C:\\npm\\claude.cmd", "-p", 'fix "a || b" in x', *deny], 2, 0),
                                      (["C:\\npm\\claude.cmd", "-p", "one & two\n"], 0, 1),
                                      (["C:\\bin\\claude.exe", "-p", "one\ntwo", *deny], 0, 2)):
                with self.assertRaises(SystemExit) as e:
                    windows.exec_instead(argv)
                self.assertEqual((e.exception.code, call.call_count), (code, calls))


@unittest.skipUnless(os.name == "nt", "the cmd.exe of Windows")
class ThroughCmd(unittest.TestCase):
    """A real hub.cmd, started from each shell: what comes out of the hub's first steps."""

    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(prefix="hub-cut-")
        cls.addClassCleanup(platforms.current.rmtree, cls.d)
        root = os.path.dirname(os.path.dirname(os.path.abspath(platforms.__file__)))
        core = os.path.join(cls.d, "core")
        os.makedirs(os.path.join(core, "bin"))
        with open(os.path.join(core, "bin", "hub"), "w", encoding="utf-8") as f:
            f.write(f"import json, sys\nsys.path.insert(0, {root!r})\nimport platforms\nplatforms.current.nested_args()\n"
                    "platforms.current.utf8_mode([__file__] + sys.argv[1:])\nprint(json.dumps(sys.argv[1:]))\n")
        setup = runpy.run_path(os.path.join(root, "deploy", "windows", "setup.py"))   # the hub.cmd the installer writes
        cls.cmd, _ = setup["scripts"](core, os.path.join(cls.d, "state"), sys.executable)
        cls.spaced, _ = setup["scripts"](core, os.path.join(cls.d, "my state"), sys.executable)   # started in quotes
        cls.env = {**{k: v for k, v in os.environ.items() if k != "PYTHONUTF8"},   # utf8_mode starts it again
                   "PATH": os.path.dirname(cls.cmd) + os.pathsep + os.environ["PATH"], "FOO": "1"}

    def run_it(self, args, **kw):
        return subprocess.run(args, env=self.env, capture_output=True, timeout=60, **kw)

    def arrives(self, text, args, **kw):
        r = self.run_it(args, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["send", "maps", text, "--fyi", "--a", "b"])

    TEXTS = ("one two\n\nthree", "say \"a\nb\" z", "\u03b1\u03b2 100%\nx & y ^ ! | > z", "\nthe last\\")

    def test_python_with_and_without_a_shell(self):
        for text in self.TEXTS:
            for cmd in (self.cmd, self.spaced):
                self.arrives(text, [cmd, "send", "maps", text, "--fyi", "--a", "b"])
        self.arrives("one two\nthree", 'hub send maps "one two\nthree" --fyi --a b', shell=True)

    def test_git_bash(self):
        bash = windows._git_bash()
        if not bash:
            self.skipTest("no Git Bash")
        for text in self.TEXTS:
            with mock.patch.dict(self.env, HUB_TEST_TEXT=text):
                self.arrives(text, [bash, "-c", 'hub.cmd send maps "$HUB_TEST_TEXT" --fyi --a b'])

    def test_powershell(self):
        script = os.path.join(self.d, "p.ps1")
        for text in ("one\ntwo", "one two\n\nthree", "\u03b1\u03b2 100%\nx & y"):
            with open(script, "w", encoding="utf-8-sig", newline="") as f:
                f.write(f"hub send maps '{text}' --fyi --a b\nexit $LASTEXITCODE\n")
            self.arrives(text, ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script])

    def test_a_cut_that_cannot_be_put_back_is_refused(self):
        r = self.run_it([self.cmd, "send", "maps", "a %FOO% b\nc"])
        self.assertEqual((r.returncode, r.stdout), (2, b""))
        self.assertIn(b"--file", r.stderr)
        for cmd in (self.cmd, self.spaced):   # Python gives a text without a space no quotes
            self.assertEqual(self.run_it([cmd, "send", "maps", "one\ntwo"]).returncode, 2)
        for text in ('say "a & b" z', 'say "a | b" z'):
            r = self.run_it([self.cmd, "send", "maps", text])
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(r.stdout, b"")
            if "&" in text:   # with a pipe cmd fails on its right side first and may start nothing
                self.assertIn(b"cmd.exe cuts", r.stderr)
        with open(os.path.join(self.d, "q.ps1"), "w", encoding="utf-8-sig", newline="") as f:
            f.write("hub send maps 'fix \"a\nb\"'\nexit $LASTEXITCODE\n")
        r = self.run_it(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", f.name])
        self.assertEqual((r.returncode, r.stdout), (2, b""))
        r = self.run_it([self.cmd, "send", "maps", 'say "a>b c" z'], cwd=self.d)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.run_it("hub status | findstr status", shell=True).returncode, 0)

    def test_a_shell_job_of_several_lines_and_plain_calls_go_on(self):
        for line, want in (("hub status\nhub list", ["status"]), ("hub status", ["status"]),
                           ('hub send maps "a & b" c^d', ["send", "maps", "a & b", "cd"])):
            r = self.run_it(line, shell=True)
            self.assertEqual((r.returncode, json.loads(r.stdout)), (0, want), r.stderr)


if __name__ == "__main__":
    unittest.main()
