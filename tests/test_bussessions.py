"""`hub bus sessions`: on a hub of hundreds of sessions its output passed Claude Code's threshold, the liaison got the
first 2 KB of it and passed letters to the wrong session."""
import tests  # noqa: F401 — keeps the machine's settings out
import io
import tempfile
import unittest
from contextlib import redirect_stdout

from core import buscli, chatscli, liaison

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
            self.assertEqual(len(out.splitlines()), 271)

    def test_a_few_sessions_get_lines_of_120(self):
        self.assertEqual(max(map(len, run(state(3)).splitlines())), 120)

    def test_more_than_can_fit_says_how_many_are_left_out(self):
        out = run(state(3000))
        self.assertLess(len(out.encode()), THRESHOLD - 5_000)
        left = 3001 - (len(out.splitlines()) - 1)
        self.assertIn(f"{left} more", out.splitlines()[-1])

    def test_a_long_name_is_whole_and_bare(self):
        rows = {f"a-project-with-a-really-long-session-name-{i:04}": {"state": "idle", "about": "maps " * 20} for i in range(500)}
        self.assertEqual(names(run({"sessions": rows})), sorted(rows))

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
        self.assertEqual(names(out), ["billing", "shop", "zeta-hub"])   # the hub session always; not a removed one, not an executor
        self.assertTrue(out.splitlines()[0].endswith("the ledger"))   # not cut
        self.assertEqual(names(run(st, "shop", "billing"))[0], "shop")
        self.assertEqual(run(st, "BILLING ledger"), out)       # the words in one pair of quotes

    def test_another_ending_of_a_word_is_found_and_a_short_word_is_a_whole_one(self):
        st = state(3, **self.MORE)
        self.assertEqual(names(run(st, "invoicing", "refunded")), ["billing", "zeta-hub"])
        self.assertIn("no session has any", run(st, "ink"))    # "link" is another word

    def found(self, *words, **about):
        return names(run({"sessions": {k.replace("_", "-"): {"state": "idle", "about": v} for k, v in about.items()}}, *words))

    def test_the_little_words_of_a_letter_do_not_outweigh_its_matter(self):
        self.assertEqual(self.found(*"The refund of the invoice was charged twice".split(),
                                    docs="the texts of the site, what was written for it", money="refunds and invoices")[0], "money")

    def test_a_session_named_exactly_so_is_first(self):
        self.assertEqual(self.found("api-dev", api_dev="", an_api_dev="the api dev archive")[0], "api-dev")

    def test_the_middle_of_another_word_is_the_weakest(self):
        self.assertEqual(self.found("rate", art="generated decorated pictures", money="the exchange rate"), ["money", "art"])

    def test_a_plural_of_a_short_word(self):
        self.assertEqual(self.found("banks", money="bank card limits", maps="tiles"), ["money"])

    def test_a_script_without_spaces(self):
        a, b, c = (chr(0x4e00 + i) for i in range(3))
        self.assertEqual(self.found(b + c, money=a + b + c + a, maps=a + a), ["money"])

    def test_a_phrase_of_such_a_script_and_a_word_with_a_glued_ending(self):
        a, b, c, d = (chr(0x4e00 + i) for i in range(4))
        self.assertEqual(self.found(a + b + c + d, money=d + d + a + b, maps=d + a), ["money"])
        refund, to = chr(0xd658) + chr(0xbd88), chr(0xc744)   # Korean
        self.assertEqual(self.found(refund + to, money=refund + " " + to, maps=to), ["money"])

    def test_other_endings(self):
        for word, about in (("invoicing", "invoices and refunds"), ("deployments", "deploy of the site"), ("prices", "pricing"),
                            ("images", "imaging"), ("caches", "caching"), ("notify", "notifications")):
            self.assertEqual(self.found(word, right=about, wrong="tiles of the maps"), ["right"])
        greek = "".join(map(chr, range(0x3b1, 0x3b8)))   # seven letters, then endings
        self.assertEqual(self.found(greek + chr(0x3bc) * 3, right=greek + chr(0x3bf), wrong="tiles"), ["right"])
        for word, about in (("contact", "a contract"), ("without", "with"), ("something", "some"), ("database", "data")):
            self.assertIn("no session has any", run({"sessions": {"maps": {"state": "idle", "about": about}}}, word))

    def test_a_vowel_sign_does_not_cut_a_word(self):
        ka, i, la, na = (chr(n) for n in (0x915, 0x93f, 0x932, 0x928))   # Hindi letters and a vowel sign
        self.assertEqual(self.found(ka + i + la + i + na, money=ka + i + la + i + na, maps=na + i + ka + " " + la), ["money"])

    def test_an_emoji_is_not_a_word(self):
        sign, heart, gear = chr(0xfe0f), chr(0x2764), chr(0x2699)
        self.assertEqual(self.found(heart + sign, "refund", maps=gear + sign + " tiles", money="refund"), ["money"])
        self.assertEqual(self.found(heart + sign + "billing", maps="tiles", money="billing"), ["money"])

    def test_a_phrase_of_thai(self):
        a, i, b, c = (chr(n) for n in (0xe01, 0xe34, 0xe19, 0xe2b))   # letters and a vowel sign
        self.assertEqual(self.found(c + a + i + b, money=a + i + b, maps=b + b), ["money"])

    def test_the_grammar_of_a_japanese_phrase_does_not_outweigh_its_matter(self):
        please = "".join(map(chr, (0x3066, 0x304f, 0x3060, 0x3055, 0x3044)))
        bill, write = chr(0x767a) + chr(0x7968), chr(0x66f8)
        self.assertEqual(self.found(bill + please, docs=write + please, money=bill)[0], "money")

    def test_a_name_typed_with_other_words(self):
        self.assertEqual(self.found("api-dev", "refund", api_dev="", an_api_dev="api dev refund")[0], "api-dev")
        self.assertEqual(self.found("api", "schema", api="", docs="the api schema")[0], "api")

    def test_the_label_of_the_hub_session_is_not_a_word_of_it(self):
        st = state(0, auth={"state": "idle", "about": "login and access"})
        self.assertEqual(names(run(st, "login", "session", "expired")), ["auth", "zeta-hub"])

    def test_the_hub_session_stays_when_the_found_do_not_fit(self):
        st = state(1500)
        st["sessions"]["zeta-hub"]["about"] = "reptiles"
        out = run(st, "tiles")
        self.assertIn("more", out.splitlines()[-2])
        self.assertEqual(out.splitlines()[-1], "zeta-hub — hub session · reptiles")

    def test_long_words_of_the_matter_outweigh_with_and_from(self):
        self.assertEqual(self.found(*"Please check this invoice from the office with a refund".split(),
                                    docs="works with texts from this site", money="invoices and refunds")[0], "money")

    def test_a_name_the_letter_only_mentions_is_not_first(self):
        self.assertEqual(self.found(*"invoice refund ledger shown on the site".split(),
                                    site="pages of the landing", money="invoices, refunds, the ledger")[0], "money")

    def test_a_word_of_everyone_still_fits(self):
        out = run(state(400), "tiles")
        self.assertLess(len(out.encode()), THRESHOLD - 5_000)
        self.assertEqual(len(out.splitlines()), 401)

    def test_nothing_found_names_the_hub_session(self):
        self.assertIn("pass it to the hub session: zeta-hub", run(state(), "submarine"))
        self.assertIn("submarine", run({"sessions": {"maps": {"state": "idle"}}}, "submarine"))

    def test_another_session_has_no_part_in_it(self):
        with self.assertRaises(SystemExit):
            run(state(3), "maps", me="billing")


