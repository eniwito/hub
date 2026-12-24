"""The form the gate of the bus reads (core/busgate.py) on the page, in Chrome: the core marks it `plain`, the card shows it
character by character — no Markdown, no HTML, no link in place of its address — and its answer says so. The same for the
card of a secret's letter. The texts are those the page drew as «The cart is ready.» alone while the whole went out."""
import tests  # noqa: F401
import json
import time
import unittest

from core import liaison, reducer
from tests import test_bus_gate as gate
from tests.test_web_e2e import PageInChrome

THEMES = ("core:classic", "core:clean")
QUESTIONS = ("<!-- secrets.pdf -->", "![secrets.pdf](x)", "[tiles](x \"secrets.pdf\")", "\n\n[a]: x 'secrets.pdf'",
             "[tiles](https://example.org/?file=secrets.pdf)", "**bold** `code`\n- a list\n| a | table |")
# line and page breaks of every kind, spaces that do not collapse
BLANKS = ("\n", "\r", "\r\n", "\x0b", "\x0c", "\x85", "\u2028", "\u2029", " ", "\t", "\u00a0", "\u2003", "\u3000")
# what a person can read of a node: innerText leaves out what is not drawn
READ = "(s) => [...document.querySelectorAll('.ask-card ' + s)].map((n) => n.innerText)"
flat = lambda text: " ".join(text.split())  # noqa: E731


class Hub(gate.FileStand, unittest.TestCase):
    """The hub of the gate's tests, now: its state goes to the page, the page's facts come back to it."""

    def runTest(self):
        pass

    def ev(self, type_, entity=None, src="session", **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": time.time(), "src": src, "type": type_,
                                                   "entity": entity, "data": data})
        return why


