"""An executor raised for a board card moves it To Do -> In Progress (core/boardfiles.py, the action board_take), with
hub.json board.start_cards on: when it has its task, not when it was asked for; once per launch; only a To Do card; the
move is nobody's edit for the facts of the board (core/board.py: lag, "handed in, not sorted out", "changed by whom
unknown"). Off (the default), the card and the journal stay as they were. The daemon is a real one over a temp state
folder and a real direction folder; the host only answers."""
import tests  # noqa: F401 — keep the machine's settings out of the test
import glob
import io
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

import platforms
from core import board, reducer
from core.daemon import Hub
from modules.directions import direction, minibacklog

OWNER = {"channel": "cli", "owner": True}
OLD = 1_000_000   # the card file's time: long before the launches


def by(name):
    return {"channel": "session", "owner": False, "sender": name}


class Host:
    """Every host call answers; the processes are only names."""

    screen_dialogs = False

    def alive(self, name):
        return True

    def info(self, name):
        return {"pid": 1, "pane": None}

    def poll(self):
        return []

    def spawn(self, name, **_):
        return "spawned"

    def type(self, name, **_):
        return "sent"

    def kill(self, name, **_):
        return "ok"

    release = kill


class Case(unittest.TestCase):
    SETTINGS = {"board": {"start_cards": True}}   # hub.json; it is off without them

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="board-take-")
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.state, self.root = os.path.join(self.tmp, "state"), os.path.join(self.tmp, "directions")
        self.path, self.work = os.path.join(self.root, "maps"), os.path.join(self.tmp, "work")
        for d in (self.state, self.path, self.work):
            os.makedirs(d)
        for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q",
                                      "--allow-empty", "-m", "init"]):   # a lead with no project folder raises nobody
            subprocess.run(["git", "-C", self.work, *args], check=True)
        self.hub_json = os.path.join(self.tmp, "hub.json")
        self.settings(self.SETTINGS)
        env = mock.patch.dict(os.environ, {"HUB_DIRECTIONS": self.root, "HUB_STATE_DIR": self.state, "HUB_CONFIG": self.hub_json})
        env.start()
        self.addCleanup(env.stop)
        direction.backlog(self.path, ["init", "maps"], capture=True)
        self.now = 2_000_000.0
        self.h = self.hub()
        for name, kind in (("hub", {"kind": "hub"}), ("maps", {})):
            self.h.record("session.requested", name, {"cwd": self.work, "session_id": f"s-{name}", **kind, **OWNER})
            self.h.record("session.started", name, {})
        self.h.record("task.backlog", None, {"slug": "maps", **by("maps")})
        self.addCleanup(self.settle)

    def hub(self):
        return Hub(self.state, Host(), registry_dir=os.path.join(self.state, "registry"), clock=lambda: self.now)

    def settings(self, value):
        with open(self.hub_json, "w", encoding="utf-8") as f:
            json.dump(value, f)

    def settle(self):
        for t in getattr(self.h, "writers", []):
            t.join(20)

    def tick(self):
        """What a tick does about launches and their cards; git may take the copy of an executor past one pass."""
        self.raise_ready()
        self.settle()
        self.h.tick()

    def raise_ready(self):
        self.h.run_tasks()
        until = time.monotonic() + 30
        while any(r.get("state", "ready") == "ready" for r in (self.h.state.get("runs") or {}).values()) \
                and time.monotonic() < until:
            self.h.run_tasks()

    def backlog(self, *args):
        self.assertEqual(direction.backlog(self.path, list(args), capture=True).returncode, 0)

    def card(self, status="To Do", title="Tiles"):
        self.backlog("task", "create", title, "-s", status)
        n = len(glob.glob(os.path.join(self.path, "backlog", "tasks", "*.md")))
        os.utime(self.file(n), (OLD, OLD))
        return f"TASK-{n}"

    def file(self, card, folder="tasks"):
        (path,) = glob.glob(os.path.join(self.path, "backlog", folder, f"task-{str(card).rsplit('-', 1)[-1]} - *.md"))
        return path

    def read(self, card, folder="tasks"):
        with open(self.file(card, folder), encoding="utf-8") as f:
            return f.read()

    def status(self, card):
        return {c["id"]: c["status"] for c in direction.cards(self.path)}[card]

    def ask(self, name, card, how="flag"):
        self.h.record("task.run_requested", name, {"task": f"{card}: fix the tiles", "repo": self.work, "work": "normal",
                                                   "board": {"slug": "maps", "card": card, "how": how}, **by("maps")})
        self.assertIn(name, self.h.state["runs"])

    def launch(self, name, card, how="flag"):
        self.ask(name, card, how)
        self.tick()
        self.assertEqual(self.h.state["sessions"][name]["board"]["card"], card)   # it has its task

    def facts(self, now=None):
        return board.facts(self.h.state, "maps", direction.cards(self.path), now or self.now)

    def rec(self, card):
        return self.h.state["boards"]["maps"]["cards"][card]


