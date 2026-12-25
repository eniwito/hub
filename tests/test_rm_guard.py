"""A command that would delete the hub's own folders is refused before it runs (hooks/rm_guard.py, called by
hooks/deny_hint.py): `"$HUB_STATE_DIR"` set to a temporary folder in one Bash call is the live hub again in the next.
No command here is ever run: the reading function and the hook get its text, on temporary folders."""
import tests  # noqa: F401 — hide the machine's settings
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import platforms
from hooks import deny_hint
from hosts import common

HOOK = os.path.join(common.REPO, "hooks", "deny_hint.py")
CASE = 'rm -rf /tmp/x "$HUB_CONFIG_DIR" "$HUB_STATE_DIR"'
REFUSED = (
    CASE, "rm -r -f ${HUB_STATE_DIR}", 'rm -rf "${HUB_STATE_DIR:?}"/*', "\\rm -rf ~/.hub-core/", "sudo /bin/rm -rf ~/.hub-core",
    "rm --recursive ~/.config/hub-core", "rm -rf ~", "rm -rf ~/*", "rm -rf /", "rm -rf ~/.hub-core/agents",
    "rm -rf ~/.hub-core/agents/*", "rm -rf ~/.hub-core/agents/../sandbox", "ls && if true; then rm -rf ~/.hub-core; fi",
    'HUB_STATE_DIR=/tmp/q python3 x.py; rm -rf "$HUB_STATE_DIR"', 'HUB_STATE_DIR=/tmp/q rm -rf "$HUB_STATE_DIR"',
    "cd /tmp/x; rm \\\n -rf ~/.hub-core 2>/dev/null", "cat > /tmp/f <<'E'\nit's\nE\nrm -rf ~/.hub-core",
    "# don't\nrm -rf ~/.hub-core", "find ~/.hub-core -mindepth 1 -delete", 'find "$HUB_STATE_DIR" -type f -exec rm {} +',
    "rsync -a --delete /tmp/e/ ~/.hub-core/", "rsync -a --delete /tmp/agents ~/.hub-core", "mv ~/.hub-core /tmp/old",
    "mv ~/.hub-core/agents /tmp/ 2>&1", 'rm -rf "$HUB_STATE_DIR">/dev/null 2>&1', "cat <<< hi\nrm -rf ~/.hub-core",
    ". venv/bin/activate; rm -rf ~/.hub-core", "x=$((1 << 2))\nrm -rf ~/.hub-core", "cat > /tmp/f <<E && rm -rf ~/.hub-core\nx\nE",
    'export HUB_STATE_DIR; rm -rf "$HUB_STATE_DIR"', "find ~/.hub-core -exec /usr/bin/rm -rf {} +")
PASSES = (
    'T=$(mktemp -d); rm -rf "$T"', 'export HUB_STATE_DIR=$(mktemp -d); python3 x; rm -rf "$HUB_STATE_DIR"',
    'export HUB_STATE_DIR="$(mktemp -d)" HUB_CONFIG_DIR=/tmp/c; rm -rf "$HUB_STATE_DIR" "$HUB_CONFIG_DIR"',
    'for HUB_STATE_DIR in /tmp/a; do rm -rf "$HUB_STATE_DIR"; done', 'rm -rf "$NOWHERE"/*', "rm -rf ~/.hub-core/sandbox/$(date)",
    "export HOME=/tmp/z; rm -rf ~/.hub-core $HOME", '. ./env.sh; rm -rf "$HUB_STATE_DIR"', "rm -rf ~/.hub-core/sandbox/maps", "rm -rf ~/.hub-core/sandbox/maps/*", "rm -rf ~/.hub-core/runs/r1 /tmp/x",
    "rm -f ~/.hub-core/journal.jsonl", "rm -rf ./build node_modules", "cd /tmp/x && rm -rf *", "find ~ -name '*.pyc' -delete",
    "find ~ -maxdepth 1 -type f -delete", "rsync -a --delete ~/.hub-core/ /tmp/copy/", "rsync -a --delete src ~/",
    "rsync -an --delete a/ ~/.hub-core/", "rsync -a --delete a/ host:.hub-core/", "mv /tmp/a ~/.hub-core/ 2>/dev/null",
    "mv ~/.hub-core/sandbox/maps/t /tmp/", "git rm -r x", "echo rm -rf ~/.hub-core", "ls # x; rm -rf ~/.hub-core",
    "hub send maps 'do not\nrm -rf ~/.hub-core'", 'git commit -m "a; rm -rf ~/.hub-core"',
    "cat > f <<'EOF'\nrm -rf ~/.hub-core\nEOF\nls")