class Critics(unittest.TestCase):
    """The critics of the core (core/critic.py) sleep by hundreds next to the sessions; they get no letters."""
    ROWS = {"critic-maps": {"state": "asleep", "critic": True, "about": "reviews the tiles"},
            "maps": {"state": "asleep", "about": "the tiles"},
            # by the core's mark, not by the name: a session of the owner's from before the critics took it
            "critic-notes": {"state": "idle", "about": "notes on the tiles"}}

    def test_they_are_not_offered_an_ordinary_sleeping_session_is(self):
        for words in ((), ("tiles",)):
            self.assertEqual(sorted(names(run({"sessions": self.ROWS}, *words))), ["critic-notes", "maps"])

    def passed(self, main, to):
        puts, out = [], io.StringIO()
        with redirect_stdout(out):
            code = main(["pass", "b1", to], lambda *a, **k: puts.append(a[0]))   # None: the core has not answered yet
        return code, out.getvalue(), puts

    def bus(self, argv, put):
        return buscli.main(argv, put, lambda: {"sessions": self.ROWS, "bus": {}}, tempfile.gettempdir(), me=liaison.NAME,
                           rejected={})

    def chats(self, argv, put):
        return chatscli.main(argv, put, lambda: {"sessions": self.ROWS}, {})

    def test_a_letter_or_a_chat_message_is_not_passed_to_one(self):
        for main, asked in ((self.bus, "bus.pass_requested"), (self.chats, "chat.pass_requested")):
            code, out, puts = self.passed(main, "critic-maps")
            self.assertEqual((code, puts), (1, []))
            self.assertIn("critic-maps is a critic", out)
            for name in ("maps", "critic-notes", "nobody"):   # nobody — the core's own refusal
                self.assertEqual(self.passed(main, name)[2], [asked])


if __name__ == "__main__":
    unittest.main()
