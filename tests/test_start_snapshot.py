"""A hubd that crashes soon after every start does not fill the disk. Each start after a crash wrote the whole state into
the journal for its readers; the rotation threshold took the snapshots for growth, and every second start moved the
journal to the archive with nothing new in it: a hub that crashed all night left hundreds of copies of its state there."""
import tests  # noqa: F401 — ignore the machine's settings
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import platforms
from core import journal, reducer, startsnap
from core.daemon import Hub
from tests.test_snapshot import NullHost

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWNER = {"channel": "web", "owner": True}


class StartSnapshot(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="startsnap-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.runs("a" * 16)
        self.path = os.path.join(self.dir, "journal.jsonl")
        hub = Hub(self.dir, NullHost(), registry_dir=self.dir)
        hub.record("session.requested", "s1", {"session_id": "id-1", "cwd": "/w", **OWNER})
        for i in range(120):   # half the threshold is three times what the 16 starts of the crash loop write (~27 KB each)
            hub.record("message.received", None, {"to": "s1", "text": f"{i} " + "word " * 4000, **OWNER})
        hub.save_state()
        self.limit = os.path.getsize(os.path.join(self.dir, journal.STATE_FILE))   # a snapshot is over half the threshold

    def runs(self, code):
        """hubd is of this code from now on (None: a core without the mark)."""
        patch = mock.patch.object(startsnap, "mark", lambda: {"code": code} if code else {})
        patch.start()
        self.addCleanup(patch.stop)

    def crash(self, ticks=1):
        """One life: a start, a look at the size in a tick; then hubd is gone with no stop snapshot."""
        hub = Hub(self.dir, NullHost(), registry_dir=self.dir, rotate_bytes=self.limit)
        hub.start()
        for _ in range(ticks):
            hub.rotate_if_big()
        hub.record("turn.tool", "s1", {"id": "t", "name": "Bash", "input": {"command": "make"}})   # a snapshot as the last line is a clean stop
        return hub

    def whys(self):
        return [e["data"]["why"] for e in journal.read(self.path) if e["type"] == "core.snapshot"]

    def in_step(self, hub):
        """The journal's readers fold the state hubd has."""
        plain = lambda st: json.loads(json.dumps({k: v for k, v in st.items() if not k.startswith("_")}))  # noqa: E731
        self.assertEqual(plain(reducer.replay(journal.read(self.path))), plain(hub.state))

    def test_a_crash_loop_does_not_rotate_the_journal_again_and_again(self):
        for ticks in (0, 1):   # it dies before its first tick, or after it
            with self.subTest(ticks=ticks):
                for _ in range(2):   # the first rotation is a real one: the journal of the setup is big
                    self.crash(ticks)
                archived, size = journal.archives(self.dir), os.path.getsize(self.path)
                self.assertTrue(archived)
                for _ in range(6):
                    hub = self.crash(ticks)
                self.assertEqual(journal.archives(self.dir), archived)
                self.assertLess(os.path.getsize(self.path) - size, self.limit // 2)
                self.in_step(hub)

    def test_a_journal_that_really_grew_in_the_loop_is_still_rotated(self):
        for _ in range(4):
            hub = self.crash()
        archived = len(journal.archives(self.dir))
        while os.path.getsize(self.path) <= hub.carried + self.limit // 2:
            hub.record("turn.tool", "s1", {"id": "t", "name": "Bash", "input": {"command": "x" * 2000}})
        last = hub.state["seq"]
        self.crash()
        self.assertEqual(len(journal.archives(self.dir)), archived + 1)
        self.assertEqual(journal.event_at(self.dir, last)["type"], "turn.tool")

    def test_other_code_after_the_crash_writes_its_snapshot_once(self):
        self.limit = 1 << 40   # no rotation: the snapshots stay in one journal
        self.crash()
        self.crash()
        before = self.whys()
        self.runs("b" * 16)   # an update
        for _ in range(2):
            self.crash(0)
            self.assertEqual(self.whys(), before + ["start"])
        self.runs("a" * 16)
        self.in_step(self.crash(0))   # and the way back
        self.assertEqual(self.whys(), before + ["start", "start"])

    def test_a_life_of_other_code_after_the_last_snapshot_is_not_covered_by_it(self):
        """The last snapshot is of this code, but another one (without the mark: an earlier core) wrote facts after it."""
        self.limit = 1 << 40
        hub = self.crash()
        hub.snapshot("stop")
        self.runs(None)
        self.crash(0)   # after a clean stop: no snapshot of its own
        before = self.whys()
        self.runs("a" * 16)
        self.crash(0)
        self.assertEqual(self.whys(), before + ["start"])


class Mark(unittest.TestCase):
    """The mark names the code hubd loaded, not the one an update has just put into its folder."""

    def mark(self, *signatures):
        """The mark of a hubd whose sources read so before its imports and after them."""
        startsnap.mark.cache_clear()
        self.addCleanup(startsnap.mark.cache_clear)
        self.addCleanup(startsnap._before.clear)
        with mock.patch.object(startsnap, "code_signature", side_effect=signatures):
            startsnap.loading()
            return startsnap.mark()

    def test_sources_changed_as_hubd_loaded_them_give_no_mark(self):
        self.assertEqual(self.mark("c" * 64, "c" * 64), {"code": "c" * 16})
        self.assertEqual(self.mark("c" * 64, "d" * 64), {})
        self.assertEqual(self.mark(OSError(), "d" * 64), {})
        self.assertEqual(self.mark("c" * 64, OSError()), {})

    def test_hubd_reads_its_sources_before_it_imports_the_core(self):
        """Taken after the import, the signature is of the disk, not of the code that runs."""
        got = subprocess.run([sys.executable, "-c", "import sys; from core import startsnap; startsnap.loading(); "
                              "print(sorted(m for m in sys.modules if m.startswith('core.')))"],
                             cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(got.stdout.strip(), "['core.startsnap']", got.stderr)
        with open(os.path.join(ROOT, "bin", "hubd"), encoding="utf-8") as f:
            text = f.read()
        self.assertLess(text.index("startsnap.loading()"), text.index("from core.daemon import"))


if __name__ == "__main__":
    unittest.main()