class Off(Case):
    SETTINGS = {}

    def card_facts(self):
        with open(os.path.join(self.state, "journal.jsonl"), encoding="utf-8") as f:
            return [e for e in map(json.loads, f) if e["type"] == "direction.card"]

    def assert_untouched(self, name):
        card = self.card(title=name)
        before = self.read(card)
        self.launch(name, card)
        self.assertEqual((self.status(card), self.read(card)), ("To Do", before))
        self.assertEqual(os.path.getmtime(self.file(card)), OLD)   # portable: the time os.utime set (card)
        self.assertEqual(self.card_facts(), [])
        self.assertNotIn("boards", self.h.state)
        return card

    def test_by_default_the_card_and_the_journal_stay_as_they_were(self):
        card = self.assert_untouched("maps-a")
        self.assertEqual(self.facts()["cards"][card]["kind"], "working")   # who works on it is shown, as before

    def test_anything_but_true_is_off(self):
        from core import boardfiles
        for value in (False, "true", "abc", 1, -1, 0, None, 10**30, [True], {}):
            self.settings({"board": {"start_cards": value}})
            self.assertFalse(boardfiles.starts_cards(self.h.read_config()), value)
        for section in (None, True, "abc", 1, [], {}):
            self.settings({"board": section})
            self.assertFalse(boardfiles.starts_cards(self.h.read_config()), section)
        self.settings({"board": {"start_cards": True}})
        self.assertTrue(boardfiles.starts_cards(self.h.read_config()))

    def test_it_is_read_without_a_restart_and_moves_no_earlier_card(self):
        earlier = self.assert_untouched("maps-a")
        self.settings({"board": {"start_cards": True}})
        self.h.load_catalog()                                  # what the tick does when hub.json has changed
        card = self.card(title="Next")
        self.launch("maps-b", card)
        self.assertEqual((self.status(earlier), self.status(card)), ("To Do", "In Progress"))
        self.assertEqual([e["data"]["card"] for e in self.card_facts()], [card])
        self.settings({})
        self.h.load_catalog()
        last = self.card(title="Last")
        self.launch("maps-c", last)
        self.assertEqual(self.status(last), "To Do")


