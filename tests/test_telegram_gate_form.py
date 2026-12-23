"""The form the gate of the bus reads (core/busgate.py) in Telegram: what goes to the Bot API is the form as it is written —
no Markdown, no link in place of its address, no title in place of a number — and the press says so. A card without the mark
goes as before."""
import tests  # noqa: F401
import html
import re
import unittest

from core import liaison
from tests import test_bus_gate as gate
from tests import test_telegram as base
from tests.test_web_gate_form import BLANKS, QUESTIONS, Hub, flat


def read(text):
    """What the chat shows of a message: its text after Telegram parsed the markup, with the address of every link that is
    not its own text."""
    text = re.sub(r'<a href="([^"]*)">(.*?)</a>', lambda m: m[2] if m[1] == m[2] else f"{m[2]} (LINK {m[1]})", text)
    return html.unescape(re.sub(r"</?(?:b|i|s|code|pre|blockquote)[^>]*>", "", text))


class GateForm(base.TelegramTest):
    def setUp(self):
        super().setUp()
        self.hub = Hub()
        self.hub.setUp()

    def ask(self, question, text, rid="r1"):
        """The liaison asks: its fact is in the journal, on the state of the hub -> the card's messages, as sent and edited."""
        self.hub.asked("The cart is ready.")
        self.j.append("core.snapshot", None, {"why": "test", "state": self.hub.st})
        fact = {"request_id": rid, "tool": "AskUserQuestion", "interactive": True, "input": gate.form(text, question=question)}
        self.j.append("permission.requested", liaison.NAME, fact)
        self.assertIsNone(self.hub.ev("permission.requested", liaison.NAME, src="hook", **fact))
        self.hub.ev("turn.ended", liaison.NAME, src="hook")
        self.bot.tick()
        return self.fake.sent()[-1], self.fake.sent("editMessageText")[-1]

    def press(self, message, label="Send"):
        """The button of the card -> the fact the bot put for the core."""
        key = next(b["callback_data"] for row in message["reply_markup"]["inline_keyboard"] for b in row if b["text"] == label)
        self.spooled()
        self.bot.on_callback({"id": "1", "from": {"id": base.OWNER}, "data": key,
                              "message": {"message_id": 101, "chat": {"id": base.OWNER, "type": "private"}}})
        (data,) = [e["data"] for e in self.spooled() if e["type"] == "permission.answered"]
        return data

    def test_the_form_goes_as_it_is_written(self):
        for n, text in enumerate(gate.AsItIsWritten.TEXTS):
            with self.subTest(text=text):
                question = f"To: {gate.CONTACT}. Send? {QUESTIONS[n % len(QUESTIONS)]} `maps` q1 docs/spec.md ({n})"
                sent, card = self.ask(question, text, rid=f"r{n}")
                self.assertTrue(flat(read(sent["text"])).endswith(flat(question)), sent["text"])
                self.assertIn(flat(question), flat(read(card["text"])))
                self.assertIn(flat(text), flat(read(card["text"])))
                self.assertNotIn("<a ", card["text"])

    def test_no_run_of_blank_characters_pushes_the_end_out_of_sight(self):
        for n, blank in enumerate(BLANKS):
            for run in (blank * 400, f"\n{blank}" * 60):
                with self.subTest(blank=ascii(blank), between_lines=run[0] == "\n"):
                    _, card = self.ask(f"To: {gate.CONTACT}. Send? ({n}, {len(run)})", f"The cart is ready.{run}We agree to pay $500",
                                       rid=f"r{n}-{len(run)}")
                    between = re.search(r"The cart is ready\.(\s*)We agree to pay \$500", read(card["text"]))[1]
                    self.assertRegex(between, r"\A(?: |\n\n?.?)\Z")   # a space, a line break or an empty line

    def test_a_long_question_with_blanks_at_its_end_keeps_its_buttons(self):
        # over one message, with nothing but blanks in the last part: Telegram refuses an empty message, and the buttons are on it
        for n, question in enumerate((f"To: {gate.CONTACT}. " + "a" * 3786 + "\n" * 9, f"To: {gate.CONTACT}. Send?" + "\n" * 8000 + "The end")):
            with self.subTest(n=n):
                before = len(self.fake.sent())
                self.ask(question, "The cart is ready.", rid=f"r{n}")
                sent = [m for m in self.fake.sent()[before:]]
                self.assertTrue(all(read(m["text"]).strip() for m in sent), [m["text"][-20:] for m in sent])
                self.assertIn("reply_markup", sent[-1])

    def test_the_press_says_it_was_shown_so_and_the_text_goes(self):
        text = gate.AsItIsWritten.TEXTS[-1]
        sent, _ = self.ask(gate.QUESTION, text)
        data = self.press(sent)
        self.assertEqual((data["plain"], data["picked"]), (True, {gate.QUESTION: [0]}))
        self.assertIsNone(self.hub.ev("permission.answered", liaison.NAME, src="telegram", **data))
        self.assertIsNone(self.hub.send(text=text)[1])

    def test_a_text_too_long_for_one_message_is_no_press(self):
        text = "The cart is ready. " * 250   # over 4096: the edit with the descriptions is refused
        self.fake.fail["editMessageText"] = [(400, "Bad Request: message is too long")]
        self.hub.asked(text)
        self.j.append("core.snapshot", None, {"why": "test", "state": self.hub.st})
        self.j.append("permission.requested", liaison.NAME, {"request_id": "r1", "tool": "AskUserQuestion", "interactive": True,
                                                             "input": gate.form(text)})
        self.bot.tick()
        self.assertNotIn("picked", self.press(self.fake.sent()[-1]))

    def test_the_gate_off_the_card_goes_as_before(self):
        self.hub.ev("core.started", None, src="core", bus_verbatim=1)
        sent, card = self.ask(gate.QUESTION, "**ready** [tiles](https://example.org/x)")
        self.assertIn("<b>ready</b>", card["text"])
        self.assertIn('<a href="https://example.org/x">tiles</a>', card["text"])
        self.assertNotIn("plain", self.press(sent))


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(GateForm(n) for n in GateForm.__dict__ if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
