"""A hubd that crashes soon after every start does not fill the disk. Each start after a crash wrote the whole state into
the journal for its readers; the rotation threshold took the snapshots for growth, and every second start moved the
journal to the archive with nothing new in it: a hub that crashed all night left hundreds of copies of its state there."""
import tests  # noqa: F401 — ignore the machine's settings
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from core import journal, reducer
from core.daemon import Hub
from tests.test_snapshot import NullHost

OWNER = {"channel": "web", "owner": True}


class StartSnapshot(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="startsnap-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.path = os.path.join(self.dir, "journal.jsonl")
        hub = Hub(self.dir, NullHost(), registry_dir=self.dir)
        hub.record("session.requested", "s1", {"session_id": "id-1", "cwd": "/w", **OWNER})
        for i in range(40):   # a state far heavier than the few facts of a start
            hub.record("message.received", None, {"to": "s1", "text": f"{i} " + "word " * 4000, **OWNER})
        hub.save_state()
        self.limit = os.path.getsize(os.path.join(self.dir, journal.STATE_FILE))   # a snapshot is over half the threshold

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
        with mock.patch("core.startsnap.mark", lambda: {"code": "0" * 16}):   # an update
            self.crash(0)
            self.assertEqual(self.whys(), before + ["start"])
            self.crash(0)
            self.assertEqual(self.whys(), before + ["start"])
        self.in_step(self.crash(0))   # and the way back
        self.assertEqual(self.whys(), before + ["start", "start"])

    def test_a_life_of_other_code_after_the_last_snapshot_is_not_covered_by_it(self):
        """The last snapshot is of this code, but another one (without the mark: an earlier core) wrote facts after it."""
        self.limit = 1 << 40
        hub = self.crash()
        hub.snapshot("stop")
        with mock.patch("core.startsnap.mark", lambda: {}):
            self.crash(0)   # after a clean stop: no snapshot of its own
        before = self.whys()
        self.crash(0)
        self.assertEqual(self.whys(), before + ["start"])


if __name__ == "__main__":
    unittest.main()