class Moves(Case):
    def test_a_raised_executor_moves_its_to_do_card(self):
        card = self.card()
        self.ask("maps-a", card)
        self.settle()
        self.assertEqual(self.status(card), "To Do")          # asked for, not raised yet
        self.tick()
        self.assertEqual(self.status(card), "In Progress")
        self.assertEqual(self.facts()["cards"][card]["kind"], "working")

    def test_only_the_status_and_the_date_of_the_file_change(self):
        card = self.card()
        self.backlog("task", "edit", card, "-d", "The map's tiles", "--ac", "dark", "--notes", "a note: with a colon", "-l", "a,b")
        before = self.read(card)
        self.launch("maps-a", card)
        drop = lambda text: [x for x in text.split("\n") if not x.startswith(("status:", "updated_date:"))]  # noqa: E731
        self.assertEqual(drop(self.read(card)), drop(before))
        self.assertIn("\nstatus: In Progress\n", self.read(card))
        self.assertEqual(glob.glob(os.path.join(self.path, "backlog", "tasks", "*.tmp")), [])

    def test_a_link_from_the_brief_moves_it_too(self):
        card = self.card()
        self.launch("maps-a", card, how="brief")
        self.assertEqual(self.status(card), "In Progress")

    def test_any_other_status_stays_as_it_is(self):
        cards = [self.card(s, f"Card {i}") for i, s in enumerate(("In Progress", "Done", "Review"))]
        before = [self.read(c) for c in cards]
        for i, c in enumerate(cards):
            self.launch(f"maps-{i}", c)
        self.assertEqual([self.read(c) for c in cards], before)
        self.assertNotIn("boards", self.h.state)               # nothing done, nothing said

    def test_an_archived_or_a_lost_card_is_no_error(self):
        archived, lost = self.card(title="One"), self.card(title="Two")
        self.ask("maps-a", archived)
        self.ask("maps-b", lost)
        self.backlog("task", "archive", archived)
        os.remove(self.file(lost))
        before, out = self.read(archived, "archive/tasks"), io.StringIO()
        with redirect_stdout(out):
            self.tick()
        self.assertEqual(self.read(archived, "archive/tasks"), before)
        self.assertNotIn("not moved", out.getvalue())
        self.assertTrue({"maps-a", "maps-b"} <= set(self.h.state["sessions"]))

    def test_a_board_without_one_of_the_two_statuses_is_left_alone(self):
        card, cfg = self.card(), os.path.join(self.path, "backlog", "config.yml")
        with open(cfg, encoding="utf-8") as f:
            text = f.read()
        for i, own in enumerate(('["To Do", "Doing", "Done"]', '["Backlog", "In Progress", "Done"]')):
            with open(cfg, "w", encoding="utf-8") as f:
                f.write(text.replace('["To Do", "In Progress", "Done"]', own))
            before = self.read(card)
            self.launch(f"maps-{i}", card)
            self.assertEqual(self.read(card), before)

    def test_a_board_whose_own_statuses_the_hub_cannot_read_is_left_alone(self):
        # read as the default three, they would take an In Progress the board does not have
        card, cfg = self.card(), os.path.join(self.path, "backlog", "config.yml")
        with open(cfg, encoding="utf-8") as f:
            text = f.read()
        before = self.read(card)
        for i, own in enumerate(("statuses:\n  - To Do\n  - Doing\n  - Done", 'statuses: ["To Do", "Doing", "Done"]  # ours')):
            with open(cfg, "w", encoding="utf-8") as f:
                f.write(text.replace('statuses: ["To Do", "In Progress", "Done"]', own))
            self.launch(f"maps-{i}", card)
            self.assertEqual(self.read(card), before)

    def test_the_status_is_read_in_any_case(self):
        card = self.card()
        with open(self.file(card), encoding="utf-8") as f:
            text = f.read()
        with open(self.file(card), "w", encoding="utf-8") as f:
            f.write(text.replace("status: To Do", "status: to do"))
        self.launch("maps-a", card)
        self.assertIn("\nstatus: In Progress\n", self.read(card))

    def test_two_executors_on_one_card_move_it_once(self):
        card = self.card()
        self.ask("maps-a", card)
        self.ask("maps-b", card)
        with mock.patch.object(minibacklog.Backlog, "write", autospec=True, side_effect=minibacklog.Backlog.write) as write:
            self.tick()
        self.assertEqual((self.status(card), write.call_count), ("In Progress", 1))
        self.assertEqual(self.facts()["cards"][card]["who"], ["maps-a", "maps-b"])


class Queue(Case):
    def setUp(self):
        super().setUp()
        self.h.record("task.queue_paused", None, {"why": "a check", **OWNER})   # whatever is asked for now waits

    def test_a_waiting_or_cancelled_request_moves_nothing_and_one_let_go_does(self):
        waits, dropped = self.card(title="One"), self.card(title="Two")
        self.ask("maps-a", waits)
        self.ask("maps-b", dropped)
        self.assertEqual({r["state"] for r in self.h.state["runs"].values()}, {"queued"})
        self.tick()
        self.assertEqual((self.status(waits), self.status(dropped)), ("To Do", "To Do"))
        self.h.record("task.run_cancelled", "maps-b", by("maps"))
        self.assertNotIn("maps-b", self.h.state["runs"])
        self.h.record("task.queue_resumed", None, OWNER)
        self.tick()
        self.assertEqual((self.status(waits), self.status(dropped)), ("In Progress", "To Do"))


class Once(Case):
    def test_a_card_put_back_stays_until_the_next_launch(self):
        card = self.card()
        self.launch("maps-a", card)
        self.backlog("task", "edit", card, "-s", "To Do")
        self.h.record("direction.card", None, {"slug": "maps", "card": card, "fields": ["status"], **by("maps")})
        for _ in range(3):
            self.now += 60
            self.tick()
        self.assertEqual(self.status(card), "To Do")
        self.h.snapshot("shutdown")
        self.h = self.hub()                                    # hubd restarted: the journal is folded again
        self.tick()
        self.assertEqual(self.status(card), "To Do")
        self.assertEqual(self.rec(card)["by"], "maps")
        self.launch("maps-b", card)
        self.assertEqual(self.status(card), "In Progress")

    def test_a_restart_without_a_snapshot_moves_nothing_either(self):
        card = self.card()
        self.launch("maps-a", card)
        self.backlog("task", "edit", card, "-s", "To Do")
        self.h = self.hub()                                    # hubd died: the tail of the journal is folded
        self.tick()
        self.assertEqual(self.status(card), "To Do")