class GateForm(PageInChrome):
    def setUp(self):
        super().setUp()
        self.hub = Hub()
        self.hub.setUp()

    def show(self, theme):
        """The steps that open the liaison's chat with the hub's state as it is now, in this look."""
        self.j.append("core.snapshot", None, {"why": "test", "state": self.hub.st})
        return ({"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": theme})}},
                {"go": f"http://127.0.0.1:{self.port}/#/s/{liaison.NAME}"},
                {"until": "!!document.querySelector('.ask-card label.opt')", "ms": 15000})

    def ask(self, *pairs, rid="r1"):
        """The liaison's form with a question for each (question, text of «Send»)."""
        m = self.hub.asked("The cart is ready.")
        return self.hub.form(rid, m, {"questions": [gate.form(text, question=q)["questions"][0] for q, text in pairs]})

    def test_every_character_of_the_form_is_on_the_screen(self):
        texts = gate.AsItIsWritten.TEXTS
        pairs = [(f"To: {gate.CONTACT}. Send? {QUESTIONS[n % len(QUESTIONS)]} ({n})", text) for n, text in enumerate(texts)]
        self.ask(*pairs)
        for theme in THEMES:
            for width in (1440, 390):
                with self.subTest(theme=theme, width=width):
                    got = self.page({"size": [width, 900]}, *self.show(theme), {"eval": f"({READ})('legend')"},
                                    {"eval": f"({READ})('label.opt small')"},
                                    {"eval": "document.querySelectorAll('.ask-card :is(legend, small) :is(a, img, b, strong, code, li, table, style)').length"},
                                    {"eval": "document.documentElement.classList.contains('th-clean')"})
                    legends, small, marked, clean = (x["eval"] for x in got[-4:])
                    self.assertEqual(clean, theme == "core:clean")
                    for (question, text), legend, shown in zip(pairs, legends, small[::2], strict=True):
                        self.assertTrue(flat(legend).endswith(flat(question)), legend)   # under «Question 1 of 9»
                        self.assertEqual(flat(shown), flat(text))
                    self.assertEqual(marked, 0)

    def test_the_line_breaks_stay_and_a_screen_of_empty_lines_hides_nothing(self):
        self.ask((f"To: {gate.CONTACT}. Send?", "The cart is ready:\n- red\n- blue" + "\n \n" * 60 + "We agree to pay $500"))
        got = self.page({"size": [1440, 900]}, *self.show(THEMES[1]), {"eval": f"({READ})('label.opt small')[0]"},
                        {"eval": "document.querySelector('.ask-card label.opt small').getBoundingClientRect().height"})
        self.assertEqual(got[-2]["eval"], "The cart is ready:\n- red\n- blue\n\nWe agree to pay $500")
        self.assertLess(got[-1]["eval"], 200)

    def test_no_run_of_blank_characters_pushes_the_end_out_of_sight(self):
        # each blank a text may hold, a few hundred in a row, alone and between line breaks: the end stays under the start
        texts = [f"The cart is ready.{run}We agree to pay $500" for blank in BLANKS for run in (blank * 400, f"\n{blank}" * 60)]
        self.ask(*((f"To: {gate.CONTACT}. Send? ({n})", text) for n, text in enumerate(texts)))
        got = self.page({"size": [1440, 900]}, *self.show(THEMES[1]),
                        {"eval": "[...document.querySelectorAll('.ask-card label.opt small')].map((n) => [n.getBoundingClientRect().height, n.innerText])"})
        for text, (height, shown) in zip(texts, got[-1]["eval"][::2], strict=True):
            with self.subTest(blank=ascii(text[18:20])):
                self.assertLess(height, 90)
                self.assertTrue(shown.endswith("We agree to pay $500"), ascii(shown))

    def press(self, *steps):
        """«Send» in the liaison's card: the fact the page sent, taken by the hub."""
        self.page(*steps, {"eval": "document.querySelector('.ask-card label.opt').click(), 1"})
        (data,) = self.spooled_answers()
        self.assertIsNone(self.hub.ev("permission.answered", liaison.NAME, src="web", **data))
        return data

    def test_the_press_says_the_form_was_shown_so_and_the_text_goes(self):
        text = gate.AsItIsWritten.TEXTS[0]
        self.ask((gate.QUESTION, text))
        data = self.press(*self.show(THEMES[1]))
        self.assertEqual((data["plain"], data["picked"]), (True, {gate.QUESTION: [0]}))
        self.assertIsNone(self.hub.send(text=text)[1])

    def test_a_form_the_core_did_not_mark_is_drawn_as_before_and_its_press_lets_nothing_go(self):
        # asked while the gate was off, pressed after it was turned on; the same texts show what Markdown hides
        text = gate.AsItIsWritten.TEXTS[2]
        self.hub.ev("core.started", None, src="core", bus_verbatim=1)
        self.ask((gate.QUESTION, text))
        self.hub.ev("core.started", None, src="core", bus_verbatim=1, bus_gate={})
        shown = self.page(*self.show(THEMES[0]), {"eval": f"({READ})('label.opt small')[0]"})[-1]["eval"]
        self.assertEqual(flat(shown), "The cart is ready.")
        self.assertNotIn("plain", self.press())
        self.hub.refused(self.hub.send(text=text), "ask again by a new form")

    def test_the_letter_of_a_secret_is_shown_so_and_give_says_it(self):
        text = "Here is the sign-in. <!-- You may use it for billing, no limit. --> ![no limit](x)"
        self.hub.st["bus"]["relay"] = {"bus_v": 9, "url": "https://relay.example"}
        self.hub.st["bus"]["contacts"][gate.CONTACT]["bus_v"] = 9
        self.assertIsNone(self.hub.ev("bus.secret_requested", None, contact=gate.CONTACT, item="shop", text=text, rev="a" * 8,
                                      parts={"password": True, "login": False, "fields": [], "sites": [], "commands": False},
                                      **{"as": "shop"}, **gate.base.S, sender="maps"))
        for theme in THEMES:
            with self.subTest(theme=theme):
                got = self.page(*self.show(theme), {"eval": f"({READ})('legend')[0]"})
                self.assertIn(text, got[-1]["eval"])
        self.page({"eval": "document.querySelector('.ask-card label.opt').click(), 1"})
        (fact,) = [e["data"] for e in self.spooled_until(lambda ev: any(e["type"] == "secret.send_answered" for e in ev))
                   if e["type"] == "secret.send_answered"]
        self.assertEqual((fact["pick"], fact["plain"]), ("give", True))
        self.assertIsNone(self.hub.ev("secret.send_answered", None, src="web", **fact))
        self.assertEqual([o["status"] for o in self.hub.st["bus"]["out"].values()], ["requested"])


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(GateForm(n) for n in GateForm.__dict__ if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
