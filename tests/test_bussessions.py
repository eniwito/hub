"""`hub bus sessions`: on a hub of hundreds of sessions its output passed Claude Code's threshold, the liaison got the
first 2 KB of it and passed letters to the wrong session."""
import tests  # noqa: F401 — keeps the machine's settings out
import io
import unittest
from contextlib import redirect_stdout

from core import buscli, liaison

THRESHOLD = 30_000   # bytes, not characters: past it Claude Code saves a command's output to a file and shows 2 KB of it


def state(n=200, about="{i} keeps the tiles of the city maps, their cache and the nightly export of them " * 6, **more):
    rows = {f"worker-with-a-long-name-{i:04}": {"state": "asleep", "about": about.format(i=i)} for i in range(n)}
    rows["zeta-hub"] = {"state": "idle", "kind": "hub", "about": "hands out\nwork"}
    rows[liaison.NAME] = {"state": "idle", "liaison": True, "about": "the liaison"}
    return {"sessions": {**rows, **more}, "bus": {}}


def run(st, *words, me=liaison.NAME):
    out = io.StringIO()
    with redirect_stdout(out):
        code = buscli.main(["sessions", *words], None, lambda: st, "/nonexistent", me=me)
    assert code == 0, (code, out.getvalue())
    return out.getvalue().rstrip("\n")


def names(text):
    return [line.split(" — ")[0] for line in text.splitlines()]


class Everyone(unittest.TestCase):
    def test_hundreds_of_sessions_fit_whole_the_hub_session_first(self):
        for n in (200, 500):
            st = state(n)
            out = run(st)
            self.assertLess(len(out.encode()), THRESHOLD - 5_000)
            self.assertEqual(names(out), ["zeta-hub", *sorted(k for k in st["sessions"] if k.startswith("worker"))])
            self.assertIn("zeta-hub — hub session · hands out work", out)
            self.assertLessEqual(max(map(len, out.splitlines())), 120)

    def test_letters_of_two_bytes_fit_too(self):
        greek = "".join(map(chr, range(0x3b1, 0x3c1))) + " "
        for words in ((), (greek.strip(),)):
            out = run(state(270, about=greek * 20), *words)
            self.assertLess(len(out.encode()), THRESHOLD - 5_000)
            self.assertEqual(len(out.splitlines()), 270 if words else 271)

    def test_a_few_sessions_get_lines_of_120(self):
        self.assertEqual(max(map(len, run(state(3)).splitlines())), 120)

    def test_more_than_can_fit_says_how_many_are_left_out(self):
        out = run(state(3000))
        self.assertLess(len(out.encode()), THRESHOLD - 5_000)
        left = 3001 - (len(out.splitlines()) - 1)
        self.assertIn(f"{left} more", out.splitlines()[-1])

    def test_no_sessions(self):
        self.assertEqual(run({"sessions": {}}), "no sessions to pass to")
        self.assertEqual(run({"sessions": {}}, "maps"), "no sessions to pass to")


class ByWords(unittest.TestCase):
    MORE = {"billing": {"state": "parked", "about": "Payments: " + "invoices and refunds, " * 20 + "the ledger"},
            "shop": {"state": "idle", "about": "the shop's pages, a link to billing"},
            "old-billing": {"state": "removed", "about": "billing"},
            "helper": {"state": "idle", "role": "executor", "about": "billing"}}

    def test_any_word_the_most_words_first_the_line_in_full(self):
        st = state(**self.MORE)
        out = run(st, "BILLING", "ledger")
        self.assertEqual(names(out), ["billing", "shop"])      # not a removed one, not an executor
        self.assertTrue(out.splitlines()[0].endswith("the ledger"))
        self.assertEqual(names(run(st, "shop", "billing"))[0], "shop")
        self.assertEqual(run(st, "BILLING ledger"), out)       # the words in one pair of quotes

    def test_another_ending_of_a_word_is_found_and_a_short_word_is_a_whole_one(self):
        st = state(3, **self.MORE)
        self.assertEqual(names(run(st, "invoicing", "refunded")), ["billing"])
        self.assertIn("no session has any", run(st, "ink"))    # "link" is another word

    def test_a_word_of_everyone_still_fits(self):
        out = run(state(400), "tiles")
        self.assertLess(len(out.encode()), THRESHOLD - 5_000)
        self.assertEqual(len(out.splitlines()), 400)

    def test_nothing_found_names_the_hub_session(self):
        self.assertIn("pass it to the hub session: zeta-hub", run(state(), "submarine"))
        self.assertIn("submarine", run({"sessions": {"maps": {"state": "idle"}}}, "submarine"))

    def test_another_session_has_no_part_in_it(self):
        with self.assertRaises(SystemExit):
            run(state(3), "maps", me="billing")


if __name__ == "__main__":
    unittest.main()