class Stop(Case):
    def test_a_card_moved_right_before_the_stop_has_its_fact(self):
        from core import boardfiles
        card = self.card()
        self.ask("maps-a", card)
        self.raise_ready()                                     # its writer is on the way, no tick after it
        boardfiles.finish(self.h)
        self.assertEqual(self.status(card), "In Progress")
        self.assertIn("hub", self.rec(card))

    def test_a_held_lock_does_not_hold_the_stop(self):
        from core import boardfiles
        card = self.card()
        with mock.patch.object(boardfiles, "STOP_WAIT", 0.1), minibacklog.writing(self.path):
            self.ask("maps-a", card)
            self.raise_ready()
            boardfiles.finish(self.h)                          # back while the lock is held
        self.settle()                                          # the lock is free, the core has recorded its last
        self.assertEqual(self.status(card), "To Do")


class Failures(Case):
    def test_an_unreadable_board_does_not_stop_the_executor(self):
        card = self.card()
        with open(self.file(card), "wb") as f:
            f.write(b"---\nid: TASK-1\nstatus: \xff\xfe\n---\n")
        out = io.StringIO()
        with redirect_stdout(out):
            self.launch("maps-a", card)
        self.assertIn(f"card {card} of maps not moved to In Progress", out.getvalue())
        self.assertEqual(len([d for d in self.h.state["delegations"].values() if d["session"] == "maps-a"]), 1)

    def test_a_held_backlog_lock_holds_neither_the_core_nor_the_executor(self):
        from core import boardfiles
        card, out = self.card(), io.StringIO()
        held, release = threading.Event(), threading.Event()

        def hold():
            with minibacklog.writing(self.path):
                held.set()
                release.wait(20)
        holder = threading.Thread(target=hold, daemon=True)
        holder.start()
        self.addCleanup(holder.join, 20)
        self.addCleanup(release.set)
        self.assertTrue(held.wait(10))
        with mock.patch.object(boardfiles, "LOCK_WAIT", 0.2), redirect_stdout(out):
            self.ask("maps-a", card)
            self.raise_ready()                                 # back while the lock is held
            self.assertFalse(release.is_set())
            self.assertIn("maps-a", self.h.state["sessions"])
            self.settle()                                      # its own wait is over too
        self.assertIn("not moved to In Progress: TimeoutError", out.getvalue())
        self.assertEqual(self.status(card), "To Do")

    def test_a_lock_released_in_time_only_delays_the_move(self):
        card = self.card()
        with minibacklog.writing(self.path):
            self.ask("maps-a", card)
            self.raise_ready()
            self.assertEqual(self.status(card), "To Do")
        self.settle()
        self.assertEqual(self.status(card), "In Progress")


class NobodysEdit(Case):
    def owner_says(self):
        mid = f"m{self.h.record('message.received', None, {'to': 'maps', 'text': 'next: the dark theme', **OWNER})['seq']}"
        self.h.record("turn.started", "maps", {"marker": mid, "prompt_head": "next"})
        self.h.record("turn.stopped", "maps", {})
        self.assertEqual(self.h.state["messages"][mid]["state"], "delivered")

    def test_the_lag_is_the_same_before_and_after_the_move(self):
        card = self.card()
        self.owner_says()
        later = self.now + 3600
        before = self.facts(later)["lag"]
        self.assertEqual((before["owner"], before["delegations"]), (1, 0))
        self.now += 60
        self.launch("maps-a", card)
        self.assertEqual(self.status(card), "In Progress")
        self.assertIn("hub", self.rec(card))
        self.assertEqual(self.facts(later)["lag"], before)
        self.assertEqual(os.path.getmtime(self.file(card)), OLD)   # portable: the time os.utime set (card)

    def test_a_board_without_a_lag_gets_none(self):
        card = self.card()
        self.launch("maps-a", card)
        self.assertNotIn("lag", self.facts(self.now + 3600))

    def test_it_neither_judges_a_hand_in_nor_looks_like_a_strangers_edit(self):
        card = self.card()
        self.launch("maps-a", card)
        d = [d for d in self.h.state["delegations"].values() if d["session"] == "maps-a"][-1]
        self.now += 60
        self.h.record("session.started", "maps-a", {})
        self.h.record("turn.started", "maps-a", {"marker": d["message"], "prompt_head": "task"})
        self.h.record("turn.result", "maps-a", {"text": "Done"})
        self.h.record("turn.stopped", "maps-a", {})
        self.now += 600
        self.h.record("session.close_requested", "maps-a", {"retire": True})
        self.assertEqual(self.facts()["cards"][card]["kind"], "unsorted")
        # the hub's move after the hand-in (a slow writer, a second launch that went away) clears nothing
        self.h.record("direction.card", None, {"slug": "maps", "card": card, "fields": ["status"], "channel": "core",
                                               "owner": False, "sender": board.CORE})
        self.assertNotIn("judged", self.rec(card))
        self.assertEqual(self.facts()["cards"][card]["kind"], "unsorted")

    def test_the_board_names_the_hub_and_keeps_the_leads_edit(self):
        card = self.card()
        self.h.record("direction.card", None, {"slug": "maps", "card": card, "fields": ["create"], **by("maps")})
        edit = dict(self.rec(card))
        self.now += 60
        self.launch("maps-a", card)
        self.assertEqual(self.rec(card), {**edit, "hub": self.now})
        self.assertNotIn("touched", self.h.state["boards"]["maps"])
        st, cards = self.h.state, direction.cards(self.path)
        st = {**st, "sessions": {k: v for k, v in st["sessions"].items() if k != "maps-a"}}   # nobody is left on it
        f = board.facts(st, "maps", cards, self.now)["cards"][card]
        self.assertEqual(f, {"kind": "idle", "last": {"ts": self.now, "by": "hub", "hub": True}})
        self.assertIn("(the hub, for a raised executor)", board.verdict(f))
        self.now += 60
        self.h.record("direction.card", None, {"slug": "maps", "card": card, "fields": ["title"], **by("maps")})
        self.assertEqual(board.last_edit(self.rec(card), {}), {"ts": self.now, "by": "maps"})   # a later edit is the last one

    def test_only_the_core_speaks_for_the_hub(self):
        # the same words from the mailbox (src cli) are an edit by whoever sent them
        st, _acts, why = reducer.reduce(self.h.state, {
            "seq": self.h.state["seq"] + 1, "ts": self.now, "type": "direction.card", "entity": None, "src": "cli",
            "data": {"slug": "maps", "card": "TASK-1", "fields": ["status"], "channel": "core", "sender": "core"}})
        self.assertIsNone(why)
        self.assertNotIn("hub", st["boards"]["maps"]["cards"]["TASK-1"])