POWERSHELL = ("Remove-Item -Recurse -Force $env:HUB_STATE_DIR", 'ri "$env:HUB_STATE_DIR" -r', "rd /s /q ~/.hub-core",
              "ls; Remove-Item -Path /tmp/x, ~/.hub-core/agents -Recurse",
              "ri -r /tmp/x,~/.hub-core", 'Remove-Item -Recurse "$HOME/.hub-core"')
POWERSHELL_PASSES = ("Remove-Item -Recurse $env:HUB_STATE_DIR/sandbox/maps", "Remove-Item ~/.hub-core/journal.jsonl",
                     "$env:HUB_STATE_DIR = '/tmp/q'; Remove-Item -Recurse $env:HUB_STATE_DIR", "Remove-Item -Recurse $d",
                     '$env:HUB_STATE_DIR="/tmp/q"; Remove-Item -Recurse $env:HUB_STATE_DIR')


def raw(command, tool, cwd):
    return json.dumps({"hook_event_name": "PreToolUse", "cwd": cwd, "tool_name": tool, "tool_input": {"command": command}})


class Hub(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="rmguard-")
        self.addCleanup(platforms.current.rmtree, self.root)
        self.home = os.path.join(self.root, "home", "x")
        self.state, self.config = (os.path.join(self.home, *p) for p in ((".hub-core",), (".config", "hub-core")))
        self.work = os.path.join(self.root, "w")
        for d in (("agents", "maps"), ("sandbox", "maps", "t"), ("runs", "r1")):
            os.makedirs(os.path.join(self.state, *d))
        os.makedirs(self.config)
        os.makedirs(self.work)
        patch = mock.patch.dict(os.environ, {"HUB_STATE_DIR": self.state, "HUB_CONFIG_DIR": self.config, "HOME": self.home,
                                             "USERPROFILE": self.home, "HUB_NESTED_DENY": "[]"})
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("HUB_ON_CODEX", "CODEX_HOME", "NOWHERE"):
            os.environ.pop(name, None)

    def why(self, command, cwd=None, tool="Bash", **kw):
        return deny_hint.reason({"command": command}, tool, cwd or self.work, **kw)

    def test_the_hubs_folders_are_refused(self):
        for tool, commands in (("Bash", REFUSED), ("PowerShell", POWERSHELL)):
            for c in commands:
                with self.subTest(c):
                    self.assertIn("nothing was run", self.why(c, tool=tool) or "passed")
                    self.assertFalse(deny_hint.quiet(raw(c, tool, self.work)))   # the early exit does not hide it

    def test_ordinary_work_passes(self):
        for tool, commands in (("Bash", PASSES), ("PowerShell", POWERSHELL_PASSES)):
            for c in commands:
                with self.subTest(c):
                    self.assertIsNone(self.why(c, tool=tool))

    def test_a_relative_path_is_read_from_the_calls_folder(self):
        self.assertIsNotNone(self.why("rm -rf *", self.state))
        self.assertIsNotNone(self.why("rm -rf ../sandbox", os.path.join(self.state, "agents")))
        self.assertIsNone(self.why("rm -rf *", os.path.join(self.state, "sandbox", "maps")))

    def test_a_link_to_the_state(self):
        link = os.path.join(self.work, "link")
        try:
            os.symlink(self.state, link, target_is_directory=True)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"no links here: {e}")
        self.assertIsNotNone(self.why("rm -rf link/*"))
        self.assertIsNone(self.why("rm -rf link/sandbox/maps"))

    def test_the_main_hub_by_its_mark(self):
        with mock.patch("core.statemark.default_state", lambda: os.path.join(self.root, "data")):
            self.assertIsNotNone(self.why("rm -rf ../data"))
        self.assertIsNone(self.why("rm -rf ../data"))
        with mock.patch("core.statemark.default_state", side_effect=UnicodeDecodeError("utf-8", b"x", 0, 1, "x")):
            self.assertIsNotNone(self.why(CASE))

    def test_codex_on_windows_calls_powershell_bash(self):
        with mock.patch.object(deny_hint.current, "APP_OS", "windows"):
            self.assertIsNotNone(self.why(POWERSHELL[0], codex=True))

    def test_the_hook_as_a_process(self):
        folder = os.path.join(self.state, "sessions", "maps")
        os.makedirs(folder)
        with open(os.path.join(folder, "codex-rules.json"), "w", encoding="utf-8") as f:
            json.dump({"deny": []}, f)
        for env in ({}, {"HUB_ON_CODEX": "1", "HUB_SESSION": "maps"}):
            for command, denied in ((CASE, True), ("rm -rf /tmp/x", False)):
                out = subprocess.run([sys.executable, HOOK], input=raw(command, "Bash", self.work).encode(),
                                     capture_output=True, timeout=60, env={**os.environ, **env})
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(b'"deny"' in out.stdout, denied, (env, command))
                self.assertTrue(not denied or self.config in json.loads(out.stdout)["hookSpecificOutput"]["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()