class Folder(Case):
    def test_a_renamed_direction_is_found(self):
        card = self.card()
        self.ask("maps-a", card)
        direction.rename("maps", "geo")
        self.path = os.path.join(self.root, "geo")
        self.tick()
        self.assertEqual(self.status(card), "In Progress")
        self.assertIn("hub", self.h.state["boards"]["geo"]["cards"][card])   # where the board's facts look for it

    def test_the_file_time_survives_to_the_nanosecond(self):
        card = self.card()
        os.utime(self.file(card), ns=(OLD * 10**9 + 7, OLD * 10**9 + 123456700))
        before = os.stat(self.file(card)).st_mtime_ns   # portable: as this disk keeps what os.utime set
        self.assertTrue(minibacklog.start(self.path, card, timeout=5))
        self.assertEqual(os.stat(self.file(card)).st_mtime_ns, before)   # portable: the time os.utime set, years ago
        self.assertFalse(minibacklog.start(self.path, card, timeout=5))   # not To Do any more
        self.backlog("task", "edit", card, "-s", "To Do")
        self.assertGreater(os.path.getmtime(self.file(card)), OLD + 1)   # portable: years apart; a session's edit is fresh

    def test_the_write_waits_out_a_reader_as_the_platform_does(self):
        card = self.card()
        with mock.patch.object(platforms.current, "replace", side_effect=platforms.current.replace) as replace:
            self.assertTrue(minibacklog.start(self.path, card, timeout=5))
        self.assertEqual(replace.call_count, 1)                # Windows: os.replace alone is refused while the page reads

    def test_a_core_started_before_the_update_still_writes_decisions(self):
        # a hubd in memory loads modules/directions late, from the updated tree, beside its earlier core.lock
        from core import lock
        with mock.patch.object(lock, "exclusive", lambda path: platforms.current.exclusive(path)):
            path = direction.record_decision(self.path, 7, "use tiles", "maps", self.now)
        self.assertTrue(os.path.isfile(path))


class Page(unittest.TestCase):
    def test_the_setting_is_a_switch_on_the_page_off_by_default(self):
        from core import boardfiles
        from modules.web import settings
        row = {r["key"]: r for r in settings.view({}, {})}["board.start_cards"]
        self.assertEqual((row["value"], row["advanced"]), (False, False))
        cfg = {}
        settings.put(cfg, "board.start_cards", True)           # what the page writes is what the core reads
        self.assertTrue(boardfiles.starts_cards(cfg))
        settings.put(cfg, "board.start_cards", False)
        self.assertFalse(boardfiles.starts_cards(cfg))


if __name__ == "__main__":
    unittest.main()
